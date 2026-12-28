"""Synthetic, local contracts for form contents, question order and stale drafts."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import unittest


SCRIPTS = (Path(__file__).resolve().parents[1] / "experts/guthon-warehouse-assistant"
           / "skills/wms-flow-entry/scripts")
plan = runpy.run_path(str(SCRIPTS / "plan_draft.py"))["plan"]
check = runpy.run_path(str(SCRIPTS / "check_draft.py"))["check"]


def field(name, **attributes):
    return dict({"FIELD_ID": name, "visible": True, "editable": True, "required": False},
                **attributes)


def job():
    context = dict(project="P", account="A", org="O", epoch="E")
    schema = dict(status="schema_ready", protocol="WMS_FORM1", billType="TEST_NEW",
                  version="v1", canDraft=True, headerFields=[field("Note")])
    return dict(scope=context, schemaScope=dict(context), schema=schema,
                draft=dict(billType="TEST_NEW", version="v1"))


class FormEvidenceTests(unittest.TestCase):
    def test_no_business_content_is_never_complete(self):
        task = job()
        task["schema"]["headerFields"].extend([
            field("Auto", required=True, hasDefault=True, FIELD_NAME="默认值"),
            field("Hidden", required=True, visible=False, FIELD_NAME="内部项"),
        ])
        for header in ({}, {"Note": "  "}, {"Auto": ""}):
            task["draft"]["header"] = header
            result = plan(task)
            self.assertEqual((result["status"], result["question"]), ("draft_only", ""))
            self.assertNotIn("内部项", str(result))
            self.assertIn("还没有本次录入", result["message"])
        task["draft"]["header"] = {"Note": "0"}
        self.assertEqual(plan(task)["status"], "draft_checked")

    def test_default_only_rows_need_verification_even_with_a_filled_header(self):
        task = job()
        fields = [field("Unit", FIELD_NAME="单位", hasDefault=True),
                  field("Tag", FIELD_NAME="标记")]
        task["schema"].update(acceptLabels=True, lineFields=fields, minLines=1,
                              sections=[dict(id="Other", fields=fields, minRows=1)])
        task["draft"].update(header={"Note": "0002"}, lines=[{"Unit": "模板单位"}],
                             sections={"Other": [{"Unit": "0", "Tag": ""}]})
        result = plan(task)
        self.assertEqual((result["status"], result["question"]), ("draft_only", ""))
        self.assertEqual([(r["group"], r["row"]) for r in result["verify"]],
                         [("lines", 1), ("Other", 1)])
        self.assertNotIn("模板单位", str(result))
        task["draft"]["lines"][0]["Tag"] = "000"
        self.assertEqual([r["group"] for r in plan(task)["verify"]], ["Other"])
        task["draft"]["sections"]["Other"][0]["Tag"] = "0"
        self.assertEqual(plan(task)["status"], "draft_checked")

    def test_default_date_alone_is_not_proof_of_a_new_order(self):
        task = job()
        task["schema"]["headerFields"] = [
            field("Day", required=True, hasDefault=True, DATA_TYPE="DATE")]
        task["draft"]["header"] = {"Day": "2026-12-27"}
        result = plan(task)
        self.assertEqual((result["status"], result["question"]), ("draft_only", ""))
        self.assertEqual([(x["group"], x["field"]) for x in result["verify"]], [("header", "Day")])
        self.assertNotIn("2026-12-27", str(result))
        task["schema"]["lineFields"] = [field("Mark")]
        task["draft"]["lines"] = [{"Mark": "001"}]
        self.assertEqual(plan(task)["status"], "draft_checked")

    def test_prefilled_controls_require_evidence_but_employee_text_is_preserved(self):
        task = job()
        task["schema"]["headerFields"] = [
            field("Count", hasDefault=True, inputKind="number", DATA_TYPE="INT"),
            field("Kind", hasDefault=True, inputKind="choice", choices=["甲", "乙"])]
        task["draft"]["header"] = {"Count": "0", "Kind": "乙"}
        result = plan(task)
        self.assertEqual((result["status"], result["counts"]["verify"]), ("draft_only", 2))
        task["schema"]["headerFields"].append(
            field("Mark", required=True, hasDefault=True, DATA_TYPE="VARCHAR"))
        task["draft"]["header"]["Mark"] = "00019"
        self.assertEqual(plan(task)["status"], "draft_checked")
        self.assertNotIn("00019", str(plan(task)))

    def test_default_only_row_whose_values_were_never_returned_is_not_filled(self):
        task = job()
        task["schema"].update(headerFields=[], minLines=1, acceptLabels=True,
                              lineFields=[field("Date", FIELD_NAME="日期", hasDefault=True)])
        for row in ({}, {"日期": ""}, {"日期": "   "}, {"日期": "2028-10-10"}):
            task["draft"].update(fieldMode="labels", lines=[row])
            result = plan(task)
            self.assertNotEqual(result["status"], "draft_checked")
            self.assertNotIn("日期", result["question"])
            self.assertNotIn("2028-10-10", str(result))

    def test_each_minimum_is_independent_and_optional_tables_need_no_rows(self):
        task = job()
        fields = [field("Tag", required=True, FIELD_NAME="标记")]
        task["schema"].update(minLines=2, lineFields=fields, sections=[
            dict(id="Optional", minRows=0, fields=fields),
            dict(id="Other", minRows=1, fields=fields),
        ])
        task["draft"]["lines"] = [{"Tag": "001"}]
        result = plan(task)
        self.assertEqual([(x["group"], x["shortage"]) for x in result["missingOrInvalid"]],
                         [("lines", 1), ("Other", 1)])
        self.assertEqual(result["question"].count("？"), 1)
        task["draft"]["lines"].append({"Tag": "002"})
        result = plan(task)
        self.assertEqual(result["first"]["group"], "Other")
        self.assertIn("附加明细", result["question"])
        self.assertNotIn("Other", result["question"])
        task["draft"]["sections"] = {"Other": [{"Tag": "003"}]}
        self.assertEqual(plan(task)["status"], "draft_checked")

    def test_mandatory_inaccessible_area_does_not_ask_employee_to_supply_system_data(self):
        task = job()
        task["schema"]["sections"] = [dict(id="Hidden", minRows=1, fields=[
            field("Owner", required=True, visible=False, FIELD_NAME="私有字段"),
            field("Code", generated=True, FIELD_NAME="内部编码")])]
        for rows in ([], [{}]):
            task["draft"].update(header={"Note": "0003"}, sections={"Hidden": rows})
            result = plan(task)
            self.assertEqual((result["status"], result["question"]), ("needs_review", ""))
            self.assertNotIn("私有字段", str(result))
            self.assertNotIn("内部编码", str(result))

    def test_one_linked_question_precedes_text_and_missing_rows(self):
        task = job()
        task["schema"].update(minLines=1, lineFields=[field("Note")], sections=[
            dict(id="Other", fields=[field("Memo", required=True, FIELD_NAME="说明"),
                                     field("Method", required=True, linked=True, FIELD_NAME="作业方式")])])
        task["draft"]["sections"] = {"Other": [{}, {}, {"Method": "示例值"}]}
        self.assertEqual(plan(task)["question"], "第1至2行的作业方式填什么？")

    def test_multi_entry_form_is_draft_only_and_corrections_cannot_cross_entry_or_scope(self):
        task = job()
        task["schema"].update(variant="入口甲", mode="native", saveOrder=True)
        task["draft"].update(variant="入口甲", header={"Note": "演练"})
        self.assertEqual(plan(task)["status"], "draft_only")
        first = dict(group="header", row=0, field="Note", before="演练", value="新内容")
        task["edits"] = [first, dict(first, field="Other")]
        for patch in [dict(variant="入口乙"), dict(denied=True), dict(canDraft=False),
                      dict(authorized=False), dict(orderToken="仅测试"), dict(confirm="YES")]:
            with self.subTest(change=patch), self.assertRaises(ValueError):
                plan(dict(task, schema=dict(task["schema"], **patch)))
        with self.assertRaises(ValueError):
            plan(dict(task, schemaScope=dict(task["scope"], epoch="other")))

    def test_stale_cli_never_echoes_values_questions_or_receipts(self):
        task = job()
        task["schema"].update(variant="新入口", headerFields=[
            field("Ask", required=True, FIELD_NAME="过期提示")])
        task["draft"].update(variant="旧入口", header={"Note": "旧资料"})
        for extra in ({}, {"orderToken": "旧回执"}):
            run = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPTS / "plan_draft.py")],
                                 input=json.dumps(dict(task, **extra)).encode(), capture_output=True,
                                 timeout=15)
            self.assertNotEqual(run.returncode, 0)
            self.assertFalse(run.stdout)
            for text in ("过期提示", "旧资料", "旧回执", "旧入口"):
                self.assertNotIn(text, run.stderr.decode("utf-8", errors="replace"))

    def test_permission_envelopes_block_both_field_questions_and_flow_edits(self):
        form = job()
        form["schema"]["headerFields"] = [field("Key", required=True, FIELD_NAME="过期提示")]
        flow = job()
        flow["schema"] = dict(status="schema_ready", protocol="FLOW1", stage="ENTER", billType="F")
        flow.update(draft=dict(stage="ENTER", header={}, lines=[dict(rowId="1", spec="A")]),
                    edit=dict(rowId="1", field="spec", before="A", value="B"))
        self.assertTrue(plan(form)["question"])
        self.assertTrue(check(flow)["editAccepted"])
        for patch in (dict(code="E_PERMISSION_DENIED"), dict(code=403), dict(errorCode="FORBIDDEN"),
                      dict(canViewDetail=False), dict(permissions={"detailVisible": False}),
                      dict(context={"detailHidden": True}), dict(coverage={"scopeIncomplete": True}),
                      dict(filtersVerified=False), dict(scopeVerified=False),
                      dict(permissions={"canDraft": False}), dict(permissions={"status": "DENIED"}),
                      dict(permissions={"allowed": True, "authorized": False}),
                      dict(coverage={"permissions": {"denied": True}}),
                      dict(permissions={"context": {"account": "other"}}),
                      dict(scope=dict(form["scope"], epoch="old")), dict(permissions=None),
                      dict(context={"org": "other"}), dict(project="other")):
            for handler, task in ((plan, form), (check, flow)):
                with self.subTest(handler=handler.__name__, change=patch), self.assertRaises(ValueError):
                    handler(dict(task, schema=dict(task["schema"], **patch)))
        # The right to save and the right to prepare a draft are separate.
        for task in (form, flow):
            task["schema"].update(code="OK", context=task["scope"],
                                  permissions=dict(canDraft=True, canSave=False))
        self.assertTrue(plan(form)["question"])
        self.assertTrue(check(flow)["editAccepted"])

    def test_flow_asks_upstream_first_and_blocks_old_scope_before_clarification(self):
        task = job()
        task["draft"] = dict(stage="ENTER", header={}, lines=[])
        self.assertEqual(check(task["draft"])["question"], "这批货按什么方式入库？")
        task["draft"]["header"]["entryType"] = "收货入库"
        self.assertEqual(check(task["draft"])["question"], "这次按哪张收货通知办理？")
        task["schema"] = dict(status="schema_ready", protocol="FLOW1", stage="ENTER", billType="F")
        first = dict(rowId="1", field="spec", before=None, value="样例")
        task["edits"] = [first, dict(first, field="origin")]
        for patch in [dict(variant="其他入口"), dict(allowed=False), dict(orderToken="旧回执")]:
            with self.subTest(change=patch), self.assertRaises(ValueError):
                check(dict(task, schema=dict(task["schema"], **patch)))


if __name__ == "__main__":
    unittest.main()
