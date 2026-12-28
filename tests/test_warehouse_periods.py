"""Inclusive calendar ranges anchored in the project, never the machine date."""
import calendar
import runpy
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "experts" / "guthon-warehouse-assistant"
period = runpy.run_path(str(ROOT / "skills/wms-work-planning/scripts/periods.py"))["period"]


class Periods(unittest.TestCase):
    def test_colloquial_dates_and_mixed_numbers(self):
        for term, normalized in (
            ("昨儿个", "昨天"), ("昨儿呢。", "昨天"), ("前儿个", "前天"),
            ("上礼拜", "上周"), ("上星期", "上周"), ("这星期", "本周"), ("这礼拜", "本周"),
            ("上个月底", "上月末"), ("本月较上月同期", "本月比上月同期"),
            ("近7天比前七天", "近七天比前七天"), ("近两周跟前2周比", "近两周比前两周"),
            ("今儿个比昨儿个", "今天比昨天"),
        ):
            with self.subTest(term=term):
                self.assertEqual(period(term, "2024-03-31"), period(normalized, "2024-03-31"))
        for term in ("近7天比前六天", "近两周比前2天", "近七七天比前七七天", "昨儿个，不对今天", "上礼拜的晚班"):
            with self.subTest(term=term), self.assertRaises(ValueError):
                period(term, "2024-03-31")

    def test_employee_followups_and_boundaries(self):
        for label, start, end in [
            ("昨天呢？", "2025-12-31", "2025-12-31"), ("前儿", "2025-12-30", "2025-12-30"),
            ("这周", "2025-12-29", "2026-01-01"), ("近7天", "2025-12-26", "2026-01-01"),
            ("上周", "2025-12-22", "2025-12-28"), ("上上个月", "2025-11-01", "2025-11-30"),
            ("近三个月", "2025-10-02", "2026-01-01"), ("最近三个完整月", "2025-10-01", "2025-12-31"),
            ("上季度", "2025-10-01", "2025-12-31"), ("本季度", "2026-01-01", "2026-01-01"),
            ("上两个完整周", "2025-12-15", "2025-12-28"), ("去年", "2025-01-01", "2025-12-31")]:
            self.assertEqual(period(label, "2026-01-01"), dict(start=start, end=end), label)

    def test_no_false_equal_periods(self):
        for lhs, rhs in (("这周呢?", "本周"), ("近十四天", "近14天"), ("过去二十天","过去20天"),
                         ("这个月比上个月同期", "本月比上月同期")):
            self.assertEqual(period(lhs, "2024-02-29"), period(rhs, "2024-02-29"))
        a = period("本月比上月同期","2024-03-31")
        self.assertFalse(a["sameDays"])
        self.assertEqual(a["baseline"], dict(start="2024-02-01", end="2024-02-29"))
        self.assertEqual(period("近一个月", "2024-03-31")["start"], "2024-03-01")
        self.assertTrue(period("本周比上周同期", "2024-04-01")["sameDays"])
        self.assertFalse(period("今年比去年同期", "2024-10-01")["sameDays"])

    def test_whole_month_and_week_ranges(self):
        day = date(2023, 1, 1)
        while day < date(2027, 1, 1):
            a = period("上个月", day.isoformat())
            end = date.fromisoformat(a["end"])
            self.assertEqual(end + timedelta(days=1), day.replace(day=1))
            self.assertEqual(a["start"], end.replace(day=1).isoformat())
            self.assertEqual(end.day, calendar.monthrange(end.year, end.month)[1])
            b = period("近两周", day.isoformat())
            self.assertEqual(date.fromisoformat(b["start"]) + timedelta(days=13), day)
            day += timedelta(days=1)

    def test_colloquial_comparisons(self):
        for label, start, end, prior, cutoff in (
            ("今天对比昨天", "2026-01-01", "2026-01-01", "2025-12-31", "2025-12-31"),
            ("今儿比昨儿", "2026-01-01", "2026-01-01", "2025-12-31", "2025-12-31"),
            ("昨天跟前天比呢？", "2025-12-31", "2025-12-31", "2025-12-30", "2025-12-30"),
            ("这周比上周同期", "2025-12-29", "2026-01-01", "2025-12-22", "2025-12-25"),
            ("上周比上上周", "2025-12-22", "2025-12-28", "2025-12-15", "2025-12-21"),
            ("上个月和上上个月比", "2025-12-01", "2025-12-31", "2025-11-01", "2025-11-30"),
            ("上季度比上上季度", "2025-10-01", "2025-12-31", "2025-07-01", "2025-09-30"),
            ("近7天比前7天", "2025-12-26", "2026-01-01", "2025-12-19", "2025-12-25"),
            ("最近两周跟前两周比", "2025-12-19", "2026-01-01", "2025-12-05", "2025-12-18"),
        ):
            with self.subTest(label=label):
                x = period(label, "2026-01-01")
                self.assertEqual((x["start"], x["end"]), (start, end))
                self.assertEqual(x["baseline"], dict(start=prior, end=cutoff))
        for ambiguous in ("上个夜班比前班", "近7天比前6天", "近三个月比前三个月",
                          "这周比上周", "去年同期", "昨天比前天，改成今天", "今年和去年整年"):
            with self.subTest(ambiguous=ambiguous), self.assertRaises(ValueError):
                period(ambiguous, "2026-01-01")

    def test_no_guessing_shifts_or_compound_inputs(self):
        for term in ("前段时间","上个班","昨天到今天", "近0天","上三天","今天别查，昨天呢","上个结算月"):
            with self.assertRaises(ValueError):
                period(term, "2025-12-31")
        with self.assertRaises(ValueError):
            period("昨日", "2025-02-29")
