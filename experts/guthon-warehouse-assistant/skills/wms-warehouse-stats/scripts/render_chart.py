"""Create self-contained HTML from a single series or normalized warehouse rows."""
import argparse
import math
import re
from decimal import Decimal
from html import escape
from pathlib import Path

from aggregate import (amount, calendar_date, check_pages, check_source, load_report,
                       report_scope, source_fields, validate_unit)
from summarize import changes, length_note, overview, timelines


def single_series(report):
    points = report["points"]
    if not isinstance(points, list) or not points:
        raise ValueError("请提供至少一个分组")
    if "targetUnit" in report or report.get("gaps"):
        raise ValueError("已有分组须按原单位展示，缺数位置传 null")
    unit = report["unit"]
    validate_unit(unit, report.get("metric"))
    scope = report_scope(report)
    evidence = dict(fields=source_fields(report, scope), identity={})
    check_source(report, **evidence)
    check_pages(report, len(points), scope, evidence)
    seen = set()
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2 or not isinstance(point[0], str):
            raise ValueError("分组需要文本标签和数值")
        label, value = point
        if not label or label.strip() != label or label.casefold() in seen:
            raise ValueError("分组名称为空或重复")
        seen.add(label.casefold())
        if value is not None:
            if type(value) not in (int, float, Decimal):
                raise ValueError("分组数值必须为数字或 null")
            number = amount(value)
            if unit == "张" and number < 0 or unit in ("张", "卷") and number != number.to_integral_value():
                raise ValueError("请核对张数或整卷数量")
    labels, values = zip(*points)
    if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", label) for label in labels):
        dates = [calendar_date(label) for label in labels]
        if (dates != sorted(dates)
                or "startDate" in scope and dates[0] < calendar_date(scope["startDate"])
                or "endDate" in scope and dates[-1] > calendar_date(scope["endDate"])):
            raise ValueError("日期分组未升序或超出已核实的期间")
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
    highlights = list(panel.get("notes", []))
    if grain:
        totals = []
        for group, entries in series.items():
            summary = overview(labels, entries)
            if "缺数期间" in summary:
                text = f'有 {len(summary["缺数期间"])} 期缺数，暂不计算合计和峰值'
                totals.append('<td class="gap">缺数</td>')
            else:
                totals.append(f'<td>{summary["合计"]}</td>')
                text = f'合计 {summary["合计"]} {unit}'
                if "最高期" in summary and len(labels) > 1:
                    dates = summary["最高期"]
                    when = "、".join(dates[:2]) + (f" 等 {len(dates)} 期" if len(dates) > 2 else "")
                    text += f' · {when}{"并列" if len(dates) > 1 else ""}最高，{summary["峰值"]} {unit}'
            highlights.append(f'<li><strong>{escape(group)}</strong>　{escape(text)}</li>')
        rows.append(f'<tr class="total"><th>期间合计</th>{"".join(totals)}</tr>')
    summary_html = f'<ul>{"".join(highlights)}</ul>' if highlights else ""
    notes = []
    if grain == "week":
        notes.append("横轴为每期起始日")
    if kind == "line" and 0 in values:
        notes.append("空心点表示 0")
    if missing_groups:
        notes.append("图底色带表示对应业务缺数")
    caption = f'<p>{" · ".join(notes)}</p>' if notes else ""
    return (f'<h2>单位　{escape(unit)}</h2>{summary_html}<div>{"".join(legend)}</div>{caption}<section>'
            f'<div style="margin:0 16px 0 {left}px;min-width:{min_width}px">'
            f'<svg xmlns="http://www.w3.org/2000/svg" width="100%" height="{axis_y+15}" role="img" '
            f'aria-label="{escape(unit)}分组图">{"".join(svg)}</svg></div></section>'
            f'<section><table><tr><th>分组</th>{headers}</tr>{"".join(rows)}</table></section>')


def check_export(item, selected=None):
    if (not isinstance(item, dict) or any(item.get(k, True) is not True for k in ("canExport", "exportAllowed"))
            or item.get("exportDenied", False) is not False):
        raise ValueError("当前范围未获准导出")
    for key in ("rows", "trendPages", "pages", "items", "sourcePages", "analyzePages", "gaps"):
        for child in item.get(key, []):
            if key == "rows" and selected is not None and isinstance(child, dict) and child.get("METRIC") != selected:
                continue
            check_export(child, item.get("metric") if key == "analyzePages" else None)
    for key in ("coverage", "pagination", "permissions"):
        if key in item:
            check_export(item[key])
    if isinstance(item.get("scope"), dict):
        check_export(item["scope"])


def comparison_panel(panel, slices, windows):
    """Never plot or include intermediate dates in either of the two totals."""
    labels = []
    for key in ("previous", "current"):
        start, end = windows[key]
        labels.append(start if start == end else f"{start} 至 {end}")
    series, notes = {}, []
    for group, values in panel["series"].items():
        result = changes(panel["labels"], values, *slices)
        series[group] = [Decimal(result[k]) if k in result else None for k in ("上期", "本期")]
        if "增减" in result:
            delta = Decimal(result["增减"])
            text = "持平"
            if delta:
                action = "增加" if delta > 0 else "减少"
                text = f"{action} {delta.copy_abs()} {panel['unit']}"
            if "变化率" in result:
                text += f'，变化率 {result["变化率"]}'
            if "说明" in result:
                text += "，" + result["说明"]
        else:
            text = "数据不全，暂不计算增减"
        notes.append(f"<li><strong>{escape(group)}</strong>　{escape(text)}</li>")
    return {"unit": panel["unit"], "labels": labels, "series": series, "notes": notes}


def render(report):
    check_export(report)
    if not isinstance(report.get("permissions", {}), dict):
        raise ValueError("请核实当前导出权限")
    if not any(src.get(key) is True for src in (report, report.get("permissions", {}))
               for key in ("canExport", "exportAllowed")):
        raise ValueError("须先核实当前范围的导出权限")
    if report["kind"] not in ("bar", "line") or len({"rows", "points", "trendPages", "analyzePages"} & report.keys()) != 1:
        raise ValueError("请选择 bar 或 line，并提供唯一的获准统计来源")
    grain = None
    intro = ""
    if "points" in report:
        if "comparison" in report:
            raise ValueError("对比需要带日期口径的统计来源")
        panels = [single_series(report)]
    else:
        panels, slices = timelines(report)
        if slices:
            windows = report["comparison"]
            panels = [comparison_panel(panel, slices, windows) for panel in panels]
            intro = "<p>" + escape(length_note(windows) or "按上期、本期顺序显示") + "</p>"
        else:
            grain = report["grain"]
    if report.get("dateBasis") == "SYSTEM_DATE":
        intro = "<p>按系统日期统计</p>" + intro
    charts = intro + "".join(draw(panel, report["kind"], grain) for panel in panels)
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
            'ul{padding:.7rem 1rem;list-style:none;background:#edf4fa;border-left:4px solid #1962a0}'
            'li{line-height:1.8;overflow-wrap:anywhere}'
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
        chart = render(load_report(args.input))
    except (KeyError, AttributeError, ValueError, TypeError, ArithmeticError, OSError):
        parser.error("统计输入有误，请核对权限、字段、范围和口径")
    with args.output.open("x", encoding="utf-8") as output:
        output.write(chart)
