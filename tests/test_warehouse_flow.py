"""Synthetic, offline draft checks with no WMS access."""
import json
from datetime import date, timedelta
from pathlib import Path
import runpy
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'experts' / 'guthon-warehouse-assistant'
SCRIPT = ROOT / "skills/wms-flow-entry/scripts/check_draft.py"
helpers = runpy.run_path(str(SCRIPT))
check, revise = helpers["check"], helpers["revise"]
plan = runpy.run_path(str(SCRIPT.with_name("plan_draft.py")))["plan"]


def draft(stage="FORECAST"):
    head = dict(company="虚构货主", companyCode="0001", warehouse="虚构仓库", warehouseCode="002",
                billDate="2024-02-29", paperNo="T-009")
    line = dict(rowId="01", product="虚构钢卷", material="Q235", spec="1*1000", origin="演练厂",
                quantity="1", quantityUnit="卷", weight="0.1", weightUnit="吨", metering="过磅", coil="0001")
    if stage != "FORECAST":
        head["sourceNo"] = "S-0001"
        line["sourceBatch"] = "0008"
    if stage in ("ENTER", "OWNEROUT"):
        head["evidence"] = "员工确认实绩"
    if stage in ("RECEIVING", "ENTER"):
        head.update(entryType="预报入库" if stage == "RECEIVING" else "收货入库", complete="0")
    if stage == "ENTER":
        line.update(sourceQuantity="2", sourceWeight="0.21")
    return {"stage": stage, "header": head, "lines": [line]}


def ordinary_notice():
    data = draft("FORECAST")
    data["stage"] = "RECEIVING"
    data["header"].update(entryType="普通入库", complete="0")
    return data


class FlowTests(unittest.TestCase):
    def test_employee_source_number_survives_selection_and_edits(self):
        context = dict(project="P", account="A", org="O", epoch="E")
        schema = dict(status="schema_ready", protocol="FLOW1", stage="OCONSIGN", billType="DEMO",
                      sourceStage="OFORECAST", sourceType="UPSTREAM")
        job = dict(scope=context, schemaScope=dict(context), draft=draft("OCONSIGN"),
                   schema=schema, expectedSourceNo="S-0001")
        self.assertEqual(check(job)["status"], "draft_checked")
        edit = dict(rowId="01", field="weight", before="0.1", value="0.2")
        for substituted in ("S-1", "S-0002", "", "s-0001", "S-0001 "):
            job["draft"]["header"]["sourceNo"] = substituted
            result = check(job)
            self.assertTrue(result["requiresVerification"])
            self.assertEqual((result["totals"], result["status"]), ({}, "needs_review"))
            self.assertNotIn("S-000", str(result))
            self.assertFalse(check(dict(job, edit=edit))["editAccepted"])
        job["draft"]["header"]["sourceNo"] = "S-0001"
        for patch in (dict(schemaScope=dict(context, epoch="changed")),
                      dict(schema=dict(schema, permissions={"canViewDetail": False}))):
            with self.assertRaises(ValueError):
                check(dict(job, **patch))
        job.update(schema=dict(schema, stage="RECEIVING", sourceStage="FORECAST",
                               ordinaryReceiving=True), draft=ordinary_notice())
        self.assertTrue(check(job)["requiresVerification"])

    def test_necessary_materials_come_from_the_authorized_form(self):
        context = dict(project="P", account="A", org="O", epoch="E")

        def field(key, name, **flags):
            return dict(dict(FIELD_ID=key, FIELD_NAME=name, required=True, visible=True,
                             editable=True), **flags)

        schema = dict(status="schema_ready", protocol="WMS_FORM1", billType="NEW_JOB",
                      version="v1", canDraft=True, acceptLabels=True,
                      headerFields=[field("Ref", "委托方", inputKind="reference"),
                                    field("Site", "交接库"), field("Secret", "隐藏项", visible=False),
                                    field("Default", "自动值", hasDefault=True),
                                    field("Locked", "受限项", editable=False),
                                    field("AutoNo", "自动编号", generated=True),
                                    field("Opt", "选填", required=False)],
                      lineFields=[field("Code", "标记"), field("Weight", "实重")], minLines=3,
                      sections=[dict(id="Dest", minRows=1, fields=[field("Origin", "来源地")]),
                                dict(id="Deferred", fields=[field("More", "附注")])])
        data = dict(billType="NEW_JOB", version="v1", fieldMode="labels",
                    header={"委托方": "虚构待核"}, lines=[{"标记": "0009"}, {"实重": "0"}])
        job = dict(scope=context, schemaScope=dict(context), draft=data, schema=schema)
        out = plan(job)
        self.assertEqual(out["needed"], [
            dict(group="header", label="交接库", rows=[0], extraRows=0),
            dict(group="lines", label="标记", rows=[2], extraRows=1),
            dict(group="lines", label="实重", rows=[1], extraRows=1),
            dict(group="Dest", label="来源地", rows=[], extraRows=1)])
        self.assertEqual(out["verify"][0]["field"], "Ref")
        self.assertNotIn("虚构待核", str(out))
        self.assertNotIn("隐藏项", str(out))
        data["header"]["未知栏目"] = "待核"
        self.assertEqual(plan(job)["needed"], [])
        with self.assertRaises(ValueError):
            plan(dict(job, schema=dict(schema, permissions={"summaryOnly": True})))

    def test_explicit_methods_do_not_fall_back_to_a_different_upstream(self):
        for stage, method in (("RECEIVING", "外部入库"), ("ENTER", "现货入库"),
                              ("ENTER", "外部入库"), ("OCONSIGN", "普通出库"),
                              ("OCONSIGN", "汇总发货"), ("OWNEROUT", "汇总出库"),
                              ("OWNEROUT", "转现"), ("OCONSIGN", "配码"),
                              ("RECEIVING", "虚构项目新增方式")):
            data = draft(stage)
            data["header"]["entryType"] = method
            data["header"].pop("sourceNo")
            data["lines"][0].pop("sourceBatch")
            res = check(data)
            self.assertEqual(res["status"], "needs_review", method)
            self.assertTrue(res["methodReview"])
            self.assertEqual(res["question"], "")
            self.assertNotIn("哪张", res["message"])
            self.assertEqual(data["header"]["entryType"], method)

    def test_spot_source_prompt_is_scoped_to_the_known_stage_and_row(self):
        for stage, parent in (("OCONSIGN", "客户提单"), ("OWNEROUT", "发货通知")):
            data = draft(stage)
            del data["header"]["sourceNo"]
            self.assertIn(parent, check(data)["question"])
            del data["lines"][0]["sourceBatch"]
            for lines in (data["lines"], []):
                result = check(dict(data, lines=lines))
                self.assertEqual(result["status"], "needs_review")
                self.assertIn("直接选库存", result["question"])
                self.assertNotIn(parent, result["question"])
                self.assertEqual(result["question"].count("？"), 1)

    def test_stock_and_line_operations_cannot_become_flow1_source_orders(self):
        for stage, modes in (
                ("OCONSIGN", ("现货物资", "明细发货", "转汇总", "换码", "预过户", "现货贸易提单")),
                ("OWNEROUT", ("现货出库", "库区位汇总出库", "混堆配码", "磅重出库", "换码")),
                ("ENTER", ("现货物资", "现货贸易入库", "预报入库", "期转现"))):
            for mode in modes:
                data = draft(stage)
                data["header"]["entryType"] = mode
                # A previous source in the draft must not cause an automatic fallback.
                res = check(data)
                self.assertTrue(res["methodReview"], mode)
                self.assertEqual(res["status"], "needs_review")
                self.assertFalse(res["question"])
                self.assertFalse(res["totals"])
                self.assertEqual(data["header"]["entryType"], mode)

    def test_missing_method_precedes_assuming_a_source_document(self):
        for stage in ("RECEIVING", "ENTER"):
            data = draft(stage)
            del data["header"]["sourceNo"], data["header"]["entryType"]
            out = check(data)
            self.assertEqual(out["status"], "needs_review")
            self.assertIn("方式", out["question"])
            self.assertNotIn("哪张", out["question"])

    def test_ordinary_receiving_is_explicit_and_local_only(self):
        data = ordinary_notice()
        result = check(data)
        self.assertEqual(result["status"], "draft_checked")
        self.assertEqual(result["question"], "")
        self.assertIn("未保存", result["message"])
        self.assertIn("才能预检", result["message"])
        del data["lines"][0]["origin"]
        self.assertIn("产地", check(data)["question"])
        for stage in ("ENTER", "FORECAST", "OWNEROUT", "OCONSIGN"):
            wrong = draft(stage)
            wrong["header"]["entryType"] = "普通入库"
            self.assertEqual(check(wrong)["status"], "needs_review")

    def test_ordinary_receiving_never_inherits_sources_even_blank(self):
        for key in ("sourceNo", "sourceBatch", "sourceType", "sourceQuantity", "sourceWeight",
                    "evidence", "ordinaryReceiving"):
            for value in ("", "演练数据"):
                for where in ("header", "line"):
                    data = ordinary_notice()
                    row = data["header"] if where == "header" else data["lines"][0]
                    row[key] = value
                    result = check(data)
                    self.assertEqual(result["status"], "needs_review", (key, where, value))
                    self.assertEqual(result["totals"], {})
                    self.assertNotIn("演练数据", str(result))
        mixed = ordinary_notice()
        mixed["lines"].append(dict(mixed["lines"][0], rowId="02", coil="02", sourceBatch="0007"))
        self.assertEqual(check(mixed)["issues"][0]["row"], 2)

    def test_missing_forecast_is_not_an_ordinary_notice(self):
        for mode in ("", "普通入库 ", "普通", "收货入库"):
            data = ordinary_notice()
            data["header"]["entryType"] = mode
            out = check(data)
            self.assertEqual(out["status"], "needs_review")
            if mode:
                self.assertTrue(out["methodReview"])
                self.assertEqual(out["question"], "")
            else:
                self.assertEqual(out["question"], "这次收货按什么方式办？")
        data = ordinary_notice()
        data["header"]["entryType"] = "预报入库"
        self.assertIn("哪张入库预报", check(data)["question"])
        for complete in ("", "00", "1"):
            wrong = ordinary_notice()
            wrong["header"]["complete"] = complete
            self.assertEqual([i["field"] for i in check(wrong)["issues"]], ["complete"])

    def test_ordinary_edits_need_current_boolean_capability_and_no_source(self):
        context = dict(project="P", account="A", org="O", epoch="E")
        schema = dict(status="schema_ready", protocol="FLOW1", stage="RECEIVING", billType="TEST-R",
                      sourceStage="FORECAST", sourceType="TEST-F")
        job = dict(scope=context, schemaScope=dict(context), draft=ordinary_notice(), schema=schema,
                   edit=dict(rowId="01", field="origin", before="演练厂", value="模拟产地"))
        for marker in (None, False, 0, 1, "true", "false"):
            blocked = dict(job, schema=dict(schema, ordinaryReceiving=marker)) if marker is not None else job
            result = check(blocked)
            self.assertTrue(result["requiresVerification"])
            self.assertFalse(result["editAccepted"] or result["confirmationValid"])
            with self.assertRaises(ValueError):
                revise(blocked)
        schema["ordinaryReceiving"] = True
        ok = check(job)
        self.assertTrue(ok["editAccepted"] and ok["requiresPreview"])
        self.assertFalse(ok["confirmationValid"])
        self.assertEqual(revise(job)["lines"][0]["origin"], "模拟产地")
        self.assertEqual(job["draft"]["lines"][0]["origin"], "演练厂")
        attempted = dict(job, edit=dict(rowId="01", field="sourceBatch", before=None, value="B1"))
        self.assertFalse(check(attempted)["editAccepted"])
        job["draft"]["header"]["sourceNo"] = ""
        self.assertFalse(check(job)["editAccepted"])

    def test_matching_paper_and_source_are_a_warning_not_proof_of_invalidity(self):
        data = draft("ENTER")
        self.assertNotIn("warning", check(data))
        data["header"]["sourceNo"] = data["header"]["paperNo"]
        result = check(data)
        self.assertIn("核对原件", result["warning"])
        self.assertEqual(result["status"], "draft_checked")
        self.assertNotIn(data["header"]["paperNo"], str(result))

    def test_future_date_blocks_actuals_only_and_does_not_replace_the_original_day(self):
        today = date.today()
        tomorrow = (today + timedelta(days=1)).isoformat()
        for stage in ("ENTER", "OWNEROUT", "FORECAST", "RECEIVING", "OCONSIGN"):
            data = draft(stage)
            data["header"]["billDate"] = today.isoformat()
            self.assertEqual(check(data)["status"], "draft_checked")
            data["header"]["billDate"] = tomorrow
            out = check(data)
            self.assertEqual(data["header"]["billDate"], tomorrow)
            if stage in ("ENTER", "OWNEROUT"):
                self.assertEqual(out["status"], "needs_review")
                self.assertEqual([x["field"] for x in out["issues"]], ["billDate"])
                self.assertEqual(out["totals"], {})
                self.assertIn("实际", out["question"])
                self.assertEqual(out["question"].count("？"), 1)
            else:
                self.assertEqual(out["status"], "draft_checked")

    def test_flow_upstream_must_match_the_stage_before_edits(self):
        context = dict(project="P", account="A", org="O", epoch="E")
        for stage, source in (("ENTER", "RECEIVING"), ("OWNEROUT", "OCONSIGN"),
                              ("FORECAST", ""), ("RECEIVING", "FORECAST"), ("OCONSIGN", "OFORECAST")):
            original = draft(stage)
            schema = dict(status="schema_ready", protocol="FLOW1", stage=stage, billType="CUSTOM",
                          sourceStage=source, sourceType="LOCAL-CODE" if source else "")
            job = dict(scope=context, schemaScope=dict(context), draft=original, schema=schema,
                       edit=dict(rowId="01", field="origin", before="演练厂", value="模拟产地"))
            self.assertTrue(check(job)["editAccepted"])
            other = "RECEIVING" if stage == "OWNEROUT" else "OCONSIGN"
            for change in (dict(sourceStage=other), dict(sourceStage="UNREGISTERED"),
                           dict(sourceType="" if source else "OTHER")):
                invalid = dict(job, schema=dict(schema, **change))
                out = check(invalid)
                self.assertEqual(out["status"], "needs_review")
                self.assertFalse(out["editAccepted"] or out["confirmationValid"])
                self.assertTrue(out["requiresVerification"])
                self.assertNotIn("模拟产地", str(out))
                self.assertEqual(original["lines"][0]["origin"], "演练厂")
                with self.assertRaises(ValueError):
                    revise(invalid)

    def test_fill_blanks_only_cannot_replace_existing_source_weight(self):
        data = draft("ENTER")
        row = data["lines"][0]
        data["lines"].append(dict(row, rowId="02", sourceBatch="B02", coil="C02"))
        del row["sourceWeight"]
        scope = dict(project="P", account="A", org="O", epoch="E")
        first = dict(rowId="01", field="sourceWeight", before=None, value="0.08")
        job = dict(scope=scope, schemaScope=dict(scope), draft=data, fillBlanksOnly=True,
                   schema=dict(status="schema_ready", protocol="FLOW1", stage="ENTER", billType="X"),
                   edits=[first, dict(first, rowId="02", before="0.21")])
        result = check(job)
        self.assertFalse(result["editAccepted"] or result["confirmationValid"])
        self.assertTrue(result["requiresVerification"])
        self.assertNotIn("sourceWeight", row)
        job["edits"] = [first]
        self.assertTrue(check(job)["editAccepted"])
        self.assertEqual([r["sourceWeight"] for r in revise(job)["lines"]], ["0.08", "0.21"])

    def test_grouped_source_weight_is_separate_from_actual_weight_and_uses_original_row_ids(self):
        data = draft("ENTER")
        data["lines"] = [dict(data["lines"][0], rowId=i, coil="C" + i, sourceBatch="B" + i)
                         for i in ("06", "03", "09", "02")]
        for i in (0, 1, 3):
            data["lines"][i].pop("sourceWeight")
        self.assertEqual(check(data)["question"], "第2至3、6行的核销重量填什么？")
        scope = dict(project="P", account="A", org="O", epoch="E")
        edits = [dict(rowId=i, field="sourceWeight", before=None, value="0.125") for i in ("02", "03", "06")]
        job = dict(scope=scope, schemaScope=dict(scope), draft=data,
                   schema=dict(status="schema_ready", protocol="FLOW1", stage="ENTER", billType="X"), edits=edits)
        changed = revise(job)
        self.assertEqual([r["sourceWeight"] for r in changed["lines"]], ["0.125", "0.125", "0.21", "0.125"])
        self.assertFalse(any("sourceWeight" in data["lines"][i] for i in (0, 1, 3)))
        out = check(job)
        self.assertTrue(out["editAccepted"] and out["requiresPreview"])
        self.assertFalse(out["confirmationValid"])
        self.assertEqual(out["totals"]["weight"], {"吨": "0.4"})
        self.assertNotIn("0.125", str(out))
        for patch in [dict(rowId="6"), dict(rowId="02"), dict(value="0"), dict(value="0.1234567"),
                      dict(rowId="09"), dict(field="weight")]:
            attempted = dict(job, edits=edits[:2] + [dict(edits[2], **patch)])
            self.assertFalse(check(attempted)["editAccepted"])
            with self.assertRaises(ValueError):
                revise(attempted)
        for changed_schema in (dict(allowed=False), dict(denied=True), dict(canDraft=False)):
            with self.assertRaises(ValueError):
                check(dict(job, schema=dict(job["schema"], **changed_schema)))
        for unit in ("千克", ""):
            data["lines"][0]["weightUnit"] = unit
            self.assertIn("重量单位", check(data)["question"])
            self.assertFalse(check(job)["editAccepted"])

    def test_rejects_conflicts_reported_on_unedited_rows_and_invalid_values_before_units_are_known(self):
        data = draft("OWNEROUT")
        data["lines"] = [dict(data["lines"][0], rowId=i, coil="C" + i, sourceBatch="B" + i)
                         for i in ("1", "2", "3")]
        context = dict(project="P", account="A", org="O", epoch="E")
        base = dict(scope=context, schemaScope=dict(context), draft=data,
                    schema=dict(status="schema_ready", protocol="FLOW1", stage="OWNEROUT", billType="X"))
        for field, value in [("coil", "c3"), ("weightUnit", "千克"), ("sourceBatch", "B8")]:
            edit = dict(rowId="1", field=field, value=value, before=data["lines"][0][field])
            result = check(dict(base, edit=edit))
            self.assertFalse(result["editAccepted"] or result["confirmationValid"])
            self.assertTrue(result["requiresPreview"])
            self.assertNotIn("totals", result)
        data["lines"][0].pop("weightUnit")
        data["lines"][0].pop("weight")
        for field, value in [("weight", "-12"), ("weightUnit", "卷")]:
            edit = dict(rowId="1", field=field, before=None, value=value)
            self.assertFalse(check(dict(base, edit=edit))["editAccepted"])
        data["lines"][0].update(quantity="0.5", quantityUnit="米")
        edit = dict(rowId="1", field="quantityUnit", before="米", value="卷")
        self.assertFalse(check(dict(base, edit=edit))["editAccepted"])

    def test_ambiguous_line_numbers_stay_in_list_coordinates_and_do_not_disclose_raw_ids(self):
        data = draft()
        data["lines"] = [dict(data["lines"][0], rowId=i, coil="C" + i, spec="")
                         for i in ("0001", "1", "09312345876")]
        question = check(data)["question"]
        self.assertEqual(question, "本次列表第1至3行的规格填什么？")
        self.assertNotIn("09312345876", question)

    def test_fractional_coils_are_not_rounded_or_counted_as_whole_outbound_units(self):
        for stage in ("OCONSIGN", "OWNEROUT"):
            data = draft(stage)
            row = data["lines"][0]
            row["quantity"] = "1.50"
            result = check(data)
            self.assertEqual(result["status"], "needs_review")
            self.assertEqual(result["totals"], {})
            self.assertIn("单位", result["question"])
            self.assertEqual(row["quantity"], "1.50")
            row["quantityUnit"] = "米"
            self.assertEqual(check(data)["status"], "draft_checked")
            row.update(quantity="2.00", quantityUnit="卷")
            self.assertEqual(check(data)["status"], "draft_checked")
            data["lines"].append(dict(row, rowId="02", sourceBatch="002"))
            self.assertIn("同一卷", check(data)["question"])

    def test_flow_corrections_require_current_scope_and_exact_original_row_identity(self):
        data = draft("ENTER")
        data["lines"].insert(0, dict(data["lines"][0], rowId="1", coil="0002", sourceBatch="0009"))
        scope = dict(project="P", account="A", org="O", epoch="E")
        job = dict(scope=scope, schemaScope=dict(scope), draft=data,
                   schema=dict(status="schema_ready", protocol="FLOW1", stage="ENTER", billType="X"),
                   edit=dict(rowId="01", field="spec", before="1*1000", value="1.5*1000"))
        revised = revise(job)
        self.assertEqual(revised["lines"][0], data["lines"][0])
        self.assertEqual(revised["lines"][1], dict(data["lines"][1], spec="1.5*1000"))
        self.assertEqual(data["lines"][1]["spec"], "1*1000")
        result = check(job)
        self.assertTrue(result["requiresPreview"])
        self.assertFalse(result["confirmationValid"])
        self.assertNotIn("1.5*1000", str(result))
        self.assertEqual(result["status"], "draft_checked")
        for change in (dict(rowId="001"), dict(field="rowId"), dict(field="sourceBatch"), dict(before="stale")):
            out = check(dict(job, edit=dict(job["edit"], **change)))
            self.assertTrue(out["question"])
            self.assertEqual(out["status"], "needs_review")
        data["lines"][0]["rowId"] = "01"
        self.assertIn("哪一行", check(job)["question"])
        for patch in [dict(schemaScope=dict(scope, epoch="other")), dict(schema=dict(job["schema"], stage="OWNEROUT")),
                      dict(edit=dict(job["edit"], confirm="YES")), dict(draft=dict(data, orderToken="test"))]:
            with self.assertRaises(ValueError):
                check(dict(job, **patch))

    def test_outbound_evidence_is_not_an_inbound_receipt(self):
        d = draft("ENTER")
        d["header"]["evidence"] = "实提凭据"
        self.assertTrue(any(x["field"] == "evidence" for x in check(d)["issues"]))

    def test_fifty_rows_are_checked_without_partial_totals_or_auto_split(self):
        data = draft("ENTER")
        row = data["lines"][0]
        data["lines"] = [dict(row, rowId=str(i), sourceBatch="B"+str(i), coil="C"+str(i)) for i in range(50)]
        self.assertEqual(check(data)["totals"]["quantity"], {"卷": "50"})
        data["lines"].append(dict(row, rowId="50", sourceBatch="B50", coil="C50"))
        result = check(data)
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["issues"][0]["field"], "lines")
        self.assertEqual(result["totals"], {})
        self.assertIn("50", result["question"])
        self.assertEqual(len(data["lines"]), 51)

    def test_receiving_and_enter_use_distinct_types_and_only_open_source(self):
        for stage, bad in (("RECEIVING", "收货入库"), ("ENTER", "预报入库")):
            for key, wrong in (("entryType", bad), ("entryType", None), ("complete", "1"),
                               ("complete", "00"), ("complete", None)):
                data = draft(stage)
                if wrong is None:
                    del data["header"][key]
                else:
                    data["header"][key] = wrong
                self.assertEqual([x["field"] for x in check(data)["issues"]], [key])

    def test_actual_and_applied_are_distinct_and_location_is_optional(self):
        data = draft("ENTER")
        line = data["lines"][0]
        result = check(data)
        self.assertEqual(result["totals"], {"quantity": {"卷": "1"}, "weight": {"吨": "0.1"}})
        line.update(zone="合成区", location="空位", layer="03")
        self.assertEqual(result, check(data))
        del line["sourceQuantity"], line["sourceWeight"]
        self.assertEqual([x["field"] for x in check(data)["issues"]], ["sourceQuantity", "sourceWeight"])
        self.assertIn("核销", check(data)["question"])
        self.assertNotIn("sourceQuantity", line)
        for bad in ("-1", "", "零", "0", "1.2吨", "1e3"):
            line.update(sourceQuantity=bad, sourceWeight=bad)
            self.assertEqual(len(check(data)["issues"]), 2)
            self.assertEqual(check(data)["totals"], {})

    def test_forecast_cannot_include_upstream_and_notifications_have_no_actuals(self):
        for key in ("sourceNo", "sourceBatch", "sourceType", "sourceQuantity", "sourceWeight"):
            for location in ("header", "line"):
                data = draft()
                record = data["header"] if location == "header" else data["lines"][0]
                record[key] = "演练"
                self.assertEqual([x["field"] for x in check(data)["issues"]], [key])
        for stage in ("FORECAST", "RECEIVING", "OCONSIGN"):
            data = draft(stage)
            data["header"]["evidence"] = "过磅单"
            self.assertEqual([x["field"] for x in check(data)["issues"]], ["evidence"])
            self.assertNotIn("实际提走", check(data)["question"])

    def test_stages_and_no_side_effect_claims(self):
        for stage in ("FORECAST", "RECEIVING", "ENTER", "OCONSIGN", "OWNEROUT"):
            with self.subTest(stage=stage):
                data = draft(stage)
                data["header"]["note"] = "这段自由文本不得回显"
                result = check(data)
                self.assertEqual(result["status"], "draft_checked")
                self.assertEqual(result["issues"], [])
                self.assertIn("未保存", result["message"])
                self.assertEqual(result["totals"], {"quantity": {"卷": "1"}, "weight": {"吨": "0.1"}})
                text = json.dumps(result, ensure_ascii=False)
                for hidden in ("自由文本", "演练厂", "虚构货主", "T-009", "orderToken", "saveOrder"):
                    self.assertNotIn(hidden, text)

    def test_require_upstream_per_line_but_not_forecast(self):
        questions = set()
        for stage in ("RECEIVING", "ENTER", "OCONSIGN", "OWNEROUT"):
            data = draft(stage)
            del data["header"]["sourceNo"]
            del data["lines"][0]["sourceBatch"]
            result = check(data)
            self.assertEqual([(x["row"], x["field"]) for x in result["issues"]],
                             [(0, "sourceNo"), (1, "sourceBatch")])
            self.assertEqual(result["totals"], {})
            questions.add(result["question"])
        self.assertEqual(len(questions), 4)

    def test_actuals_are_never_implied(self):
        for stage in ("ENTER", "OWNEROUT"):
            data = draft(stage)
            for value in ("", "计划数", "通知数", "已确认计划", "累计入库量"):
                data["header"]["evidence"] = value
                result = check(data)
                self.assertEqual(result["issues"][0]["field"], "evidence")
                self.assertIn("实际", result["question"])
                self.assertEqual(result["totals"], {})
            accepted = ["过磅单", "签收单", "员工确认实绩"]
            if stage == "OWNEROUT":
                accepted.append("实提凭据")
            for value in accepted:
                data["header"]["evidence"] = value
                self.assertEqual(check(data)["issues"], [])

    def test_date_and_missing_details(self):
        for value in ("", "待定", "今天", "2026-02-29", "2028-02-30", "20280229", "2026-1-5", "2028-02-29T00:00"):
            data = draft()
            data["header"]["billDate"] = value
            data["lines"] = []
            self.assertEqual([i["field"] for i in check(data)["issues"]], ["billDate", "lines"])

    def test_duplicate_rows_and_leading_zeroes(self):
        data = draft("ENTER")
        original = data["lines"][0]
        data["lines"].append(dict(original, rowId="1", coil="1", sourceBatch="8"))
        self.assertEqual(check(data)["issues"], [])
        data["lines"].append(dict(original))
        result = check(data)
        self.assertEqual({(i["row"], i["otherRow"], i["field"]) for i in result["issues"]},
                         {(3, 1, key) for key in ("rowId", "coil", "sourceBatch")})
        self.assertIn("第3行", result["question"])
        self.assertEqual(result["totals"], {})

    def test_decimal_exact_and_mixed_units(self):
        data = draft()
        line = data["lines"][0]
        data["lines"].extend([dict(line, rowId="02", coil="002", weight="0.2"),
                              dict(line, rowId="03", coil="003", weight="150", weightUnit="千克", quantityUnit="件")])
        self.assertEqual(check(data)["totals"], {"quantity": {"卷": "2", "件": "1"},
                                                  "weight": {"吨": "0.3", "千克": "150"}})
        line["weight"] = "123456789012345678901234567890.123"
        self.assertEqual(check(data)["totals"]["weight"]["吨"], "123456789012345678901234567890.323")

    def test_invalid_values_do_not_report_totals(self):
        for key, values in (("weight", ("NaN", "1e3", "2吨", "0", "-4", "", "待确认", "9" * 65)),
                            ("quantity", ("-0.5", "?", "0", "1,000")),
                            ("quantityUnit", ("吨", "Kg", "公斤", "")),
                            ("weightUnit", ("卷", "公斤/吨", "件", " ", "kg\nkg"))):
            for value in values:
                with self.subTest(key=key, value=value):
                    data = draft()
                    data["lines"][0][key] = value
                    result = check(data)
                    self.assertEqual([i["field"] for i in result["issues"]], [key])
                    self.assertEqual(result["totals"], {})

    def test_missing_identity_requires_matching(self):
        data = draft()
        del data["header"]["companyCode"]
        data["header"]["warehouseCode"] = " "
        result = check(data)
        self.assertEqual((result["status"], result["question"]), ("needs_review", ""))
        self.assertEqual([x["reason"] for x in result["issues"]], ["待匹配档案"] * 2)

    def test_reject_unknown_mode_untrusted_envelope_and_non_strings(self):
        for data in ([], {}, dict(draft(), stage="OFORECAST"), dict(draft(), saveOrder=True),
                     dict(draft(), header={"note": [1]}), dict(draft(), lines="[]"),
                     dict(draft(), lines=[{"weight": 2.0}]), dict(draft(), lines=[None])):
            with self.assertRaises(ValueError):
                check(data)

    def test_one_missing_item_asks_only_about_that_item(self):
        for stage, field, word in [("ENTER", "origin", "产地"), ("RECEIVING", "product", "品名"),
                                   ("OWNEROUT", "weight", "重量"), ("ENTER", "sourceWeight", "核销重量")]:
            data = draft(stage)
            del data["lines"][0][field]
            question = check(data)["question"]
            self.assertIn("第1行", question)
            self.assertIn(word, question)
            self.assertNotIn("哪张", question)
            self.assertEqual(question.count("？"), 1)
        data = draft("OWNEROUT")
        del data["header"]["warehouse"]
        self.assertIn("仓库", check(data)["question"])

    def test_batch_and_coil_match_service_case_rules(self):
        data = draft("ENTER")
        row = data["lines"][0]
        row.update(sourceBatch="Batch-A", coil="COIL-03")
        data["lines"].append(dict(row, rowId="02", sourceBatch="batch-a", coil="coil-03"))
        out = check(data)
        self.assertEqual({i["field"] for i in out["issues"]}, {"sourceBatch", "coil"})
        self.assertEqual(out["totals"], {})

    def test_unit_totals_stay_exact_but_incompatible_handoff_is_flagged(self):
        data = draft()
        row = data["lines"][0]
        data["lines"].append(dict(row,rowId="02",coil="007",weight="100",weightUnit="千克"))
        out = check(data)
        self.assertEqual(out["status"], "needs_review")
        self.assertEqual(out["totals"]["weight"], {"吨":"0.1","千克":"100"})
        self.assertIn("单位",out["question"])
        for value in ("0.1234567","12345678901"):
            data = draft()
            data["lines"][0]["weight"] = value
            out = check(data)
            self.assertEqual(out["status"], "needs_review")
            self.assertEqual(out["totals"]["weight"]["吨"], value)

    def test_unexpected_control_or_wrong_stage_field_never_passes(self):
        for field in ("orderToken","confirm","sourceQuantity","sourceBatch","pageId"):
            data = draft("RECEIVING")
            data["header"][field] = "DO_NOT_ECHO"
            out = check(data)
            self.assertEqual(out["status"], "needs_review")
            self.assertNotIn("DO_NOT_ECHO", str(out))
        data = draft()
        data["lines"][0]["quantity"] = "1.1"
        self.assertEqual(check(data)["status"], "needs_review")
        data = draft()
        data["header"]["paperNo"] = "A"*31
        self.assertEqual(check(data)["status"],"needs_review")

    def test_cli_standard_input_and_duplicate_json(self):
        def run(raw):
            return subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT)],
                                  input=raw, capture_output=True, timeout=15)
        raw = json.dumps(draft(), ensure_ascii=False).encode()
        good = run(raw)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(json.loads(good.stdout), check(draft()))
        for bad in (raw + raw, b'{"stage":"hidden",' + raw[1:], b'\xff', b' ' * 2_097_153):
            result = run(bad)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(result.stdout)
            self.assertNotIn(b"hidden", result.stderr)


if __name__ == "__main__":
    unittest.main()
