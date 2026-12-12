"""Aggregate only normalized, already authorized warehouse rows. No network access."""
from bisect import bisect_left
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation


def calendar_date(value):
    day = date.fromisoformat(value)
    if day.isoformat() != value:
        raise ValueError("请按 YYYY-MM-DD 提供业务日期")
    return day


def periods(start, end, grain):
    if start > end or grain not in ("day", "week", "month"):
        raise ValueError("请核对起止日期和统计粒度 day / week / month")
    first = start
    while first <= end:
        if grain == "week":
            last = first + timedelta(days=min(6 - first.weekday(), (end - first).days))
        elif grain == "month":
            last = min(end, first.replace(day=monthrange(first.year, first.month)[1]))
        else:
            last = first
        yield first, last
        if last == end:
            break
        first = last + timedelta(days=1)


def aggregate(report):
    """Group source rows by business, original unit and clipped calendar period."""
    start, end = calendar_date(report["start"]), calendar_date(report["end"])
    groups, metric, gaps = report["groups"], report["metric"], report["gaps"]
    if not isinstance(groups, list) or not groups or not all(
            isinstance(group, str) and group.strip() for group in groups):
        raise ValueError("groups 应列出本次统计的业务类型")
    known = set(groups)
    if len(known) != len(groups) or metric not in ("bills", "quantity", "weight"):
        raise ValueError("业务类型不能重复，指标仅支持 bills / quantity / weight")
    if not isinstance(gaps, list) or not isinstance(report["rows"], list):
        raise ValueError("rows 和 gaps 都须为数组")
    buckets = list(periods(start, end, report["grain"]))
    labels = [str(a) if a == b else f"{a} 至 {b}" for a, b in buckets]
    ends = [last for _, last in buckets]
    # Exact day labels are already validated in-range ISO dates. Reuse them
    # for dense daily reports instead of parsing both ends of every gap.
    dates = dict(zip(labels, ends)) if report["grain"] == "day" else {}
    totals = defaultdict(dict)
    seen = {}
    units = {"张"} if metric == "bills" else set()
    for row in report["rows"]:
        day = dates.get(row["date"]) or calendar_date(row["date"])
        group, key = row["group"], row["id"]
        if group not in known or not start <= day <= end:
            raise ValueError("数据超出已确认的业务类型或期间，请先核实筛选")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("缺少稳定的单头或明细唯一标识")
        unit, value = "张", Decimal(1)
        if metric != "bills":
            unit = row["unit"]
            if not isinstance(unit, str) or not unit.strip() or unit != unit.strip():
                raise ValueError("件重统计必须保留明确的原单位")
            try:
                value = Decimal(str(row["value"]))
            except InvalidOperation as error:
                raise ValueError("缺失或无效的数量、重量不能当作零") from error
            if not value.is_finite():
                raise ValueError("数量和重量必须是有限数")
        signature = day, group, unit, value
        if key in seen:
            if seen[key] != signature:
                raise ValueError("相同标识的日期、业务、单位或数值冲突，请核对后重新统计")
            continue
        seen[key] = signature
        units.add(unit)
        daily = totals[unit, group]
        daily[day] = daily.get(day, 0) + value

    if not units:
        raise ValueError("没有可核实单位的件重记录，请按实际查询范围报告空结果或缺数")
    # None denotes the whole dimension. Find each inclusive gap's clipped buckets
    # once, and keep only the farthest stop per start and scope.
    missing = defaultdict(dict)
    for gap in gaps:
        a = dates.get(gap["start"]) or calendar_date(gap["start"])
        b = dates.get(gap["end"]) or calendar_date(gap["end"])
        if not start <= a <= b <= end or ("group" in gap and gap["group"] not in known):
            raise ValueError("缺数期间或业务类型超出本次统计范围")
        if "unit" in gap and gap["unit"] not in units:
            raise ValueError("缺数单位未出现在本次统计中，请核对原单位")
        spans = missing[gap.get("unit"), gap.get("group")]
        first, stop = bisect_left(ends, a), bisect_left(ends, b) + 1
        spans[first] = max(stop, spans.get(first, 0))
    ranges = {scope: sorted(spans.items()) for scope, spans in missing.items()}

    panels = []
    for unit in sorted(units):
        series = {}
        for group in groups:
            points = [0] * len(labels)
            for scope in ((None, None), (unit, None), (None, group), (unit, group)):
                covered = 0
                for first, stop in ranges.get(scope, ()):
                    if stop > covered:
                        first = max(first, covered)
                        points[first:stop] = [None] * (stop - first)
                        covered = stop
            # Preserve daily Decimal addition order even for unsorted input rows.
            for day, amount in sorted(totals.get((unit, group), {}).items()):
                i = bisect_left(ends, day)
                if points[i] is not None:
                    points[i] += amount
            series[group] = points
        panels.append({"unit": unit, "labels": labels, "series": series})
    return panels
