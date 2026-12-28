"""Resolve one calendar expression against a verified project business day (inclusive)."""
import calendar
import json
import re
import sys
from datetime import date, timedelta

DAY = timedelta(days=1)
ALIASES = {"今儿": "今天", "今日": "今天", "昨儿": "昨天", "昨日": "昨天", "前儿": "前天",
           "今儿个": "今天", "昨儿个": "昨天", "前儿个": "前天",
           "这个月": "本月", "这月": "本月", "上个月": "上月", "上个月底": "上月末", "上月底": "上月末",
           "这周": "本周", "这星期": "本周", "上星期": "上周", "这礼拜": "本周", "上礼拜": "上周",
           "这个星期": "本周", "上个星期": "上周", "这个礼拜": "本周", "上个礼拜": "上周",
           "这个季度": "本季度", "这季度": "本季度", "上个季度": "上季度"}
ALIASES_RE = re.compile("|".join(sorted(ALIASES, key=len, reverse=True)))
# Each side is a calendar expression, never an arbitrary employee sentence.
COMPARE = {"今天比昨天": ("今天", "昨天"), "昨天比前天": ("昨天", "前天"),
           "上周比上上周": ("上周", "上上周"), "上月比上上月": ("上月", "上上月"),
           "上季度比上上季度": ("上季度", "上上季度"), "去年比前年": ("去年", "前年")}
DIGITS = "一二三四五六七八九"
COUNT = r"[1-9][0-9]{0,2}|[一二两三四五六七八九十]{1,3}"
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


def compare(current, previous):
    def length(window):
        return date.fromisoformat(window["end"]) - date.fromisoformat(window["start"])
    return {**current, "baseline": previous, "sameDays": length(current) == length(previous)}


def count(word):
    n = int(word) if word.isascii() else NUMBERS.get(word)
    if not n:
        raise ValueError(ASK)
    return n


def period(expression, business_date):
    today = date.fromisoformat(business_date)
    if today.isoformat() != business_date:
        raise ValueError(ASK)
    term = expression.strip().rstrip("？?。").removesuffix("呢").strip()
    term = ALIASES_RE.sub(lambda match: ALIASES[match.group()], term)
    term = re.sub(r"^([^比跟和对较]+)(?:跟|和|较|对比?)([^比跟和对较]+)比?$", r"\1比\2", term)
    if term in COMPARE:
        current, prior = COMPARE[term]
        return compare(period(current, business_date), period(prior, business_date))
    rolling = re.fullmatch(rf"((?:最近|近|过去)({COUNT})(天|周))比前({COUNT})\3", term)
    if rolling:
        if count(rolling[2]) != count(rolling[4]):
            raise ValueError(ASK)
        current = period(rolling[1], business_date)
        first = date.fromisoformat(current["start"])
        return compare(current, span(first - (today - first + DAY), first - DAY))
    week = today - DAY * today.weekday()
    month = today.replace(day=1)
    quarter = month.replace(month=1 + ((today.month - 1) // 3) * 3)
    year = month.replace(month=1)
    if term in ("今天", "昨天", "前天"):
        day = today - DAY * ("今天", "昨天", "前天").index(term)
        return span(day, day)
    if term == "上月末":
        return span(month - DAY, month - DAY)
    if term in ("上周", "上上周"):
        n = 1 if term == "上周" else 2
        start = week - timedelta(weeks=n)
        return span(start, start + 6 * DAY)
    current = {"本周": week, "本月": month, "本季度": quarter, "今年": year}
    if term == "本周比上周同期":
        return compare(span(week, today), span(week - 7 * DAY, today - 7 * DAY))
    offsets = {"本月比上月同期": 1, "本季度比上季度同期": 3, "本月比去年同期": 12,
               "本季度比去年同期": 12, "今年比去年同期": 12}
    if term in offsets:
        first = current[term.split("比", 1)[0]]
        delta = -offsets[term]
        return compare(span(first, today), span(shift(first, delta), shift(today, delta)))
    if term in current:
        return span(current[term], today)
    previous = {"上月": (month, 1), "上上月": (shift(month, -1), 1),
                "上季度": (quarter, 3), "上上季度": (shift(quarter, -3), 3),
                "去年": (year, 12), "前年": (shift(year, -12), 12)}
    if term in previous:
        first, months = previous[term]
        return span(shift(first, -months), first - DAY)
    match = re.fullmatch(rf"(?:最近|近|过去|上)({COUNT})个?(完整|自然)?(天|周|月)", term)
    if match:
        word, full, unit = match.groups()
        n = count(word)
        if term.startswith("上") and not full:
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
