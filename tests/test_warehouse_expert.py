"""Offline regression cases for the expert-specific scripts, using synthetic rows."""
import json
import sys
import unittest
from pathlib import Path


SKILLS = Path(__file__).resolve().parents[1] / "experts" / "guthon-warehouse-assistant" / "skills"
sys.path[:0] = [str(SKILLS / skill / "scripts") for skill in (
    "wms-batch-query", "wms-pickup-stock-check", "wms-warehouse-stats", "wms-business-review")]

from aggregate import aggregate
from check_capacity import reconcile
from match_list import match_list
from plan_batch import prepare
from split_material import parse, read_terms


def page(n, codes, total=3):
    return {"mode": "LIST", "code": "OK", "dateBasis": "BILL_DATE",
            "pagination": {"pageNo": n, "pageSize": 2, "totalCount": total, "hasMore": n * 2 < total},
            "items": [{"BILL_TYPE_CODE": "T", "BILL_CODE": code, "BILL_DATE": "2026-12-01",
                       "ORG_CODE": str(n)} for code in codes]}


class ExpertTests(unittest.TestCase):
    def setUp(self):
        self.data = {"billCodes": ["001", "003", "001", "1"],
                     "filters": {"billtypeCode": "T", "startDate": "2026-12-01", "endDate": "2026-12-31"},
                     "pages": [page(1, ["001", "002"])]}

    def test_resume_and_repeat(self):
        interim = match_list(self.data)
        self.assertEqual(interim["下一组页码"], [2])
        self.assertNotIn("本范围未命中", interim["按不同单号统计"])
        self.data["pages"] += [page(2, ["003"]), page(1, ["001", "002"])]
        self.data["filters"] = json.dumps(self.data["filters"])
        report = match_list(self.data)
        self.assertEqual(report["按不同单号统计"], {"已定位": 2, "本范围未命中": 1})
        self.assertEqual([x["单号"] for x in report["逐行"]], self.data["billCodes"])

    def test_same_code_and_partial_coverage(self):
        self.data["pages"].append(page(2, ["001"]))
        self.assertEqual(match_list(self.data)["逐行"][0]["状态"], "同号待选")
        self.data["pages"][1]["code"] = "PARTIAL"
        self.assertFalse(match_list(self.data)["清单取齐"])

    def test_drift_and_denial(self):
        for invalid in (page(2, ["003", "004"], total=4), page(2, []), {"code": "E_PERMISSION_DENIED"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                match_list({**self.data, "pages": [*self.data["pages"], invalid]})

    def test_many_exact_order_resume_and_scope(self):
        codes = ["a", "001", "a", "1", "A"]
        first, last = page(1, ["A", "001"]), page(2, ["001"])
        for part in [first, last]:
            part["mode"] = "FIND_MANY"
            part.pop("dateBasis")
        last["items"][0]["BILL_TYPE_CODE"] = "U"
        req = {"billCodes": codes, "filters": json.dumps({"billCodes": ["a", "001", "1", "A"]}),
               "pages": [last]}
        self.assertEqual(match_list(req)["下一组页码"], [1])
        req["pages"].append(first)
        result = match_list(req)
        self.assertTrue(result["清单取齐"])
        self.assertEqual([r["单号"] for r in result["逐行"]], codes)
        self.assertEqual(result["按不同单号统计"], {"本范围未命中": 2, "同号待选": 1, "已定位": 1})
        last["coverage"] = {"unavailableTypes": ["T"]}
        self.assertFalse(match_list(req)["清单取齐"])
        last["items"][0]["BILL_CODE"] = "0001"
        with self.assertRaises(ValueError):
            match_list(req)

    def test_many_not_a_list_or_a_write(self):
        for filters in ({"billCodes": ["001"]}, {"billCodes": ["001"] * 101},
                        {"billCodes": self.data["billCodes"], "startDate": "2026-12-01"}):
            with self.subTest(filters=filters), self.assertRaises(ValueError):
                match_list({**self.data, "filters": filters})
        cap = {"pageId": "BATCH", "operation": "BATCH", "maxRequests": 50, "maxTotalPageSize": 1000}
        for operation in ["SAVE", "SUBMIT", "APPROVE", "BATCH"]:
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                prepare({"batch": cap, "operation": operation, "billCodes": ["001"]})

    def test_system_date_outside_or_inconsistent(self):
        part = page(1, ["001"], total=1)
        part["dateBasis"] = "SYSTEM_DATE"
        row = part["items"][0]
        row["SYSTEM_DATE"] = "2026-11-30"
        for both in [True, False]:
            if not both:
                row.pop("BILL_DATE")
            with self.subTest(both=both), self.assertRaises(ValueError):
                match_list({**self.data, "pages": [part]})

    def test_batch_capacity(self):
        cap = {"pageId": "BATCH", "operation": "BATCH", "maxRequests": 50, "maxTotalPageSize": 1000}
        plan = prepare({"batch": cap, "billCodes": [f"{n:04d}" for n in range(51)]})
        self.assertEqual([len(json.loads(x["arguments"]["filters"])["requests"]) for x in plan], [50, 1])

    def test_selected_stock_shortage_and_edit(self):
        stock = {"STOCK_KEY": "K", "GOODS_SUPPLYNUM": "7", "GOODS_SUPPLYWEIGHT": "12",
                 "PARTSNAME_NUMUNIT": "件", "PARTSNAME_WEIGHTUNIT": "吨", "GOODS_SPEC": "1.2*1250"}
        lines = [{"rowId": i, "stockKey": "K", "spec": "1.2×1250", "quantity": "4",
                  "quantityUnit": "件", "weight": "6", "weightUnit": "吨"} for i in ("1", "2")]
        rows = [{"rowId": "1", "status": "matched", "stock": stock}, {"rowId": "2", "status": "insufficient"}]
        report = reconcile({"lines": lines, "rows": rows})
        self.assertEqual(report["已匹配行复算"][0]["含待核行的缺口试算"]["数量"]["差额"], "-1")
        self.assertIn("2", report["待核行"])
        lines[0]["spec"] = "1.5×1250"
        changed = reconcile({"lines": lines, "rows": rows})
        self.assertFalse(changed["已匹配行复算"])
        self.assertIn("1", changed["待核行"])

    def test_gap_in_one_unit(self):
        day = "2026-12-01"
        report = {"start": day, "end": day, "grain": "day", "groups": ["入库"], "metric": "weight",
                  "gaps": [{"start": day, "end": day, "unit": "千克"}],
                  "rows": [{"date": day, "group": "入库", "unit": u, "id": u, "value": "2"}
                           for u in ("吨", "千克")]}
        self.assertEqual({p["unit"]: p["series"]["入库"] for p in aggregate(report)},
                         {"吨": [2], "千克": [None]})

    def test_coil_boundary(self):
        terms = read_terms(SKILLS / "wms-business-review/references/material-terms.json")
        self.assertEqual(parse("卷号0017Q235B钢板", terms)["状态"], "分界待核")


if __name__ == "__main__":
    unittest.main()
