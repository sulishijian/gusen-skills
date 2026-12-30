"""Synthetic report conflicts. Numbers and exported charts must agree or fail together."""
import json
import sys
import unittest
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

STATS = Path(__file__).resolve().parents[1] / "experts/guthon-warehouse-assistant/skills/wms-warehouse-stats"
sys.path.insert(0, str(STATS / "scripts"))

from render_chart import render
from summarize import summarize


class StatisticsIntegrity(unittest.TestCase):
    def setUp(self):
        self.day = "2025-02-01"
        self.row = dict(group="入库", date=self.day, id="01", WAREHOUSE_CODE="01", COMPANY_CODE="Y")
        self.base = dict(kind="line", title="示例", scope="本库", canExport=True,
                         start=self.day, end="2025-02-02", grain="day", metric="bills", groups=["入库"],
                         warehouseCode="01", ownerCode="Y", rows=[self.row], gaps=[])
        self.point = dict(kind="bar", title="示例", scope="本库", canExport=True,
                          unit="张", points=[["甲", 1], ["乙", 2]])

    def blocked(self, report):
        for fn in (summarize, render):
            with self.subTest(fn=fn.__name__), self.assertRaises(ValueError):
                fn(report)

    def test_single_page_metadata_is_checked_before_using_zero_or_peak(self):
        valid = dict(pageNo=1, pageSize=1, totalCount=1, hasMore=False)
        self.assertEqual(summarize(dict(self.base, pagination=valid))["分组"][0]["合计"], "1")
        for update in (dict(totalCount=2, hasMore=True), dict(totalCount=2), dict(hasMore=True),
                       dict(totalCount=True), dict(pageNo=2), dict(pageSize=0), dict(pageNo=False)):
            page = {**valid, **update}
            self.blocked(dict(self.base, pagination=page))
            self.blocked(dict(self.base, coverage=dict(pagination=page)))
            self.blocked(dict(self.base, **page))
        self.blocked(dict(self.base, coverage=dict(missingPages=[2])))
        self.blocked(dict(self.base, pageNo=2, pagination=valid))
        self.blocked(dict(self.base, rows=[dict(self.row, pagination=valid)]))

    def test_verified_pages_check_denial_even_on_a_duplicate_header(self):
        first = dict(pageNo=1, pageSize=1, totalCount=2, rowCount=1, hasMore=True)
        last = dict(first, pageNo=2, hasMore=False)
        report = dict(self.base, sourcePages=[first, last], rows=[self.row, dict(self.row)])
        self.assertEqual(summarize(report)["分组"][0]["合计"], "1")
        self.assertIn("合计 1 张", render(report))
        for changed in (dict(totalCount=1), dict(rowCount=0), dict(pageNo=1), dict(pageSize=2), dict(hasMore=True),
                        dict(appliedFilters=dict(companyCode="Z")), dict(coverage=dict(missingPages=[1])),
                        dict(permissions=dict(scope=dict(revoked=True))), dict(appliedFilters=dict(dataState="X"))):
            self.blocked(dict(report, sourcePages=[first, {**last, **changed}]))
        no_export = dict(report, sourcePages=[first, dict(last, permissions=dict(canExport=False))])
        self.assertEqual(summarize(no_export)["分组"][0]["合计"], "1")
        with self.assertRaises(ValueError):
            render(no_export)

    def test_retained_scope_row_aliases_and_native_dates_must_agree(self):
        for key in ("billCode", "billTypeCode", "ownerCode", "companyCode", "billDate", "warehouse_code"):
            self.blocked(dict(self.base, permissions=dict(scope=dict(hiddenFields=[key]))))
        for changed in (dict(OWNER_CODE="Z"), dict(warehouseCode="1"), dict(scope=dict(companyCode="Z")),
                        dict(billDate="2025-02-02"), dict(BILL_CODE="1"), dict(dateBasis="SYSTEM_DATE"),
                        dict(permissions=dict(scope=dict(warehouseCode="02")))):
            self.blocked(dict(self.base, rows=[self.row, {**self.row, **changed}]))
        for changed in (dict(filters=dict(ownerCode="Y"), appliedFilters=dict(ownerCode="Z")),
                        dict(filters=dict(status="OK"), appliedFilters=dict(status="OTHER")),
                        dict(appliedFilters=dict(warehouseCode="1")), dict(scope=dict(ownerCode="Z")),
                        dict(appliedFilters=dict(startDate="2025-02-02")), dict(dateField="SYSTEM_DATE")):
            self.blocked({**self.base, **changed})
        custom_date = dict(self.base, dateField="ENTRY_TIME", rows=[dict(self.row, ENTRY_TIME=self.day+" 12:45:03")])
        self.assertEqual(summarize(custom_date)["分组"][0]["合计"], "1")
        self.blocked(dict(custom_date, hiddenFields=["entryTime"]))
        self.blocked(dict(custom_date, rows=[dict(self.row, ENTRY_TIME="2025-02-02")]))
        projected = dict(self.base, dateBasis="SYSTEM_DATE", rows=[dict(self.row, BILL_DATE=self.day)])
        self.assertEqual(summarize(projected)["日期口径"], "系统日期")
        self.blocked(dict(projected, rows=[dict(self.row, BILL_DATE="2025-02-02")]))

    def test_convert_only_trusted_weight_and_preserve_gaps(self):
        rows = [dict(self.row, id=str(i), value=v, GOODS_WEIGHT=v, unit=u, PARTSNAME_WEIGHTUNIT=u)
                for i, (v, u) in enumerate([("10", "克"), ("2", "吨"), ("1000", "KG"), ("0.01", "公斤")])]
        request = dict(self.base, metric="weight", rows=rows)
        self.assertEqual(len(summarize(request)["分组"]), 4)
        request.update(targetUnit="吨")
        rows[2]["GOODS_WEIGHT_KG"] = 1000000  # derived column is not an extra receipt or the source weight
        self.assertEqual(summarize(request)["分组"][0]["合计"], "3.00002")
        self.assertIn("合计 3.00002 吨", render(request))
        for change in (dict(unit="千克"), dict(value=1), dict(permissions=dict(hiddenFields=["detailId"])),
                       dict(goodsWeight="9"), dict(PARTSNAME_WEIGHTUNIT="件"), dict(scope=dict(canViewDetail=False))):
            self.blocked(dict(request, rows=[{**rows[0], **change}]))
        for unit in ("件", "未知", "", "unknown", "磅", "吨/件"):
            self.blocked(dict(request, rows=[dict(self.row, value="1", unit=unit)]))
        self.blocked(dict(request, rows=[dict(self.row, value="1")]))
        self.blocked(dict(self.base, targetUnit="吨"))
        request["gaps"] = [dict(start=self.day, end=self.day, unit="KG")]
        self.assertNotIn("峰值", summarize(request)["分组"][0])
        self.assertIn("暂不计算合计", render(request))

    def test_direct_grouped_points_deny_bad_labels_counts_or_paging(self):
        self.assertIn("<td>1</td>", render(self.point))
        for extra in (dict(points=[["a", 1], ["A", 1]]), dict(points=[[" ", 1]]), dict(unit="未知"),
                      dict(points=[["甲", Decimal("0.5")]]), dict(points=[["甲", -1]]),
                      dict(points=[["2025-02-02", 1], [self.day, 2]]), dict(points=[["甲", True]]),
                      dict(permissions=dict(hiddenFields=["billCount"])), dict(coverage=dict(hasMore=True)),
                      dict(pagination=dict(pageNo=1, pageSize=2, totalCount=3, hasMore=True))):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                render({**self.point, **extra})

    def test_trend_date_type_and_scope_contradictions(self):
        raw = (STATS / "references/chart-input.md").read_text(encoding="utf8")
        sample = json.loads(raw.split("```json\n")[1].split("\n```")[0])
        page = sample["trendPages"][0]["pages"][0]
        page["dateField"] = "BUSINESS_DAY"
        self.assertEqual(summarize(sample)["分组"][0]["合计"], "6")
        for change in (dict(dateField="SYSTEM_DATE"), dict(scope=dict(warehouseCode="02")),
                       dict(ORG_CODE="B"), dict(BILL_TYPE_CODE="OTHER"), dict(DATE_BASIS="SYSTEM_DATE"),
                       dict(hiddenFields=["billCount"]), dict(permissions=dict(hiddenFields=["periodEnd"]))):
            for level in ("page", "row"):
                report = deepcopy(sample)
                target = report["trendPages"][0]["pages"][0]
                if level == "row":
                    target = target["items"][0]
                target.update(change)
                self.blocked(report)

    def analysis(self):
        where = dict(COMPANY_CODE="X", WAREHOUSE_CODE="01",
                     _MOVE_DATE_DATE_START_=self.day, _MOVE_DATE_DATE_END_="2025-02-02")
        metrics = ["bills", "quantity", "weight"]
        data = [dict(METRIC=metric, BUSINESS_DAY=self.day, MISSING_ROWS=0, SOURCE_UNIT=unit, AMOUNT=amount)
                for metric, unit, amount in [("bills", "张", 1), ("quantity", "件", 2),
                                              ("weight", "吨", "0.75"), ("weight", "千克", 250)]]
        pages = [dict(pageId="MOVE", menuPath="示例 / 调拨", title="调拨", sourceTables=["DEMO"],
                      mode="ANALYZE", status="ok", warehouseGuard="WMS_SCOPE1", dateField="MOVE_DATE", metrics=metrics,
                      pageNo=i+1, pageSize=2, totalCount=4, hasMore=i == 0, appliedFilters=where.copy(),
                      containsFilters=["MATERIAL_NAME"], rows=data[i*2:i*2+2]) for i in range(2)]
        return dict(pageId="MOVE", title="示例", scope="测试仓", start=self.day, end="2025-02-02",
                    dateField="MOVE_DATE", metric="weight", grain="day", canExport=True, kind="bar",
                    filters=dict(where=where, metrics=metrics), analyzePages=pages,
                    permissions=dict(access="summary", canViewDetail=False))

    def test_group_analysis_converts_without_raw_access_and_isolates_missing_metric(self):
        report = self.analysis()
        self.assertEqual(len(summarize(report)["分组"]), 2)
        obj = dict(report, targetUnit="吨")
        self.assertEqual(summarize(obj)["分组"][0]["合计"], "1")
        self.assertIn("合计 1 吨", render(obj))
        item = report["analyzePages"][-1]["rows"][0]
        item.pop("AMOUNT")
        item.pop("SOURCE_UNIT")
        item.update(MISSING_ROWS=1)
        self.blocked(report)
        for metric, expected in (("bills", "1"), ("quantity", "2")):
            self.assertEqual(summarize(dict(report, metric=metric))["分组"][0]["合计"], expected)

    def test_analysis_must_match_page_filters_source_and_metric_permissions(self):
        for update in (dict(pageId="OTHER"), dict(dateField="ORD_DATE"), dict(totalCount=5), dict(pageNo=1),
                       dict(hasMore=True), dict(mode="REPORT"), dict(menuPath="同名"), dict(status="denied"),
                       dict(appliedFilters={"COMPANY_CODE": "Z"}), dict(metrics=["bills"]),
                       dict(permissions=dict(scope=dict(hiddenFields=["sourceUnit"])))):
            report = self.analysis()
            report["analyzePages"][-1].update(update)
            self.blocked(report)
        for update in (dict(SOURCE_UNIT="吨"), dict(AMOUNT=None), dict(MISSING_ROWS=1),
                       dict(BUSINESS_DAY="2025-02-03"), dict(permissions=dict(canViewSummary=False))):
            report = self.analysis()
            report["analyzePages"][-1]["rows"][-1].update(update)
            self.blocked(report)
        report = self.analysis()
        self.blocked(dict(report, warehouseCode="02"))
        self.blocked(dict(report, end="2025-02-03"))
        self.blocked(dict(report, rows=[]))
        self.blocked(dict(report, analyzePages=report["analyzePages"][:1]))
        report["analyzePages"][0]["permissions"] = dict(canExport=False)
        self.assertTrue(summarize(report))
        with self.assertRaises(ValueError):
            render(report)

    def test_analysis_contains_filters_require_intended_match_mode(self):
        report = self.analysis()
        report["filters"]["where"].update(MATERIAL_NAME="物资")
        for page in report["analyzePages"]:
            page["appliedFilters"].update(MATERIAL_NAME="物资")
        self.blocked(report)
        self.assertTrue(summarize(dict(report, acceptedContains=["MATERIAL_NAME"])))

    def test_warehouse_name_must_resolve_to_one_consistent_authorized_code(self):
        report = self.analysis()
        where = report["filters"]["where"]
        where["warehouseName"] = "示例库"
        code = where.pop("WAREHOUSE_CODE")
        for page in report["analyzePages"]:
            page.update(appliedFilters=dict(where), resolvedWarehouseCode=code)
        self.assertTrue(summarize(report))
        self.blocked(dict(report, warehouseCode="different"))
        self.blocked(dict(report, warehouseName="另一库"))
        page["resolvedWarehouseCode"] = "different"
        self.blocked(report)
        del page["resolvedWarehouseCode"]
        self.blocked(report)
        page["resolvedWarehouseCode"] = code
        where["WAREHOUSE_CODE"] = code
        for page in report["analyzePages"]:
            page["appliedFilters"] = where.copy()
        self.blocked(report)

    def test_warehouse_guard_must_cover_every_analysis_page(self):
        for index in (0, 1):
            report = self.analysis()
            page = report["analyzePages"][index]
            del page["warehouseGuard"]
            page["scopeVerified"] = True
            self.blocked(report)
        report = self.analysis()
        report["analyzePages"][0]["rows"][0]["status"] = "E_WAREHOUSE_DENIED"
        self.blocked(report)
        self.blocked(dict(self.analysis(), warehouseName="另一个仓库"))

    def test_analysis_new_warehouse_or_empty_baseline(self):
        report = self.analysis()
        for page in report["analyzePages"]:
            for row in page["rows"]:
                row["BUSINESS_DAY"] = report["end"]
        report.update(comparison=dict(previous=[self.day] * 2, current=[report["end"]] * 2), targetUnit="吨")
        result = summarize(report)["分组"][0]
        self.assertEqual((result["上期"], result["本期"], result["增减"]), ("0", "1", "1"))
        self.assertNotIn("变化率", result)
        self.assertIn("基期为零", render(report))
        report["filters"]["where"]["WAREHOUSE_CODE"] = "02"
        self.blocked(report)
        report["analyzePages"][0]["appliedFilters"]["WAREHOUSE_CODE"] = "02"
        self.blocked(report)


if __name__ == "__main__":
    unittest.main()
