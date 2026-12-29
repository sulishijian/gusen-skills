"""Offline employee follow-ups with fictitious orders, warehouses and amounts."""
import sys
import unittest
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "experts" / "guthon-warehouse-assistant" / "skills"
sys.path[:0] = [str(SKILLS / skill / "scripts") for skill in ("wms-work-planning", "wms-warehouse-stats")]

from periods import period
from summarize import summarize


class AnalyticsQuestions(unittest.TestCase):
    def test_busiest_day_depends_on_metric(self):
        # “哪天单子最多？那按吨算呢？”同一份明细按单头和按重量得到不同峰值。
        data = [
            ("2025-03-01", "A", "A1", "1.1", "吨"),
            ("2025-03-01", "A", "A2", "800", "千克"),
            ("2025-03-02", "B", "B1", "250", "kg"),
            ("2025-03-02", "C", "C1", "0.35", "吨"),
        ]
        base = dict(start="2025-03-01", end="2025-03-02", groups=["入库"], grain="day",
                    warehouseCode="010", ownerCode="X", gaps=[])
        headers, items = [], []
        for day, head, detail, weight, unit in data:
            keys = dict(date=day, group="入库", WAREHOUSE_CODE="010", COMPANY_CODE="X")
            headers.append(dict(keys, id=head))
            items.append(dict(keys, id=detail, unit=unit, value=weight))

        bills = summarize(dict(base, rows=headers, metric="bills"))["分组"][0]
        self.assertEqual((bills["合计"], bills["最高期"], bills["峰值"]), ("3", ["2025-03-02"], "2"))
        request = dict(base, rows=items, metric="weight", targetUnit="吨")
        weight = summarize(request)["分组"][0]
        self.assertEqual((weight["合计"], weight["最高期"], weight["峰值"]), ("2.5", ["2025-03-01"], "1.9"))

        # “换另一个客户呢？”或调岗后不能复用上一问的原行。
        for change in (dict(ownerCode="Y"), dict(warehouseCode="10"), dict(access="summary"),
                       dict(permissions=dict(hiddenFields=["COMPANY_CODE"]))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                summarize({**request, **change})

    def test_month_followup_compares_like_for_like_and_preserves_gaps(self):
        # “这月比上月同期呢？跟去年比呢？”不把两段之间的业务算进基期。
        rows = [dict(group="实提", date=day, unit=unit, value=value, id=f"R{i}")
                for i, (day, value, unit) in enumerate([
                    ("2024-03-02", "0.8", "吨"), ("2025-02-10", "5", "吨"),
                    ("2025-03-01", "300", "公斤"), ("2025-03-02", "0.9", "吨")])]

        def compare(expression, gaps):
            span = period(expression, "2025-03-02")
            prev = span["baseline"]
            comparison = dict(previous=[prev["start"], prev["end"]], current=[span["start"], span["end"]])
            args = dict(start=prev["start"], end=span["end"], comparison=comparison, grain="day",
                        groups=["实提"], metric="weight", targetUnit="吨", gaps=gaps,
                        rows=[r for r in rows if r["date"] >= prev["start"]])
            return summarize(args)["分组"][0]

        month = compare("这个月比上个月同期", [])
        self.assertEqual((month["上期"], month["增减"]), ("0", "1.2"))
        self.assertNotIn("变化率", month)
        year = compare("本月比去年同期", [])
        self.assertEqual((year["上期"], year["增减"], year["变化率"]), ("0.8", "0.4", "50%"))
        gap = dict(start="2025-03-01", end="2025-03-01", unit="公斤")
        incomplete = compare("本月比去年同期", [gap])
        self.assertEqual(incomplete["本期缺数期间"], ["2025-03-01"])
        self.assertTrue({"增减", "变化率", "本期"}.isdisjoint(incomplete))

    def test_customer_changes_reconcile_with_total_even_for_identical_names(self):
        # “实提比昨天少了多少？哪家的变化最大？”客户编码不能合并前导零。
        yesterday, today = "2025-04-02", "2025-04-03"
        base = dict(start=yesterday, end=today, grain="day", metric="weight", targetUnit="吨",
                    groups=["实提"], gaps=[], comparison=dict(previous=[yesterday] * 2, current=[today] * 2))
        items = [
            dict(id=f"L{i}", date=day, group="实提", unit=unit, value=weight,
                 COMPANY_CODE=code, COMPANY_NAME="同名示例")
            for i, (code, day, unit, weight) in enumerate([
                ("07", yesterday, "吨", "8"), ("07", today, "kg", "1500"),
                ("7", yesterday, "公斤", "500"), ("7", today, "吨", "1.5")])]
        all_owners = summarize(dict(base, rows=items))["分组"][0]
        self.assertEqual(all_owners["增减"], "-5.5")
        changes = {}
        for code in ("07", "7"):
            own = [row for row in items if row["COMPANY_CODE"] == code]
            changes[code] = summarize(dict(base, rows=own, ownerCode=code))["分组"][0]["增减"]
        self.assertEqual(changes, {"07": "-6.5", "7": "1"})
