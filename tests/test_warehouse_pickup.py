"""Ticket availability, using fabricated identities, inventory and quantities."""
import json
import runpy
import sys
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'experts' / 'guthon-warehouse-assistant'
sys.path.insert(0, str(ROOT / "skills/wms-business-review/scripts"))
from check_pickup import verify_pickup
match = runpy.run_path(str(ROOT / "skills/wms-pickup-stock-check/scripts/check_capacity.py"))["reconcile"]


class SelectedStock(unittest.TestCase):
    def setUp(self):
        self.data = dict(lines=[], rows=[], stockType="明细发货",
                         scope=dict(project="P", account="A", member="M", department="D", role="R"))
        for i, key in enumerate(("A", "A", "B", "C"), 1):
            self.data["lines"].append(dict(rowId=str(i), stockKey=key, quantity="2", quantityUnit="件",
                                           weight="5", weightUnit="吨"))
            stock = dict(STOCK_KEY=key, GOODS_SUPPLYNUM="3", GOODS_SUPPLYWEIGHT="9",
                         PARTSNAME_NUMUNIT="件", PARTSNAME_WEIGHTUNIT="t",
                         DATA_TIMESTAMP="T1", GOODS_QUALITYFLAG=0)
            self.data["rows"].append(dict(rowId=str(i), status="matched", stock=stock))

    def test_scope_restrictions_override_successful_rows(self):
        for flag in (dict(access="summary"), dict(permissions=dict(canViewDetail=False)),
                     dict(authorized=False), dict(current=False), dict(coverage=dict(complete=False))):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                match(dict(self.data, scope=dict(self.data["scope"], **flag)))

    def test_candidate_page_number_is_not_a_scope_expiration(self):
        self.data["scope"]["current"] = True
        self.data["rows"][2] = dict(rowId="3", status="multiple", pagination=dict(current=2, hasMore=True))
        result = match(self.data)
        self.assertEqual(result["待核行"], {"3": "multiple"})
        self.assertEqual([r["库存标识"] for r in result["已匹配行复算"]], ["A", "C"])

    def test_insufficient_snapshot_must_agree_before_using_any_shared_balance(self):
        row = self.data["rows"][1]
        row["status"] = "insufficient"
        self.assertEqual(match(self.data)["缺口清单"],
                         [{"原行":["1", "2"], "缺口":{"数量":"1 件", "重量":"1 吨"}, "口径":"含待核行试算"}])
        for conflict in (dict(DATA_TIMESTAMP="T2"), dict(GOODS_SUPPLYNUM="4"),
                         dict(PARTSNAME_WEIGHTUNIT="kg"), dict(GOODS_QUALITYFLAG=1)):
            with self.subTest(conflict=conflict):
                data = deepcopy(self.data)
                data["rows"][1]["stock"].update(conflict)
                result = match(data)
                self.assertEqual(set(result["待核行"]), {"1", "2"})
                self.assertEqual([r["库存标识"] for r in result["已匹配行复算"]], ["B", "C"])
                self.assertFalse(result["缺口清单"])

    def test_insufficient_old_batch_after_switch_invalidates_both_batches(self):
        self.data["lines"][1]["stockKey"] = "B"
        self.data["rows"][1]["status"] = "insufficient"
        result = match(self.data)
        self.assertEqual(set(result["待核行"]), {"1", "2", "3"})
        self.assertEqual([r["库存标识"] for r in result["已匹配行复算"]], ["C"])

    def test_explicit_coil_across_two_stocks_even_when_counted_as_pieces(self):
        for i in (2, 3):
            self.data["lines"][i].update(coil="001", quantity="1")
            self.data["rows"][i]["stock"]["GOODS_CODESTR2"] = "001"
        self.assertEqual(set(match(self.data)["待核行"]), {"3", "4"})

    def test_weight_only_line_rejects_conflicting_explicit_count_unit(self):
        line = self.data["lines"][2]
        line.update(quantity="0", quantityUnit="卷")
        self.assertIn("计数单位", match(self.data)["待核原因"]["3"])
        del line["quantityUnit"]
        self.assertNotIn("3", match(self.data)["待核行"])


class Pickup(unittest.TestCase):
    def test_nested_downgrade_rejects_pickup_and_available_stock(self):
        for field in ("permissions", "coverage", "pagination"):
            data = deepcopy(self.data)
            data["sources"]["库存"]["rows"][0][field] = dict(detailAllowed=False)
            self.reject(data)
            stock = dict(STOCK_KEY="K", GOODS_SUPPLYNUM="2", GOODS_SUPPLYWEIGHT="12",
                         PARTSNAME_NUMUNIT="卷", PARTSNAME_WEIGHTUNIT="吨")
            stock[field] = dict(authorized=False)
            line = dict(rowId="1", quantity="1", weight="8", quantityUnit="卷", weightUnit="吨")
            with self.assertRaises(ValueError):
                match(dict(lines=[line], rows=[dict(rowId="1", status="matched", stock=stock)]))

    def setUp(self):
        scope = dict(project="项目甲", member="会员", department="甲部", role="经办", account="A", org="O",
                     warehouse="库", owner="甲", batch="0001", basis="净重", method="明细发货",
                     asOf="2026-12-10 13:00", current=True)
        ticket = dict(id=["库","提单","P1","01"], state="有效", valid=True, netVerified=True,
                      remaining={"数量":"4卷","重量":"21吨"})
        stock = dict(id=["库","库存","B1","02"], state="有效", stockKey="01", eligibleVerified=True,
                     parent=ticket["id"], balanceForTicket=True, pledged=False, disputed=False, frozen=False,
                     pdaBusy=False, otherHold=False, available={"数量":"3卷","重量":"14000kg"})
        def source(row):
            return dict(scope=scope.copy(), verified=True, tool="wms.queryReportByPage", complete=True,
                        access="detail", rows=[row])
        self.data = dict(scope=scope, units={"数量":"卷","重量":"吨"}, sources={"提单":source(ticket),"库存":source(stock)})

    def reject(self, data):
        result = verify_pickup(data)
        self.assertEqual(result["结果"], "待核")
        self.assertNotIn("上限", result)
        self.assertNotIn("甲部", json.dumps(result, ensure_ascii=False))

    def test_revoked_fields_or_effect_do_not_yield_a_pickup_ceiling(self):
        for source in self.data["sources"].values():
            for flag in (dict(hiddenFields=["行号"]), dict(effective=False),
                         dict(stateConflict=True), dict(permissions=dict(hiddenFields=["重量"]))):
                row = source["rows"][0]
                source["rows"][0] = dict(row, **flag)
                self.reject(self.data)
                source["rows"][0] = row

    def test_failed_match_cannot_reuse_successful_lines(self):
        stock = {"STOCK_KEY":"K", "GOODS_SUPPLYNUM":"2", "GOODS_SUPPLYWEIGHT":"12",
                 "PARTSNAME_NUMUNIT":"卷", "PARTSNAME_WEIGHTUNIT":"吨"}
        line = dict(rowId="1", quantity="1", weight="8", quantityUnit="卷", weightUnit="吨")
        data = dict(scope={"member":"M","department":"D","role":"R"}, lines=[line],
                    rows=[dict(rowId="1", status="matched", stock=stock)], status="stock_matched")
        self.assertTrue(match(data)["已匹配行复算"])
        for flag in ({"code":"E_PERMISSION_DENIED"},{"access":"summary"},{"canViewDetail":False},
                     {"status":"forbidden"},{"complete":False},{"role":"Z"},{"department":"X"}):
            for part in (data, line, data["rows"][0], stock):
                with self.subTest(flag=flag), self.assertRaises(ValueError):
                    previous = part.copy()
                    try:
                        part.update(flag)
                        match(data)
                    finally:
                        part.clear()
                        part.update(previous)

    def test_split_distinct_batches_and_duplicate_join(self):
        rows = self.data["sources"]["库存"]["rows"]
        rows.extend([deepcopy(rows[0]), dict(rows[0], id=["库","库存","B1","03"], stockKey="02",
                                            available={"数量":"2卷","重量":"5.5吨"})])
        result = verify_pickup(self.data)
        self.assertEqual(result["该行可用"], {"数量":"5 卷","重量":"19.5 吨"})
        self.assertEqual(result["上限"], {"数量":"4 卷","重量":"19.5 吨"})
        self.assertEqual(result["按未提量尚缺"], {"重量":"1.5 吨"})
        rows[-1]["stockKey"] = "01"
        self.reject(self.data)

    def test_already_deducted_locks_not_counted_again(self):
        self.data["sources"]["库存"]["rows"][0]["locked"] = {"数量":"1卷","重量":"8吨"}
        self.assertEqual(verify_pickup(self.data)["上限"], {"数量":"3 卷","重量":"14 吨"})
        self.assertEqual(verify_pickup(self.data)["按未提量尚缺"], {"数量":"1 卷","重量":"7 吨"})

    def test_blocked_and_unverified_have_different_replies(self):
        row = self.data["sources"]["库存"]["rows"][0]
        row["frozen"] = True
        self.assertIn("有冻结", verify_pickup(self.data)["原因"])
        del row["frozen"]
        self.assertIn("未排除", verify_pickup(self.data)["原因"])

    def test_scope_identity_permissions_and_gaps(self):
        for key in ("account","member","department","role","org","project","warehouse","owner","asOf","batch","method"):
            data = deepcopy(self.data)
            data["sources"]["库存"]["scope"][key] = "X"
            self.reject(data)
        for change in ({"code":"E_PERMISSION_DENIED"},{"access":"summary"},{"complete":False},{"authorized":False},
                       {"permittedFacts":["数量"]},{"tool":"sql.query"},{"rows":[]},{"hasMore":True}):
            data = deepcopy(self.data)
            data["sources"]["提单"].update(change)
            self.reject(data)

    def test_suspect_hold_or_missing_evidence(self):
        for key in ("pledged","disputed","pdaBusy","frozen","otherHold","balanceForTicket","eligibleVerified"):
            data = deepcopy(self.data)
            row = data["sources"]["库存"]["rows"][0]
            row[key] = not row[key]
            self.reject(data)
            del row[key]
            self.reject(data)

    def test_ambiguous_or_stale_ticket(self):
        for change in ({"valid":False},{"state":"手动结束"},{"state":"已审核"},{"netVerified":False},
                       {"remaining":{"数量":"1.5卷","重量":"5吨"}}):
            data = deepcopy(self.data)
            data["sources"]["提单"]["rows"][0].update(change)
            self.reject(data)
        self.data["sources"]["库存"]["rows"][0]["parent"] = ["库","提单","P1","1"]
        self.reject(self.data)


if __name__ == "__main__":
    unittest.main()
