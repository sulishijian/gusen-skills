"""Synthetic, offline tests for the warehouse inspection skill."""
import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'experts' / "guthon-warehouse-assistant"
sys.path.insert(0, str(ROOT / "skills/wms-exception-inspection/scripts"))
from inspect_wms import inspect_reports


class InspectionTests(unittest.TestCase):
    def setUp(self):
        self.scope = dict(project="P", account="U", org="O", warehouse="W", start="2026-12-01", end="2026-12-13")
        self.row = dict(BILL="0001", LINE="A", WAREHOUSE_NAME="W", ORG_NAME="O",
                        OCONSIGN_DATE="2026-12-02", OCONSIGN_DETAIL_NNUM=2,
                        OCONSIGN_DETAIL_NWEIGHT="-0.200", PARTSNAME_NUMUNIT="卷", PARTSNAME_WEIGHTUNIT="吨")
        self.page = dict(rows=[self.row], pageNo=1, pageSize=1, totalCount=1, hasMore=False)
        self.source = dict(scope=self.scope.copy(), pageId="T", access="detail", rule="dispatch",
                           keys=["BILL", "LINE"], effective=True, pages=[self.page])
        self.data = dict(scope=self.scope, sources=[self.source])

    def result(self):
        return inspect_reports(self.data)[0]

    def findings(self):
        return self.result()["alerts"][0]["findings"]

    def test_row_or_nested_downgrade_is_not_an_alert(self):
        for layer in (self.row, self.page, self.data, self.source):
            for change in (dict(canViewDetail=False), dict(authorized=False), dict(canView=False),
                           dict(detailAllowed=False), dict(denied=True), dict(summaryOnly=True),
                           dict(permissions=dict(allowed=False)), dict(coverage=dict(detailAllowed=False)),
                           dict(role="别的岗位"), dict(verified=False)):
                original = layer.copy()
                layer.update(change)
                with self.subTest(change=change):
                    self.assertNotIn("alerts", self.result())
                    self.assertNotIn("0001", str(self.result()))
                layer.clear()
                layer.update(original)
        self.source.update(pages=[], access="summary", complete=True, exceptionCount=2, canViewDetail=False)
        self.assertEqual(self.result()["exceptionCount"], 2)
        self.source.update(coverage=dict(complete=False))
        self.assertNotIn("exceptionCount", self.result())

    def test_stock_checks_snapshot_and_keeps_lock_components_separate(self):
        self.source.update(rule="stock", asOf="2026-12-13 09:00:00")
        self.row.update(GOODS_DATE="2024-11-01", GOODS_NUM=3, GOODS_WEIGHT="5.0",
                        GOODS_SUPPLYNUM="-1", GOODS_SUPPLYWEIGHT="5.2",
                        GOODS_SLOCKNUM=1, GOODS_SLOCKWEIGHT="2.0")
        self.assertEqual([f["issue"] for f in self.findings()], ["可供为负待核", "可供超实物待核"])
        self.row.update(GOODS_SUPPLYNUM=2, GOODS_SUPPLYWEIGHT=2)
        self.assertEqual(self.result()["alerts"], [])
        self.row["SNAPSHOT_DATE"] = "2026-12-13"
        self.assertEqual(self.result()["status"], "已查全")
        for date in ("2026-12-01", "2026-12-13T08:59:59", None):
            self.row["SNAPSHOT_DATE"] = date
            self.assertNotIn("alerts", self.result())
        self.row.pop("SNAPSHOT_DATE")
        self.source["asOf"] = "2026-12-12"
        self.assertNotIn("alerts", self.result())
        del self.source["asOf"]
        self.assertNotIn("alerts", self.result())

    def test_source_scope_partial(self):
        self.source["coverage"] = {"unavailableTypes": ["X"]}
        self.assertEqual(self.result()["status"], "未取齐")

    def test_mixed_units_and_zero(self):
        issues = self.findings()
        self.assertEqual([i["issue"] for i in issues], ["已安排未实提", "实提超安排"])
        self.assertEqual([i["unit"] for i in issues], ["卷", "吨"])
        self.row.update(OCONSIGN_DETAIL_NNUM=0, OCONSIGN_DETAIL_NWEIGHT="0.000")
        self.assertEqual(self.result()["alerts"], [])
        for value in [None, "NaN", True, "Infinity", ""]:
            self.row["OCONSIGN_DETAIL_NNUM"] = value
            self.assertEqual(self.result()["status"], "待核")

    def test_identity_and_window(self):
        for field in self.scope:
            self.source["scope"][field] = "wrong"
            self.assertNotIn("alerts", self.result())
            self.source["scope"][field] = self.scope[field]
        for field in ["WAREHOUSE_NAME", "ORG_NAME", "OCONSIGN_DATE", "account", "project"]:
            prev = self.row.copy()
            self.row[field] = "2026-12-14"
            self.assertNotIn("alerts", self.result())
            self.row = self.page["rows"][0] = prev
        self.page["account"] = "other"
        self.assertNotIn("alerts", self.result())

    def test_permissions_and_summary(self):
        for access, status in [("denied", "无权"), ("unavailable", "未接入"), ("summary", "仅汇总")]:
            self.source.update(access=access, exceptionCount=5, complete=True)
            self.assertEqual(self.result(), {"source": 1, "status": status})
        self.source["pages"] = []
        self.assertEqual(self.result()["exceptionCount"], 5)
        self.source["complete"] = False
        self.assertNotIn("exceptionCount", self.result())

    def test_mixed_permission_and_failed_source(self):
        self.source.update(rule="fee", currency="元", fields=dict(date="OCONSIGN_DATE"))
        self.row.update(DATAS_DETAIL_INMONEY=675)
        summary = dict(self.source, access="summary", complete=True, pages=[], exceptionCount=1)
        for ordered in ([summary, self.source], [self.source, summary]):
            results = inspect_reports(dict(scope=self.scope, sources=ordered))
            self.assertTrue(all(r["status"] == "仅汇总" and "alerts" not in r for r in results))
            self.assertNotIn("675", json.dumps(results))
        for failed in [dict(success=False), dict(error="权限异常"), dict(tool="other.tool")]:
            with self.subTest(failed=failed):
                blocked = dict(self.source, **failed)
                self.assertNotIn("alerts", inspect_reports(dict(scope=self.scope, sources=[blocked]))[0])
        for flags in [dict(partial=True), dict(coverage={"unavailableTypes": ["X"]})]:
            restricted = dict(summary, **flags)
            self.assertNotIn("exceptionCount", inspect_reports(dict(scope=self.scope, sources=[restricted]))[0])

    def test_denial_stops_same_page(self):
        self.data["sources"].append(dict(self.source, pages=[{"code": "E_PERMISSION_DENIED"}]))
        result = inspect_reports(self.data)
        self.assertTrue(all(r["status"] == "无权" for r in result))
        self.assertNotIn("0001", json.dumps(result))

    def test_nested_denial_and_failed_metadata_override_old_detail(self):
        for where in ("job", "source", "page", "row"):
            for flag in (dict(access="summary"), dict(access="DENIED"), dict(code=403),
                         dict(code="E_PERMISSION_DENIED"), dict(status="denied"), dict(status="error"),
                         dict(queryable=False), dict(success=False), dict(account="another"),
                         dict(tool="other.service")):
                with self.subTest(where=where, flag=flag):
                    data = deepcopy(self.data)
                    current = data["sources"][0]
                    page = current["pages"][0]
                    data["sources"].append(deepcopy(self.source))
                    target = dict(job=data, source=current, page=page, row=page["rows"][0])[where]
                    target.update(flag)
                    results = inspect_reports(data)
                    self.assertNotIn("0001", json.dumps(results))
                    self.assertFalse(any("alerts" in result for result in results))

    def test_nested_partial_does_not_claim_complete(self):
        for target in [self.data, self.source, self.page, self.row]:
            target["complete"] = False
            self.assertEqual(self.result()["status"], "未取齐")
            del target["complete"]
        self.data["partial"] = True
        self.source.update(access="summary", complete=True, pages=[], exceptionCount=6)
        self.assertNotIn("exceptionCount", self.result())

    def test_explicit_mapping_does_not_hide_scope(self):
        self.source.update(filtered=["warehouse", "org"], fields=dict(warehouse="W", org="O"))
        self.assertTrue(self.result()["alerts"])
        for key in ["WAREHOUSE_NAME", "ORG_NAME", "仓库名称"]:
            before = self.row.copy()
            self.row[key] = "其他"
            self.assertNotIn("alerts", self.result())
            self.row = self.page["rows"][0] = before

    def test_no_personal_or_fee_columns_as_keys_or_units(self):
        for key in ("PHONE", "车牌号码", "司机姓名", "ID_CARD", "DATAS_DETAIL_INMONEY", "电子邮箱",
                    "ＭＯＢＩＬＥ", "提货人", "CUSTOMER_CONTACT", "经办人"):
            self.row[key] = "不应返回"
            self.source["keys"] = ["BILL", key]
            self.assertNotIn("alerts", self.result())
            self.source.update(keys=["BILL"], fields={"qtyUnit": key})
            self.assertNotIn("alerts", self.result())
            del self.source["fields"]

    def test_independent_source_stays_visible(self):
        restricted = dict(self.source, pageId="other", access="denied", pages=[])
        self.data["sources"].append(restricted)
        results = inspect_reports(self.data)
        self.assertTrue(results[0]["alerts"])
        self.assertEqual(results[1]["status"], "无权")

    def test_fee_field_restriction_is_not_overridden_by_detail(self):
        self.source.update(rule="fee", fields=dict(date="OCONSIGN_DATE"), currency="元",
                           permittedFacts=["金额"])
        self.row["DATAS_DETAIL_INMONEY"] = "327.52"
        self.assertEqual(self.findings()[0]["value"], "327.52")
        self.row["permittedFacts"] = []
        self.assertNotIn("327.52", json.dumps(self.result()))
        self.assertNotIn("alerts", self.result())

    def test_paging_and_same_bill(self):
        self.page.update(totalCount=2, hasMore=True)
        self.assertEqual(self.result()["status"], "未取齐")
        self.source["pages"].append(dict(self.page, pageNo=2, hasMore=False, rows=[dict(self.row, LINE="B")]))
        self.assertEqual(len(self.result()["alerts"]), 2)
        self.source["pages"].append(deepcopy(self.page))
        self.assertEqual(self.result()["status"], "已查全")
        self.source["pages"][1]["rows"][0]["LINE"] = "A"
        self.assertEqual(len(self.result()["alerts"]), 1)
        self.assertEqual(self.result()["status"], "未取齐")
        self.source["pages"][1]["rows"][0]["OCONSIGN_DETAIL_NNUM"] = 9
        self.assertEqual(self.result()["alerts"], [])

    def test_empty_partial_and_invalid_pagination(self):
        self.page.update(rows=[], totalCount=0)
        self.assertEqual(self.result()["status"], "已查全")
        self.page["code"] = "PARTIAL"
        self.assertEqual(self.result()["status"], "未取齐")
        self.page["totalCount"] = 1
        self.assertNotIn("alerts", self.result())
        self.source["pages"] = []
        self.assertNotIn("alerts", self.result())

    def test_states_and_aliases(self):
        self.source.update(fields=dict(date="OCONSIGN_DATE", value="STATE"), pending=["P"], clear=["D"])
        for rule in ("warning", "approval", "receiving", "vehicle"):
            self.source["rule"] = rule
            self.row.update(STATE="P", QUEUE_WAREHOUSENAME="W")
            self.assertEqual(len(self.findings()), 1)
            self.row["STATE"] = "D"
            self.assertEqual(self.result()["alerts"], [])
            self.row["STATE"] = "?"
            self.assertEqual(self.result()["status"], "待核")

    def test_expiry_requires_open_and_confirmed_window(self):
        self.source.update(rule="pickup")
        self.row.update(OFORECAST_DATE="2026-12-02", VALIDITY_DATE="2026-12-15", GOODS_NUM=2,
                        GOODS_WEIGHT="6.8", OFORECAST_DETAIL_OUTNUM=1, OFORECAST_DETAIL_OUTWEIGHT="3.4")
        self.assertEqual(len(self.findings()), 2)
        self.row["VALIDITY_DATE"] = None
        self.row["GOODS_WEIGHT"] = None
        result = self.result()
        self.assertEqual(result["status"], "待核")
        self.assertEqual(result["unresolved"], 1)
        self.assertEqual(result["alerts"][0]["unverified"], ["weight", "expiry"])
        self.assertEqual(result["alerts"][0]["findings"][0]["metric"], "qty")
        self.row.update(GOODS_WEIGHT="6.8", VALIDITY_DATE="2026-12-15")
        self.source["noticeDays"] = 2
        self.assertEqual(self.findings()[2]["issue"], "提单临期")
        self.row["VALIDITY_DATE"] = "2026-12-12"
        self.assertEqual(self.findings()[2]["issue"], "提单已过期")
        self.row.update(OFORECAST_DETAIL_OUTNUM=2, OFORECAST_DETAIL_OUTWEIGHT="6.8")
        self.assertEqual(self.result()["alerts"], [])

    def test_ledger_count_fee_and_transfer(self):
        self.source.update(fields=dict(date="OCONSIGN_DATE", qty="Q", weight="W", value="F"))
        self.row.update(Q=0, W=1, F="12.50", GOODS_NUM=0, GOODS_WEIGHT=2)
        for rule in ("ledger", "count", "transfer"):
            self.source["rule"] = rule
            self.assertEqual(len(self.findings()), 1)
        self.source.update(rule="fee", currency="元")
        self.assertEqual(self.findings()[0]["value"], "12.50")
        self.source["rule"] = "transit"
        self.assertEqual(self.result()["status"], "待核")
        self.row.update(actualInboundQty=0, actualInboundWeight="0.7")
        self.assertEqual(self.result()["status"], "待核")
        self.assertEqual(self.result()["alerts"], [])
        self.row.update(actualInboundQtyUnit="卷", actualInboundWeightUnit="吨")
        self.assertEqual(self.findings()[0]["value"], "0.3")

    def test_transit_requires_both_units(self):
        self.source.update(rule="transit", fields=dict(inWeightUnit="入库重单位"))
        self.row.update(ALLOTOUT_DATE="2026-12-10", ALLOTOUT_DETAIL_NUM=6,
                        ALLOTOUT_DETAIL_WEIGHT=6, actualInboundQty=6, actualInboundWeight=6000,
                        actualInboundQtyUnit="卷", 入库重单位="千克")
        self.assertEqual(self.result()["status"], "已查全")
        self.assertEqual(self.result()["alerts"], [])
        self.row.update(actualInboundWeight=5900, actualInboundQtyUnit="捆")
        self.assertEqual(self.result()["unresolved"], 1)
        self.assertEqual(self.findings(), [
            dict(issue="调拨到库待核", metric="weight", value="0.1", unit="吨")])
        self.row["入库重单位"] = None
        self.assertEqual(self.result()["status"], "待核")
        self.assertEqual(self.result()["alerts"], [])

    def test_binding_and_source_repeat(self):
        self.row.pop("ORG_NAME")
        self.assertNotIn("alerts", self.result())
        self.source["filtered"] = ["org"]
        self.data["sources"].append(deepcopy(self.source))
        one, two = inspect_reports(self.data)
        self.assertTrue(one["alerts"])
        self.assertNotIn("alerts", two)
        self.source["effective"] = False
        self.assertNotIn("alerts", self.result())

    def test_ledger_net_zero_does_not_hide_details(self):
        self.source.update(rule="ledger")
        self.row.update(RECONCILIATION_DATE="2026-12-05", DIFFER_WEIGHT=0, DIFFER_NUM=0, DIFFER_COUNT=2)
        self.assertEqual(self.findings(), [{"issue": "台账明细差异待核", "value": 2, "unit": "条"}])
        self.row["DIFFER_COUNT"] = 0
        self.assertEqual(self.result()["alerts"], [])
        self.row.pop("DIFFER_COUNT")
        self.assertEqual(self.result()["status"], "待核")

    def test_source_incomplete_and_omission(self):
        self.page["status"] = "ok"
        self.source["complete"] = False
        self.assertEqual(self.result()["status"], "未取齐")
        self.source.update(complete=True, rule="approval", fields=dict(value="DATA_AUDITSTR", date="OCONSIGN_DATE"),
                           pending=["P"], clear=["D"])
        self.page["omittedColumns"] = [{"name": "DATA_AUDITSTR", "label": "审核"}]
        self.row["DATA_AUDITSTR"] = "P"
        self.assertEqual(self.result()["alerts"], [])
        self.assertEqual(self.result()["unresolved"], 1)

    def test_expiry_local_time(self):
        self.source["rule"] = "pickup"
        self.row.update(OFORECAST_DATE="2026-12-02", VALIDITY_DATE="2026-12-13 23:59:59", GOODS_NUM=1,
                        GOODS_WEIGHT="3.4", OFORECAST_DETAIL_OUTNUM=0, OFORECAST_DETAIL_OUTWEIGHT=0)
        self.assertEqual(self.findings()[2]["issue"], "提单今日到期")

    def pending_approval(self):
        self.source.update(rule="approval", asOf="2026-12-13 12:00", noticeMinutes=30,
                           fields=dict(value="STATE", date="OCONSIGN_DATE", deadline="DUE"),
                           pending=["等审核"], clear=["已审"])
        self.row.update(STATE="等审核", DUE="2026-12-13 12:30")

    def test_pending_risk_window_and_completion(self):
        self.pending_approval()
        for clock, outcome in [("12:30", "即将到时"), ("12:00", "已到截止时间"), ("11:59:59", "已超时")]:
            self.row.update(DUE="2026-12-13T" + clock)
            risk = self.findings()[1]
            self.assertIn(outcome, risk["issue"])
            self.assertIn("流程", risk["nextCheck"])
            self.assertEqual(risk["noticeMinutes"], 30)
        self.row.update(DUE="2026-12-13 12:30:01")
        self.assertEqual(self.findings(), [{"issue": "待审核"}])
        self.row.update(DUE="2026-12-12 08:00", STATE="已审")
        self.assertEqual(self.result()["alerts"], [])
        self.row["STATE"] = "等审核"
        self.source.pop("noticeMinutes")
        self.assertIn("已超时", self.findings()[1]["issue"])
        self.row["DUE"] = "2026-12-13 12:01"
        self.assertEqual(len(self.findings()), 1)

    def test_missing_deadline_and_invalid_parameters_do_not_guess(self):
        for clock in (None, "2026-12-13", "2026-12-13T09:00:00Z", "2026-12-13 12:00+08:00"):
            self.pending_approval()
            self.row["DUE"] = clock
            self.assertEqual(self.findings(), [{"issue": "待审核"}])
            self.assertEqual(self.result()["alerts"][0]["unverified"], ["deadline"])
        for change in (dict(noticeMinutes=True), dict(noticeMinutes=-1), dict(noticeMinutes=0.5),
                       dict(asOf="2026-12-14 12:00"), dict(asOf="2026-12-13")):
            self.pending_approval()
            self.source.update(change)
            self.assertEqual(self.result()["status"], "待核")
            self.assertEqual(len(self.findings()), 1)
        self.pending_approval()
        self.row["OCONSIGN_DATE"] = "2026-12-13 09:00"
        self.source["fields"]["deadline"] = "OCONSIGN_DATE"
        self.assertEqual(self.findings(), [{"issue": "待审核"}])
        self.assertEqual(self.result()["status"], "待核")

    def stock_demand(self):
        self.source.update(rule="stock", asOf="2026-12-13 09:00", demandAsOf="2026-12-13 09:00",
                           demandVerified=True, fields=dict(demandQty="Q", demandQtyUnit="U",
                                                            demandWeight="W", demandWeightUnit="WU"))
        self.row.update(GOODS_NUM=20, GOODS_SUPPLYNUM=10, GOODS_SLOCKNUM=8,
                        GOODS_WEIGHT="5.5", GOODS_SUPPLYWEIGHT="5", GOODS_SLOCKWEIGHT="0.5",
                        Q=11, U="卷", W="5100", WU="千克")

    def test_snapshot_and_verified_net_demand(self):
        self.stock_demand()
        qty, weight = self.findings()
        self.assertEqual((qty["issue"], qty["value"], qty["unit"]), ("本批可供不足", "1", "卷"))
        self.assertEqual((weight["value"], weight["unit"]), ("0.1", "吨"))
        self.assertIn("共用", qty["nextCheck"])
        self.row.update(Q=10, W="5000")
        self.assertEqual(self.result()["alerts"], [])
        self.row.update(U="捆", WU="卷")
        self.assertEqual(self.result()["status"], "待核")
        self.assertEqual(self.result()["alerts"], [])

    def test_uncertain_stock_demand_has_no_false_shortage(self):
        for change in (dict(demandVerified=False), dict(demandAsOf="2026-12-13 11:00"), dict(complete=False)):
            self.stock_demand()
            self.source.update(change)
            self.assertNotEqual(self.result()["status"], "已查全")
            self.assertEqual(self.result()["alerts"], [])
        self.source.pop("complete")
        self.stock_demand()
        self.source["fields"]["demandQty"] = "GOODS_NUM"
        self.assertNotIn("alerts", self.result())
        self.stock_demand()
        self.row["GOODS_SUPPLYNUM"] = -1
        self.assertEqual(self.findings()[0]["issue"], "可供为负待核")
        self.assertNotIn("qty", [r["metric"] for r in self.findings() if r["issue"] == "本批可供不足"])

    def test_risk_never_reuses_withdrawn_or_missing_fields(self):
        self.pending_approval()
        for layer in [self.data, self.source, self.page, self.row]:
            for access in ("summary", "denied"):
                previous = layer.copy()
                layer.update(access=access)
                self.assertNotIn("alerts", self.result())
                layer.clear()
                layer.update(previous)
            layer["omittedColumns"] = ["DUE"]
            self.assertEqual(self.findings(), [{"issue": "待审核"}])
            self.assertEqual(self.result()["status"], "未取齐")
            del layer["omittedColumns"]
        self.stock_demand()
        self.data.update(access="summary")
        self.assertNotIn("alerts", self.result())

    def test_open_pickup_expiry_converts_verified_units(self):
        self.source.update(rule="pickup", noticeDays=1, fields=dict(planWeightUnit="PLAN_UNIT"))
        self.row.update(OFORECAST_DATE="2026-12-02", VALIDITY_DATE="2026-12-14", GOODS_NUM=1,
                        GOODS_WEIGHT=1500, PLAN_UNIT="公斤", OFORECAST_DETAIL_OUTNUM=1,
                        OFORECAST_DETAIL_OUTWEIGHT="1.5")
        self.assertEqual(self.result()["alerts"], [])
        self.row["OFORECAST_DETAIL_OUTWEIGHT"] = "1.4"
        gap, risk = self.findings()
        self.assertEqual(gap["value"], "0.1")
        self.assertEqual((risk["remainingDays"], risk["expiry"]), (1, "2026-12-14"))
        self.assertIn("实际", risk["nextCheck"])
        self.row["PLAN_UNIT"] = "件"
        self.assertEqual(self.result()["status"], "待核")
        self.assertEqual(self.result()["alerts"], [])


    def balances(self):
        self.source.update(rule="stock", asOf="2026-12-13 09:00", duplicateCoils=True)
        self.row.update(GOODS_NUM=1, GOODS_WEIGHT="5.0", GOODS_SUPPLYNUM=0, GOODS_SUPPLYWEIGHT="0",
                        GOODS_SLOCKNUM=1, GOODS_SLOCKWEIGHT="5", GOODS_CODEBILL="M1", COMPANY_CODE="C1",
                        GOODS_CODESTR2="0017", PRODUCTAREA_NAME="甲厂")
        other = dict(self.row, GOODS_CODEBILL="M2", LINE="B")
        self.page.update(totalCount=2, hasMore=True)
        self.source["pages"].insert(0, dict(self.page, pageNo=2, hasMore=False, rows=[other]))
        return other

    def test_duplicate_coils_group_by_distinct_stocks_once_across_pages(self):
        self.balances()
        self.source["pages"].append(deepcopy(self.page))
        result = self.result()
        self.assertEqual(result["status"], "已查全")
        self.assertEqual(len(result["alerts"]), 1)
        alert = result["alerts"][0]
        self.assertEqual(alert["key"], ["0001", "A"])
        hit = alert["findings"][0]
        self.assertIn("待核", hit["issue"])
        self.assertIn("分切", hit["nextCheck"])
        self.assertEqual((hit["stockCount"], hit["relatedKeys"]), (2, [["0001", "B"]]))
        self.assertNotIn("0017", json.dumps(result))
        self.source["duplicateCoils"] = False
        self.assertFalse(self.result()["alerts"])

    def test_handover_rejects_previous_member_department_or_role(self):
        other = self.balances()
        self.scope.update(member="M", department="D", role="R")
        self.assertNotIn("alerts", self.result())
        self.source["scope"] = self.scope.copy()
        self.assertEqual(self.findings()[0]["stockCount"], 2)
        for dimension in ("member", "department", "role"):
            for layer in (self.source["scope"], self.source, self.page, other):
                previous = layer.copy()
                layer[dimension] = "previous"
                self.assertNotIn("alerts", self.result())
                layer.clear()
                layer.update(previous)
            self.source["fields"] = {dimension: "SESSION_VALUE"}
            other["SESSION_VALUE"] = "previous"
            self.assertNotIn("alerts", self.result())
            del self.source["fields"], other["SESSION_VALUE"]

    def test_coil_number_alone_never_proves_duplicate_stock(self):
        other = self.balances()
        before = other.copy()
        for change in (dict(COMPANY_CODE="C2"), dict(PRODUCTAREA_NAME="乙厂"), dict(GOODS_CODEBILL="M1"),
                       dict(GOODS_CODESTR2="17"), dict(GOODS_CODESTR2="0017-1"),
                       dict(GOODS_NUM=0, GOODS_WEIGHT=0, GOODS_SLOCKNUM=0, GOODS_SLOCKWEIGHT=0)):
            with self.subTest(change=change):
                other.update(before, **change)
                self.assertEqual(self.result()["alerts"], [])
        for change in (dict(PRODUCTAREA_NAME=""), dict(GOODS_CODESTR2=17), dict(COMPANY_CODE=None),
                       dict(GOODS_CODEBILL="M1", GOODS_CODESTR2="0002"), dict(GOODS_WEIGHT=0, GOODS_SLOCKWEIGHT=0)):
            with self.subTest(change=change):
                other.update(before, **change)
                self.assertEqual(self.result()["status"], "待核")
                self.assertEqual(self.result()["alerts"], [])

    def test_coil_conflict_never_combines_partial_mixed_or_withdrawn_evidence(self):
        other = self.balances()
        for layer in (self.data, self.source, self.page, other):
            for flag in (dict(access="denied"), dict(status="仅汇总"), dict(code=403), dict(complete=False),
                         dict(omittedColumns=["goods_codestr2"]), dict(permittedFacts=[])):
                with self.subTest(flag=flag):
                    old = layer.copy()
                    layer.update(flag)
                    result = self.result()
                    self.assertNotEqual(result["status"], "已查全")
                    self.assertFalse(result.get("alerts"))
                    layer.clear()
                    layer.update(old)
        self.source["asOf"] = "2026-12-13"
        self.row["SNAPSHOT_DATE"] = "2026-12-13 09:00"
        other["SNAPSHOT_DATE"] = "2026-12-13 10:00"
        self.assertNotIn("alerts", self.result())
        other["SNAPSHOT_DATE"] = self.row["SNAPSHOT_DATE"]
        self.data["sources"].append(dict(self.source, omittedColumns=["GOODS_CODESTR2"]))
        self.assertFalse(any(r.get("alerts") for r in inspect_reports(self.data)))

    def test_overlock_keeps_verified_excess_despite_missing_free_quantity(self):
        self.balances()
        del self.row["GOODS_SUPPLYNUM"]
        self.source["fields"] = {"weightLockUnit": "LU"}
        for page in self.source["pages"]:
            page["rows"][0].update(LU="公斤", GOODS_SLOCKWEIGHT=5000)
        self.row.update(GOODS_SLOCKNUM=3, GOODS_SLOCKWEIGHT="5125")
        result = self.result()
        self.assertEqual(result["status"], "待核")
        self.assertEqual(result["alerts"][0]["unverified"], ["qtyFree"])
        qty, weight, coil = self.findings()
        self.assertEqual((qty["excess"], weight["excess"], weight["unit"]), ("2", "0.125", "吨"))
        self.assertEqual(coil["stockCount"], 2)
        self.row.update(LU="件", GOODS_SLOCKNUM=1)
        self.assertFalse(any("超实物" in hit["issue"] for hit in self.findings()))
        self.assertIn("weightLock", self.result()["alerts"][0]["unverified"])
        self.source["fields"]["qtyLock"] = "GOODS_NUM"
        self.assertNotIn("alerts", self.result())

    def test_demand_and_free_use_same_weight_conversion(self):
        self.stock_demand()
        self.source["fields"]["weightFreeUnit"] = "FU"
        self.row.update(FU="公斤", GOODS_SUPPLYWEIGHT=5000, Q=0)
        self.assertEqual(self.findings()[0]["value"], "0.1")
        self.row["FU"] = "卷"
        self.assertFalse(self.result()["alerts"])
        self.assertEqual(self.result()["status"], "待核")

    def test_handover_minutes_start_at_confirmed_pending_transition_not_document_date(self):
        self.pending_approval()
        self.source["fields"]["waitSince"] = "STARTED"
        self.source.update(backlogMinutes=90)
        self.row["STARTED"] = "2026-12-13 10:30:01"
        self.assertEqual(len(self.findings()), 2)
        self.row["STARTED"] = "2026-12-13 10:30:00"
        self.assertEqual(self.findings()[-1]["waitingMinutes"], 90)
        self.row["STATE"] = "已审"
        self.assertEqual(self.result()["alerts"], [])
        self.row["STATE"] = "等审核"
        for start in (None, "2026-12-13", "2026-12-13 12:01", "2026-12-13T10:00:00Z"):
            self.row["STARTED"] = start
            self.assertEqual(self.result()["status"], "待核")
            self.assertIn("waitSince", self.result()["alerts"][0]["unverified"])
            self.assertEqual(len(self.findings()), 2)

    def test_prior_shift_backlog_and_near_expiry_only_on_positive_remaining_dispatch(self):
        self.source.update(fields={"waitSince": "OPEN_DATE", "expiry": "UNTIL"}, backlogDays=5, noticeDays=2)
        self.row.update(OCONSIGN_DETAIL_NWEIGHT=0, OPEN_DATE="2026-12-08", UNTIL="2026-12-15")
        remaining, deadline, backlog = self.findings()
        self.assertEqual((remaining["metric"], deadline["remainingDays"], backlog["calendarDays"]), ("qty", 2, 5))
        self.row.update(OCONSIGN_DETAIL_NNUM=0)
        self.assertEqual(self.result()["alerts"], [])
        self.row.update(OCONSIGN_DETAIL_NNUM=-1)
        self.assertEqual(len(self.findings()), 1)
        self.row.update(OCONSIGN_DETAIL_NNUM=2, OCONSIGN_DETAIL_NWEIGHT=1)
        self.source.update(noticeDays=1, backlogDays=6)
        self.assertEqual(len(self.findings()), 2)
        self.row["UNTIL"] = "2026-12-13"
        self.assertIn("今日到期", self.findings()[-1]["issue"])

    def test_age_and_expiry_require_real_stock_and_explicit_fields(self):
        self.balances()
        self.source.update(duplicateCoils=False, fields=dict(waitSince="IN_DATE", expiry="BEST_BEFORE"),
                           backlogDays=30, noticeDays=3)
        for page in self.source["pages"]:
            page["rows"][0].update(IN_DATE="2026-12-07", BEST_BEFORE="2027-01-01")
        self.row.update(IN_DATE="2026-11-13", BEST_BEFORE="2026-12-16")
        expiry, age = self.findings()
        self.assertEqual((expiry["remainingDays"], age["calendarDays"]), (3, 30))
        self.row.update(GOODS_NUM=0, GOODS_WEIGHT=0, GOODS_SLOCKNUM=0, GOODS_SLOCKWEIGHT=0)
        self.assertEqual(self.result()["alerts"], [])
        self.row.update(GOODS_NUM=1, GOODS_WEIGHT=5)
        self.page.update(omittedColumns=["BEST_BEFORE"])
        self.assertEqual(self.result()["status"], "未取齐")
        self.assertEqual(len(self.findings()), 1)
        self.assertEqual(self.findings()[0]["calendarDays"], 30)

    def test_bad_thresholds_and_wrong_source_mapping_never_pass_as_clean(self):
        self.row.update(OCONSIGN_DETAIL_NNUM=0, OCONSIGN_DETAIL_NWEIGHT=0)
        for change in [dict(backlogDays=False), dict(backlogDays=-1), dict(backlogDays=0.2),
                       dict(backlogMinutes=5, backlogDays=1), dict(noticeDays=True), dict(noticeDays=2),
                       dict(backlogDays=2, fields={"waitSince": "OCONSIGN_DATE"}),
                       dict(noticeDays=1, fields={"expiry": "OCONSIGN_DATE"}),
                       dict(duplicateCoils=True), dict(tool="wms."), dict(tool="wms.other.external")]:
            with self.subTest(change=change):
                data = dict(self.data, sources=[dict(self.source, **change)])
                self.assertNotEqual(inspect_reports(data)[0]["status"], "已查全")
        del self.row["PARTSNAME_NUMUNIT"]
        self.assertEqual(self.result()["status"], "待核")


if __name__ == "__main__":
    unittest.main()
