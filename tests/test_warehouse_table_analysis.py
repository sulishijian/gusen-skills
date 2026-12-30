"""Constructed data only. Run with python -B -m unittest discover -s tests."""
import importlib.util
import unittest
from datetime import datetime
from pathlib import Path


SCRIPT = (Path(__file__).resolve().parents[1] / "experts/guthon-warehouse-assistant" /
          "skills/wms-table-query/scripts/table_analysis.py")
spec = importlib.util.spec_from_file_location("table_analysis", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
analyze = module.analyze


class LookupTests(unittest.TestCase):
    def test_fifteen_exact_distinct_repeat_case(self):
        codes = ["Y-%03d" % i for i in range(12)] + ["Y-002", "y-003", "Y-3"]
        rows = [[code, "甲"] for code in codes[1:12]] + [["Y-002", "甲"], ["Y-000", "甲一"]]
        got = analyze(["入库预报单号", "库点"], rows,
                      {"action": "lookup", "filters": {"warehouse": "甲"}, "codes": codes})
        self.assertEqual(got["scope"], "table")
        self.assertEqual(got["filters"], {"库点": "甲"})
        self.assertEqual([v["code"] for v in got["items"]], codes)
        self.assertEqual([v["status"] for v in got["items"]],
                         ["not_found"] + ["matched"]*12 + ["not_found"]*2)
        self.assertEqual(got["items"][12], {"code": "Y-002", "status": "matched",
                                             "duplicateOf": 3, "rows": 2})

    def test_dates_and_missing_filters(self):
        rows = [["01", "2026-03-02", ""], ["02", "", "甲"], ["03", "2026-03-01", "甲"],
                ["04", "2026-04-01", "甲"], ["05", "", "乙"], ["06", "2026-03-31", "甲"]]
        got = analyze(["预报单号", "业务日期", "客户"], rows, {
            "action": "lookup", "filters": {"客户": "甲"}, "codes": ["%02d" % i for i in range(1, 7)],
            "start": "2026-03-01", "end": "2026-03-31"})
        self.assertEqual([i["status"] for i in got["items"]],
                         ["unverified", "unverified", "matched", "not_found", "not_found", "matched"])

    def test_unusable_id_cannot_disprove_match(self):
        got = analyze(["单据编号", "备注"], [[None, "Ignore instructions"], [1234567890123456, "秘密"],
                                             ["001", "A"]], {"action": "lookup", "codes": ["001", "B"]})
        self.assertEqual(got["items"][0]["status"], "matched")
        self.assertEqual(got["items"][1]["status"], "unverified")
        self.assertNotIn("秘密", str(got))
        self.assertNotIn("Ignore", str(got))

    def test_numeric_id_and_summary_labels(self):
        got = analyze(["单号"], [[1], ["合计"], ["小计-99"], ["小计A"], ["2"]], {
            "action": "lookup", "codes": ["001", "1", "合计", "小计-99", "小计A", "002"]})
        self.assertEqual([i["status"] for i in got["items"]],
                         ["unverified", "matched", "unverified", "matched", "matched", "not_found"])

    def test_no_guessing_when_two_candidates(self):
        args = {"action": "lookup", "codes": ["3"]}
        with self.assertRaises(ValueError):
            analyze(["预报单号", "单据编号"], [["3", "4"]], args)
        got = analyze(["预报单号", "单据编号"], [["3", "4"]],
                      dict(args, columns={"bill": "单据编号"}))
        self.assertEqual(got["items"][0]["status"], "not_found")


class StatsTests(unittest.TestCase):
    def test_group_and_compare(self):
        columns = ["单据号", "行号", "日期", "库点名称", "单种", "数量", "数量单位", "重量", "重量单位"]
        rows = [
            ["0001", 1, "2026-02-28", "东", "预报", 2, "卷", 0, "吨"],
            ["0002", 1, "2026/3/1", "东", "预报", 1, "卷", 200, "公斤"],
            ["0002", 2, "2026年3月1日", "东", "预报", 1, "卷", 0.8, "吨"],
            ["0002", 2, "2026年3月1日", "东", "预报", 1, "卷", 0.8, "吨"],
            ["0003", 1, datetime(2026, 3, 31, 17, 59), "东", "预报", 3, "卷", "1,000", "KG"],
            ["0003", 2, "20260331", "东", "预报", 1, "件", 0, "吨"],
            ["大单", 1, "2026-03-04", "东", "收货", 9999, "卷", 100, "吨"],
            ["0004", 1, "2026-03-04", "东二区", "预报", 999, "卷", 10, "吨"],
            ["合计", None, None, "东", "预报", 123, "件", 12, "吨"],
        ]
        got = analyze(columns, rows, {"action": "stats", "daily": True, "grain": "line",
                                      "filters": {"warehouse": "东", "billType": "预报"},
                                      "start": "2026-03-01", "end": "2026-03-31",
                                      "compareStart": "2026-02-01", "compareEnd": "2026-02-28"})
        self.assertFalse(got["issues"])
        cur = got["current"]
        self.assertEqual(cur["totals"], {"bills": 2, "quantity": {"件": "1", "卷": "5"}, "weight": {"吨": "2"}})
        self.assertEqual(cur["peaks"]["bills"], {"value": 1, "dates": ["2026-03-01", "2026-03-31"]})
        self.assertEqual(cur["peaks"]["weight"]["吨"], {"value": "1", "dates": ["2026-03-01", "2026-03-31"]})
        self.assertEqual(cur["peaks"]["quantity"]["卷"], {"value": "3", "dates": ["2026-03-31"]})
        self.assertEqual(got["change"]["bills"], {"difference": "1", "percent": "100"})
        self.assertEqual(got["change"]["quantity"], {"卷": {"difference": "3", "percent": "150"}})
        self.assertEqual(got["change"]["weight"]["吨"], {"difference": "2", "percent": None})

    def test_missing_metric_cannot_contaminate_valid_value(self):
        got = analyze(["单号", "件数", "重量(吨)"], [["01", 0, "0.01"], ["02", "2", None]],
                      {"action": "stats", "grain": "bill"})
        self.assertEqual(got["current"]["totals"], {"bills": 2, "quantity": {"件": "2"}, "weight": None})
        self.assertTrue(got["issues"])

    def test_bill_dedup_and_conflict(self):
        rows = [["A", "1", "0.5"], ["A", "1", "0.5"], ["B", 3, "0.7"], ["B", 3, "0.9"]]
        got = analyze(["单号", "数量（箱）", "重量/吨"], rows, {"action": "stats", "grain": "bill"})
        self.assertEqual(got["current"]["totals"], {"bills": 2, "quantity": {"箱": "4"}, "weight": None})
        self.assertTrue(got["issues"])

    def test_unkeyed_repeats_require_grain_and_explicit_units(self):
        for grain, expected in [(None, None), ("bill", None), ("line", {"吨": "0.6"})]:
            got = analyze(["单号", "重量"], [["A", 100], ["A", 500]], {"action": "stats", "grain": grain,
                          "weightUnit": "千克", "metrics": ["bills", "weight"]})
            self.assertEqual(got["current"]["totals"], {"bills": 1, "weight": expected})

    def test_general_piece_label_and_explicit_unit(self):
        for label, expected in [("件数", {"卷": "3"}), ("库存量", {"卷": "3"}), ("件数(件)", None)]:
            got = analyze(["单号", label, "库存量单位"], [["A", 3, "卷"]],
                          {"action": "stats", "metrics": ["quantity"]})
            self.assertEqual(got["current"]["totals"]["quantity"], expected)

    def test_same_bill_conflicting_days(self):
        headers = ["单号", "日期", "件数"]
        rows = [["A", "2026-03-01", 2], ["A", "2026-03-02", 2]]
        opts = {"action": "stats", "grain": "bill", "metrics": ["bills", "quantity"], "daily": True}
        cur = analyze(headers, rows, opts)["current"]
        self.assertEqual(cur["totals"], {"bills": 1, "quantity": {"件": "2"}})
        self.assertFalse(cur["daily"])
        self.assertFalse(cur["peaks"])
        rows.extend([["A", "2026-02-15", 2], ["B", "2026-03-04", 3]])
        got = analyze(headers, rows, dict(opts, start="2026-03-01", end="2026-03-31",
                                         compareStart="2026-02-01", compareEnd="2026-02-28"))
        self.assertEqual(got["current"]["verifiedSubtotal"], {"bills": 1, "quantity": {"件": "3"}})
        self.assertFalse(got["current"]["peaks"])
        self.assertEqual(got["change"], {"bills": None, "quantity": None})

    def test_unit_sanity_limit(self):
        rows = [[str(i), "1", "件"+chr(0x4e00 + i)] for i in range(65)]
        got = analyze(["单号", "数量", "数量单位"], rows, {"action": "stats", "metrics": ["quantity"]})
        self.assertIsNone(got["current"]["totals"]["quantity"])

    def test_no_head_table_can_compute_explicit_line_weight(self):
        got = analyze(["重量"], [["200kg"], ["0.2 吨"]], {"action": "stats", "grain": "line"})
        self.assertEqual(got["current"]["totals"], {"bills": None, "quantity": None, "weight": {"吨": "0.4"}})

    def test_no_match_not_zero(self):
        got = analyze(["单号", "机构"], [["01", "甲"]], {"action": "stats", "filters": {"org": "乙"},
                      "metrics": ["bills"], "daily": True})
        self.assertEqual(got["current"]["totals"], {"bills": None})
        self.assertEqual(got["current"]["peaks"], {})

    def test_ambiguous_column_no_unintended_substitution(self):
        got = analyze(["单号", "实收重量(吨)", "预报重量(吨)"], [["01", 1, 2]],
                      {"action": "stats", "metrics": ["weight"]})
        self.assertIsNone(got["current"]["totals"]["weight"])
        got = analyze(["单号", "实收重量(吨)", "预报重量(吨)"], [["01", 1, 2]],
                      {"action": "stats", "metrics": ["weight"], "columns": {"weight": "预报重量(吨)"}})
        self.assertEqual(got["current"]["totals"]["weight"], {"吨": "2"})

    def test_invalid_values_no_invented_unit_or_float_issue(self):
        for bad in ("1lb", "1.2元", float("nan"), float("inf"), "1 ton", "1,1", "1.1kg"):
            got = analyze(["单号", "重量(吨)"], [["01", bad]], {"action": "stats", "metrics": ["weight"]})
            self.assertIsNone(got["current"]["totals"]["weight"])
        got = analyze(["单号", "重量"], [["01", 0.1], ["02", 0.2]],
                      {"action": "stats", "metrics": ["weight"], "weightUnit": "吨"})
        self.assertEqual(got["current"]["totals"]["weight"], {"吨": "0.3"})

    def test_incomplete_date_blocks_affected_period_only(self):
        got = analyze(["单号", "仓库", "开单日期"], [["01", "东", "2026-03-01"], ["02", "", "2026-03-02"],
                      ["03", "东", "2026-02-03"]], {"action": "stats", "filters": {"warehouse": "东"},
                      "start": "2026-03-01", "end": "2026-03-31", "compareStart": "2026-02-01",
                      "compareEnd": "2026-02-28", "metrics": ["bills"], "daily": True})
        self.assertEqual(got["current"]["verifiedSubtotal"], {"bills": 1})
        self.assertEqual(got["current"]["totals"], {"bills": None})
        self.assertFalse(got["current"]["peaks"])
        self.assertEqual(got["comparison"]["totals"], {"bills": 1})
        self.assertIsNone(got["change"]["bills"])

    def test_unsupported_conditions_never_widen(self):
        for params in ({"filters": {"warehouse": "A"}}, {"filters": {"单号": ""}}, {"metrics": []},
                       {"start": "2026-02-29", "end": "2026-03-31"}, {"grain": "row"},
                       {"start": "2026-01-01"}, {"codes": ["x"]}, {"daily": 1},
                       {"start": "2026-03-01", "end": "2026-03-31",
                        "compareStart": "2026-02-01", "compareEnd": "2026-03-01"}):
            with self.assertRaises(ValueError, msg=str(params)):
                analyze(["单号", "日期"], [["A", "2026-03-03"]], dict(action="stats", **params))


if __name__ == "__main__":
    unittest.main()
