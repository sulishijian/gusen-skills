"""Answer a question from one authorized timeline, without exporting a chart."""
import argparse
import json
from calendar import monthrange
from decimal import Decimal, ROUND_HALF_UP, localcontext
from pathlib import Path

from aggregate import aggregate, calendar_date, load_report, periods


def number(value):
    text = format(Decimal(value), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def overview(labels, values):
    if None in values:
        return {"缺数期间": [label for label, value in zip(labels, values) if value is None]}
    with localcontext() as ctx:
        ctx.prec = 64
        total = number(sum(values))
    if not any(values):
        return {"合计": total, "全期为零": True}
    peak = max(values)
    return {"合计": total, "峰值": number(peak),
            "最高期": [label for label, value in zip(labels, values) if value == peak]}


def comparison_ranges(report, comparison):
    """Only use complete buckets. A partial month needs day-level evidence."""
    if not isinstance(comparison, dict) or set(comparison) != {"previous", "current"}:
        raise ValueError("请提供上期及本期的完整日期范围")
    buckets = list(periods(calendar_date(report["start"]), calendar_date(report["end"]), report["grain"]))
    starts = {a: i for i, (a, _) in enumerate(buckets)}
    ends = {b: i + 1 for i, (_, b) in enumerate(buckets)}
    ranges = []
    for key in ("previous", "current"):
        pair = comparison[key]
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("每个对比期间都须给出起止日")
        a, b = map(calendar_date, pair)
        if a not in starts or b not in ends or a > b:
            raise ValueError("对比期间未对齐原始周期，请核实范围或改用日数据")
        ranges.append((a, b, slice(starts[a], ends[b])))
    (a, b, previous), (c, d, current) = ranges
    if b >= c:
        raise ValueError("上期必须早于本期，不得重叠")

    def full_months(first, last):
        if first.day == 1 and last.day == monthrange(last.year, last.month)[1]:
            return (last.year - first.year) * 12 + last.month - first.month + 1
        return 0

    def matching_cutoff():
        # Allow e.g. Feb 1–28 vs Mar 1–30, never arbitrary unequal partial ranges.
        offset = (c.year - a.year) * 12 + c.month - a.month
        if report["grain"] != "day" or a.day != 1 or c.day != 1 or offset not in (1, 3, 12):
            return False
        if offset == 3 and (c.month - 1) % 3:
            return False
        if offset == 12 and (c.year != d.year or (
                c.month != 1 and c.month != d.month and ((c.month - 1) % 3 or d.month - c.month > 2))):
            return False
        shift = (d.year - b.year) * 12 + d.month - b.month
        return shift == offset and b.day == min(d.day, monthrange(b.year, b.month)[1])

    if ((b - a) != (d - c) and not (full_months(a, b) and full_months(a, b) == full_months(c, d))
            and not matching_cutoff()):
        raise ValueError("请核对同期截点，或比较相同天数或相同数量的完整自然月")
    return previous, current


def changes(labels, values, previous, current):
    with localcontext() as ctx:
        ctx.prec = 96
        out = {}
        for title, span in (("上期", previous), ("本期", current)):
            selected = values[span]
            if None in selected:
                out[title + "缺数期间"] = [k for k, v in zip(labels[span], selected) if v is None]
            else:
                out[title] = number(sum(selected))
        if "上期" in out and "本期" in out:
            start, end = Decimal(out["上期"]), Decimal(out["本期"])
            out["增减"] = number(end - start)
            if start > 0:
                rate = ((end - start) * 100 / start).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                out["变化率"] = (number(rate) if rate else "0") + "%"
            else:
                out["说明"] = "基期为零，不计算变化率" if not start else "基期为负，只报增减量"
    return out


def timelines(report):
    """Validate the entire source once before restricting totals to the requested windows."""
    if not isinstance(report, dict) or "points" in report or ("rows" in report) == ("trendPages" in report):
        raise ValueError("请提供单一的趋势页或授权行来源")
    data = dict(report)
    comparison = data.pop("comparison", None)
    panels = aggregate(data)
    slices = comparison_ranges(data, comparison) if "comparison" in report else None
    return panels, slices


def length_note(comparison):
    lengths = []
    for key in ("previous", "current"):
        start, end = map(calendar_date, comparison[key])
        lengths.append((end - start).days + 1)
    if lengths[0] != lengths[1]:
        return f"上期 {lengths[0]} 天，本期 {lengths[1]} 天，按各期实际天数比较"


def summarize(report):
    panels, slices = timelines(report)
    results = []
    for panel in panels:
        labels = panel["labels"]
        for group, values in panel["series"].items():
            answer = changes(labels, values, *slices) if slices else overview(labels, values)
            results.append({"业务": group, "单位": panel["unit"], **answer})
    output = {"分组": results}
    if report.get("dateBasis") == "SYSTEM_DATE":
        output["日期口径"] = "系统日期"
    if slices:
        output["对比期间"] = report["comparison"]
        note = length_note(report["comparison"])
        if note:
            output["期间说明"] = note
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    try:
        report = load_report(parser.parse_args().input)
        result = summarize(report)
    except (OSError, KeyError, AttributeError, TypeError, ValueError, ArithmeticError):
        parser.error("请核对当前权限、日期口径、筛选、单位、分页及对比范围")
    print(json.dumps(result, ensure_ascii=False))
