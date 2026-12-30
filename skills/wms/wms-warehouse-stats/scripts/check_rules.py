"""Warehouse checks on pre-authorized, normalized, single-scope net rows only."""
import re
from collections import defaultdict
from decimal import Context, Decimal, ROUND_HALF_UP, localcontext

from aggregate import amount, mass_power, validate_unit

SOURCES = {"01": ("pickup",), "04": ("stock",), "05": ("inbound", "outbound"),
           "10": ("pickup", "dispatch")}
POLICIES = {
    "01": {"qtyLimit", "weightLimit", "qtyUnit", "weightUnit"},
    "04": {"ageDays", "ageOp"},
    "05": {"qtyTolerance", "weightTolerance", "poundQtyTolerance",
           "poundWeightTolerance", "qtyUnit", "weightUnit"},
    "10": {"overPercent"},
}
MEASURES = ("qty", "weight")


def _number(value):
    # Decimal accepts underscores, infinities and some non-ASCII input. Reject them here.
    if (type(value) not in (int, str, Decimal, float)
            or (type(value) is int and value.bit_length() > 120)):
        raise ValueError("数值无效")
    raw = str(value)
    if len(raw) > 128 or not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", raw):
        raise ValueError("数值无效")
    result = amount(raw)
    if result < 0:
        raise ValueError("须先核清负数及冲销")
    return result


def _days(value):
    days = _number(value)
    if days != days.to_integral() or days > 99999999:
        raise ValueError("天数无效")
    return days


def _plain(value):
    if not value:
        return "0"
    out = format(value, "f")
    return out.rstrip("0").rstrip(".") if "." in out else out


def _measure(row, key, kind, target):
    unit = row.get(key + "Unit", row.get(kind + "Unit"))
    for label in (unit, target):
        validate_unit(label, "quantity" if kind == "qty" else "weight")
    value = _number(row.get(key))
    if unit == target:
        return value
    if kind == "qty":
        raise ValueError("不同数量单位不合并")
    return value.scaleb(mass_power(unit) - mass_power(target))


def _entry(row, metric, status, reason, **evidence):
    out = {k: row[k] for k in ("bill", "rowKey") if k in row}
    out.update(metric=metric, status=status, reason=reason)
    out.update({k: _plain(v) if isinstance(v, Decimal) else v for k, v in evidence.items()})
    return out


def _orders(rows, policy):
    groups = defaultdict(list)
    for row in rows:
        groups[row["bill"]].append(row)
    limited = [k for k in MEASURES if k + "Limit" in policy]
    for bill, lines in groups.items():
        key = {"bill": bill}
        requested = limited or [k for k in MEASURES if any(k in x for x in lines)]
        if not requested:
            yield _entry(key, "row", "pending", "缺少可汇总的提单件重")
        for metric in requested:
            unit = metric + "Unit"
            target = policy.get(unit) if limited else policy.get(unit, lines[0].get(unit))
            try:
                total = sum(_measure(x, metric, metric, target) for x in lines)
                if not limited:
                    yield _entry(key, metric, "fact", "提单合计，未指定上限", unit=target, actual=total)
                    continue
                threshold = _number(policy[metric + "Limit"])
            except ValueError:
                yield _entry(key, metric, "pending", "提单件重、上限或单位待核")
                continue
            if total > threshold:
                yield _entry(key, metric, "suspect", "提单超过单笔上限", unit=target,
                             actual=total, standard=threshold, delta=total - threshold)


def _stock(row, policy):
    balances = {}
    for kind in MEASURES:
        try:
            balances[kind] = _measure(row, kind, kind, row.get(kind + "Unit"))
        except ValueError:
            continue
    if not any(balances.values()):
        if len(balances) != len(MEASURES):
            yield _entry(row, "ageDays", "pending", "实物余量未核全")
        return
    try:
        age, threshold = _days(row.get("ageDays")), _days(policy.get("ageDays"))
        op = policy.get("ageOp")
        if age < 1 or op not in ("gte", "gt"):
            raise ValueError
    except ValueError:
        yield _entry(row, "ageDays", "pending", "在库天数、阈值或比较口径待核")
        return
    if age > threshold or (op == "gte" and age == threshold):
        reason = "库龄达到或超过指定天数" if op == "gte" else "库龄超过指定天数"
        units = {k + "Unit": row[k + "Unit"] for k in balances}
        yield _entry(row, "ageDays", "suspect", reason, unit="天", actual=age,
                     standard=threshold, delta=age - threshold, **balances, **units)


def _differences(row, source, policy):
    # Both native pages skip scale differences when the scale weight is absent or zero.
    pairs = []
    if source == "inbound":
        for kind in MEASURES:
            key = "expected" + kind.title()
            if key in row or kind + "Tolerance" in policy:
                pairs.append((kind, kind, key, kind))
    try:
        weighed = row.get("poundWeight") is not None and _number(row["poundWeight"]) > 0
    except ValueError:
        yield _entry(row, "poundWeight", "pending", "磅重待核")
    else:
        if weighed:
            for kind in MEASURES:
                key = "pound" + kind.title()
                if key in row or key + "Tolerance" in policy:
                    pairs.append((key, key, kind, kind))
        elif not pairs or "poundQtyTolerance" in policy or "poundWeightTolerance" in policy:
            yield _entry(row, "poundWeight", "pending", "缺少可比的应实记录或有效磅重")
    for metric, actual_key, standard_key, kind in pairs:
        tolerance_key = metric + "Tolerance"
        has_tolerance = tolerance_key in policy
        unit = (policy if has_tolerance else row).get(kind + "Unit")
        try:
            actual = _measure(row, actual_key, kind, unit)
            expected = _measure(row, standard_key, kind, unit)
            tolerance = _number(policy[tolerance_key]) if has_tolerance else None
        except ValueError:
            yield _entry(row, metric, "pending", "应实值、磅单、容差或单位待核")
            continue
        delta = actual - expected
        if not delta:
            continue
        values = dict(unit=unit, actual=actual, standard=expected, delta=delta)
        if has_tolerance:
            values["tolerance"] = tolerance
        is_scale = metric.startswith("pound")
        label = "磅差" if is_scale else "应实差"
        if not is_scale and row.get("complete") is not True:
            yield _entry(row, metric, "fact", "来源未确认完结，仅展示应实差", **values)
        elif not has_tolerance:
            yield _entry(row, metric, "fact", label + "未核定容差", **values)
        elif abs(delta) > tolerance:
            yield _entry(row, metric, "suspect", label + "超过容差，待核凭据", **values)


def _excess(row, source, policy):
    # Each actual is cumulative, after reversals, on the same effective source line.
    for kind in MEASURES:
        unit = row.get(kind + "Unit")
        try:
            planned = _measure(row, kind, kind, unit)
            actual = _measure(row, "actual" + kind.title(), kind, unit)
        except ValueError:
            yield _entry(row, kind, "pending", "安排量、累计实绩或单位待核")
            continue
        delta = actual - planned
        values = dict(unit=unit, actual=actual, standard=planned, delta=delta)
        if not planned:
            yield _entry(row, kind, "pending", "计划量为零，不计算比例", **values)
            continue
        if delta <= 0:
            continue
        if (source == "dispatch" and kind == "weight" and row.get("overApplicable") is True
                and "overPercent" in policy):
            try:
                percent = _number(policy["overPercent"])
            except ValueError:
                yield _entry(row, kind, "pending", "发货容差比例待核", **values)
                continue
            # Both sides of the native comparison are fractions rounded to 4 places.
            ratio = round(delta / planned, 4)
            values.update(ratioPercent=ratio * 100, tolerance=percent)
            if ratio > round(percent / 100, 4):
                yield _entry(row, kind, "suspect", "实提超出发货重量容差",
                             beyondTolerance=delta - planned * percent / 100, **values)
            else:
                yield _entry(row, kind, "fact", "实提超过安排但未超容差", **values)
        else:
            label = "出库超过提单量" if source == "pickup" else "实提超过安排量"
            yield _entry(row, kind, "fact", label + "，仅列正差", **values)


def evaluate(code, source, rows, policy):
    """Check one previously scoped source. Findings are never confirmed incidents.

    The caller verifies access, coverage, stable keys, units and business status
    before mapping. Missing metric-specific units on a secondary measure mean that
    the caller has explicitly checked it shares the base measure's unit.
    """
    if (not isinstance(code, str) or source not in SOURCES.get(code, ())
            or not isinstance(policy, dict) or set(policy) - POLICIES[code]
            or not isinstance(rows, list)):
        raise ValueError("检查项目、来源或规则配置不符")
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("缺少有效明细")
        keys = [row.get("rowKey")]
        if source != "stock" or "bill" in row:
            keys.append(row.get("bill"))
        if any(not isinstance(k, str) or not k.strip() or k != k.strip() for k in keys):
            raise ValueError("单据或行标识不完整")
        identity = tuple(keys)
        if identity in seen:
            raise ValueError("明细标识重复，须先核实")
        seen.add(identity)
    with localcontext(Context(prec=128, rounding=ROUND_HALF_UP)):
        if code == "01":
            return list(_orders(rows, policy))
        output = []
        for row in rows:
            if code == "04":
                output.extend(_stock(row, policy))
            elif code == "05":
                output.extend(_differences(row, source, policy))
            else:
                output.extend(_excess(row, source, policy))
        return output
