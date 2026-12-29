"""Synthetic offline checks for source identity, scope and field visibility during paging."""
import json
import re
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "experts" / "guthon-warehouse-assistant"
sys.path.insert(0, str(ROOT / "skills/wms-batch-query/scripts"))
from match_list import match_list
from plan_batch import prepare
from resume_details import resume_details


SCOPE = {"project": "demo", "account": "A", "org": "O", "epoch": "v1"}
CAP = {"pageId": "BATCH", "operation": "BATCH", "maxRequests": 50,
       "maxTotalPageSize": 1000, "defaultPageSize": 1}
ROUTE = {"pageId": "P", "menuId": "M", "variant": "V", "permissionVersion": "v1", "schemaVersion": "s1"}
COLUMNS = ["DETAIL_ID", "GOODS_NUM"]
MANY = {"operation": "FIND_MANY", "pageId": "BILLS", "match": "EXACT",
        "pagination": "GLOBAL", "maxCodes": 100, "pageSize": 100}


def detail(code, number=1, count=1, **evidence):
    return {"mode": "DETAIL", "code": "OK", "bill": {"BILL_CODE": code, "BILL_TYPE_CODE": "T", "ORG_CODE": "A"},
            "pagination": {"pageNo": number, "pageSize": 1, "totalCount": count},
            "items": [{"DETAIL_ID": number, "GOODS_NUM": 4}] if count else [], **evidence}


def turn(*items, scope=SCOPE):
    code = "OK" if all(r["code"] == "OK" for r in items) else "PARTIAL"
    pairs = [{"index": n, "result": r} for n, r in enumerate(items, 1)]
    return {"scope": scope, "responses": [{"mode": "BATCH", "code": code, "items": pairs[::-1]}]}


def task(*turns, scope=SCOPE, codes=("01",)):
    return {"scope": scope, "query": {"batch": CAP, "billCodes": list(codes), "operation": "DETAIL"},
            "rounds": list(turns)}


def page(number):
    return {"code": "OK", "mode": "FIND_MANY", "items": [{"BILL_CODE": f"0{number}", "BILL_TYPE_CODE": "T"}],
            "pagination": {"pageNo": number, "pageSize": 1, "totalCount": 2}}


class BatchScopeTests(unittest.TestCase):
    def test_report_example_keeps_each_code_on_the_selected_page(self):
        doc = ROOT / "skills/wms-report-query/references/reports.md"
        examples = [json.loads(text) for text in
                    re.findall(r"```json\n(.*?)\n```", doc.read_text(encoding="utf-8"), re.S)]
        search, = (item for item in examples if item["operation"] == "SEARCH")
        self.assertEqual(json.loads(search["filters"])["kind"], "REPORT")
        batch, = (item for item in examples if item["operation"] == "BATCH")
        rows = json.loads(batch["filters"])["requests"]
        self.assertEqual(len({row["pageId"] for row in rows}), 1)
        self.assertEqual([row["filters"]["DOC_NO"] for row in rows], ["0001", "0002"])
        for row in rows:
            row["filters"].update(WAREHOUSE_CODE="007", COMPANY_CODE="013")
        cap = dict(CAP, reportOperations=["REPORT"])
        request, = prepare({"batch": cap, "requests": rows + [rows[0]]})
        self.assertEqual(json.loads(request["arguments"]["filters"])["requests"], rows)
        self.assertEqual(request["sourceIndices"], [[1, 3], [2]])
        for flags in ({"reportOperations": ["QUERY"]}, {"permissions": {"queryable": False}},
                      {"access": "SUMMARY"}, {"coverage": {"canViewDetail": False}}):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                prepare({"batch": {**cap, **flags}, "requests": rows})

    def test_52_rows_use_one_typed_lookup_with_original_positions(self):
        unique = ["01", "1", "Ab", "ab"] + [f"Test-{n}" for n in range(46)]
        rows = [*unique, "01", "ab"]
        group, = prepare({"findMany": MANY, "billtypeCode": "T", "billCodes": rows})
        self.assertEqual(group["sourceIndices"][0], [1, 51])
        self.assertEqual(group["sourceIndices"][3], [4, 52])
        args = group["arguments"]
        self.assertEqual((args["operation"], args["pageNo"], args["pageSize"]), ("FIND_MANY", "1", "100"))
        self.assertEqual(json.loads(args["filters"]), {"billtypeCode": "T", "billCodes": unique})
        response = {**page(1), "coverage": {"visibleTypes": 1, "queriedTypes": 1},
                    "pagination": {"pageNo": 1, "pageSize": 100, "totalCount": 1, "hasMore": False}}
        data = {"billtypeCode": "T", "billCodes": rows, "filters": args["filters"], "pages": [response]}
        self.assertEqual(match_list(data)["按不同单号统计"], {"已定位": 1, "本范围未命中": 49})
        for selector in ({}, {"billtypeCode": "U"}):
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                match_list({**data, "filters": {"billCodes": unique, **selector}})
        for gap in ({"code": "PARTIAL"}, {"coverage": {"visibleTypes": 59, "queriedTypes": 59}}):
            report = match_list({**data, "pages": [{**response, **gap}]})
            self.assertEqual(report["按不同单号统计"], {"有候选待核": 1, "待核": 49})
            self.assertEqual(report["下一组页码"], [])

    def test_find_many_preserves_type_and_rejects_downgrades(self):
        data = {"findMany": {**MANY, "maxCodes": 2}, "billtypeCode": "T", "billCodes": ["a", "b", "c", "a"]}
        groups = prepare(data)
        self.assertEqual([json.loads(g["arguments"]["filters"]) for g in groups],
                         [{"billtypeCode": "T", "billCodes": ["a", "b"]},
                          {"billtypeCode": "T", "billCodes": ["c"]}])
        self.assertEqual([g["sourceIndices"] for g in groups], [[[1, 4], [2]], [[3]]])
        with self.assertRaises(ValueError):
            prepare({"findMany": MANY, "billCodes": ["a"]})
        for change in ({"billtypeCode": ""}, {"operation": "DETAIL"}, {"billCodes": [" a"]},
                       {"billCodes": ["😀" * 65]}, {"warehouseCode": "01"}, {"batch": CAP}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                prepare({**data, **change})
        for change in ({"pageId": "BATCH"}, {"operation": "SAVE"}, {"match": "LIKE"},
                       {"access": "SUMMARY"}, {"permissions": {"hiddenFields": ["BILL_CODE"]}},
                       {"coverage": {"partial": True}}, {"permissions": {"canViewHeader": False}},
                       {"permissions": {"hiddenFields": ["billCode"]}}, {"revoked": True}, {"expired": True},
                       {"maxCodes": 0}, {"maxFilterLength": 2}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                prepare({**data, "findMany": {**MANY, **change}})

    def test_warehouse_filter_requires_visible_identity_fields(self):
        filters = {"billtypeCode": "T", "warehouseCode": "01", "orgCode": "01",
                   "startDate": "2026-12-01", "endDate": "2026-12-31"}
        part = {"mode": "LIST", "code": "OK", "dateBasis": "BILL_DATE", "appliedFilters": filters,
                "pagination": {"pageNo": 1, "pageSize": 1, "totalCount": 1},
                "items": [{"BILL_CODE": "a", "BILL_TYPE_CODE": "T", "BILL_DATE": "2026-12-01",
                           "WAREHOUSE_CODE": "01", "ORG_CODE": "01"}]}
        data = {"scope": SCOPE, "billCodes": ["a"], "filters": filters, "pages": [part]}
        self.assertTrue(match_list(data)["清单取齐"])
        for field in ("ORG_CODE", "WAREHOUSE_CODE", "warehouseCode", "orgCode"):
            denied = {"hiddenFields": [field]}
            with self.assertRaises(ValueError):
                prepare({"batch": {**CAP, "orgCode": True, "warehouseCode": True, **denied},
                         "requests": [{"pageId": "BILLS", "operation": "LIST", "filters": filters}]})
            for change in ({"scope": {**SCOPE, **denied}}, {"pages": [{**part, "permissions": denied}]},
                           {"pages": [{**part, "items": [{**part["items"][0], **denied}]}]}):
                with self.subTest(field=field, change=change), self.assertRaises(ValueError):
                    match_list({**data, **change})

    def test_partial_batch_code_never_waives_explicit_coverage_gaps(self):
        denied = {"status": "error", "code": "E_PERMISSION_DENIED"}
        for step in (turn(detail("01"), detail("02")), turn(detail("01"), denied)):
            response, = step["responses"]
            report = resume_details(task(step, codes=("01", "02")))
            self.assertEqual(report["逐行"][0]["状态"], "已取齐")
            for gap in ({"partial": True}, {"unavailableTypes": ["T"]},
                        {"visibleTypes": 2, "queriedTypes": 1}, {"status": "PARTIAL"},
                        {"coverage": {"code": "PARTIAL"}}, {"permissions": {"complete": False}}):
                bad = dict(step, responses=[{**response, **gap}])
                with self.subTest(code=response["code"], gap=gap), self.assertRaises(ValueError):
                    resume_details(task(bad, codes=("01", "02")))

    def test_ambiguous_first_page_preserves_identity_for_next_page(self):
        codes = ["01", "02"]
        parts = [dict(page(n), **ROUTE) for n in (1, 2)]
        for part in parts:
            part["pagination"].update(pageSize=2, totalCount=3)
        parts[0]["items"].append({"BILL_CODE": "01", "BILL_TYPE_CODE": "X"})
        data = {"billCodes": codes, "filters": {"billCodes": codes}, "pages": parts}
        result = match_list(data)
        self.assertEqual(result["按不同单号统计"], {"同号待选": 1, "已定位": 1})
        self.assertEqual(result["逐行"][0]["页码与行号"], [[1, 1], [1, 2]])
        parts[1]["menuId"] = "changed"
        with self.assertRaises(ValueError):
            match_list(data)

    def test_verified_legacy_outcomes_are_distinct(self):
        miss = {"status": "error", "code": "E_BILL_NOT_FOUND"}
        denied = {"status": "error", "code": "E_PERMISSION_DENIED"}
        result = resume_details(task(turn(miss, detail("02", count=0), denied), codes=("01", "02", "03")))
        self.assertEqual(result["按不同单号统计"], {"本范围未命中": 1, "零行": 1, "无权": 1})

    def test_scoped_retry_preserves_only_the_valid_remaining_item(self):
        for flag in ({"scopeVerified": False}, {"filtersVerified": False}, {"scopeIncomplete": True},
                     {"permissions": {"hiddenFields": ["DETAIL_ID"]}}, {"detailVisible": False},
                     {"visibleFields": ["GOODS_NUM"]}, {"permissions": {"coverage": {"detailHidden": True}}},
                     {"filters": {"billCode": "9"}}, {"appliedFilters": {"billCode": "01", "warehouseCode": "x"}}):
            for code in ("E_BATCH_ITEM_FAILED", "E_BILL_NOT_FOUND"):
                with self.subTest(flag=flag, code=code):
                    bad = {"status": "error", "code": code, **flag}
                    report = resume_details(task(turn(bad, detail("02", count=2)), codes=("01", "02", "01")))
                    self.assertEqual(report["按不同单号统计"], {"待核": 1, "待续查": 1})
                    args, = report["续查"]
                    request, = json.loads(args["filters"])["requests"]
                    self.assertEqual((request["filters"], request["pageNo"]), ({"billCode": "02"}, 2))

    def test_scope_failure_not_an_absence_or_zero_rows(self):
        for code in ("REPORT_SCOPE_UNAVAILABLE", "E_REPORT_SCOPE", "E_DETAIL_UNAVAILABLE"):
            report = resume_details(task(turn({"code": code, "status": "error"})))
            self.assertEqual(report["逐行"], [{"原序号": 1, "状态": "待核"}])
            self.assertFalse(report["续查"])
        for failure in ({"scopeVerified": False}, {"hiddenFields": ["DETAIL_ID"]}, {"access": "HEADER"}):
            report = resume_details(task(turn(detail("01", count=0, permissions=failure))))
            self.assertEqual(report["逐行"], [{"原序号": 1, "状态": "待核"}])

    def test_route_and_projection_are_bound_per_bill_even_on_retries(self):
        first = turn(detail("01", count=2, visibleFields=COLUMNS, **ROUTE), detail("02", menuId="another"))
        for change in ([{key: "changed"} for key in ROUTE] +
                       [{"visibleFields": ["DETAIL_ID", "GOODS_NUM", "GOODS_WEIGHT"]},
                        {"permissions": {"org": "other"}}, {"permissions": {"menuId": "other"}}]):
            with self.subTest(change=change):
                next_page = detail("01", 2, 2, **{**ROUTE, "visibleFields": COLUMNS, **change})
                result = resume_details(task(first, turn(next_page), codes=("01", "02")))
                self.assertEqual(result["按不同单号统计"], {"待核": 1, "已取齐": 1})
                self.assertNotIn("明细行数", result["逐行"][0])
                self.assertFalse(result["续查"])
        retry = turn({"code": "E_BATCH_ITEM_FAILED", "pageId": "old"})
        report = resume_details(task(retry, turn(detail("01", pageId="new"))))
        self.assertEqual(report["按不同单号统计"], {"待核": 1})

    def test_missing_route_or_hidden_value_is_not_a_valid_page(self):
        first = turn(detail("01", count=2, **ROUTE))
        self.assertEqual(resume_details(task(first, turn(detail("01", 2, 2))))["逐行"][0]["状态"], "待核")
        for result in (detail("01", hiddenFields=["GOODS_NUM"]), detail("01", visibleFields=["DETAIL_ID"]),
                       detail("01", items=[{"DETAIL_ID": 1, "ORG_CODE": "other"}])):
            self.assertEqual(resume_details(task(turn(result)))["逐行"][0]["状态"], "待核")

    def test_optional_local_evidence_is_not_in_mcp_arguments(self):
        scoped = {**SCOPE, **ROUTE, "visibleFields": COLUMNS}
        data = task(scope=scoped)
        self.assertEqual(resume_details(data)["续查"], resume_details(task())["续查"])
        data["rounds"].append(turn(detail("01", count=2), scope=scoped))
        data["rounds"].append(turn(detail("01", 2, 2), scope={**scoped, "visibleFields": COLUMNS[::-1]}))
        self.assertEqual(resume_details(data)["逐行"][0]["明细行数"], 2)
        for modified in (SCOPE, {**scoped, "permissionVersion": "v2"}, {**scoped, "variant": "V2"}):
            data["rounds"][-1]["scope"] = modified
            with self.subTest(modified=modified), self.assertRaises(ValueError):
                resume_details(data)

    def test_unverified_scope_cannot_plan_detail_queries(self):
        for denied in ({"scopeVerified": False}, {"filtersVerified": 1}, {"hiddenFields": ["DETAIL_ID"]},
                       {"detailVisible": False}, {"visibleFields": "DETAIL_ID"}):
            with self.subTest(denied=denied), self.assertRaises(ValueError):
                prepare({**task()["query"], "batch": {**CAP, "permissions": {"coverage": denied}}})

    def test_header_pages_do_not_merge_across_routes_or_filters(self):
        codes = ["01", "02", "03"]
        data = {"billCodes": codes, "filters": {"billCodes": codes},
                "pages": [{**page(i), **ROUTE} for i in (1, 2)]}
        self.assertEqual(match_list(data)["按不同单号统计"], {"已定位": 2, "本范围未命中": 1})
        for change in ([{key: "other"} for key in ROUTE] +
                       [{"permissions": {"scopeVerified": False}}, {"hiddenFields": ["BILL_CODE"]},
                        {"filters": {"billCodes": ["01", "02"]}}, {"coverage": {"filtersVerified": False}},
                        {"code": "REPORT_SCOPE_UNAVAILABLE"}]):
            data["pages"][1] = {**page(2), **ROUTE, **change}
            with self.subTest(change=change), self.assertRaises(ValueError):
                match_list(data)

    def test_list_checks_current_source_and_does_not_drop_filter_evidence(self):
        codes = ["01", "02", "03"]
        filters = {"billCodes": codes}
        first = dict(page(1), appliedFilters=filters)
        data = {"billCodes": codes, "filters": filters, "scope": {**SCOPE, **ROUTE},
                "pages": [first, dict(page(2), appliedFilters=filters)]}
        self.assertTrue(match_list(data)["清单取齐"])
        for changed in (page(2), dict(page(2), appliedFilters=filters, menuId="other")):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                match_list({**data, "pages": [first, changed]})
        with self.assertRaises(ValueError):
            match_list({**data, "scope": {**SCOPE, "scopeVerified": False}})


if __name__ == "__main__":
    unittest.main()
