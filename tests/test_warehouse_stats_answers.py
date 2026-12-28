"""Employee questions and partial replies. All inputs are synthetic and offline."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SKILLS = Path(__file__).resolve().parents[1] / "experts" / "guthon-warehouse-assistant" / "skills"
sys.path[:0] = [str(SKILLS / skill / "scripts") for skill in ("wms-warehouse-stats", "wms-batch-query")]

from aggregate import aggregate
from match_list import match_list
from plan_batch import prepare
from render_chart import render
from resume_details import resume_details
from summarize import summarize


def sample(relative, block=1):
    return json.loads((SKILLS / relative).read_text(encoding="utf-8").split("```json\n")[block]
                      .split("\n```")[0])


class EmployeeStatistics(unittest.TestCase):
    def test_withdrawn_detail_or_scope_blocks_even_cached_duplicates_and_html(self):
        day = "2024-02-29"
        row = dict(group="入库", date=day, id="D1", unit="吨", value="3.456", WAREHOUSE_CODE="01", ORG_CODE="A")
        report = dict(kind="line", title="示例", scope="本库", canExport=True, start=day, end=day,
                      metric="weight", groups=["入库"], grain="day", gaps=[], warehouseCode="01", orgCode="A",
                      permissions=dict(project="P", account="U", epoch="current"), rows=[row])
        for restriction in (dict(canViewSummary=False), dict(detailVisible=False), dict(detailHidden=True), dict(scopeVerified=False),
                            dict(scopeIncomplete=True), dict(filtersVerified=False), dict(hiddenFields=["WAREHOUSE_CODE"]),
                            dict(hiddenFields=["warehouseCode"]), dict(hiddenFields=["orgCode"]),
                            dict(hiddenFields=["GOODS_WEIGHT"]), dict(hiddenFields=["value"]),
                            dict(hiddenFields=["DETAIL_ID"]), dict(visibleFields=["value", "unit"]),
                            dict(visibleFields="value"), dict(visibleFields=[None]), dict(scopeVerified=1),
                            dict(scopeIncomplete=0), dict(detailHidden=None), dict(revoked=True), dict(expired=True),
                            dict(scope=dict(epoch="old")), dict(account="other"), dict(project="other")):
            for item in (restriction, dict(permissions=restriction), dict(coverage=dict(permissions=restriction))):
                for call in (summarize, render):
                    with self.subTest(mark=item, fn=call.__name__), self.assertRaises(ValueError):
                        call(dict(report, rows=[row, dict(row, **item)]))
        report["permissions"].update(visibleFields=["id", "group", "date", "unit", "value", "warehouseCode", "ORG_CODE"],
                                     hiddenFields=["GOODS_NUM"])
        self.assertIn("3.456", render(report))
        with self.assertRaises(ValueError):
            aggregate(dict(report, points=[["入库", 1]]))
        for flag in (dict(permissions=dict(exportAllowed=False)), dict(scope=dict(canExport=False)),
                     dict(exportDenied=True)):
            obj = dict(report, rows=[dict(row, **flag)])
            self.assertEqual(summarize(obj)["分组"][0]["合计"], "3.456")
            with self.assertRaises(ValueError):
                render(obj)

    def test_summary_can_still_use_authorized_totals_but_not_hidden_fields_or_mixed_scopes(self):
        self.page.update(permissions=dict(detailHidden=True, access="SUMMARY", epoch="current"))
        self.report.update(detailVisible=False, canViewHeader=False, summaryOnly=True)
        self.assertEqual(self.answer()["合计"], "6")
        for target, denied in ((self.page["pagination"], dict(filtersVerified=False)),
                               (self.page["coverage"], dict(scopeIncomplete=True)),
                               (self.page["items"][0], dict(hiddenFields=["BILL_COUNT"])),
                               (self.page["items"][1], dict(scope=dict(epoch="old")))):
            target["permissions"] = denied
            for call in (summarize, render):
                with self.subTest(mark=denied, fn=call.__name__), self.assertRaises(ValueError):
                    call(self.report)
            del target["permissions"]
        point = dict(kind="bar", title="业务", scope="本库", unit="张", points=[["入库", 1]], canExport=True)
        self.assertIn("<td>1</td>", render(dict(point, access="summary", detailHidden=True)))
        for denied in (dict(scopeVerified=False), dict(hiddenFields=["points"]), dict(revoked=True),
                       dict(canViewSummary=False)):
            with self.assertRaises(ValueError):
                render(dict(point, permissions=denied))

    def test_scoped_trends_obey_explicit_summary_and_warehouse_denials(self):
        self.report["warehouseCode"] = "01"
        self.page["appliedFilters"]["warehouseCode"] = "01"
        self.assertEqual(self.answer()["合计"], "6")
        for flags in ({"canViewSummary": False}, {"hiddenFields": ["WAREHOUSE_CODE"]}):
            self.page["permissions"] = flags
            for call in (summarize, render):
                with self.subTest(flags=flags, call=call.__name__), self.assertRaises(ValueError):
                    call(self.report)

    def test_no_file_created_on_contradictory_permissions(self):
        self.page["items"][1]["permissions"] = dict(filtersVerified=False)
        with tempfile.TemporaryDirectory() as tmp:
            src, dest = Path(tmp) / "source.json", Path(tmp) / "chart.html"
            src.write_text(json.dumps(self.report), encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", "-X", "utf8",
                                     str(SKILLS / "wms-warehouse-stats/scripts/render_chart.py"), str(src), str(dest)],
                                    capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(dest.exists())

    def test_restricted_page_and_nested_permissions(self):
        raw = dict(start="2024-02-01", end="2024-02-01", grain="day", metric="bills", groups=["单"],
                   gaps=[], rows=[dict(id="1", group="单", date="2024-02-01")])
        for limit in ({"summaryOnly":True}, {"access":"summary"}, {"canViewHeader":False}):
            with self.assertRaises(ValueError):
                aggregate(dict(raw, permissions=limit))
        with self.assertRaises(ValueError):
            aggregate(dict(raw, metric="quantity", rows=[dict(raw["rows"][0],value="1.5",unit="卷")]))
        for obj in (dict(self.report, permissions=dict(exportAllowed=False)),
                    dict(self.report, exportAllowed=False)):
            self.assertEqual(summarize(obj)["分组"][0]["合计"], "6")
            with self.assertRaises(ValueError):
                render(obj)
        cap = dict(pageId="BATCH", operation="BATCH", maxRequests=50, maxTotalPageSize=1000)
        cap["permissions"] = dict(access="HEADER")
        self.assertTrue(prepare(dict(batch=cap, operation="FIND", billCodes=["001"])))
        with self.assertRaises(ValueError):
            prepare(dict(batch=cap, operation="DETAIL", billCodes=["001"]))
        cap["permissions"] = dict(allowed=False)
        with self.assertRaises(ValueError):
            prepare(dict(batch=cap, operation="FIND", billCodes=["001"]))

    def setUp(self):
        self.report = sample("wms-warehouse-stats/references/chart-input.md")
        self.page = self.report["trendPages"][0]["pages"][0]
        self.periods = dict(previous=["2026-12-01"] * 2, current=["2026-12-03"] * 2)

    def answer(self, **add):
        answer, = summarize({**self.report, **add})["分组"]
        return answer

    def test_comparison_excludes_intermediate_dates_and_never_combines_totals(self):
        report = dict(self.report, comparison=self.periods)
        chart = render(report)
        self.assertIn("减少 2 张", chart)
        self.assertIn("变化率 -50%", chart)
        self.assertNotIn("2026-12-02", chart)
        self.assertNotIn("期间合计", chart)
        self.assertNotIn("合计 6 张", chart)
        self.assertEqual(summarize(report)["分组"][0]["增减"], "-2")
        with self.assertRaises(ValueError):
            render(dict(report, comparison=dict(previous=self.periods["current"], current=self.periods["previous"])))

    def test_partial_month_dates_and_independent_gaps(self):
        prev = ["2025-02-01", "2025-02-28"]
        curr = ["2025-03-01", "2025-03-30"]
        report = dict(kind="bar", title="实提", scope="东库", metric="weight", grain="day",
                      start=prev[0], end=curr[1], groups=["实提"], permissions=dict(canExport=True),
                      comparison=dict(previous=prev, current=curr), gaps=[],
                      rows=[dict(id=str(i), group="实提", unit="吨", value=v, date=d)
                            for i, (d, v) in enumerate([(prev[0], "5"), ("2025-02-20", "913"), (curr[0], "8")])])
        self.assertIn("上期 28 天，本期 30 天", summarize(report)["期间说明"])
        self.assertIn("上期 28 天，本期 30 天", render(report))
        with self.assertRaises(ValueError):
            summarize(dict(report, comparison=dict(previous=prev, current=[curr[0], "2025-03-16"])))
        report["comparison"] = dict(previous=prev[:1]*2, current=curr[:1]*2)
        chart = render(report)
        self.assertIn("增加 3 吨", chart)
        self.assertNotIn("913", chart)
        self.assertNotIn("2025-02-20", chart)
        report["gaps"] = [dict(start=curr[0], end=curr[0])]
        chart = render(report)
        self.assertIn("暂不计算增减", chart)
        self.assertNotIn("变化率", chart)
        self.assertIn("缺数", chart)
        answer = summarize(report)["分组"][0]
        self.assertEqual(answer["上期"], "5")
        self.assertNotIn("增减", answer)

    def test_export_needs_explicit_current_authority(self):
        report = {k:v for k,v in self.report.items() if k not in ("canExport", "exportAllowed")}
        for claims in ({}, {"canExport":1}, {"canExport":"true"}, {"authorized":True},
                       {"canExport":True, "permissions":{"canExport":False}}):
            self.assertEqual(summarize(dict(report, **claims))["分组"][0]["合计"], "6")
            with self.assertRaises(ValueError):
                render(dict(report, **claims))
        self.assertIn("合计 6 张", render(dict(report, permissions={"exportAllowed":True})))
        with self.assertRaises(ValueError):
            render(dict(self.report, rows=[]))
        with self.assertRaises(ValueError):
            summarize(dict(self.report, rows=[]))
        with self.assertRaises(ValueError):
            render(dict(kind="bar", title="单据", scope="本库", unit="张",
                        points=[["入库", 3]], canExport=True, comparison=self.periods))

    def test_sparse_trend_answers_and_chart_share_ties(self):
        self.assertEqual(self.answer(), {"单位": "张", "业务": "入库", "合计": "6", "峰值": "4", "最高期": ["2026-12-01"]})
        self.page["items"][1]["BILL_COUNT"] = 4
        self.assertEqual(self.answer()["最高期"], ["2026-12-01", "2026-12-03"])
        self.report["trendPages"][0]["group"] = "<em>入库</em>"
        chart = render(self.report)
        self.assertIn("合计 8 张", chart)
        self.assertIn("并列最高，4 张", chart)
        self.assertIn("&lt;em&gt;", chart)
        self.assertNotIn("<em>", chart)
        self.page["items"].clear()
        self.page["pagination"]["totalCount"] = 0
        self.assertTrue(self.answer()["全期为零"])
        self.assertNotIn("最高期", self.answer())

    def test_comparison_positive_negative_and_zero_base(self):
        result = self.answer(comparison=self.periods)
        self.assertEqual((result["增减"], result["变化率"]), ("-2", "-50%"))
        self.page["items"][0]["BILL_COUNT"] = 3
        self.page["items"][1]["BILL_COUNT"] = 4
        self.assertEqual(self.answer(comparison=self.periods)["变化率"], "33.33%")
        self.periods["previous"] = ["2026-12-02"] * 2
        now = self.answer(comparison=self.periods)
        self.assertEqual((now["上期"], now["增减"]), ("0", "4"))
        self.assertNotIn("变化率", now)

    def test_whole_leap_months_and_unknown_dates(self):
        raw = dict(start="2024-02-01", end="2024-03-31", grain="month", metric="bills", groups=["出库"],
                   dateBasis="SYSTEM_DATE", gaps=[], rows=[dict(id="1", group="出库", date="2024-02-29")])
        prev = ["2024-02-01", "2024-02-29"]
        curr = ["2024-03-01", "2024-03-31"]
        raw["comparison"] = dict(previous=prev, current=curr)
        answer = summarize(raw)
        self.assertEqual(answer["日期口径"], "系统日期")
        self.assertEqual(answer["分组"][0]["变化率"], "-100%")
        raw["gaps"] = [dict(start="2024-03-31", end="2024-03-31")]
        answer = summarize(raw)["分组"][0]
        self.assertIn("本期缺数期间", answer)
        self.assertNotIn("增减", answer)
        self.assertNotIn("变化率", answer)
        for grain, period in (("day", ["2024-03-01", "2024-03-18"]), ("month", ["2024-03-01", "2024-03-29"]),
                              ("month", prev), ("day", ["2024-02-28", "2024-03-27"])):
            with self.subTest(period=period), self.assertRaises(ValueError):
                summarize({**raw, "grain": grain, "comparison": dict(previous=prev, current=period)})

    def test_missing_is_not_zero_or_a_peak_and_never_mix_units(self):
        day = "2026-12-01"
        report = dict(kind="line", title="测试", scope="本库", start=day, end=day, grain="day", metric="weight",
                      groups=["入库", "出库"], gaps=[dict(start=day, end=day, group="出库", unit="千克")],
                      rows=[dict(id=str(i), date=day, unit=unit, group=group, value=v, access="DETAIL")
                            for i, (group, unit, v) in enumerate(
                                [("入库", "吨", "12345678901234567890.1234567890"), ("出库", "千克", "9"),
                                 ("入库", "吨", "0.0000000001")])])
        groups = {g["业务"]: g for g in summarize(report)["分组"]}
        self.assertEqual(groups["入库"]["合计"], "12345678901234567890.1234567891")
        self.assertEqual(groups["出库"], {"单位": "千克", "业务": "出库", "缺数期间": [day]})
        self.assertEqual(len(summarize(report)["分组"]), 2)
        self.assertIn("暂不计算合计和峰值", render(dict(report, canExport=True)))
        report["rows"][0]["canViewDetail"] = False
        with self.assertRaises(ValueError):
            summarize(report)

    def test_authority_and_period_coverage(self):
        self.page["access"] = "SUMMARY"
        self.assertEqual(self.answer()["合计"], "6")
        for item, field, value in ((self.page, "authorized", False), (self.page, "status", "DENIED"),
                                   (self.page["items"][0], "canView", False), (self.page, "partial", True),
                                   (self.page["coverage"], "complete", False), (self.page["pagination"], "verified", False)):
            item[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.answer()
            del item[field]
        self.page["canExport"] = False
        self.assertEqual(self.answer()["合计"], "6")
        with self.assertRaises(ValueError):
            render(self.report)
        self.page["canExport"] = True
        self.page["items"][0]["canExport"] = False
        with self.assertRaises(ValueError):
            render(self.report)
        raw = sample("wms-warehouse-stats/references/chart-input.md", 2)
        aggregate({**raw, "access": "HEADER", "canViewDetail": False})
        with self.assertRaises(ValueError):
            aggregate({**raw, "access": "SUMMARY"})
        raw["rows"][1]["DATE_BASIS"] = "SYSTEM_DATE"
        with self.assertRaises(ValueError):
            aggregate(raw)


SCOPE = dict(project="P", org="O", account="A", epoch="v1")
CAP = dict(pageId="BATCH", operation="BATCH", maxRequests=50, maxTotalPageSize=1000, defaultPageSize=2)


def task(*codes):
    return dict(scope=SCOPE, query=dict(batch=CAP, operation="DETAIL", billtypeCode="T", billCodes=list(codes)), rounds=[])


def detail(code, page=1, total=1):
    return dict(code="OK", mode="DETAIL", bill=dict(BILL_CODE=code, BILL_TYPE_CODE="T", access="DETAIL"),
                items=[dict(DETAIL_ID=str(i)) for i in range((page-1)*2, min(page*2, total))],
                pagination=dict(pageNo=page, pageSize=2, totalCount=total))


def reply(*results):
    return dict(scope=SCOPE, responses=[dict(mode="BATCH", code="PARTIAL" if any(
        result["code"] != "OK" for result in results) else "OK", items=list(reversed([
            dict(index=i, result=res) for i, res in enumerate(results, 1)])))])


class PartialBatches(unittest.TestCase):
    def test_fifty_bills_retry_only_unfinished_pages_and_preserve_duplicates(self):
        codes = [f"{i:03}" for i in range(50)]
        data = task(*codes, "002", "001")
        self.assertEqual(len(resume_details(data)["续查"]), 1)
        failure = dict(status="error", code="E_BATCH_ITEM_FAILED")
        results = [detail("000", total=5), dict(status="error", code="E_PERMISSION_DENIED"), failure,
                   detail("003", total=0), dict(status="error", code="E_BILL_NOT_UNIQUE"),
                   *[detail(c) for c in codes[5:]]]
        data["rounds"].append(reply(*results))
        first = resume_details(data)
        self.assertEqual(first["按不同单号统计"], {"已取齐": 45, "无权": 1, "待续查": 2, "零行": 1, "同号待选": 1})
        args, = first["续查"]
        requests = json.loads(args["filters"])["requests"]
        self.assertEqual([(r["filters"]["billCode"], r["pageNo"]) for r in requests], [("000", 2), ("000", 3), ("002", 1)])
        self.assertTrue(all(r["pageSize"] == 2 and r["filters"]["billtypeCode"] == "T" for r in requests))
        data["rounds"].append(reply(detail("000", 2, 5), detail("000", 3, 5), failure))
        complete = resume_details(data)
        self.assertFalse(complete["续查"])
        self.assertEqual(complete["逐行"][0]["明细行数"], 5)
        self.assertEqual(complete["逐行"][-2]["状态"], "待核")
        self.assertEqual(complete["逐行"][-1], {"原序号": 52, "状态": "无权"})
        self.assertNotIn("001", json.dumps(complete, ensure_ascii=False))

    def test_bad_pages_cannot_complete_or_replay(self):
        for changed in (dict(canViewDetail=False), dict(access="HEADER"), dict(status="DENIED"), dict(complete=False),
                        dict(coverage={"authorized": False}), dict(coverage={"visibleTypes": 2, "queriedTypes": 1}),
                        dict(items=[{"DETAIL_ID": "0"}]), dict(bill={"BILL_CODE": "other", "BILL_TYPE_CODE": "T"}),
                        dict(items=[{"DETAIL_ID": 2, "scope": {**SCOPE, "org": "other"}}]),
                        dict(pagination=dict(pageNo=2, pageSize=2, totalCount=4))):
            data = task("01")
            data["rounds"].extend([reply(detail("01", 1, 3)), reply({**detail("01", 2, 3), **changed})])
            result = resume_details(data)
            self.assertFalse(result["续查"])
            self.assertEqual(result["逐行"], [{"原序号": 1, "状态": "待核"}])

    def test_multiple_batches_retry_with_smaller_cap_and_late_denial(self):
        data = task("a", "b", "c")
        data["query"]["batch"] = {**CAP, "maxRequests": 2}
        failed = dict(code="E_BATCH_ITEM_FAILED", status="error")
        first = reply(detail("a", 1, 5), failed)
        first["responses"].extend(reply(detail("c"))["responses"])
        data["rounds"].append(first)
        self.assertEqual(len(resume_details(data)["续查"]), 2)
        second = reply(detail("a", 2, 5), dict(code="E_PERMISSION_DENIED", status="error"))
        second["responses"].extend(reply(detail("b"))["responses"])
        data["rounds"].append(second)
        result = resume_details(data)
        self.assertEqual(result["按不同单号统计"], {"已取齐": 2, "无权": 1})
        self.assertEqual(result["逐行"][0], {"原序号": 1, "状态": "无权"})
        self.assertEqual(result["续查"], [])

    def test_malformed_index_and_changed_scope_stop(self):
        data = task("a", "A")
        for index in (1, 3, True):
            step = reply(detail("a"), detail("A"))
            step["responses"][0]["items"][0]["index"] = index
            with self.assertRaises(ValueError):
                resume_details({**data, "rounds": [step]})
        for key in SCOPE:
            step = {**reply(detail("a"), detail("A")), "scope": {**SCOPE, key: "other"}}
            with self.assertRaises(ValueError):
                resume_details({**data, "rounds": [step]})
        for access in ("HEADER", "SUMMARY", "DENIED"):
            with self.assertRaises(ValueError):
                prepare({**data["query"], "batch": {**CAP, "access": access}})

    def test_list_header_only_does_not_grant_detail(self):
        data = sample("wms-batch-query/references/list-check.md", 2)
        part = data["pages"][0]
        part.update(access="HEADER", canViewDetail=False)
        hit = match_list(data)["逐行"][0]
        self.assertEqual(hit["状态"], "已定位")
        self.assertTrue(hit["仅单头"])
        part.update(coverage=dict(complete=False))
        self.assertFalse(match_list(data)["清单取齐"])
        part["items"][0]["access"] = "DENIED"
        with self.assertRaises(ValueError):
            match_list(data)

    def test_strict_json_cli(self):
        examples = {"wms-warehouse-stats/scripts/summarize.py": sample("wms-warehouse-stats/references/chart-input.md"),
                    "wms-batch-query/scripts/resume_details.py": task("01"),
                    "wms-batch-query/scripts/match_list.py": sample("wms-batch-query/references/list-check.md", 2)}
        examples["wms-batch-query/scripts/match_list.py"]["pages"][0]["access"] = "DETAIL"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            for script, data in examples.items():
                run = [sys.executable, "-B", "-X", "utf8", str(SKILLS / script), str(path)]
                text = json.dumps(data)
                path.write_text(text, encoding="utf8")
                self.assertEqual(subprocess.run(run, capture_output=True).returncode, 0)
                if '"access": "DETAIL"' in text:
                    text = text.replace('"access": "DETAIL"', '"access":"DENIED","access":"DETAIL"')
                else:
                    text = '{"access":"DENIED","access":"DETAIL",' + text[1:]
                path.write_text(text, encoding="utf8")
                self.assertNotEqual(subprocess.run(run, capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
