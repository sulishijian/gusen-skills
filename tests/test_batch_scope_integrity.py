"""Offline batch regressions. All employee, document and permission data below is fictitious."""
import json
import sys
import unittest
from pathlib import Path


BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "experts/guthon-warehouse-assistant/skills/wms-batch-query/scripts"))
from match_list import match_list
from plan_batch import prepare
from resume_details import resume_details


CAP = dict(pageId="BATCH", operation="BATCH", maxRequests=50, defaultPageSize=1, maxTotalPageSize=1000,
           warehouseCode=True, orgCode=True, grains=["day"], billOperations=["LIST", "DETAIL", "SUM", "TREND"])
SCOPE = dict(project="P", account="a", org="operating", role="reader", epoch="1")
FILTERS = dict(billtypeCode="T", startDate="2026-02-01", endDate="2026-02-28", warehouseCode="01", orgCode="A")


def plan(action, filters, **authority):
    request = dict(pageId="BILLS", operation=action, filters=filters)
    return prepare(dict(batch={**CAP, **authority}, requests=[request]))


def listing():
    row = dict(BILL_TYPE_CODE="T", BILL_CODE="001", ORG_CODE="A", WAREHOUSE_CODE="01", BILL_DATE="2026-02-12")
    page = dict(mode="LIST", code="OK", dateBasis="BILL_DATE", dateField="entryDay", items=[row],
                appliedFilters=FILTERS.copy(), pagination=dict(pageNo=1, pageSize=1, totalCount=1, hasMore=False))
    return dict(scope=SCOPE.copy(), billCodes=["001", "01"], filters=FILTERS.copy(), pages=[page])


def details():
    rounds = []
    for number in (1, 2):
        bill = dict(BILL_TYPE_CODE="T", BILL_CODE="001", ORG_CODE="A", WAREHOUSE_CODE="01", COMPANY_CODE="C")
        paging = dict(pageNo=number, pageSize=1, totalCount=2, hasMore=number == 1)
        result = dict(code="OK", mode="DETAIL", bill=bill, pagination=paging,
                      items=[dict(DETAIL_ID=number, GOODS_NUM=1, PARTSNAME_NUMUNIT="件")])
        item = dict(index=1, result=result, pageNo=number)
        rounds.append(dict(scope=SCOPE.copy(), responses=[dict(code="OK", mode="BATCH", items=[item])]))
    query = dict(batch=CAP.copy(), billCodes=["001", "001"], operation="DETAIL", billtypeCode="T")
    return dict(scope=SCOPE.copy(), query=query, rounds=rounds)


class BatchScopeIntegrity(unittest.TestCase):
    def test_planning_respects_nested_scope_and_forbids_dropped_selectors(self):
        for restriction in (dict(revoked=True), dict(canViewDetail=False), dict(hiddenFields=["detail_id"]),
                            dict(hiddenFields=["BILLcode"]), dict(missingPages=[2]), dict(orgCode="A"),
                            dict(ownerCode="CO"), dict(role="other"), dict(startDate="2026-02-10")):
            with self.subTest(restriction=restriction), self.assertRaises(ValueError):
                plan("DETAIL", dict(billCode="001"), role="reader", permissions=dict(scope=restriction))
        self.assertEqual(len(plan("DETAIL", dict(billCode="001"), scope=dict(visibleFields=["DetailId"]))), 1)

    def test_header_date_and_scope_fields_are_checked_before_planning(self):
        for hidden in ("warehouse_code", "ORGcode", "billDate", "BILL_type_CODE", "bill_code"):
            with self.subTest(hidden=hidden), self.assertRaises(ValueError):
                plan("LIST", FILTERS, permissions=dict(coverage=dict(hiddenFields=[hidden])))
        for key in ("warehouseCode", "orgCode", "startDate", "endDate", "billtypeCode"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                plan("LIST", FILTERS, scope={key: "other"})
        with self.assertRaises(ValueError):
            plan("TREND", dict(FILTERS, grain="day"), scope=dict(hiddenFields=["periodStart"]))
        for action in ("TREND", "SUM"):
            filters = dict(FILTERS, grain="day") if action == "TREND" else FILTERS
            with self.assertRaises(ValueError):
                plan(action, filters, permissions=dict(hiddenFields=["billCount"]))
            self.assertEqual(len(plan(action, filters, access="SUMMARY", hiddenFields=["BILL_CODE"])), 1)

    def test_explicit_missing_pages_never_create_absences(self):
        for flags in (dict(coverage=dict(missingPages=[2])), dict(permissions=dict(scope=dict(missingPages=[2]))),
                      dict(permissions=dict(coverage=dict(visibleTypes=2, queriedTypes=2))),
                      dict(coverage=dict(visibleTypes=True, queriedTypes=1)), dict(gaps=["unknown"])):
            data = listing()
            data["pages"][0].update(flags)
            checked = match_list(data)
            self.assertFalse(checked["清单取齐"])
            self.assertEqual(checked["按不同单号统计"], {"有候选待核": 1, "待核": 1})
            self.assertFalse(checked["下一组页码"])

    def test_date_permissions_apply_to_both_raw_and_display_columns(self):
        for hidden in ("billDate", "BILL_DATE", "entry_day"):
            data = listing()
            data["pages"][0]["pagination"]["permissions"] = dict(hiddenFields=[hidden])
            with self.subTest(hidden=hidden), self.assertRaises(ValueError):
                match_list(data)
        data = listing()
        page = data["pages"][0]
        page.update(dateBasis="SYSTEM_DATE", dateField="createdTime")
        self.assertTrue(match_list(data)["清单取齐"])
        page["scope"] = dict(hiddenFields=["systemDate"])
        with self.assertRaises(ValueError):
            match_list(data)
        page["scope"] = dict(hiddenFields=["billDate"])
        with self.assertRaises(ValueError):
            match_list(data)
        row = page["items"][0]
        row["SYSTEM_DATE"] = row.pop("BILL_DATE")
        self.assertTrue(match_list(data)["清单取齐"])

    def test_row_aliases_and_original_date_cannot_disagree(self):
        for change in (dict(billCode="01"), dict(billTypeCode="B"), dict(orgCode="B"),
                       dict(warehouseCode="1"), dict(entryDay="2026-02-10"), dict(dateBasis="SYSTEM_DATE")):
            data = listing()
            data["pages"][0]["items"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                match_list(data)
        data = listing()
        data["pages"][0]["DATE_BASIS"] = "SYSTEM_DATE"
        with self.assertRaises(ValueError):
            match_list(data)

    def test_report_scope_preserves_filter_types(self):
        request = dict(pageId="P", operation="REPORT", filters={"custom": 1})
        with self.assertRaises(ValueError):
            prepare(dict(batch=dict(CAP, scope={"appliedFilters": {"custom": True}}), requests=[request]))

    def test_nested_restrictions_bind_even_when_paging_appears_complete(self):
        data = listing()
        data["scope"]["canViewDetail"] = False
        self.assertTrue(match_list(data)["逐行"][0]["仅单头"])
        for change in (dict(role="writer"), dict(ownerCode="another"), dict(warehouseCode="02"),
                       dict(orgCode="B"), dict(endDate="2026-02-03"), dict(dateBasis="SYSTEM_DATE"),
                       dict(revoked=True), dict(scopeVerified=False)):
            data["pages"][0]["permissions"] = dict(scope=change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                match_list(data)

    def test_resume_does_not_release_a_count_with_any_denied_or_inconsistent_page(self):
        for change in (dict(hiddenFields=["partsnameNumUnit"]), dict(hiddenFields=["detail_id"]),
                       dict(pagination=dict(pageNo=2, pageSize=1, totalCount=2, missingPages=[3])),
                       dict(permissions=dict(scope=dict(canViewDetail=False))),
                       dict(coverage=dict(scope=dict(role="another"))),
                       dict(items=[dict(DETAIL_ID=2, detailId=3)]),
                       dict(items=[dict(DETAIL_ID=2, companyCode="another")]),
                       dict(items=[dict(DETAIL_ID=2, WAREHOUSE_CODE="1")])):
            data = details()
            result = data["rounds"][1]["responses"][0]["items"][0]["result"]
            result.update(change)
            with self.subTest(change=change):
                checked = resume_details(data)
                self.assertEqual(checked["按不同单号统计"], {"待核": 1})
                self.assertFalse(checked["续查"])
                self.assertNotIn("明细行数", checked["逐行"][0])

    def test_continuation_preserves_original_query_and_dynamic_columns(self):
        data = details()
        second = data["rounds"].pop()
        data["scope"]["visibleFields"] = ["detailId", "GOODS_NUM", "partsname_numunit"]
        for step in (data["rounds"][0], second):
            step["scope"]["visibleFields"] = ["PARTSNAME_NUMUNIT", "goodsNum", "DETAIL_ID"]
        continuation, = resume_details(data)["续查"]
        request, = json.loads(continuation["filters"])["requests"]
        self.assertEqual(request["filters"], dict(billtypeCode="T", billCode="001"))
        self.assertEqual(request["pageNo"], 2)
        data["rounds"].append(second)
        self.assertEqual(resume_details(data)["按不同单号统计"], {"已取齐": 1})
        second["responses"][0]["items"][0]["result"]["items"][0]["customWeight"] = 1
        self.assertEqual(resume_details(data)["按不同单号统计"], {"待核": 1})

    def test_round_cannot_change_scope_or_replace_the_original_query(self):
        for change in (dict(query={"operation": "FIND"}), dict(appliedFilters={"companyCode": "other"}),
                       dict(scope={**SCOPE, "role": "writer"}), dict(permissions={"scope": {"revoked": True}})):
            data = details()
            data["rounds"][1].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                resume_details(data)


if __name__ == "__main__":
    unittest.main()
