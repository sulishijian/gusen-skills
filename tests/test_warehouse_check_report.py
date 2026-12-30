"""End-to-end checks, all rows fictitious. Never contact a service."""
import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/wms/wms-warehouse-stats/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import check_report as engine
finally:
    sys.path.pop(0)


def document():
    scope = dict(project="demo", account="staff", org="test", warehouse="west", owner="item",
                 permissionVersion="v1", asOf="2026-02-03", startDate="2026-02-01", endDate="2026-02-03")
    context = dict(scope=scope, grants={}, detail=True, basis="employee_table", rules={
        "01": {"policy": {"weightLimit": "100", "weightUnit": "吨"}},
        "04": {"policy": {"ageDays": 90, "ageOp": "gte"}},
        "05": {"policy": {"weightTolerance": 1, "poundWeightTolerance": "0.5", "weightUnit": "吨"}},
        "10": {"policy": {"overPercent": 2}},
    })
    data = {}
    base = dict(bill="001", rowKey="a", qty="2", qtyUnit="件", weight="100", weightUnit="吨")
    tables = {
        "pickup": [dict(base, weight=60, actualWeight=62, actualQty=2),
                   dict(base, rowKey="b", weight="45000", weightUnit="kg", actualWeight=45000, actualQty=2)],
        "dispatch": [dict(base, actualWeight=103, actualQty=2)],
        "stock": [dict(rowKey="stock", ageDays=90, weight=3, weightUnit="吨")],
        "inbound": [dict(base, expectedWeight=102, poundWeight=100)],
        "outbound": [dict(base, poundWeight=101)],
    }
    for name, rows in tables.items():
        context["grants"][name] = dict(verified=True, access="detail", canReport=True, allowEvidence=True,
                                       scope=scope.copy(), source=name, visibleFields=list(rows[0]),
                                       wholeBills=True, netBySource=True, snapshot="cutoff",
                                       sourceClosed=True, overApplicable=True)
        data[name] = dict(scope=scope.copy(), snapshot="cutoff", source=name, complete=True,
                          pages=[dict(pageNo=i+1, pageSize=1, totalCount=len(rows),
                                      hasMore=i+1 < len(rows), rows=[row]) for i, row in enumerate(rows)])
    return {"context": context, "sources": data}


def results(doc):
    return {(v["code"], v["source"]): v for v in engine.check_report(**doc)["checks"]}


class Reports(unittest.TestCase):
    def test_all_sources_reuse_rows_and_no_double_count(self):
        doc = document()
        original = copy.deepcopy(doc)
        rows = results(doc)
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows["01", "pickup"]["evidence"][0]["delta"], "5")
        self.assertEqual(rows["01", "pickup"]["objects"], 1)
        self.assertEqual(rows["04", "stock"]["counts"]["suspect"], 1)
        self.assertEqual(rows["05", "inbound"]["evidence"][0]["delta"], "-2")
        self.assertEqual(rows["05", "outbound"]["evidence"][0]["delta"], "1")
        self.assertEqual(rows["10", "pickup"]["counts"]["fact"], 1)
        self.assertEqual(rows["10", "dispatch"]["counts"]["suspect"], 1)
        self.assertEqual(doc, original)
        self.assertNotIn("confirmed", str(rows))

    def test_declared_scope_and_checks_only(self):
        doc = document()
        doc["context"].update(checks=["05"], targets={"05": ["outbound"]}, detail=False)
        r = results(doc)
        self.assertEqual(list(r), [("05", "outbound")])
        self.assertNotIn("evidence", r["05", "outbound"])
        doc["context"]["targets"]["05"] = ["pickup"]
        with self.assertRaises(ValueError):
            results(doc)

    def test_no_permission_escalation_or_raw_rows_for_summary(self):
        for flag in [dict(access="summary"), dict(allowEvidence=True, canReport=False),
                     dict(verified="true"), dict(hiddenFields=["weight"]), dict(visibleFields=["rowKey"]),
                     dict(permissions={"summaryOnly": True}), dict(permissions={"revoked": True})]:
            with self.subTest(flag=flag):
                doc = document()
                doc["context"]["grants"]["pickup"].update(flag)
                r = results(doc)
                for code in ("01", "10"):
                    self.assertIn("gap", r[code, "pickup"])
                    self.assertNotIn("objects", r[code, "pickup"])
                self.assertIn("counts", r["04", "stock"])
        doc = document()
        doc["context"]["summaryOnly"] = True
        with self.assertRaises(ValueError):
            results(doc)

    def test_hidden_evidence_and_no_source_leak(self):
        doc = document()
        doc["context"]["checks"] = ["04"]
        doc["context"]["grants"]["stock"]["allowEvidence"] = False
        doc["sources"]["stock"]["pages"][0]["rows"][0]["rowKey"] = "sensitive-test"
        rendered = engine.markdown(engine.check_report(**doc))
        self.assertNotIn("sensitive-test", rendered)
        self.assertIn("满 90 天", rendered)
        self.assertNotIn("staff", rendered)
        self.assertNotIn("超发初筛", rendered)

    def test_denial_at_any_layer_invalidates_earlier_pages(self):
        for change in [dict(scope={"org": "b"}), dict(snapshot="other"), dict(hasMore=True),
                       dict(permissions={"access": "summary"}), dict(partial=True), dict(denied=True),
                       dict(totalCount=3), dict(pageNo=1), dict(pageSize=2),
                       dict(appliedFilters={"owner": "other"}), dict(permissions={"hiddenFields": ["weight"]})]:
            doc = document()
            doc["sources"]["pickup"]["pages"][-1].update(change)
            self.assertIn("gap", results(doc)["01", "pickup"], change)
        doc = document()
        doc["sources"]["pickup"]["pages"].pop()
        self.assertIn("gap", results(doc)["01", "pickup"])

    def test_cannot_supply_controls_from_rows(self):
        for extra in ({"overApplicable": True}, {"complete": True}, {"owner": "different"},
                      {"permissions": {"canViewDetail": True}}, {"driverPhone": "never"}):
            doc = document()
            doc["sources"]["pickup"]["pages"][0]["rows"][0].update(extra)
            self.assertIn("gap", results(doc)["01", "pickup"])

    def test_repeated_keys_must_be_proven_same_display(self):
        doc = document()
        pages = doc["sources"]["pickup"]["pages"]
        pages[1]["rows"][0] = dict(pages[0]["rows"][0])
        self.assertIn("gap", results(doc)["01", "pickup"])
        doc["context"]["grants"]["pickup"]["repeatedDisplayVerified"] = True
        self.assertEqual(results(doc)["01", "pickup"]["counts"]["suspect"], 0)
        pages[1]["rows"][0]["weight"] = "80"
        self.assertIn("gap", results(doc)["01", "pickup"])

    def test_project_version_required(self):
        doc = document()
        doc["context"]["rules"]["01"].update(mode="project", version="rev-1")
        self.assertIn("gap", results(doc)["01", "pickup"])
        doc["context"]["grants"]["pickup"]["ruleVersions"] = {"01": "rev-1"}
        self.assertIn("rev-1", results(doc)["01", "pickup"]["basis"])

    def test_independent_sources_and_missing_evidence(self):
        doc = document()
        del doc["sources"]["stock"]
        doc["context"]["grants"]["pickup"]["netBySource"] = False
        doc["context"]["grants"]["inbound"]["sourceClosed"] = False
        r = results(doc)
        self.assertIn("gap", r["04", "stock"])
        self.assertIn("gap", r["10", "pickup"])
        self.assertEqual(r["01", "pickup"]["counts"]["suspect"], 1)
        self.assertEqual(r["05", "inbound"]["counts"]["fact"], 1)
        self.assertEqual(r["10", "dispatch"]["counts"]["suspect"], 1)

    def test_cli_and_escaped_markdown(self):
        doc = document()
        doc["sources"]["dispatch"]["pages"][0]["rows"][0]["bill"] = "<b>|[bad](source)"
        cmd = [sys.executable, "-B", "-X", "utf8", str(SCRIPTS / "check_report.py"), "--markdown"]
        out = subprocess.run(cmd, input=json.dumps(doc).encode(), capture_output=True, check=True)
        body = out.stdout.decode()
        self.assertIn("待核", body)
        self.assertIn("未人工确认", body)
        self.assertNotIn("<b>", body)
        self.assertNotIn("[bad]", body)
        out = subprocess.run(cmd, input=b'{"context":{},"context":"hidden"}', capture_output=True)
        self.assertTrue(out.returncode)
        self.assertNotIn(b"hidden", out.stdout + out.stderr)
        self.assertFalse(out.stdout)

    def test_source_restrictions_must_agree_on_every_page(self):
        for changes in ({"wholeBills": False}, {"netBySource": False},
                        {"hiddenFields": ["GOODS_WEIGHT"]}, {"permissions": {"canReport": False}},
                        {"filters": {"owner": "different"}}, {"warehouse": "another"},
                        {"source": "other"}, {"permissions": {"permissionVersion": "expired"}}):
            doc = document()
            doc["sources"]["pickup"]["pages"][-1].update(changes)
            self.assertIn("gap", results(doc)["01", "pickup"], changes)
        doc = document()
        doc["context"]["grants"]["pickup"]["filters"] = {"warehouse": "unknown"}
        for page in doc["sources"]["pickup"]["pages"]:
            page["appliedFilters"] = {"warehouse": "unknown"}
        self.assertIn("gap", results(doc)["01", "pickup"])

    def test_invalid_rule_on_zero_rows_and_duplicate_empty_page(self):
        for code, name, field in (("01", "pickup", "weightLimit"), ("04", "stock", "ageDays"),
                                  ("05", "inbound", "weightTolerance"), ("10", "dispatch", "overPercent")):
            doc = document()
            page = dict(pageNo=1, totalCount=0, pageSize=5, hasMore=False, rows=[])
            doc["sources"][name]["pages"] = [page]
            self.assertEqual(results(doc)[code, name]["objects"], 0)
            doc["context"]["rules"][code]["policy"][field] = "-1"
            self.assertIn("gap", results(doc)[code, name])
            doc["context"]["rules"][code]["policy"][field] = "1"
            doc["sources"][name]["pages"].append(dict(page, pageNo=2))
            self.assertIn("gap", results(doc)[code, name])

    def test_published_json_and_complete_checklist(self):
        sample = (SCRIPTS.parent / "references/warehouse-checks.md").read_text(encoding="utf-8")
        data = json.loads(sample.split("```json")[1].split("```")[0])
        self.assertEqual(results(data)["04", "stock"]["counts"]["suspect"], 1)
        data["context"]["rules"]["04"]["policy"]["ageOp"] = "gt"
        self.assertEqual(results(data)["04", "stock"]["counts"]["suspect"], 0)
        doc = document()
        doc["context"]["fullChecklist"] = True
        rendered = engine.markdown(engine.check_report(**doc))
        self.assertIn("其余六项未启动", rendered)
        self.assertIn("02 合同逾期", rendered)

    def test_table_to_report(self):
        ref = SCRIPTS.parents[1] / "wms-table-query"
        example = (ref / "references/checks.md").read_text(encoding="utf-8")
        task = json.loads(example.split("```json")[1].split("```")[0])
        out = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ref / "scripts/check_rows.py")],
                             input=json.dumps(task).encode(), check=True, capture_output=True)
        rows = json.loads(out.stdout)
        doc = document()
        doc["context"]["checks"] = ["01"]
        for obj in (doc["context"], doc["context"]["grants"]["pickup"], doc["sources"]["pickup"]):
            obj["scope"].update(task["scope"])
        doc["context"]["grants"]["pickup"]["visibleFields"] = list(rows[0])
        for page, row in zip(doc["sources"]["pickup"]["pages"], rows):
            page["rows"] = [row]
        self.assertEqual(results(doc)["01", "pickup"]["evidence"][0]["delta"], "5")

    def test_pending_and_unrated_are_distinct_from_zero(self):
        doc = document()
        doc["context"]["detail"] = False
        doc["sources"]["inbound"]["pages"][0]["rows"][0].pop("expectedWeight")
        r = results(doc)
        self.assertTrue(r["05", "inbound"]["pendingReasons"])
        self.assertFalse(r["10", "pickup"]["standardApplied"])
        self.assertNotIn("evidence", r["05", "inbound"])
        doc["context"]["detail"] = True
        self.assertEqual(results(doc)["10", "dispatch"]["evidence"][0]["beyondTolerance"], "1")

    def test_zero_plan_never_certifies_zero_excess(self):
        doc = document()
        doc["sources"]["dispatch"]["pages"][0]["rows"][0].update(weight=0, actualWeight=0)
        part = results(doc)["10", "dispatch"]
        self.assertEqual(part["counts"]["pending"], 1)
        self.assertNotIn("ratioPercent", part["evidence"][0])
