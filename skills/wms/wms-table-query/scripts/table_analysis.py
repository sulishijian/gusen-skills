"""Pure table analysis. Call only on authorized, rectangular data from this request."""

import math
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext


_ALIASES = {
    "bill": "单号 单据号 单据编号 业务单号 本单号 预报单号 入库预报单号 入库单号 出库单号 收货单号 发货单号 提单号 billCode billNo",
    "date": "日期 业务日期 单据日期 制单日期 开单日期 预报日期 入库日期 出库日期 businessDate billDate",
    "warehouse": "库点 仓库 库名 仓库名称 库点名称 warehouseName",
    "owner": "货主 货主名称 货权单位 ownerName",
    "billType": "单种 单据类型 单据种类 单据名称 业务类型",
    "line": "行号 明细行号 明细号 明细编号 明细ID lineId detailId",
    "quantity": "数量 件数 合计数量 总数量 总件数 预报数量 预报件数 入库数量 出库数量 实收数量 实收件数 实提数量 实提件数 库存量 库存数量 库存件数 qty "
                "数量合计 件数合计 合计件数 整单数量 整单件数 单头数量 单头件数 明细数量 明细件数 行数量 行件数",
    "quantityUnit": "数量单位 件数单位 计数单位 库存量单位 库存数量单位 库存单位 qtyUnit",
    "weight": "重量 总重 总重量 合计重量 净重 吨数 预报重量 实收重量 实提重量 入库重量 出库重量 库存重量 "
              "重量合计 整单重量 整单总重 单头重量 单头总重 明细重量 行重量",
    "weightUnit": "重量单位 计重单位 库存重量单位",
    "org": "机构 所属机构 机构名称",
    "project": "项目 项目名称",
    "status": "单据状态 状态",
}
_METRICS = ("bills", "quantity", "weight")
_LABEL = {"bills": "单号", "quantity": "数量", "weight": "重量"}
_WEIGHT = {"吨": 0, "t": 0, "公吨": 0, "千克": 3, "公斤": 3, "kg": 3, "克": 6, "g": 6}
_SUMMARY = re.compile(r"^(?:本页|本组|本期|当日)?(?:小计|合计|总计|汇总)[:：]?$")
_AMOUNT = re.compile(r"([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)([A-Za-z\u4e00-\u9fff]{1,6})?")
_SUFFIX = re.compile(r"(?:\(([^()]+)\)|（([^（）]+)）|\[([^\[\]]+)\]|/([^/]+))$")


def _text(value):
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        if abs(value) >= 10 ** 15 or not math.isfinite(value):
            return ""  # Excel numbers at this precision are not safe identifiers.
        if value == int(value):
            return str(int(value))
    return str(value).strip()


def _date(value):
    if isinstance(value, date):
        return value.isoformat()[:10]
    s = _text(value).replace("/", "-").replace("年", "-").replace("月", "-").replace("日", "")
    match = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})([ T].*)?", s)
    try:
        if match:
            day = date(*map(int, match.groups()[:3])).isoformat()
            if match[4]:
                datetime.fromisoformat(day + match[4])
            return day
        if re.fullmatch(r"\d{8}", s):
            return datetime.strptime(s, "%Y%m%d").date().isoformat()
    except ValueError:
        pass
    return None


def _range(opts, first, last):
    if first not in opts and last not in opts:
        return None, None
    a, b = opts.get(first), opts.get(last)
    if not all(isinstance(v, str) and _date(v) == v for v in (a, b)) or a > b:
        raise ValueError("请核对起止日，按 YYYY-MM-DD 传入完整日期范围")
    return a, b


def _header(header):
    label = re.sub(r"[\s_]", "", header).lower()
    suffix = _SUFFIX.search(label)
    if suffix:
        return label[:suffix.start()], next(u for u in suffix.groups() if u)
    return label, "吨" if label == "吨数" else ""


def _columns(headers, opts):
    if not headers or not all(isinstance(h, str) and h.strip() for h in headers):
        raise ValueError("需要非空表头")
    positions = {h: i for i, h in enumerate(headers)}
    if len(positions) != len(headers):
        raise ValueError("表头重名，请先明确列名")
    explicit = opts.get("columns", {})
    if not isinstance(explicit, dict) or set(explicit) - _ALIASES.keys():
        raise ValueError("字段映射有未识别项")
    labels = [_header(h)[0] for h in headers]
    indices = {}
    for name, aliases in _ALIASES.items():
        if name in explicit:
            col = explicit[name]
            if not isinstance(col, str) or col not in positions:
                raise ValueError("请核对映射的原始表头")
            indices[name] = positions[col]
        else:
            names = {name.lower(), *aliases.lower().split()}
            candidates = [i for i, label in enumerate(labels) if label in names]
            if len(candidates) == 1:
                indices[name] = candidates[0]
            elif candidates and name in ("billType", "line"):
                raise ValueError("单种或行号有多个候选，请明确对应列")
    if len(indices) != len(set(indices.values())):
        raise ValueError("同一列不能同时充当多个字段")
    filters = opts.get("filters", {})
    if not isinstance(filters, dict):
        raise ValueError("筛选条件应为字段与完整值")
    tests = {}
    for field, value in filters.items():
        index = indices.get(field) if field in _ALIASES else positions.get(field)
        if (index is None or not isinstance(value, str) or not value.strip()
                or index in tests or field in positions and index != positions[field]):
            if index is None:
                human = {"billType": "单据类型", "owner": "货主", "warehouse": "库点",
                         "org": "机构", "project": "项目", "status": "状态"}.get(field, "筛选")
                raise ValueError(human + "列缺失或不唯一，请核对原始表头")
            raise ValueError("筛选列重名或值不明确，不能放宽范围")
        tests[index] = value.strip()
    return indices, tests


def _measure(value, units, metric, fallback):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            return None
    else:
        if len(_text(value)) > 96:
            return None
        match = _AMOUNT.fullmatch(re.sub(r"\s+(?=[A-Za-z\u4e00-\u9fff])", "", _text(value)))
        if not match:
            return None
        number = Decimal(match[1].replace(",", ""))
        units.append(match[2])
    if not number.is_finite() or number.adjusted() > 24 or number.as_tuple().exponent < -18:
        return None
    units = {u.strip().lower() for u in units if u and u.strip()}
    if not units and fallback:
        units.add(fallback)
    if not units:
        return None
    if metric == "weight":
        scales = {_WEIGHT.get(unit) for unit in units}
        if len(scales) != 1 or None in scales:
            return None
        return "吨", number.scaleb(-scales.pop())
    if len(units) != 1:
        return None
    unit = units.pop()
    if unit in _WEIGHT or not re.fullmatch(r"[a-z\u4e00-\u9fff]{1,6}", unit):
        return None
    return unit, number


def _number(decimal):
    text = format(decimal, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _lookup(records, codes, uncertain, numeric_ids):
    if (not isinstance(codes, list) or not codes or
            not all(isinstance(c, str) and 0 < len(c.strip()) <= 256 and c.isprintable() for c in codes)):
        raise ValueError("核号清单须为非空的单号文本列表")
    counts = Counter(bill for bill, _, _, _, _ in records)
    first, items = {}, []
    for index, raw in enumerate(codes, 1):
        code = raw.strip()
        lost_zero = code.startswith("0") and (code.lstrip("0") or "0") in numeric_ids
        status = "matched" if counts[code] else (
            "unverified" if "" in counts or "" in uncertain or code in uncertain or lost_zero else "not_found")
        item = {"code": code, "status": status, "rows": counts[code] if status != "unverified" else None}
        if code in first:
            item["duplicateOf"] = first[code]
        else:
            first[code] = index
        items.append(item)
    return items


def _amount_grain(label, grain):
    """A repeated head total and a detail amount can coexist in one export."""
    if label.startswith(("明细", "行", "本行", "line", "detail")):
        return "line" if grain == "line" else None
    if (label.startswith(("单头", "整单", "全单", "单据总", "合计", "总", "billtotal",
                          "headertotal", "documenttotal", "total"))
            or label.endswith(("合计", "总计", "总重量", "总重", "总数量", "总件数"))):
        return "head"
    return grain


def _totals(records, grains, metrics, warn):
    """Billing keys are independent of row keys. Never multiply an amount by count."""
    result = dict.fromkeys(metrics)
    if not records:
        return result
    heads = Counter((kind, bill) for bill, kind, _, _, _ in records)
    unkeyed = any(not bill or kind is None for kind, bill in heads)
    if "bills" in metrics:
        if unkeyed:
            warn("单号或单种缺失、列有歧义，无法确定张数")
        else:
            result["bills"] = len(heads)
    for metric in metrics:
        if metric == "bills":
            continue
        grain = grains.get(metric)
        seen, sums = {}, defaultdict(Decimal)
        first_lines = {}
        for index, (bill, kind, line, _, values) in enumerate(records):
            pair = values.get(metric)
            if pair is None:
                warn(_LABEL[metric] + "有缺值、列不明或单位缺失冲突")
                break
            head = (kind, bill)
            if grain in ("bill", "head"):
                if unkeyed:
                    warn("按单头汇总需要完整的单号和单种")
                    break
                # A guessed bill grain cannot collapse distinct detail rows, even
                # when every value is equal after unit conversion.
                if grain == "bill" and line is not None and heads[head] > 1:
                    if not line or first_lines.setdefault(head, line) != line:
                        warn("同一单有多个或缺失行号，请核实" + _LABEL[metric] + "是每行数值还是整单合计")
                        break
                key = head
            elif line and bill and kind is not None:
                key = head + (line,)
            elif (line is not None and heads[head] > 1) or (not grain and (unkeyed or heads[head] > 1)):
                warn("需核对单头或明细口径及明细行号")
                break
            else:
                key = index
            if key in seen:
                if seen[key] != pair:
                    warn("同一条记录的" + _LABEL[metric] + "有冲突")
                    break
                continue
            seen[key] = pair
            unit, amount = pair
            sums[unit] += amount
            if len(sums) > 64:
                warn("数量单位种类异常，请核对对应列")
                break
        else:
            result[metric] = {unit: _number(amount) for unit, amount in sorted(sums.items())}
    return result


def _peak(series):
    top = max(Decimal(value) for _, value in series)
    return {"value": next(v for _, v in series if Decimal(v) == top),
            "dates": [day for day, value in series if Decimal(value) == top]}


def _peaks(daily, totals):
    peaks = {}
    for metric, total in totals.items():
        if total is None or not daily or any(row[metric] is None for row in daily):
            continue
        if metric == "bills":
            peaks[metric] = _peak([(row["date"], row[metric]) for row in daily])
        else:
            by_unit = defaultdict(list)
            for row in daily:
                for unit, value in row[metric].items():
                    by_unit[unit].append((row["date"], value))
            peaks[metric] = {unit: _peak(series) for unit, series in by_unit.items()}
    return peaks


def _difference(current, base):
    delta = Decimal(current) - Decimal(base)
    pct = None
    if Decimal(base) > 0:
        pct = _number((delta * 100 / Decimal(base)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return {"difference": _number(delta), "percent": pct}


def _change(current, base):
    result = {}
    for key, value in current.items():
        previous = base[key]
        if value is None or previous is None:
            result[key] = None
        elif key == "bills":
            result[key] = _difference(value, previous)
        else:
            result[key] = {u: _difference(value[u], previous[u]) for u in value if u in previous}
    return result


def _stats(records, period, metrics, daily, grains, uncertain, conflict, warn):
    result = {"start": period[0], "end": period[1], "rows": len(records)}
    totals = _totals(records, grains, metrics, warn)
    if not records:
        warn("表内该期间没有可核实的匹配记录，不能认定业务量为零")
    if uncertain:
        result["verifiedSubtotal"] = totals
        totals = dict.fromkeys(metrics)
    result["totals"] = totals
    if not daily:
        return result
    by_day = defaultdict(list)
    for row in records:
        by_day[row[3]].append(row)
    if None in by_day or conflict:
        warn("业务日期缺失或相互矛盾，无法逐日统计")
        result.update(daily=[], peaks={})
        return result
    days = [{"date": day, **_totals(group, grains, metrics, warn)}
            for day, group in sorted(by_day.items())]
    result["daily"] = days
    result["peaks"] = _peaks(days, totals)
    return result


def _calculate(headers, rows, options):
    cols, tests = _columns(headers, options)
    action = options.get("action")
    current = _range(options, "start", "end")
    previous = _range(options, "compareStart", "compareEnd")
    daily = options.get("daily", False)
    grain = options.get("grain")
    if action not in ("lookup", "stats") or grain not in (None, "bill", "line") or type(daily) is not bool:
        raise ValueError("请核对查单、统计、行口径和按天选项")
    if previous[0] and (action != "stats" or not current[0] or previous[1] >= current[0]):
        raise ValueError("请核对本期和上期，上期需早于本期且不重叠")
    if current[0] and "date" not in cols:
        raise ValueError("日期列缺失或不唯一，不能扩大查询范围")
    if action == "lookup" and "bill" not in cols:
        raise ValueError("请明确需核对的本单号列")
    if action == "stats" and "codes" in options:
        raise ValueError("统计不能默默忽略指定的单号清单")
    metrics = options.get("metrics", list(_METRICS)) if action == "stats" else []
    if action == "stats" and (not isinstance(metrics, list) or not metrics or
                              any(m not in _METRICS for m in metrics) or len(set(metrics)) != len(metrics)):
        raise ValueError("请核对张数、数量、重量指标")
    amounts, grains = {}, {}
    for metric in metrics:
        if metric != "bills" and metric in cols:
            unit = metric + "Unit"
            default = options.get(unit, "")
            if not isinstance(default, str):
                raise ValueError("统一单位必须为表格明确给出的文字")
            label, header_unit = _header(headers[cols[metric]])
            grains[metric] = _amount_grain(label, grain)
            fallback = "件" if label.endswith("件数") and unit not in cols else ""
            amounts[metric] = (header_unit, default, fallback)
    result = {"scope": "table", "filters": {headers[i]: v for i, v in tests.items()}, "issues": []}

    def warn(message):
        if message not in result["issues"]:
            result["issues"].append(message)

    periods = [current] + ([previous] if previous[0] else [])
    records = [[] for _ in periods]
    uncertain = [set() for _ in periods]
    numeric_ids = set()
    first_dates, split_heads, ambiguous_days = {}, set(), set()
    head_dates = grain == "bill" or "head" in grains.values()
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != len(headers):
            raise ValueError("表格行与表头列数不一致")
        if all(v is None or isinstance(v, str) and not v.strip() for v in row):
            continue
        raw_bill = row[cols["bill"]] if "bill" in cols else None
        bill = _text(raw_bill)
        line = _text(row[cols["line"]]) if "line" in cols else None
        if (_SUMMARY.fullmatch(bill) or _SUMMARY.fullmatch(line or "")
                or not bill and _SUMMARY.fullmatch(_text(row[0]))):
            if action == "lookup" and bill:
                uncertain[0].add(bill)
            continue
        matches = [(_text(row[index]), required) for index, required in tests.items()]
        if any(actual and actual != required for actual, required in matches):
            continue
        day = _date(row[cols["date"]]) if "date" in cols and (current[0] or daily) else None
        selection = [n for n, (a, b) in enumerate(periods) if not a or not day or a <= day <= b]
        kind = (_text(row[cols["billType"]]) or None) if "billType" in cols else ""
        if action == "stats" and (head_dates or line) and day and bill and all(a for a, _ in matches):
            # A repeated bill total or line dated twice must not create two peaks.
            head = (kind, bill)
            period = selection[0] if selection else None
            key = head if head_dates else head + (line,)
            old_day, old_period = first_dates.setdefault(key, (day, period))
            if old_period != period:
                split_heads.add(head)
            elif old_day != day:
                ambiguous_days.add(period)
        if not selection:
            continue
        if action == "lookup" and isinstance(raw_bill, (int, float)) and bill:
            numeric_ids.add(bill)
        if (current[0] and not day) or any(not actual for actual, _ in matches):
            for n in selection:
                uncertain[n].add(bill)
            warn("部分行缺少筛选值或有效日期，仅可核实已匹配部分")
            continue
        values = {}
        for metric, (header_unit, default, fallback) in amounts.items():
            unit = metric + "Unit"
            supplied = _text(row[cols[unit]]) if unit in cols else ""
            values[metric] = _measure(row[cols[metric]], [header_unit, default, supplied], metric, fallback)
        records[selection[0]].append((bill, kind, line, day, values))

    if action == "lookup":
        result.update(start=current[0], end=current[1],
                      items=_lookup(records[0], options.get("codes"), uncertain[0], numeric_ids))
        if any(item["status"] == "unverified" for item in result["items"]):
            warn("缺少完整单号或筛选值，未核实项不能判定为表内未见")
    else:
        for i, period in enumerate(periods):
            period_rows = records[i]
            if split_heads:
                period_rows = [r for r in period_rows if (r[1], r[0]) not in split_heads]
                if len(period_rows) != len(records[i]):
                    uncertain[i].add("")
                    warn("同一单头日期跨期冲突，排除冲突单据后仅报已核实小计")
            result[("current", "comparison")[i]] = _stats(
                period_rows, period, metrics, daily, grains, uncertain[i], i in ambiguous_days, warn)
        if previous[0]:
            result["change"] = _change(result["current"]["totals"], result["comparison"]["totals"])
    return result


def analyze(headers: list, rows: list, options: dict) -> dict:
    """Return only file-scoped evidence. Never infer system state or grant access."""
    if not (isinstance(headers, (list, tuple)) and isinstance(rows, (list, tuple))
            and isinstance(options, dict)):
        raise ValueError("需要本轮表格、数据行及核对条件")
    with localcontext() as ctx:
        ctx.prec = 96
        return _calculate(headers, rows, options)
