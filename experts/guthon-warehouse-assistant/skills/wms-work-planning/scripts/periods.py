"""Resolve one calendar expression against a verified project business day (inclusive)."""
import calendar
import json
import re
import sys
from datetime import date, timedelta

DAY = timedelta(days=1)
WORDS = {"今儿": "今天", "今日": "今天", "昨儿": "昨天", "昨日": "昨天",
         "前儿": "前天", "这周": "本周", "这个月": "本月", "上个月": "上月",
         "上上个月": "上上月", "这季度": "本季度", "上个季度": "上季度",
         "本月对上月同期": "本月比上月同期", "这月": "本月"}
DIGITS = "一二三四五六七八九"
NUMBERS = {word: i for i, word in enumerate(DIGITS, 1)}
NUMBERS["两"] = 2
for tens, prefix in enumerate(["", *DIGITS[1:]], 1):
    for ones, suffix in enumerate(["", *DIGITS]):
        NUMBERS[prefix + "十" + suffix] = tens * 10 + ones
ASK = "想看从哪天到哪天？"


def shift(d, months):
    year, idx = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(year, idx + 1, min(d.day, calendar.monthrange(year, idx + 1)[1]))


def span(a, b):
    if a > b:
        raise ValueError(ASK)
    return {"start": a.isoformat(), "end": b.isoformat()}


def period(expression, business_date):
    today = date.fromisoformat(business_date)
    if today.isoformat() != business_date:
        raise ValueError(ASK)
    term = expression.strip().rstrip("？?").removesuffix("呢").strip()
    term = term.replace("这个月比", "本月比").replace("上个月同期", "上月同期")
    term = WORDS.get(term, term)
    week = today - DAY * today.weekday()
    month = today.replace(day=1)
    quarter = month.replace(month=1 + ((today.month - 1) // 3) * 3)
    year = month.replace(month=1)
    if term in ("今天", "昨天", "前天"):
        day = today - DAY * ("今天", "昨天", "前天").index(term)
        return span(day, day)
    if term == "上月末":
        return span(month - DAY, month - DAY)
    if term in ("本周", "上周", "上上周"):
        n = ("本周", "上周", "上上周").index(term)
        start = week - timedelta(weeks=n)
        return span(start, start + 6 * DAY if n else today)
    if term in ("本月比上月同期", "本周比上周同期", "本月比去年同期", "今年比去年同期"):
        first = week if term.startswith("本周") else year if term.startswith("今年") else month
        offset = -12 if "去年" in term else -1
        if term.startswith("本周"):
            prior_start, prior_end = first - 7 * DAY, today - 7 * DAY
        else:
            prior_start, prior_end = shift(first, offset), shift(today, offset)
        return {**span(first, today), "baseline": span(prior_start, prior_end),
                "sameDays": today - first == prior_end - prior_start}
    current = {"本月": month, "本季度": quarter, "今年": year}
    if term in current:
        return span(current[term], today)
    previous = {"上月": (month, 1), "上上月": (shift(month, -1), 1),
                "上季度": (quarter, 3), "去年": (year, 12)}
    if term in previous:
        first, months = previous[term]
        return span(shift(first, -months), first - DAY)
    match = re.fullmatch(r"(?:最近|近|过去|上)([1-9][0-9]{0,2}|[一二两三四五六七八九十]{1,3})个?(完整|自然)?(天|周|月)", term)
    if match:
        word, full, unit = match.groups()
        n = int(word) if word.isascii() else NUMBERS.get(word)
        if not n or (term.startswith("上") and not full):
            raise ValueError(ASK)
        if full:
            end = {"月": month, "周": week, "天": today}[unit]
            start = shift(end, -n) if unit == "月" else end - DAY * n * (7 if unit == "周" else 1)
            return span(start, end - DAY)
        if unit == "月":
            return span(shift(today, -n) + DAY, today)
        return span(today - DAY * (n * (7 if unit == "周" else 1) - 1), today)
    raise ValueError(ASK)


if __name__ == "__main__":
    try:
        _, business_day, term = sys.argv
        print(json.dumps(period(term, business_day), ensure_ascii=False))
    except (ValueError, OverflowError):
        sys.exit(ASK)
