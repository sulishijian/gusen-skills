"""Aggregate only normalized, already authorized warehouse rows. No network access."""
import json
from bisect import bisect_left
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, localcontext


SCOPE_COLUMNS = {"warehouseCode": "WAREHOUSE_CODE", "orgCode": "ORG_CODE"}
IDENTITY = {"project", "connection", "account", "org", "member", "department", "role", "epoch",
            "permissionVersion"}


def source_fields(report):
    """Every tuple describes one required field and its equivalent source names."""
    scope = [(key, name) for key, name in SCOPE_COLUMNS.items() if key in report]
    if "points" in report:
        return scope + [("points", "value"), ("unit",)]
    if "trendPages" in report:
        return scope + [("PERIOD_START",), ("PERIOD_END",), ("BILL_COUNT",)]
    fields = scope + [("group", "BILL_TYPE_CODE"), ("date", report.get("dateBasis", "BILL_DATE"))]
    metric = report["metric"]
    if metric == "bills":
        return fields + [("id", "BILL_CODE")]
    quantity = metric == "quantity"
    return fields + [("id", "DETAIL_ID"), ("unit", "PARTSNAME_NUMUNIT" if quantity else "PARTSNAME_WEIGHTUNIT"),
                     ("value", metric, "GOODS_NUM" if quantity else "GOODS_WEIGHT")]


def check_fields(layer, fields):
    for key in ("visibleFields", "hiddenFields"):
        if key not in layer:
            continue
        names = layer[key]
        if not isinstance(names, list) or any(not isinstance(v, str) or not v or v != v.strip() for v in names):
            raise ValueError("统计字段权限格式不明")
        actual = {v.casefold() for v in names}
        for aliases in fields:
            found = any(v.casefold() in actual for v in aliases)
            if found != (key == "visibleFields"):
                raise ValueError("本次统计所需字段不可见")


def load_report(path):
    def unique(pairs):
        item = dict(pairs)
        if len(item) != len(pairs):
            raise ValueError("统计输入存在重复字段")
        return item
    return json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal, object_pairs_hook=unique)


def access(item):
    return str(item.get("access", "detail")).strip().lower()


def check_source(item, *, detail=False, row=False, raw=False, fields=(), identity=None):
    """An explicit denial always wins over cached values or a nominal OK."""
    if not isinstance(item, dict):
        raise ValueError("请核对统计数据来源")
    flags = ("success", "allowed", "authorized", "canView", "permitted", "queryable", "complete", "verified",
             "scopeVerified", "filtersVerified", "canViewSummary")
    if detail:
        flags += ("canViewDetail", "detailAllowed", "detailVisible")
    if raw and (access(item) == "summary" or item.get("summaryOnly", False) is not False
                or item.get("canViewHeader", True) is not True):
        raise ValueError("仅有汇总权限时不能使用原始行")
    status = str(item.get("status", "OK")).strip().upper()
    code = str(item.get("code", "OK")).strip().upper()
    coverage = item.get("coverage", {})
    if (any(item.get(k, True) is not True for k in flags)
            or (detail and item.get("detailHidden", False) is not False)
            or any(item.get(k, False) is not False for k in ("scopeIncomplete", "revoked", "expired"))
            or any(item.get(k) for k in ("error", "denied", "partial", "truncated", "unavailableTypes", "missingPages"))
            or code not in ("OK", "SUCCESS")
            or (not row and status not in ("OK", "SUCCESS"))
            or status in ("FAILED", "ERROR", "PARTIAL", "DENIED", "FORBIDDEN", "UNAUTHORIZED",
                          "E_PERMISSION_DENIED", "PERMISSION_DENIED", "401", "403", "无权限", "无权", "权限不足",
                          "E_REPORT_SCOPE", "REPORT_SCOPE_UNAVAILABLE", "REVOKED", "EXPIRED")
            or access(item) not in (("detail",) if detail else ("detail", "summary", "header"))
            or not isinstance(coverage, dict) or coverage.get("complete", True) is not True
            or coverage.get("partial") or coverage.get("unavailableTypes")
            or ("queriedTypes" in coverage and (type(coverage["queriedTypes"]) is not int
                                                or coverage["queriedTypes"] < 1
                                                or type(coverage.get("visibleTypes")) is not int))
            or coverage.get("queriedTypes") != coverage.get("visibleTypes")):
        raise ValueError("当前统计权限、返回状态或覆盖未核实，不能用旧结果计算")
    check_fields(item, fields)
    if identity is None:
        identity = {}
    for key in IDENTITY.intersection(item):
        value = item[key]
        if (not isinstance(value, str) or not value or value.strip() != value
                or identity.setdefault(key, value) != value):
            raise ValueError("当前项目、账号或授权范围已变化，请重新核实")
    for key in ("coverage", "permissions", "pagination", "scope"):
        if key == "scope" and isinstance(item.get(key), str):
            continue  # Display label, never evidence of current permissions.
        if key in item:
            check_source(item[key], detail=detail, raw=raw, fields=fields, identity=identity)


def _scope_filters(report):
    if "orgCode" in report and "warehouseCode" not in report:
        raise ValueError("机构编码须和仓库编码同时使用")
    filters = {key: report[key] for key in SCOPE_COLUMNS if key in report}
    if any(not isinstance(v, str) or not v or v.strip() != v for v in filters.values()):
        raise ValueError("须提供完整的仓库和机构编码")
    return filters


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


def _trend_counts(pages, expected, basis, positions, evidence):
    """Accept one complete, ordered set of sparse TREND pages for one bill type."""
    if not isinstance(pages, list) or not pages:
        raise ValueError("缺少趋势页，无法确认未返回的期间是否为零")
    counts = [0] * len(positions)
    signature, previous, seen = None, -1, 0
    for number, page in enumerate(pages, 1):
        check_source(page, **evidence)
        if (not isinstance(page, dict) or page.get("code") != "OK" or page.get("mode") != "TREND"
                or page.get("appliedFilters") != expected or page.get("dateBasis") != basis
                or not isinstance(page.get("dateField"), str) or not page["dateField"].strip()):
            raise ValueError("趋势来源、筛选范围或日期口径不一致")
        coverage = page.get("coverage")
        if (not isinstance(coverage, dict) or coverage.get("unavailableTypes") != []
                or any(type(coverage.get(k)) is not int or coverage[k] != 1
                       for k in ("queriedTypes", "visibleTypes"))):
            raise ValueError("单据类型覆盖不完整")
        window, items = page.get("pagination"), page.get("items")
        if not isinstance(window, dict) or not isinstance(items, list):
            raise ValueError("缺少趋势分页或统计结果")
        no, size, total = (window.get(k) for k in ("pageNo", "pageSize", "totalCount"))
        if (any(type(i) is not int for i in (no, size, total)) or no != number
                or not 1 <= size <= 100 or not 0 <= total <= len(positions)):
            raise ValueError("趋势页码或有单的周期数异常")
        if signature is None:
            signature = size, total, page["dateField"]
        if (signature != (size, total, page["dateField"]) or (number > 1 and seen >= total)
                or len(items) != min(size, total - seen) or window.get("hasMore") is not (seen + len(items) < total)):
            raise ValueError("趋势重复、提前结束或总数变化")
        for row in items:
            check_source(row, row=True, **evidence)
            index = positions.get((row.get("PERIOD_START"), row.get("PERIOD_END")), -1)
            count = row.get("BILL_COUNT")
            if index <= previous or type(count) is not int or count <= 0:
                raise ValueError("周期越界、重复、乱序或单据张数无效")
            counts[index] = count
            previous = index
        seen += len(items)
    if seen != signature[1]:
        raise ValueError("趋势缺页，未核实的期间不能填零")
    return counts


def _trend_panels(report, evidence):
    valid = {"kind", "title", "scope", "start", "end", "metric", "grain", "dateBasis",
             "warehouseCode", "orgCode", "trendPages", "access", "canExport", "exportAllowed", "authorized",
             "permissions", "summaryOnly", "scopeVerified", "filtersVerified", "scopeIncomplete",
             "visibleFields", "hiddenFields", "canViewHeader", "canViewDetail", "detailAllowed",
             "detailVisible", "detailHidden", "exportDenied", "canViewSummary"} | IDENTITY
    if report.keys() - valid or report.get("metric") != "bills":
        raise ValueError("趋势页仅支持张数，不能混入明细或其他筛选")
    basis = report.get("dateBasis")
    if basis not in ("BILL_DATE", "SYSTEM_DATE"):
        raise ValueError("须核实业务日期或系统日期")
    start, end = calendar_date(report["start"]), calendar_date(report["end"])
    buckets = list(periods(start, end, report["grain"]))
    labels = [str(a) if a == b else f"{a} 至 {b}" for a, b in buckets]
    positions = {(str(a), str(b)): i for i, (a, b) in enumerate(buckets)}
    filters = {"startDate": str(start), "endDate": str(end), "grain": report["grain"]}
    filters.update(_scope_filters(report))
    groups = report["trendPages"]
    if not isinstance(groups, list) or not groups:
        raise ValueError("至少需要一个有完整趋势页的类型")
    series, codes = {}, set()
    for group in groups:
        if not isinstance(group, dict) or group.keys() != {"group", "billtypeCode", "pages"}:
            raise ValueError("每个趋势组须给出名称、类型编码和原返回页")
        label, code = group["group"], group["billtypeCode"]
        if (any(not isinstance(x, str) or not x or x.strip() != x for x in (label, code))
                or label in series or code.upper() in codes):
            raise ValueError("趋势组名称和单据类型编码须各自唯一")
        codes.add(code.upper())
        series[label] = _trend_counts(group["pages"], dict(filters, billtypeCode=code), basis, positions, evidence)
    return [{"unit": "张", "labels": labels, "series": series}]


def aggregate(report):
    """Group source rows by business, original unit and clipped calendar period."""
    if not isinstance(report, dict) or "points" in report or ("rows" in report) == ("trendPages" in report):
        raise ValueError("请提供单一的趋势页或授权行来源")
    if report.get("dateBasis", "BILL_DATE") not in ("BILL_DATE", "SYSTEM_DATE"):
        raise ValueError("请核对统计日期口径")
    evidence = dict(detail="rows" in report and report.get("metric") != "bills", raw="rows" in report,
                    fields=source_fields(report), identity={})
    check_source(report, **evidence)
    with localcontext() as context:
        context.prec = 64
        return _aggregate(report, evidence)


def _aggregate(report, evidence):
    if "trendPages" in report:
        return _trend_panels(report, evidence)
    start, end = calendar_date(report["start"]), calendar_date(report["end"])
    groups, metric, gaps = report["groups"], report["metric"], report["gaps"]
    if not isinstance(groups, list) or not groups or not all(
            isinstance(group, str) and group.strip() for group in groups):
        raise ValueError("groups 应列出本次统计的业务类型")
    known = set(groups)
    if len({g.strip().casefold() for g in groups}) != len(groups) or metric not in ("bills", "quantity", "weight"):
        raise ValueError("业务类型不能重复，指标仅支持 bills / quantity / weight")
    if not isinstance(gaps, list) or not isinstance(report["rows"], list):
        raise ValueError("rows 和 gaps 都须为数组")
    checks = [(key, SCOPE_COLUMNS[key], value) for key, value in _scope_filters(report).items()]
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
        check_source(row, row=True, **evidence)
        basis = report.get("dateBasis", "BILL_DATE")
        if row.get("DATE_BASIS", basis) != basis or row.get("dateBasis", basis) != basis:
            raise ValueError("统计行日期口径不一致")
        # Check every source row before deduplication, including repeated IDs.
        for key, column, expected in checks:
            if row.get(column, row.get(key)) != expected or row.get(key, expected) != expected:
                raise ValueError(f"统计行缺少 {column} 或与已选范围不一致")
        day = dates.get(row["date"]) or calendar_date(row["date"])
        group, key = row["group"], row["id"]
        if group not in known or not start <= day <= end:
            raise ValueError("数据超出已确认的业务类型或期间，请先核实筛选")
        if not isinstance(key, str) or not key or key != key.strip():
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
            if not value.is_finite() or value.adjusted() >= 36 or value.as_tuple().exponent < -18:
                raise ValueError("数重或精度超出可核对范围")
            if (unit in ("未知", "待核", "不清楚", "未指定", "无", "-") or
                    metric == "quantity" and unit == "卷" and value != value.to_integral_value()):
                raise ValueError("请先核实单位和整卷数量")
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
            # No row in this unit is not evidence of a zero in that unit.
            if metric != "bills" and (unit, group) not in totals:
                if (unit, group) in ranges or (None, group) in ranges:
                    series[group] = [None] * len(labels)
                continue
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
