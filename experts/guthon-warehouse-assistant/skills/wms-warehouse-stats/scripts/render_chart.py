"""Create self-contained HTML from a single series or normalized warehouse rows."""
import argparse
import json
import math
import re
from decimal import Decimal
from html import escape
from pathlib import Path

from aggregate import aggregate


def single_series(report):
    points = report["points"]
    if not isinstance(points, list) or not points:
        raise ValueError("请提供至少一个分组")
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2 or not isinstance(point[0], str):
            raise ValueError("分组需要文本标签和数值")
    labels, values = zip(*points)
    return {"unit": report["unit"], "labels": labels, "series": {report["unit"]: values}}


def date_ticks(labels, grain, centers):
    """Sample only axis text. The plot and table keep every period."""
    cross_year = labels[0][:4] != labels[-1][-10:-6]
    marks = []
    wide_limit = 5 if cross_year else 7
    for css, limit in (("wide", wide_limit), ("narrow", 3)):
        count = min(limit, len(labels))
        if len(labels) == count + 1:
            count -= 1
        marks.append(f'<g class="{css}">')
        for k in range(count):
            i = round(k * (len(labels) - 1) / max(1, count - 1))
            label = labels[i]
            if grain == "month":
                short = label[:7]
            elif count == 1:
                short = label
            else:
                short = label[:10] if cross_year else label[5:10]
            anchor = "middle"
            if len(labels) > 4:
                if i == 0:
                    anchor = "start"
                elif i == len(labels) - 1:
                    anchor = "end"
            marks.append(f'<text x="{centers[i]}%" y="0" text-anchor="{anchor}">'
                         f'<title>{escape(label)}</title>{escape(short)}</text>')
        marks.append('</g>')
    return "".join(marks)


def draw(panel, kind, grain=None):
    unit, labels, series = panel["unit"], panel["labels"], panel["series"]
    values = [v for group in series.values() for v in group if v is not None]
    if any(type(v) not in (int, float, Decimal) or not math.isfinite(float(v)) for v in values):
        raise ValueError("数值须为有限数或 null")
    low, high = float(min([0, *values])), float(max([0, *values]))
    ticks = 4
    if low == high:
        high = 1
    if unit == "张" and low == 0:
        ticks = min(4, max(1, math.ceil(high)))
        high = math.ceil(high / ticks) * ticks
    left = max(40, 9 * max(len(f"{v:g}") for v in (low, high)) + 12)
    slot = 100 / len(labels)
    centers = [(i + 0.5) * slot for i in range(len(labels))]
    min_slot = 13 * len(series) + 6 if kind == "bar" else 2.4
    calendar = grain or all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", label) for label in labels)
    if not calendar:
        min_slot = max(min_slot, 14 * max(map(len, labels)) + 12)
    min_width = max(228, min_slot * len(labels))

    def y(value):
        return 232 - 204 * (float(value) - low) / (high - low)

    svg, legend = [], []
    for i in range(ticks + 1):
        tick = low + (high - low) * i / ticks
        pos = y(tick)
        svg.append(f'<line x1="0" y1="{pos}" x2="100%" y2="{pos}" stroke="#dae3ea"/>'
                   f'<text x="-8" y="{pos+4}" text-anchor="end">{tick:g}</text>')
    gapped = (group for group, points in series.items() if None in points)
    missing_groups = {group: i for i, group in enumerate(gapped)}
    axis_y = 256 + 13 * len(missing_groups)
    if calendar:
        svg.append(f'<g transform="translate(0,{axis_y})">{date_ticks(labels, grain, centers)}</g>')
    else:
        for x, label in zip(centers, labels):
            svg.append(f'<text x="{x}%" y="{axis_y}" text-anchor="middle">{escape(label)}</text>')

    for index, (group, points) in enumerate(series.items()):
        color = f"hsl({(206 + index * 137) % 360},65%,36%)"
        legend.append(f'<span><b style="color:{color}">●</b> {escape(group)}</span>')
        previous = None
        bar_width = slot * 0.8 / len(series)
        for x, label, value in zip(centers, labels, points):
            if kind == "bar":
                x += (index - (len(series) - 1) / 2) * bar_width
            caption = f"{escape(group)} · {escape(label)}"
            if value is None:
                previous = None
                lane = 242 + 13 * missing_groups[group]
                gap_width = bar_width if kind == "bar" else slot
                svg.append(f'<rect x="{x-gap_width/2}%" y="{lane}" '
                           f'width="{gap_width}%" height="5" '
                           f'fill="{color}"><title>{caption} · 缺数</title></rect>')
                continue
            pos = y(value)
            tip = f"<title>{caption} · {value} {escape(unit)}</title>"
            if kind == "bar":
                if value == 0:
                    svg.append(f'<text x="{x}%" y="{pos-5}" text-anchor="middle" fill="{color}">{tip}0</text>')
                else:
                    svg.append(f'<rect x="{x-bar_width*0.45}%" y="{min(pos,y(0))}" width="{bar_width*0.9}%" '
                               f'height="{abs(pos-y(0))}" fill="{color}">{tip}</rect>')
            else:
                if previous is not None:
                    px, py = previous
                    svg.append(f'<line x1="{px}%" y1="{py}" x2="{x}%" y2="{pos}" stroke="{color}" stroke-width="2"/>')
                fill = "white" if value == 0 else color
                radius = 2 if len(labels) > 40 else 3.5
                svg.append(f'<circle cx="{x}%" cy="{pos}" r="{radius}" fill="{fill}" stroke="{color}">{tip}</circle>')
                previous = x, pos

    headers = "".join(f"<th>{escape(group)}</th>" for group in series)
    rows = []
    for label, entries in zip(labels, zip(*series.values())):
        cells = "".join(f"<td>{v}</td>" if v is not None else '<td class="gap">缺数</td>' for v in entries)
        rows.append(f"<tr><th>{escape(label)}</th>{cells}</tr>")
    if grain:
        totals = "".join(f"<td>{sum(v)}</td>" if None not in v else '<td class="gap">缺数</td>'
                         for v in series.values())
        rows.append(f'<tr class="total"><th>期间合计</th>{totals}</tr>')
    notes = []
    if grain == "week":
        notes.append("横轴为每期起始日")
    if kind == "line" and 0 in values:
        notes.append("空心点表示 0")
    if missing_groups:
        notes.append("图底色带表示对应业务缺数")
    caption = f'<p>{" · ".join(notes)}</p>' if notes else ""
    return (f'<h2>单位　{escape(unit)}</h2><div>{"".join(legend)}</div>{caption}<section>'
            f'<div style="margin:0 16px 0 {left}px;min-width:{min_width}px">'
            f'<svg xmlns="http://www.w3.org/2000/svg" width="100%" height="{axis_y+15}" role="img" '
            f'aria-label="{escape(unit)}分组图">{"".join(svg)}</svg></div></section>'
            f'<section><table><tr><th>分组</th>{headers}</tr>{"".join(rows)}</table></section>')


def render(report):
    if report["kind"] not in ("bar", "line") or len({"rows", "points", "trendPages"} & report.keys()) != 1:
        raise ValueError("请选择 bar 或 line，提供 rows、points 或 trendPages 其中一种")
    by_date = "points" not in report
    panels = aggregate(report) if by_date else [single_series(report)]
    charts = "".join(draw(panel, report["kind"], report["grain"] if by_date else None) for panel in panels)
    missing = any(None in group for panel in panels for group in panel["series"].values())
    note = '<p class="gap">部分覆盖，缺数见下表。缺数期间不计为零。</p>' if missing else ""
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{escape(report["title"])}</title>'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<style>body{font:16px system-ui;margin:1.5rem auto;max-width:1120px;padding:0 16px;color:#182a39}'
            'section{overflow-x:auto}svg{display:block;overflow:visible}p{line-height:1.55;color:#456}'
            'table{border-collapse:collapse;min-width:100%;font-variant-numeric:tabular-nums}'
            'h1{font-size:1.6rem}h2{font-size:1.1rem;margin-top:2em}.narrow{display:none}'
            'th,td{padding:.5rem .9rem;border-bottom:1px solid #ddd;white-space:nowrap;text-align:right}'
            'th:first-child{text-align:left}svg text{font:13px system-ui}span{margin-right:1em}'
            '.gap{color:#9c4209}.total{font-weight:bold;background:#edf4fa}'
            '@media(max-width:720px){.wide{display:none}.narrow{display:inline}svg text{font-size:11px}'
            'body{padding:0 10px;font-size:14px}th,td{padding:.5rem}}'
            '</style>'
            f'<h1>{escape(report["title"])}</h1><p>{escape(report["scope"])}</p>{note}{charts}</html>')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        chart = render(json.loads(args.input.read_text(encoding="utf-8-sig"), parse_float=Decimal))
    except (KeyError, ValueError, TypeError, OverflowError) as error:
        parser.error(f"统计输入有误，请核对字段、范围和口径。{error}")
    with args.output.open("x", encoding="utf-8") as output:
        output.write(chart)
