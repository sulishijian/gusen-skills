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
from resume_details import resume_details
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

    def test_late_header_limit_covers_earlier_hits_and_rejects_mixed_identity(self):
        first, last = self.data["pages"][0], page(2, ["003"])
        self.data["pages"].append(last)
        first["scope"] = {"account": "A", "epoch": "v1"}
        last["permissions"] = {"coverage": {"access": "HEADER"}}
        report = match_list(self.data)
        self.assertTrue(report["清单取齐"])
        self.assertTrue(all(hit["仅单头"] for hit in report["逐行"][:3]))
        for gap in ({"complete": False}, {"queriedTypes": 1, "visibleTypes": 2}):
            last["permissions"] = {"coverage": gap}
            self.assertFalse(match_list(self.data)["清单取齐"])
        for change in ({"account": "B"}, {"epoch": "v2"}, {"scope": {"account": "B", "epoch": "v1"}}):
            last["permissions"] = {"coverage": change}
            with self.subTest(change=change), self.assertRaises(ValueError):
                match_list(self.data)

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
        self.assertEqual([p["offset"] for p in plan], [0, 50])
        self.assertTrue(all(p.keys() == {"offset", "arguments"} for p in plan))

    def test_batch_large_duplicate_list_and_nested_limits(self):
        cap = {"pageId": "BATCH", "operation": "BATCH", "maxRequests": 50, "maxTotalPageSize": 1000}
        codes = [f"{n:04d}" for n in range(50)]
        query = {"batch": cap, "operation": "DETAIL", "billCodes": codes * 100}
        batch, = prepare(query)
        rows = json.loads(batch["arguments"]["filters"])["requests"]
        self.assertEqual([row["filters"]["billCode"] for row in rows], codes)
        self.assertEqual(batch["sourceIndices"][-1], list(range(50, 5001, 50)))
        for restriction in ({"coverage": {"denied": True}},
                            {"permissions": {"permissions": {"canViewDetail": False}}},
                            {"permissions": {"coverage": {"access": "HEADER"}}}):
            with self.subTest(restriction=restriction), self.assertRaises(ValueError):
                prepare({**query, "batch": {**cap, **restriction}})
        for invalid in (1, None, ["0001"], " 0001"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                prepare({**query, "billCodes": [*codes, invalid]})

    def test_detail_resume_conflict_never_becomes_missing_or_retried(self):
        scope = {"project": "P", "org": "W", "account": "A", "epoch": "v1"}
        cap = {"pageId": "BATCH", "operation": "BATCH", "maxRequests": 50, "maxTotalPageSize": 1000,
               "defaultPageSize": 1}
        query = {"batch": cap, "billCodes": ["001", "001"], "operation": "DETAIL"}

        def turn(result):
            return {"scope": scope, "responses": [{"mode": "BATCH", "code": "PARTIAL",
                                                  "items": [{"index": 1, "result": result}]}]}

        first = {"code": "OK", "mode": "DETAIL", "items": [{"DETAIL_ID": "1"}],
                 "bill": {"BILL_TYPE_CODE": "T", "BILL_CODE": "001"},
                 "pagination": {"pageNo": 1, "pageSize": 1, "totalCount": 2}}
        missing = {"code": "E_BILL_NOT_FOUND", "status": "error"}
        data = {"scope": scope, "query": query}
        self.assertEqual(resume_details(dict(data, rounds=[turn(missing)]))["按不同单号统计"],
                         {"本范围未命中": 1})
        failed = {"code": "E_BATCH_ITEM_FAILED", "status": "error", "permissions": {"account": "B"}}
        changed = {**first, "coverage": {"scope": {**scope, "epoch": "new"}}}
        for rounds in ([turn(first), turn(missing)], [turn(changed)], [turn(failed)]):
            report = resume_details(dict(data, rounds=rounds))
            self.assertEqual(report["续查"], [])
            self.assertEqual(report["按不同单号统计"], {"待核": 1})
            self.assertEqual(report["逐行"], [{"原序号": i, "状态": "待核"} for i in (1, 2)])

    def test_batch_duplicate_details_restore_global_positions(self):
        cap = {"pageId": "BATCH", "operation": "BATCH", "maxRequests": 2, "maxTotalPageSize": 1000}
        codes = ["01", "1", "01", "a", "A", "1", "a"]
        plan = prepare({"batch": cap, "operation": "DETAIL", "billCodes": codes})
        self.assertEqual([p["offset"] for p in plan], [0, 2])
        self.assertEqual([p["sourceIndices"] for p in plan], [[[1, 3], [2, 6]], [[4, 7], [5]]])
        restored = [None] * len(codes)
        for batch in plan:
            args = batch["arguments"]
            self.assertEqual(args.keys(), {"pageId", "operation", "filters"})
            for index, item in enumerate(json.loads(args["filters"])["requests"], 1):
                for pos in batch["sourceIndices"][index - 1]:
                    restored[pos - 1] = item["filters"]["billCode"]
        self.assertEqual(restored, codes)
        same = prepare({"batch": cap, "operation": "DETAIL", "billCodes": ["001"] * 51})
        self.assertEqual(len(same), 1)
        self.assertEqual(same[0]["sourceIndices"], [list(range(1, 52))])
        self.assertEqual(len(json.loads(same[0]["arguments"]["filters"])["requests"]), 1)

    def test_batch_identity_includes_type_operation_and_full_filters(self):
        cap = {"pageId": "BATCH", "operation": "BATCH", "maxRequests": 50, "maxTotalPageSize": 1000}
        bill = {"pageId": "BILLS", "operation": "DETAIL", "filters": {"billCode": "01", "billtypeCode": "A"}}
        query = {"pageId": "R", "operation": "QUERY", "filters": {"extra": {"k": 1, "v": [1, 2]}}}
        distinct = [bill, {**bill, "operation": "FIND"}, {**bill, "filters": {"billCode": "01", "billtypeCode": "B"}},
                    {**bill, "pageNo": 2}, {**bill, "pageSize": 20}, query, {**query, "pageId": "S"},
                    {**query, "filters": {"extra": {"k": 1, "v": [2, 1]}}},
                    {**query, "filters": {"extra": {"k": True, "v": [1, 2]}}}]
        equivalents = [{**query, "filters": {"extra": {"v": [1, 2], "k": 1}}},
                       {**bill, "pageNo": "1", "pageSize": 10, "filters": {"billtypeCode": "A", "billCode": "01"}}]
        batch, = prepare({"batch": cap, "requests": distinct + equivalents})
        self.assertEqual(json.loads(batch["arguments"]["filters"])["requests"], distinct)
        self.assertEqual(batch["sourceIndices"][0], [1, 11])
        self.assertEqual(batch["sourceIndices"][5], [6, 10])
        with self.assertRaises(ValueError):
            prepare({"batch": cap, "requests": [bill, {**bill, "pageNo": True}]})

    def test_batch_scoped_trend_and_limits(self):
        cap = {"pageId": "BATCH", "operation": "BATCH", "maxRequests": 50,
               "maxTotalPageSize": 1000, "maxPageSize": 100, "maxFilterLength": 96000,
               "warehouseCode": True, "orgCode": True, "billOperations": ["TREND", "SUM", "LIST"],
               "grains": ["day", "week", "month"]}
        filters = {**self.data["filters"], "warehouseCode": "01", "orgCode": "A", "grain": "week"}
        task = {"pageId": "BILLS", "operation": "TREND", "filters": filters, "pageSize": "100"}
        pages = [{**task, "pageNo": i} for i in range(1, 13)]
        plan = prepare({"batch": cap, "requests": pages})
        self.assertEqual([p["offset"] for p in plan], [0, 10])
        self.assertEqual(json.loads(plan[1]["arguments"]["filters"])["requests"], pages[10:])
        scoped = [task, {**task, "filters": {**filters, "warehouseCode": "1"}},
                  {**task, "filters": {**filters, "orgCode": "B"}}]
        batch, = prepare({"batch": cap, "requests": scoped + [task]})
        self.assertEqual(json.loads(batch["arguments"]["filters"])["requests"], scoped)
        self.assertEqual(batch["sourceIndices"], [[1, 4], [2], [3]])
        for variant in ({"billOperations": ["LIST"]}, {"grains": ["month"]}, {"maxPageSize": 25},
                        {"warehouseCode": False}, {"orgCode": False}, {"maxFilterLength": 40}):
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                prepare({"batch": {**cap, **variant}, "requests": [task]})
        for variant in ({"owner": "Y"}, {"startDate": "2026-02-30"}, {"grain": "quarter"},
                        {"warehouseCode": " 01"}, {"orgCode": ""}):
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                prepare({"batch": cap, "requests": [{**task, "filters": {**filters, **variant}}]})
        with self.assertRaises(ValueError):
            prepare({"batch": cap, "requests": [{**task, "operation": "SUM"}]})

    def test_batch_legacy_and_exact_length(self):
        cap = {"pageId": "BATCH", "operation": "BATCH", "maxRequests": 50, "maxTotalPageSize": 1000}
        codes = [f"{n:04d}" for n in range(50)]
        plan = prepare({"batch": cap, "operation": "DETAIL", "billCodes": codes})
        self.assertEqual(len(plan), 1)
        items = json.loads(plan[0]["arguments"]["filters"])["requests"]
        self.assertEqual([p["filters"]["billCode"] for p in items], codes)
        with self.assertRaises(ValueError):
            prepare({"batch": cap, "billCodes": ["😀" * 65]})
        for operation in ["LIST", "SUM", "TREND"]:
            with self.assertRaises(ValueError):
                prepare({"batch": cap, "requests": [{"pageId": "BILLS", "operation": operation,
                         "filters": {**self.data["filters"], "warehouseCode": "01"}}]})
        task = {"pageId": "R", "operation": "QUERY", "filters": {"NAME": "示例😀"}}
        size = len(json.dumps({"requests": [task]}, ensure_ascii=False, separators=(",", ":")).encode("utf-16-le")) // 2
        plan = prepare({"batch": {**cap, "maxFilterLength": size}, "requests": [task, {**task, "pageId": "S"}]})
        self.assertEqual([p["offset"] for p in plan], [0, 1])

    def test_list_requires_matching_warehouse_and_organization(self):
        filters = {**self.data["filters"], "warehouseCode": "01", "orgCode": "A"}
        p = page(1, ["001"], total=1)
        p["appliedFilters"] = filters
        p["items"][0].update({"WAREHOUSE_CODE": "01", "ORG_CODE": "A"})
        data = {"billCodes": ["001"], "filters": filters, "pages": [p]}
        self.assertTrue(match_list(data)["清单取齐"])
        for k, v in (("WAREHOUSE_CODE", "1"), ("ORG_CODE", "B")):
            bad = {**p, "items": [{**p["items"][0], k: v}]}
            with self.assertRaises(ValueError):
                match_list({**data, "pages": [bad]})
        for wrong in (None, {**filters, "warehouseCode": "1"}):
            with self.assertRaises(ValueError):
                match_list({**data, "pages": [{**p, "appliedFilters": wrong}]})

    def trend_sample(self):
        text = (SKILLS / "wms-warehouse-stats/references/chart-input.md").read_text(encoding="utf-8")
        return json.loads(text.split("```json\n", 1)[1].split("\n```", 1)[0])

    def test_sparse_trend_chart_and_valid_empty(self):
        from render_chart import render
        trend = self.trend_sample()
        self.assertEqual(aggregate(trend)[0]["series"]["入库"], [4, 0, 2])
        self.assertIn("<td>6</td>", render(trend))
        page = trend["trendPages"][0]["pages"][0]
        page["items"] = []
        page["pagination"]["totalCount"] = 0
        self.assertEqual(aggregate(trend)[0]["series"]["入库"], [0, 0, 0])
        for extra in ({"rows": []}, {"metric": "weight"}, {"orgCode": "B"}, {"ownerCode": "T"}):
            with self.assertRaises(ValueError):
                aggregate({**trend, **extra})

    def test_incomplete_or_wrong_trend_is_never_zero(self):
        trend = self.trend_sample()
        pages = trend["trendPages"][0]["pages"]
        first = pages[0]
        second = {**first, "items": first["items"][1:],
                  "pagination": {**first["pagination"], "pageNo": 2, "pageSize": 1}}
        first["items"] = first["items"][:1]
        first["pagination"].update({"pageSize": 1, "hasMore": True})
        with self.assertRaises(ValueError):
            aggregate(trend)
        pages.append(second)
        self.assertEqual(aggregate(trend)[0]["series"]["入库"], [4, 0, 2])
        for variant in ({"code": "PARTIAL"}, {"dateBasis": "SYSTEM_DATE"}, {"dateField": "OTHER"},
                        {"mode": "SUM"}, {"appliedFilters": {**first["appliedFilters"], "warehouseCode": "1"}},
                        {"pagination": first["pagination"]}, {"items": first["items"]}, {"items": []},
                        {"items": [{**second["items"][0], "BILL_COUNT": False}]},
                        {"coverage": {**first["coverage"], "unavailableTypes": ["X"]}}):
            pages[1] = {**second, **variant}
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                aggregate(trend)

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

    def test_raw_rows_check_scope_before_deduplication(self):
        day = "2026-12-01"
        report = {"start": day, "end": day, "grain": "day", "groups": ["入库"], "metric": "bills", "gaps": []}
        row = {"date": day, "group": "入库", "id": "001"}
        self.assertEqual(aggregate({**report, "rows": [row]})[0]["series"]["入库"], [1])
        self.assertEqual(aggregate({**report, "warehouseCode": "01",
                                    "rows": [{**row, "WAREHOUSE_CODE": "01"}]})[0]["series"]["入库"], [1])
        scope = {"warehouseCode": "01", "orgCode": "A"}
        ok = {**row, "WAREHOUSE_CODE": "01", "ORG_CODE": "A"}
        self.assertEqual(aggregate({**report, **scope, "rows": [ok, {**row, **scope}]})[0]["series"]["入库"], [1])
        for bad in (row, {**row, "WAREHOUSE_CODE": "01"}, {**row, "ORG_CODE": "A"},
                    {**ok, "WAREHOUSE_CODE": "1"}, {**ok, "ORG_CODE": "B"},
                    {**ok, "warehouseCode": "02"}, {**ok, "orgCode": "B"}, {**ok, "WAREHOUSE_CODE": 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                aggregate({**report, **scope, "rows": [ok, bad]})
        for invalid in ({"orgCode": "A"}, {"warehouseCode": " 01"}, {"warehouseCode": 1}, {**scope, "orgCode": ""}):
            with self.subTest(scope=invalid), self.assertRaises(ValueError):
                aggregate({**report, **invalid, "rows": []})
        for metric in ("quantity", "weight"):
            line = {**ok, "unit": "件" if metric == "quantity" else "吨", "value": 1}
            with self.subTest(metric=metric), self.assertRaises(ValueError):
                aggregate({**report, **scope, "metric": metric,
                           "rows": [line, {**line, "id": "002", "WAREHOUSE_CODE": "02"}]})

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
