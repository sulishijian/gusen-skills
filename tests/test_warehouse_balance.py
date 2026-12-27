"""Synthetic evidence only. No WMS connections."""
import json
import runpy
import sys
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'experts' / 'guthon-warehouse-assistant'
SCRIPTS = ROOT / "skills/wms-business-review/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    verify = runpy.run_path(str(SCRIPTS / "verify_chain.py"))["verify"]
finally:
    sys.path.pop(0)


def row(kind, number, qty, weight, parent=None, **extra):
    entry = dict(id=["东", kind, number, "01"], state="有效", netVerified=True,
                 facts={"数量": f"{qty} 卷", "重量": weight})
    if parent:
        entry.update(parent=parent["id"].copy(), sameBasis=True)
    return dict(entry, **extra)


def task(stages, mode="inbound"):
    scope = dict(project="示例", account="甲", member="M", org="一", department="D", role="R",
                 warehouse="东", owner="丙", batch="01", basis="净重", asOf="2026-12-15T12:00")
    return dict(mode=mode, scope=scope, units={"数量": "卷", "重量": "吨"},
                sources={name: dict(tool="wms.queryReportByPage", scope=scope.copy(), access="detail",
                                    complete=True, verified=True, rows=list(rows))
                         for name, rows in stages.items()})


class BalanceTests(unittest.TestCase):
    def test_other_project_ordered_flow(self):
        first = row("A", "01", 10, "2吨")
        last = row("B", "02", 8, "1800kg", first)
        payload = task({"移出": [first], "确认": [last]}, "linked")
        payload["stages"] = []
        for page, name, kind in (("a", "移出", "A"), ("b", "确认", "B")):
            payload["stages"].append(dict(name=name, pageId=page, billType=kind))
            payload["sources"][name].update(pageId=page, billType=kind, scopeVerified=True,
                                             basisVerified=True, linksVerified=True)
        result = verify(payload)
        self.assertEqual(result["分段"]["移出至确认"]["按实绩"]["欠"], {"数量": "2 卷", "重量": "0.2 吨"})
        for patch in (dict(pageId="其他"), dict(billType="A"), dict(linksVerified=1),
                      dict(basisVerified=False), dict(scopeVerified=False), dict(hiddenFields=["来源行"])):
            changed = deepcopy(payload)
            changed["sources"]["确认"].update(patch)
            self.held(changed)
        for key in ("menuId", "variant", "schemaVersion", "permissionVersion"):
            changed = deepcopy(payload)
            changed["stages"][1][key] = "新"
            changed["sources"]["确认"][key] = "旧"
            self.held(changed)
        for obj in (payload, payload["stages"][0], payload["sources"]["确认"], last):
            for key in ("linksVerified", "basisVerified", "effectVerified"):
                obj[key] = False
                self.held(payload)
                del obj[key]
        last["id"][1] = "不同单种"
        self.held(payload)

    def test_field_scope_and_effect_override(self):
        for patch in (dict(effective=False), dict(effectVerified=False), dict(stateConflict=True),
                      dict(state="已作废", stateConflict=True), dict(state="已撤销", effectVerified=False),
                      dict(permissions=dict(hiddenFields=["行号"])),
                      dict(hiddenFields=["数量"]), dict(permissions=dict(visibleFields=["单号"])),
                      dict(scopeVerified=False), dict(menuId="其他"), dict(variant="另一业务")):
            changed = deepcopy(self.data)
            changed["sources"]["收货"]["rows"][0].update(patch)
            self.held(changed)
        self.data["permissions"] = {"hiddenFields": ["重量"]}
        self.held(self.data)

    def setUp(self):
        self.plan = row("预报", "001", 100, "2000 吨")
        self.received = row("收货", "002", 98, "1960000 kg", self.plan)
        self.enter = row("入库", "003", 96, "1920 t", self.received)
        self.data = task({"预报": [self.plan], "收货": [self.received], "入库": [self.enter]})

    def held(self, data):
        result = verify(data)
        self.assertEqual(result["结果"], "待核")
        self.assertEqual(set(result), {"结果", "原因"})
        self.assertNotIn("秘密", json.dumps(result, ensure_ascii=False))

    def test_stage_and_end_to_end(self):
        result = verify(self.data)
        self.assertEqual(result["各环节"]["收货"]["重量"], "1960 吨")
        self.assertEqual(result["首末实绩"]["欠"], {"数量": "4 卷", "重量": "80 吨"})
        for step in ("预报至收货", "收货至入库"):
            self.assertEqual(result["分段"][step]["按核销"]["欠"], {"数量": "2 卷", "重量": "40 吨"})

    def test_outbound_partial_trucks_and_join_duplicates(self):
        ticket = row("提单", "单", 6, "60吨")
        send = row("发货", "安排", 5, "50吨", ticket)
        a, b = row("实提", "甲", 2, "20吨", send), row("实提", "乙", 2, "15000 公斤", send)
        data = task({"提单": [ticket], "发货": [send], "实提": [a, b, deepcopy(a)]}, "outbound")
        result = verify(data)
        self.assertEqual(result["各环节"]["实提"]["重量"], "35 吨")
        self.assertEqual(result["首末实绩"]["欠"]["重量"], "25 吨")
        self.assertEqual(result["分段"]["发货至实提"]["按实绩"]["欠"]["重量"], "15 吨")

    def test_short_and_over_do_not_offset(self):
        plan = row("预报", "004", 1, "10吨")
        receive = row("收货", "005", 3, "50吨", plan)
        self.data["sources"]["预报"]["rows"].append(plan)
        self.data["sources"]["收货"]["rows"].append(receive)
        result = verify(self.data)["分段"]["预报至收货"]["按实绩"]
        self.assertEqual(result["欠"], result["超"])
        self.assertEqual([r["应减实"]["重量"] for r in result["差异行"]], ["40 吨", "-40 吨"])

    def test_actual_and_applied_are_distinct(self):
        self.enter.update(sameBasis=False, applied={"数量": "96 卷", "重量": "1920.001 吨"})
        result = verify(self.data)["分段"]["收货至入库"]
        self.assertEqual(result["按核销"]["欠"]["重量"], "39.999 吨")
        self.assertEqual(result["按实绩"]["欠"]["重量"], "40 吨")
        self.enter["sameBasis"] = True
        self.held(self.data)
        self.enter.pop("sameBasis")
        self.enter.pop("applied")
        self.held(self.data)

    def test_partial_reversal_precedes_original(self):
        correction = row("冲销", "负", 1, "250 千克", state="冲减生效", reverses=self.enter["id"],
                         netVerified=False, sameBasis=False, applied={"数量": "1卷", "重量": "0.2 吨"})
        self.enter.update(netVerified=False)
        self.data["sources"]["入库"]["rows"].insert(0, correction)
        result = verify(self.data)
        self.assertEqual(result["各环节"]["入库"], {"数量": "95 卷", "重量": "1919.75 吨"})
        self.assertEqual(result["分段"]["收货至入库"]["按核销"]["欠"]["重量"], "40.2 吨")
        self.enter["netVerified"] = True
        self.held(self.data)
        self.enter["netVerified"] = False
        correction["facts"]["数量"] = "97 卷"
        self.held(self.data)

    def test_void_and_missing_parent(self):
        for state in ["已全额冲销", "已作废", "已撤销"]:
            self.enter["state"] = state
            self.assertEqual(verify(self.data)["各环节"]["入库"]["数量"], "0 卷")
        self.enter["state"] = "有效"
        self.received["state"] = "已撤销"
        self.held(self.data)

    def test_non_execution_states_do_not_prove_fulfillment(self):
        for state in ["草稿", "已保存", "已提交", "已审核", "部分执行", "执行完成", "未核实"]:
            self.enter["state"] = state
            self.held(self.data)

    def test_exact_parent_required(self):
        self.enter["parent"][2] = "2"
        self.held(self.data)
        self.enter["parent"] = self.received["id"]
        self.enter["parents"] = [self.received["id"], self.plan["id"]]
        self.held(self.data)

    def test_conflicting_repeat(self):
        self.data["sources"]["收货"]["rows"].append(dict(self.received, facts={"重量": "7 吨"}))
        self.held(self.data)

    def test_scope_changes_are_not_summed(self):
        for key in self.data["scope"]:
            data = deepcopy(self.data)
            data["sources"]["收货"]["scope"][key] = "秘密"
            self.held(data)
        self.enter["warehouse"] = "秘密"
        self.held(self.data)

    def test_access_and_coverage(self):
        for invalid in [dict(complete=False), dict(verified=False), dict(access="denied"),
                        dict(access="header"), dict(access="summary"), dict(authorized=False),
                        dict(hasMore=True), dict(coverage={"unavailableTypes": ["秘密"]}),
                        dict(code="403"), dict(permittedFacts=["数量"]), dict(tool="not.wms")]:
            for level in ["task", "source", "row"]:
                data = deepcopy(self.data)
                source = data["sources"]["收货"]
                target = {"task": data, "source": source, "row": source["rows"][0]}[level]
                target.update(invalid)
                self.held(data)

    def test_missing_stage_not_empty_stage(self):
        self.data["sources"]["入库"]["rows"] = []
        self.assertEqual(verify(self.data)["各环节"]["入库"]["重量"], "0 吨")
        self.data["sources"].pop("入库")
        self.held(self.data)

    def test_units_and_missing_values(self):
        for key, value in [("数量", "1.5卷"), ("数量", "10件"), ("重量", None),
                           ("重量", "9斤"), ("重量", "-0.1吨"), ("重量", "NaN吨")]:
            data = deepcopy(self.data)
            data["sources"]["收货"]["rows"][0]["facts"][key] = value
            self.held(data)
        self.data["units"] = {"重量": "千克"}
        self.assertEqual(verify(self.data)["首末实绩"]["欠"], {"重量": "80000 千克"})


if __name__ == "__main__":
    unittest.main()
