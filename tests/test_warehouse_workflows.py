"""Fictitious handoffs across the installed skills. No MCP or live employee data."""
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "experts" / "guthon-warehouse-assistant"
SKILLS = ROOT / "skills"


def script(skill, name):
    return SKILLS / ("wms-" + skill) / "scripts" / (name + ".py")


def run(path, *args):
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(path), *map(str, args)],
                            capture_output=True, encoding="utf8")
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class EmployeeJourneys(unittest.TestCase):
    def test_compare_month_to_date_then_narrow_scope(self):
        # "东库这个月发了多少吨，比上月同期呢？"
        span = run(script("work-planning","periods"), "2024-03-02", "这个月比上个月同期")
        prior = span["baseline"]
        values = [("02-01", 5), ("02-02", 3), ("02-15", 100), ("03-01", 9), ("03-02", 1)]
        rows = [dict(id=str(i), date="2024-" + day, value=qty, unit="吨", group="发货",
                     WAREHOUSE_CODE="E", ORG_CODE="O") for i, (day, qty) in enumerate(values)]
        report = dict(warehouseCode="E",orgCode="O",metric="weight",grain="day",groups=["发货"],
                      rows=rows,gaps=[],start=prior["start"],end=span["end"],
                      comparison=dict(previous=[prior["start"],prior["end"]], current=[span["start"],span["end"]]))
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / "report.json"
            stats = script("warehouse-stats","summarize")
            file.write_text(json.dumps(report),encoding="utf8")
            answer = run(stats, file)["分组"][0]
            self.assertEqual((answer["上期"],answer["本期"],answer["增减"],answer["变化率"]), ("8","10","2","25%"))
            report["gaps"] = [dict(start=span["start"], end=span["start"])]
            file.write_text(json.dumps(report), encoding="utf8")
            self.assertNotIn("变化率", run(stats, file)["分组"][0])
            report["access"] = "summary"
            file.write_text(json.dumps(report), encoding="utf8")
            with self.assertRaises(AssertionError):
                run(stats, file)

    def test_overlapping_customer_lines_and_pending_approval(self):
        # "审了就能提吗？" Derive both independent conditions from the same selected stock.
        scope = dict(project="P",account="A",org="O",warehouse="W",owner="C",
                     target="T",asOf="2026-12-02T00:30+08:00",revision="1")
        stock = dict(STOCK_KEY="K", GOODS_SUPPLYNUM="4", GOODS_SUPPLYWEIGHT="22",
                     PARTSNAME_NUMUNIT="卷", PARTSNAME_WEIGHTUNIT="吨")
        lines = [dict(rowId=rid, quantity=n, weight=w, quantityUnit="卷", weightUnit="吨")
                 for rid,n,w in (("01","3","12"),("02","2","7"))]
        matched = [dict(rowId=line["rowId"], status="matched",stock=stock) for line in lines]
        data = dict(lines=lines,rows=matched,scope=scope)
        check = runpy.run_path(str(script("pickup-stock-check","check_capacity")))["reconcile"]
        result = check(data)
        self.assertEqual(result["缺口清单"],[{"原行":["01","02"],"缺口":{"数量":"1 卷"},"口径":"已匹配行"}])
        supply = result["已匹配行复算"][0]
        facts = {}
        for field, title in (("quantity","数量"),("weight","重量")):
            measure = supply[title]
            facts[field] = dict(stock=supply["库存标识"], supply=[measure["可供"],measure["单位"]],
                                lines={r["rowId"]:[r[field],r[field+"Unit"]] for r in lines})
        context = dict(scope=scope,access="DETAIL",status="OK",complete=True)
        job = dict(context, scenario="开不了单", sources=[
            dict(context, tool="wms.orderEntry",operation="matchStock",facts=facts),
            dict(context, tool="wms.queryReportByPage",operation="REPORT",
                 facts=dict(pending=True,approvalRequired=True))])
        diagnose = runpy.run_path(str(script("business-diagnosis","diagnose")))["diagnose"]
        self.assertEqual(diagnose(job)["员工答复"], "单据待审，这批还差 1 卷，重量够。")
        job["sources"][0]["scope"] = dict(scope, revision="0")
        with self.assertRaises(ValueError):
            diagnose(job)

    def test_duplicate_denials_do_not_become_permissions(self):
        for skill, name in [("business-review","trace_chain"), ("business-review","check_pickup"),
                            ("business-review","verify_chain"),("exception-inspection","inspect_wms"),
                            ("pickup-stock-check","check_capacity")]:
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "job.json"
                p.write_text('{"access":"denied","access":"detail","token":"not-for-output"}',encoding="utf8")
                result = subprocess.run([sys.executable, "-B", "-X","utf8",str(script(skill,name)),str(p)],
                                        capture_output=True, encoding="utf8")
                self.assertNotEqual(result.returncode,0)
                self.assertNotIn("not-for-output", result.stderr + result.stdout)
                self.assertNotIn("Traceback", result.stderr)
