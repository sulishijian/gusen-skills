"""Only public Skill, synthetic dates and authorized sample scopes. No calls to WMS."""
from copy import deepcopy
from pathlib import Path
import json
import re
import runpy
import unittest

PUBLIC = Path(__file__).resolve().parents[1] / "skills/wms"
FLOW = PUBLIC / "wms-flow-entry"
SCRIPTS = FLOW / "scripts"
tools = runpy.run_path(str(SCRIPTS / "check_draft.py"))
check = tools["check"]
valid = runpy.run_path(str(SCRIPTS / "plan_draft.py"))["valid"]


def job(stage="ENTER"):
    scope = dict(project="demo", account="a", org="b", epoch="1")
    schema = dict(protocol="FLOW1", stage=stage, billType="code", status="schema_ready",
                  businessDate="2032-03-01", billTimeSupported=True)
    head = dict(paperNo="TEST", billDate=schema["businessDate"], company="客户", companyCode="c",
                warehouse="库点", warehouseCode="w")
    row = dict(rowId="01", quantity="1", weight="0.1", quantityUnit="件", weightUnit="吨",
               product="示例", material="材质", spec="规格", origin="产地", metering="磅计")
    if stage != "FORECAST":
        head["sourceNo"] = "S"
        row["sourceBatch"] = "B"
    if stage in ("ENTER", "OWNEROUT"):
        head["evidence"] = "过磅单"
    if stage in ("ENTER", "RECEIVING"):
        head.update(entryType="收货入库" if stage == "ENTER" else "预报入库", complete="0")
    if stage == "ENTER":
        row.update(sourceQuantity="1", sourceWeight="0.1")
    return dict(scope=scope, schemaScope=scope.copy(), schema=schema,
                draft=dict(stage=stage, header=head, lines=[row]))


class EntryTime(unittest.TestCase):
    def test_timed_capability_preserves_every_flow_and_explicit_midnight(self):
        for stage in tools["UPSTREAM"]:
            task = job(stage)
            head = task["draft"]["header"]
            self.assertEqual(check(task)["status"], "draft_checked")
            self.assertNotIn("billTime", head)
            for stamp, normalized in (("00:00:00", "00:00:00"), ("16:25:34", "16:25:34"),
                                      ("08:03", "08:03:00"), ("23:59:59", "23:59:59")):
                head["billTime"] = stamp
                before = deepcopy(task)
                self.assertEqual(check(task)["status"], "draft_checked")
                self.assertEqual(tools["bill_time"](stamp), normalized)
                self.assertEqual(before, task)

    def test_which_day_requires_time_comes_from_the_current_service(self):
        for stage in tools["UPSTREAM"]:
            task = job(stage)
            head = task["draft"]["header"]
            head["billDate"] = "2032-02-29"
            result = check(task)
            self.assertEqual([v["field"] for v in result["issues"]], ["billTime"])
            self.assertIn("业务时间", result["question"])
            head["billTime"] = "14:29"
            self.assertEqual(check(task)["status"], "draft_checked")
            del head["billTime"]
            head["billDate"] = "2032-03-02"
            actual = stage in ("ENTER", "OWNEROUT")
            self.assertEqual([v["field"] for v in check(task)["issues"]], ["billDate" if actual else "billTime"])
            head["billTime"] = "00:00:00"
            self.assertEqual(check(task)["status"], "needs_review" if actual else "draft_checked")

    def test_invalid_time_and_date_are_not_replaced(self):
        task = job()
        head = task["draft"]["header"]
        for value in ("", "1:02", "24:00", "00:60", "14:20:60", "待定", "12:30Z", " 07:08", "01:02:03 "):
            head["billTime"] = value
            self.assertEqual([v["field"] for v in check(task)["issues"]], ["billTime"])
            self.assertEqual(head["billTime"], value)
        head["billTime"] = "07:08"
        for value in ("2032-03-01 07:08", "2032-03-01T07:08", "2031-02-29", "待定"):
            head["billDate"] = value
            self.assertEqual([v["field"] for v in check(task)["issues"]], ["billDate"])

    def test_authorization_and_capability_never_come_from_a_header(self):
        task = job()
        task["draft"]["header"]["billTime"] = "15:31:41"
        self.assertTrue(check(task["draft"])["requiresVerification"])
        for value in ("true", 1, False, None):
            task["schema"]["billTimeSupported"] = value
            self.assertTrue(check(task)["requiresVerification"])
        task["schema"]["billTimeSupported"] = True
        task["schema"]["businessDate"] = "2031-02-29"
        self.assertTrue(check(task)["requiresVerification"])
        task["schema"]["businessDate"] = "2032-03-01"
        task["schema"]["permissions"] = {"canViewDetail": False}
        with self.assertRaises(ValueError):
            check(task)
        task["schema"].pop("permissions")
        task["schemaScope"]["epoch"] = "stale"
        with self.assertRaises(ValueError):
            check(task)

    def test_no_change_to_legacy_date_only_drafts(self):
        task = job()
        task["draft"]["header"]["billDate"] = "2024-02-29"
        del task["schema"]["billTimeSupported"], task["schema"]["businessDate"]
        self.assertEqual(check(task)["status"], "draft_checked")
        self.assertEqual(check(task["draft"])["status"], "draft_checked")
        task["draft"]["header"]["billTimeSupported"] = "true"
        self.assertEqual(check(task)["status"], "needs_review")

    def test_edit_keeps_the_time_and_invalidates_confirmation(self):
        task = job()
        task["draft"]["header"]["billTime"] = "16:25:34"
        task["edit"] = dict(rowId="01", field="weight", before="0.1", value="0.2")
        out = check(task)
        self.assertTrue(out["editAccepted"])
        self.assertFalse(out["confirmationValid"])
        self.assertEqual(tools["revise"](task)["header"]["billTime"], "16:25:34")
        task["schema"]["billTimeSupported"] = False
        self.assertFalse(check(task)["editAccepted"])

    def test_dynamic_date_and_timestamp_follow_declared_type(self):
        for kind in ("DATETIME", "TIMESTAMP"):
            self.assertTrue(valid("2032-03-01 09:24:17", {"DATA_TYPE": kind}))
            self.assertFalse(valid("2032-03-01", {"DATA_TYPE": kind}))
        self.assertFalse(valid("2032-03-01 09:24:17", {"DATA_TYPE": "DATE"}))
        self.assertTrue(valid("2032-03-01", {"DATA_TYPE": "DATE"}))

    def test_menu_names_and_business_time_visible_in_public_instructions(self):
        for folder in (FLOW, PUBLIC / "wms-ocr-order-entry"):
            page = (folder / "SKILL.md").read_text(encoding="utf8")
            self.assertIn("入库登记”按入库单（ENTER）", page)
            self.assertIn("收货登记”按收货通知（RECEIVING）", page)
            self.assertIn("不能为入库自动新建收货通知", page)
            self.assertIn("billTimeSupported", page)
            self.assertIn("businessDate", page)
        self.assertIn("matchedMenu", (FLOW / "references/dynamic.md").read_text(encoding="utf8"))
        page = (FLOW / "references/flow.md").read_text(encoding="utf8")
        preview, = [json.loads(json.loads(block)["request"]) for block in
                    re.findall(r"```json\n(.*?)\n```", page, re.S) if "previewOrder" in block]
        self.assertEqual(preview["stage"], "ENTER")
        self.assertEqual(preview["header"]["billTime"], "14:26:37")
        self.assertEqual(preview["header"]["billDate"], "2026-12-14")


if __name__ == "__main__":
    unittest.main()
