"""Fictitious diagnostic evidence. No warehouse requests."""
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'experts' / 'guthon-warehouse-assistant'
SKILL = ROOT / "skills/wms-business-diagnosis"
SCRIPT = SKILL / "scripts/diagnose.py"
diagnose = runpy.run_path(str(SCRIPT))["diagnose"]


def case(scenario, *facts):
    def header():
        return dict(scope=dict(project="P", account="A", org="O", warehouse="W", owner="C",
                               target="TEST", asOf="S", revision="R"),
                    access="DETAIL", status="OK", complete=True)

    return dict(header(), scenario=scenario,
                sources=[dict(header(), tool="wms.queryReportByPage", operation="REPORT", facts=f)
                         for f in facts])


def example():
    return json.loads((SKILL / "references/evidence.md").read_text(encoding="utf8").split("```json")[1].split("```")[0])


class DiagnosisTests(unittest.TestCase):
    def test_plain_employee_answer_and_fractional_coils(self):
        data = example()
        data["sources"].append(dict(data["sources"][0], tool="wms.queryReportByPage",
                                    operation="REPORT", facts=dict(pending=True, approvalRequired=True)))
        self.assertEqual(diagnose(data)["员工答复"], "单据待审，这批还差 1 卷，重量够。")
        data["sources"][0]["facts"]["quantity"]["supply"][0] = "1.5"
        with self.assertRaises(ValueError):
            diagnose(data)

    def test_active_queue_overnight_and_pause(self):
        wait = dict(start="2026-12-01T23:45+08:00")
        facts = dict(arrived=True, queued=True, picked=False, exited=False, wait=wait)
        data = case("车到提不出", facts)
        for item in (data, *data["sources"]):
            item["scope"].update(asOf="2026-12-02T00:30+08:00", member="m")
        answer = lambda: diagnose(data)["员工答复"]
        self.assertEqual(answer(), "已排队 45 分钟，暂时无法确认是否超时。")
        wait.update(pausedMinutes=15, limitMinutes=30, operator=">")
        self.assertIn("计时 30 分钟，未超时", answer())
        wait["operator"] = ">="
        self.assertIn("已超时", answer())
        for value in (True, None):
            if value:
                facts["exited"] = value
            else:
                del facts["exited"]
            self.assertNotIn("分钟", answer())
            self.assertNotIn("已超时", answer())
        for invalid in (dict(start="2026-12-02T02:30+08:00"), dict(pausedMinutes=46), dict(limitMinutes=True),
                        dict(start="2026-12-01T23:45"), dict(operator="="), dict(start="2026-12-05")):
            facts["wait"] = {**wait, **invalid}
            with self.assertRaises(ValueError):
                diagnose(data)
        facts["wait"] = wait
        data["sources"][0]["scope"]["member"] = "other"
        with self.assertRaises(ValueError):
            diagnose(data)

    def test_capacity_shared_stock(self):
        data = example()
        result = diagnose(data)
        self.assertIn("缺 1 卷", str(result["已证实"]))
        self.assertIn("重量满足", str(result["已证实"]))
        facts = data["sources"][0]["facts"]
        facts["quantity"]["supply"][0] = "11"
        facts["weight"]["supply"][0] = "46.9"
        self.assertIn("件数满足", str(diagnose(data)))
        self.assertIn("缺 0.1 吨", str(diagnose(data)))

    def test_waiting_vehicle_and_insufficient_coils_are_independent(self):
        data = example()
        data["scenario"] = "车到提不出"
        w = data["sources"][0]["facts"]["weight"]
        del w["lines"]
        w.update(total=["47000", "公斤"], covers=["02", "01"])
        flow = dict(pending=True, approvalRequired=True, arrived=True, queued=True)
        data["sources"].append(dict(data["sources"][0], tool="wms.queryReportByPage",
                                    operation="REPORT", facts=flow))
        out = diagnose(data)
        self.assertIn("审核条件尚未满足，本批也无法配齐", out["已证实"][0])
        self.assertIn("缺 1 卷", str(out["已证实"]))
        self.assertIn("重量满足", str(out["已证实"]))
        self.assertIn("批次", out["下一步"][0])
        self.assertNotIn("超时", str(out))
        self.assertNotIn("审核", str(out["下一步"]))
        for required in (False, None):
            if required is None:
                del flow["approvalRequired"]
            else:
                flow["approvalRequired"] = required
            out = diagnose(data)
            self.assertIn("缺 1 卷", str(out["已证实"]))
            self.assertNotIn("审核条件尚未满足", str(out))
        flow["approvalRequired"] = True
        data["sources"][0]["facts"]["quantity"]["supply"][0] = "11"
        self.assertNotIn("无法配齐", str(diagnose(data)))

    def test_weight_total_requires_unique_matching_lines(self):
        data = example()
        facts = data["sources"][0]["facts"]
        w = facts["weight"]
        del w["lines"]
        w.update(total=["47", "吨"], covers=["01"])
        self.assertIn("原行不同", str(diagnose(data)["待核"]))
        for rows in ([], ["01", "01"], [1, 2], "01"):
            w["covers"] = rows
            with self.assertRaises(ValueError):
                diagnose(data)
        w["covers"] = ["01", "02"]
        del facts["quantity"]
        with self.assertRaises(ValueError):
            diagnose(data)

    def test_mixed_and_partial_evidence(self):
        data = example()
        facts = data["sources"][0]["facts"]
        del facts["weight"]["lines"]["01"]
        self.assertNotIn("缺 1 卷", str(diagnose(data)))
        del facts["weight"]
        self.assertIn("重量", str(diagnose(data)["待核"]))
        for v in ("NaN", "Infinity", "-1", 0.1, "1e12", True):
            facts["quantity"]["supply"][0] = v
            with self.assertRaises(ValueError):
                diagnose(data)

    def test_scope_and_later_denial(self):
        for field in example()["scope"]:
            data = example()
            data["sources"][0]["scope"][field] = "other"
            with self.assertRaises(ValueError):
                diagnose(data)
        for key, value in (("access", "SUMMARY"), ("access", "DENIED"), ("status", "error"),
                           ("complete", False), ("complete", 1), ("partial", True), ("code", 403)):
            for level in ("top", "last"):
                data = case("单据卡住", {"pending": True}, {"approvalRequired": True})
                (data if level == "top" else data["sources"][-1])[key] = value
                with self.assertRaises(ValueError):
                    diagnose(data)

    def test_missing_wrong_and_unsafe_sources(self):
        for change in ({"tool": "proxy.wms.queryReportByPage"}, {"operation": "saveOrder"},
                       {"facts": {"pending": 1}}, {"facts": {"pending": True, "phone": "X"}},
                       {"scope": {}}, {"facts": {"arrived": True}}):
            data = case("单据卡住", {"pending": True})
            data["sources"][0].update(change)
            with self.assertRaises(ValueError):
                diagnose(data)

    def test_no_assumed_workflow_and_contradictions(self):
        job = case("单据卡住", {"pending": True, "lockPresent": True})
        self.assertIn("尚不确定", str(diagnose(job)["待核"]))
        self.assertIn("占用", str(diagnose(job)["可能原因"]))
        job["sources"][0]["facts"]["approvalRequired"] = True
        self.assertIn("要求先审核", str(diagnose(job)["已证实"]))
        result = diagnose(case("单据卡住", {"pending": True}, {"pending": False}))
        self.assertFalse(result["已证实"] or result["可能原因"])
        self.assertTrue(result["待核"])

    def test_truck(self):
        result = diagnose(case("车到提不出", {"arrived": True, "queued": True}))
        self.assertIn("待调度", str(result["已证实"]))
        self.assertIn("出门情况未核实", str(result["待核"]))
        self.assertNotIn("超时", str(result))
        result = diagnose(case("车到提不出", {"arrived": True, "queued": True, "exited": True}))
        self.assertNotIn("待调度", str(result["已证实"]))
        self.assertIn("按车次", str(result["待核"]))

    def test_ledger_dependency(self):
        job = case("账货不符", {"different": True, "reversal": True})
        self.assertFalse(diagnose(job)["已证实"])
        job["sources"][0]["facts"]["aligned"] = True
        result = diagnose(job)
        self.assertIn("差异", str(result["已证实"]))
        self.assertIn("冲销", str(result["可能原因"]))
        self.assertNotIn("冲销", str(result["已证实"]))

    def test_cli_and_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "example.json"
            for content, valid in ((json.dumps(example()), True),
                                   ('{"access":"DENIED","access":"DETAIL",' + json.dumps(example())[1:], False)):
                src.write_text(content, encoding="utf8")
                response = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT), str(src)],
                                          capture_output=True, encoding="utf8")
                self.assertEqual(response.returncode == 0, valid)
                if valid:
                    self.assertEqual(json.loads(response.stdout), diagnose(example()))
                else:
                    self.assertEqual(response.stdout, "")
                    self.assertNotIn("DENIED", response.stderr)
