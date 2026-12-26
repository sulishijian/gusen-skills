"""Stock reuse and selected-line corrections, with fictional data."""
import runpy
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'experts' / 'guthon-warehouse-assistant'
match = runpy.run_path(str(ROOT / "skills/wms-pickup-stock-check/scripts/check_capacity.py"))["reconcile"]
split = runpy.run_path(str(ROOT / "skills/wms-business-review/scripts/split_material.py"))["parse_many"]


class Stock(unittest.TestCase):
    def setUp(self):
        self.lines = []
        self.rows = []
        for row_id, key in (("01", "A"), ("02", "A"), ("03", "B"), ("04", "C")):
            self.lines.append(dict(rowId=row_id, stockKey=key, quantity="2", quantityUnit="卷",
                                   weight="6.15", weightUnit="吨", spec="1.2×1250"))
            stock = dict(STOCK_KEY=key, GOODS_SUPPLYNUM="3", GOODS_SUPPLYWEIGHT="12",
                         PARTSNAME_NUMUNIT="卷", PARTSNAME_WEIGHTUNIT="t", GOODS_QUALITYFLAG=0,
                         WAREHOUSE_CODE="W", COMPANY_CODE="O", GOODS_SPEC="1.2*1250")
            self.rows.append(dict(rowId=row_id, status="matched", stock=stock))
        self.data = dict(lines=self.lines, rows=self.rows, stockType="明细发货", companyCode="O", warehouseCode="W")

    def test_shared_deficit_counted_once(self):
        gap = {"原行":["01", "02"], "缺口":{"数量":"1 卷", "重量":"0.3 吨"}, "口径":"已匹配行"}
        self.assertEqual(match(self.data)["缺口清单"], [gap])
        self.rows[1] = dict(rowId="02", status="insufficient")
        result = match(self.data)
        self.assertEqual(result["缺口清单"], [dict(gap, 口径="含待核行试算")])
        self.assertIn("前行", result["待核原因"]["02"])
        self.lines[1]["weightUnit"] = "公斤"
        self.assertEqual(match(self.data)["缺口清单"], [])

    def test_switch_second_line_requires_fresh_old_and_new_balances(self):
        self.lines[1]["stockKey"] = "B"
        stale = match(self.data)
        self.assertEqual(set(stale["待核行"]), {"01", "02", "03"})
        self.assertEqual([r["原行"] for r in stale["已匹配行复算"]], [["04"]])
        self.rows[1]["stock"]["STOCK_KEY"] = "B"
        fresh = match(self.data)
        self.assertEqual([r["原行"] for r in fresh["缺口清单"]], [["02", "03"]])
        self.assertEqual(fresh["已匹配行复算"][0]["数量"]["差额"], "1")

    def test_exclusions_and_partial_candidate_do_not_invent_shortages(self):
        self.data["existingStockKeys"] = ["A"]
        self.rows[2] = dict(rowId="03", status="multiple", hasMore=True)
        self.rows[3] = dict(rowId="04", status="capacity_short")
        result = match(self.data)
        self.assertFalse(result["缺口清单"])
        self.assertFalse(result["已匹配行复算"])
        self.assertIn("草稿", result["待核原因"]["01"])
        self.assertIn("选", result["待核原因"]["03"])
        self.assertIn("单批", result["待核原因"]["04"])

    def test_repeated_coil_across_keys_and_illegal_count(self):
        for n in (2, 3):
            self.lines[n].update(coil="0007", quantity="1")
            self.rows[n]["stock"]["GOODS_CODESTR2"] = "0007"
        self.lines[1]["quantity"] = "1.5"
        result = match(self.data)
        self.assertIn("整卷", result["待核原因"]["02"])
        for n in ("03", "04"):
            self.assertIn("卷号", result["待核原因"][n])

    def test_restricted_or_partial_stock_snapshot(self):
        for flags in (dict(verified=False), dict(permitted=False), dict(tool="other.query"),
                      dict(coverage={"partial":True}), dict(pagination={"hasMore":True})):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                match(dict(self.data, rows=[dict(self.rows[0], **flags), *self.rows[1:]]))

    def test_ambiguous_coil_asks_about_boundary_only(self):
        texts = ["卷号0017Q235B钢板", "甲厂钢板Q235B1.5×1250", "卷号0017Q235B钢板"]
        result = split(texts, {"品名":["钢板"], "产地候选":["甲厂"], "材质":["Q235B"]})
        self.assertEqual(result[0]["确认问题"], "原单上是「卷号0017Q235B」还是「卷号0017」？")
        self.assertNotIn("字段", result[0])
        self.assertEqual(result[1]["字段"]["规格"], "1.5×1250")
        self.assertEqual([r["原文"] for r in result], texts)


if __name__ == "__main__":
    unittest.main()
