"""Aggregate only normalized, already authorized warehouse rows. No network access."""
import json
from bisect import bisect_left
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from functools import lru_cache


SCOPE_COLUMNS = {"warehouseCode": "WAREHOUSE_CODE", "orgCode": "ORG_CODE", "ownerCode": "COMPANY_CODE"}
IDENTITY = {"project", "connection", "account", "org", "member", "department", "role", "epoch",
            "permissionVersion"}
MASS_POWER = {"吨": 6, "公吨": 6, "t": 6, "千克": 3, "公斤": 3, "kg": 3, "克": 0, "g": 0}
LAYERS = ("coverage", "permissions", "pagination", "scope")
WAREHOUSE_GUARD = "WMS_SCOPE1"
WAREHOUSE_DENIED = ("WAREHOUSE_DENIED", "E_WAREHOUSE_DENIED")
WAREHOUSE_UNKNOWN = ("WAREHOUSE_UNVERIFIED", "E_WAREHOUSE_UNVERIFIED")
LIMITS = set(SCOPE_COLUMNS) | {"startDate", "endDate", "grain", "dateBasis", "dateField", "billtypeCode"}
ALIASES = {k.casefold(): k for k in LIMITS}
ALIASES["companycode"] = "ownerCode"


@lru_cache(maxsize=256)
def field_key(name):
    """Match WMS snake/camel field names, without changing any business IDs."""
    compact = name.replace("_", "").casefold()
    return ALIASES.get(compact, compact)


def merge(out, key, value):
    if key in out and (out[key] != value or type(out[key]) is not type(value)):
        raise ValueError("数据来源、筛选回显或同义字段不一致")
    out[key] = value


def normalize(item):
    if not isinstance(item, dict):
        raise ValueError("请核对统计来源对象")
    fields = {}
    for name, value in item.items():
        if not isinstance(name, str) or not name or name != name.strip():
            raise ValueError("字段名称格式错误")
        merge(fields, field_key(name), value)
    return fields


def limits(item, expected=None, *, normalized=None):
    """Check explicit filters at each level. Display text cannot grant scope."""
    result = dict(expected or {})
    current = normalize(item) if normalized is None else normalized
    for key in LIMITS.intersection(current):
        merge(result, key, current[key])
    requested = normalize(item["filters"]) if "filters" in item else None
    if "appliedFilters" in item:
        applied = normalize(item["appliedFilters"])
        if requested is not None and applied != requested:
            raise ValueError("回显条件缺项或范围有变化")
        requested = applied
    for key, value in (requested or {}).items():
        merge(result, key, value)
    for key in LAYERS:
        if isinstance(item.get(key), dict):
            result = limits(item[key], result)
    for key in LIMITS.intersection(result):
        value = result[key]
        if not isinstance(value, str) or not value or value != value.strip():
            raise ValueError("请提供明确的筛选值并保留编码前导零")
    # SYSTEM_DATE can legitimately be projected as BILL_DATE by a source.
    if (result.get("dateBasis") == "BILL_DATE"
            and field_key(result.get("dateField", "")) in ("systemdate", "datasystemdate")):
        raise ValueError("业务日期与实际系统日期字段不符")
    return result


def report_scope(report):
    expected = {"dateBasis": report.get("dateBasis", "BILL_DATE")}
    if expected["dateBasis"] not in ("BILL_DATE", "SYSTEM_DATE"):
        raise ValueError("请核对统计日期口径")
    for name in ("start", "end"):
        if name in report:
            expected[name + "Date"] = report[name]
    result = limits(report, expected)
    # Only ANALYZE carries a server-resolved name and code on every page.
    if "analyzePages" not in report and ("warehousename" in normalize(report)
            or "warehousename" in result or "resolvedWarehouseCode" in report):
        raise ValueError("暂时无法核实该仓库权限。")
    if "orgCode" in result and "warehouseCode" not in result:
        raise ValueError("机构编码须和仓库编码同时使用")
    return result


def validate_unit(unit, metric=None):
    if (not isinstance(unit, str) or not unit.strip() or unit != unit.strip()
            or unit.casefold() in {"未知", "待核", "不清楚", "未指定", "无", "-", "?", "null", "none", "n/a", "unknown"}
            or metric == "quantity" and unit.casefold() in MASS_POWER
            or metric == "weight" and unit in {"卷", "件", "张", "捆", "根", "支", "箱", "包"}
            or metric == "bills" and unit != "张"):
        raise ValueError("单位不明或与指标不符")


def mass_power(unit):
    validate_unit(unit, "weight")
    if unit.casefold() not in MASS_POWER:
        raise ValueError("无法确认重量单位换算关系，请按原单位分列")
    return MASS_POWER[unit.casefold()]


def amount(raw):
    try:
        value = Decimal(str(raw))
    except InvalidOperation as error:
        raise ValueError("缺失或无效的数量、重量不能当作零") from error
    if not value.is_finite() or value.adjusted() >= 36 or value.as_tuple().exponent < -18:
        raise ValueError("数重或精度超出可核对范围")
    return value


def source_fields(report, scope=None):
    """Every tuple describes one required field and its equivalent source names."""
    selected = scope if scope is not None else report_scope(report)
    scope = [(key, name) for key, name in SCOPE_COLUMNS.items() if key in selected]
    if "points" in report:
        return scope + [("points", "value", "BILL_COUNT") if report.get("unit") == "张" else ("points", "value"),
                        ("unit",)]
    if "trendPages" in report:
        return scope + [("PERIOD_START",), ("PERIOD_END",), ("BILL_COUNT",)]
    if "analyzePages" in report:
        return scope + [("BUSINESS_DAY",), ("METRIC",), ("MISSING_ROWS",), ("SOURCE_UNIT",),
                        ("AMOUNT", report["metric"])]
    basis = selected["dateBasis"]
    fields = scope + [("group", "BILL_TYPE_CODE"), ("date", basis, selected.get("dateField", basis))]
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
        actual = {field_key(v) for v in names}
        for aliases in fields:
            found = any(field_key(v) in actual for v in aliases)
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


def check_source(item, *, detail=False, row=False, raw=False, fields=(), identity=None,
                 require_warehouse_guard=False):
    """An explicit denial always wins over cached values or a nominal OK."""
    if not isinstance(item, dict):
        raise ValueError("请核对统计数据来源")
    # A business status or nominal success must not override a warehouse error.
    for key in ("code", "status", "errorCode", "error"):
        if key not in item:
            continue
        value = item[key]
        if isinstance(value, str):
            value = value.strip().upper()
            if value in WAREHOUSE_DENIED:
                raise ValueError("当前账号无该仓库权限。")
            if value in WAREHOUSE_UNKNOWN:
                raise ValueError("暂时无法核实该仓库权限。")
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
            or any(item.get(k) for k in ("error", "errorCode", "denied", "partial", "truncated", "unavailableTypes", "missingPages"))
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
    for key in LAYERS:
        if key == "scope" and isinstance(item.get(key), str):
            continue  # Display label, never evidence of current permissions.
        if key in item:
            check_source(item[key], detail=detail, raw=raw, fields=fields, identity=identity)
    if (item.get("mode") == "WAREHOUSES"
            or ((require_warehouse_guard or "warehouseGuard" in item)
                and item.get("warehouseGuard") != WAREHOUSE_GUARD)):
        raise ValueError("暂时无法核实该仓库权限。")


def _scope_filters(scope):
    return {key: scope[key] for key in SCOPE_COLUMNS if key in scope}


def window(item):
    meta = {k: item[k] for k in ("pageNo", "pageSize", "totalCount", "hasMore", "rowCount") if k in item}
    for key in LAYERS:
        if isinstance(item.get(key), dict):
            for name, value in window(item[key]).items():
                merge(meta, name, value)
    return meta


def check_pages(report, count, expected, evidence):
    """A flattened list is not proof of completeness when the source says otherwise."""
    top = window(report)
    if "sourcePages" not in report:
        if top and (top.get("hasMore", False) is not False
                    or any(type(v) is not int for key, v in top.items() if key != "hasMore")
                    or top.get("totalCount") != count or top.get("rowCount", count) != count
                    or top.get("pageNo", 1) != 1 or top.get("pageSize", max(1, count)) < max(1, count)):
            raise ValueError("分页未取齐或条数不符，不能汇总")
        return
    pages = report["sourcePages"]
    if top or not isinstance(pages, list) or not pages:
        raise ValueError("请仅保留一组完整的原始分页证据")
    seen, size = 0, None
    guarded = "warehouseCode" in expected and (
        "warehouseGuard" in report or any(isinstance(p, dict) and "warehouseGuard" in p for p in pages))
    for i, page in enumerate(pages, 1):
        check_source(page, require_warehouse_guard=guarded, **evidence)
        claims = limits(page, expected)
        if claims != expected:
            raise ValueError("分页含未核实的额外筛选条件")
        if "appliedFilters" in page and "filters" in report and normalize(page["appliedFilters"]) != normalize(report["filters"]):
            raise ValueError("分页回显与原始筛选不一致")
        meta = window(page)
        if any(type(meta.get(k)) is not int for k in ("pageNo", "pageSize", "totalCount", "rowCount")):
            raise ValueError("须提供原始页码、页大小、总数和本页条数")
        if size is None:
            size = meta["pageSize"]
        if (meta["pageNo"] != i or meta["totalCount"] != count or size < 1
                or meta["pageSize"] != size or (i > 1 and seen >= count)
                or meta["rowCount"] != min(size, count - seen)):
            raise ValueError("分页不连续、条数不足或总数变化")
        seen += meta["rowCount"]
        if "hasMore" in meta and meta["hasMore"] is not (seen < count):
            raise ValueError("分页结束标志与条数不符")
    if seen != count:
        raise ValueError("分页未取齐")


def calendar_date(value):
    if not isinstance(value, str):
        raise ValueError("请按 YYYY-MM-DD 提供业务日期")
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
        check_source(page, require_warehouse_guard="warehouseCode" in expected, **evidence)
        selected = limits(page, dict(expected, dateBasis=basis))
        if _scope_filters(selected) != _scope_filters(expected):
            raise ValueError("趋势未核实仓库、机构或货主范围")
        if (not isinstance(page, dict) or page.get("code") != "OK" or page.get("mode") != "TREND"
                or page.get("appliedFilters") != expected or page.get("dateBasis") != basis
                or not isinstance(page.get("dateField"), str) or not page["dateField"].strip()):
            raise ValueError("趋势来源、筛选范围或日期口径不一致")
        coverage = page.get("coverage")
        if (not isinstance(coverage, dict) or coverage.get("unavailableTypes") != []
                or any(type(coverage.get(k)) is not int or coverage[k] != 1
                       for k in ("queriedTypes", "visibleTypes"))):
            raise ValueError("单据类型覆盖不完整")
        meta, items = page.get("pagination"), page.get("items")
        if not isinstance(meta, dict) or not isinstance(items, list):
            raise ValueError("缺少趋势分页或统计结果")
        complete = window(page)
        no, size, total = (meta.get(k) for k in ("pageNo", "pageSize", "totalCount"))
        if (any(type(i) is not int for i in (no, size, total)) or no != number
                or type(complete.get("rowCount", 0)) is not int or complete.get("rowCount", len(items)) != len(items)
                or not 1 <= size <= 100 or not 0 <= total <= len(positions)):
            raise ValueError("趋势页码或有单的周期数异常")
        if signature is None:
            signature = size, total, page["dateField"]
        if (signature != (size, total, page["dateField"]) or (number > 1 and seen >= total)
                or len(items) != min(size, total - seen) or meta.get("hasMore") is not (seen + len(items) < total)):
            raise ValueError("趋势重复、提前结束或总数变化")
        for row in items:
            check_source(row, row=True, **evidence)
            actual = limits(row, selected)
            if _scope_filters(actual) != _scope_filters(expected):
                raise ValueError("趋势行的机构、仓库或货主限制未核实")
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


def _trend_panels(report, evidence, scope):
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
    filters.update(_scope_filters(scope))
    if "ownerCode" in filters:
        raise ValueError("须改用可核实货主的报表")
    groups = report["trendPages"]
    if not isinstance(groups, list) or not groups:
        raise ValueError("至少需要一个有完整趋势页的类型")
    series, codes, labels_seen = {}, set(), set()
    for group in groups:
        if not isinstance(group, dict) or group.keys() != {"group", "billtypeCode", "pages"}:
            raise ValueError("每个趋势组须给出名称、类型编码和原返回页")
        label, code = group["group"], group["billtypeCode"]
        if (any(not isinstance(x, str) or not x or x.strip() != x for x in (label, code))
                or label.casefold() in labels_seen or code.upper() in codes):
            raise ValueError("趋势组名称和单据类型编码须各自唯一")
        labels_seen.add(label.casefold())
        codes.add(code.upper())
        if scope.get("billtypeCode", code) != code:
            raise ValueError("单据类型超出已确认范围")
        series[label] = _trend_counts(group["pages"], dict(filters, billtypeCode=code), basis, positions, evidence)
    return [{"unit": "张", "labels": labels, "series": series}]


def check_row(row, scope, required, fields, day):
    """Compare retained source columns before de-duplication or any conversion."""
    native = normalize(row)
    selected = limits(row, scope, normalized=native)
    if any(native.get(k) != v for k, v in required.items()):
        raise ValueError("统计行缺少限定的仓库、机构或货主编码")
    if window(row):
        raise ValueError("请保留完整分页证据，不能只使用行内页码")
    dates = {field_key(selected["dateBasis"])}
    if "dateField" in selected:
        dates.add(field_key(selected["dateField"]))
    elif selected["dateBasis"] == "SYSTEM_DATE" and "systemdate" not in native:
        dates.add("billdate")
    for key in dates.intersection(native):
        value = native[key]
        if not isinstance(value, str) or value[:10] != day:
            raise ValueError("来源日期和统计日期不一致")
        if len(value) > 10:
            if value[10] not in (" ", "T") or datetime.fromisoformat(value).tzinfo is not None:
                raise ValueError("请先按项目时区核准业务日期")
    for key in ("id", "unit", "value"):
        if key in fields:
            for alias in fields[key][1:]:
                column = field_key(alias)
                if column not in native:
                    continue
                original = native[column]
                if key == "value":
                    if amount(original) != amount(row["value"]):
                        raise ValueError("归一数值与实绩原值不一致")
                elif original != row[key]:
                    raise ValueError("原始标识或单位与统计行不一致")
    return selected


def analyze(report):
    """Use server-authorized groups directly, never fabricate raw detail identifiers."""
    pages, request = report["analyzePages"], report.get("filters")
    metric, field = report.get("metric"), report.get("dateField")
    if (not isinstance(pages, list) or not pages or not isinstance(request, dict)
            or set(request) != {"where", "metrics"} or not isinstance(request["where"], dict)
            or not isinstance(field, str) or not field.strip()
            or not isinstance(report.get("pageId"), str) or not report["pageId"].strip()
            or "sourcePages" in report or report.get("gaps") or window(report)):
        raise ValueError("请核实分析请求、来源及日期列")
    where, metrics = request["where"], request["metrics"]
    if (not isinstance(metrics, list) or metric not in metrics or len(set(metrics)) != len(metrics)
            or not set(metrics) <= {"bills", "quantity", "weight"}):
        raise ValueError("请指定本次获准的单个分析指标")
    effective = dict(where)
    if "warehousename" in normalize(where) and "warehouseName" not in where:
        raise ValueError("请按已核实的报表仓库筛选字段取数")
    if "warehouseName" in where:
        name = where["warehouseName"]
        resolved = pages[0].get("resolvedWarehouseCode") if isinstance(pages[0], dict) else None
        if (not isinstance(name, str) or not name or name != name.strip()
                or "warehouseCode" in normalize(where) or report.get("warehouseName", name) != name
                or not isinstance(resolved, str) or not resolved or resolved != resolved.strip()
                or report.get("resolvedWarehouseCode", resolved) != resolved
                or any(not isinstance(p, dict) or p.get("resolvedWarehouseCode") != resolved for p in pages)):
            raise ValueError("库点全名与本次匹配结果未核实")
        effective["WAREHOUSE_CODE"] = resolved
    elif ("warehouseName" in report or "resolvedWarehouseCode" in report
          or any(not isinstance(p, dict) or "resolvedWarehouseCode" in p for p in pages)):
        raise ValueError("库点核名结果与查询方式不符")
    scope = report_scope(dict(report, filters=effective))
    if (_scope_filters(scope) != _scope_filters(normalize(effective))
            or where.get(f"_{field}_DATE_START_") != report["start"]
            or where.get(f"_{field}_DATE_END_") != report["end"]):
        raise ValueError("分析条件未覆盖完整范围")
    evidence = dict(fields=source_fields(report, scope), identity={})
    check_source(report, **evidence)
    buckets = list(periods(calendar_date(report["start"]), calendar_date(report["end"]), report["grain"]))
    labels = [str(a) if a == b else f"{a} 至 {b}" for a, b in buckets]
    ends = [last for _, last in buckets]
    target = report.get("targetUnit")
    if "targetUnit" in report:
        if metric != "weight":
            raise ValueError("只有明确的重量可以换算单位")
        power = mass_power(target)
    accepted = report.get("acceptedContains", [])
    if not isinstance(accepted, list) or not all(isinstance(k, str) for k in accepted):
        raise ValueError("请核对本次包含查询的字段")
    totals = defaultdict(lambda: [0] * len(labels))
    seen, days, selected = set(), set(), set()
    signature, offset = None, 0
    for index, page in enumerate(pages, 1):
        check_source(page, require_warehouse_guard="warehouseCode" in scope, **evidence)
        entries, contains = page.get("rows"), page.get("containsFilters")
        tables, menu = page.get("sourceTables"), page.get("menuPath")
        if (page.get("mode") != "ANALYZE" or page.get("status") != "ok"
                or page.get("pageId") != report["pageId"] or page.get("dateField") != field
                or page.get("metrics") != metrics or page.get("appliedFilters") != where
                or not isinstance(menu, str) or not menu.strip() or not isinstance(tables, list) or not tables
                or report.get("menuPath", menu) != menu or report.get("sourceTables", tables) != tables
                or not isinstance(entries, list) or not isinstance(contains, list)
                or set(accepted) != set(contains).intersection(where)
                or limits(page, scope) != scope):
            raise ValueError("分析来源、筛选、模糊匹配或指标回显不符")
        meta = window(page)
        if any(type(meta.get(k)) is not int for k in ("pageNo", "pageSize", "totalCount")):
            raise ValueError("缺少分析分页")
        size, total = meta["pageSize"], meta["totalCount"]
        source = (menu, tables, page.get("title"), contains, size, total)
        if signature is None:
            signature = source
            group = report.get("group", page.get("title"))
            if not isinstance(group, str) or not group.strip():
                raise ValueError("请核实本次分析的业务名称")
        if (signature != source or meta["pageNo"] != index or size < 1 or total < 0
                or meta.get("rowCount", len(entries)) != len(entries)
                or index > 1 and offset >= total or len(entries) != min(size, total - offset)
                or meta.get("hasMore") is not (offset + len(entries) < total)):
            raise ValueError("分析分页不完整、重复或来源变化")
        offset += len(entries)
        for row in entries:
            if not isinstance(row, dict) or row.get("METRIC") not in metrics:
                raise ValueError("分析行指标未核实")
            day = calendar_date(row.get("BUSINESS_DAY"))
            if not buckets[0][0] <= day <= ends[-1]:
                raise ValueError("分析日期超出范围")
            days.add(day)
            check_source(row, row=True, **evidence)
            if row["METRIC"] != metric:
                continue
            unit = row.get("SOURCE_UNIT")
            validate_unit(unit, metric)
            if (type(row.get("MISSING_ROWS")) is not int or row["MISSING_ROWS"] != 0
                    or field in row and str(row[field])[:10] != row["BUSINESS_DAY"]
                    or (day, unit) in seen or limits(row, scope) != scope or window(row)):
                raise ValueError("分析指标有缺数、重复或范围冲突")
            seen.add((day, unit))
            selected.add(day)
            value = amount(row.get("AMOUNT"))
            if ((metric == "bills" and value < 1) or (unit in ("张", "卷") and value != value.to_integral_value())):
                raise ValueError("请核实单据张数或整卷数量")
            if target:
                value = value.scaleb(mass_power(unit) - power)
                unit = target
            totals[unit][bisect_left(ends, day)] += value
    if offset != total or days != selected or not totals and metric != "bills":
        raise ValueError("未核齐该指标的页、业务日或单位")
    if not totals:
        totals["张"] = [0] * len(labels)
    return [{"unit": unit, "labels": labels, "series": {group: totals[unit]}} for unit in sorted(totals)]


def aggregate(report):
    """Group source rows by business, original unit and clipped calendar period."""
    if (not isinstance(report, dict) or "points" in report
            or len({"rows", "trendPages", "analyzePages"} & report.keys()) != 1):
        raise ValueError("请提供单一的趋势页或授权行来源")
    if "analyzePages" in report:
        with localcontext() as context:
            context.prec = 96
            return analyze(report)
    scope = report_scope(report)
    evidence = dict(detail="rows" in report and report.get("metric") != "bills", raw="rows" in report,
                    fields=source_fields(report, scope), identity={})
    check_source(report, **evidence)
    with localcontext() as context:
        context.prec = 96
        return _aggregate(report, evidence, scope)


def _aggregate(report, evidence, scope):
    if "trendPages" in report:
        return _trend_panels(report, evidence, scope)
    start, end = calendar_date(report["start"]), calendar_date(report["end"])
    groups, metric, gaps = report["groups"], report["metric"], report["gaps"]
    if not isinstance(groups, list) or not groups or not all(
            isinstance(group, str) and group.strip() for group in groups):
        raise ValueError("groups 应列出本次统计的业务类型")
    known = set(groups)
    if (len({g.strip().casefold() for g in groups}) != len(groups) or any(g != g.strip() for g in groups)
            or metric not in ("bills", "quantity", "weight")):
        raise ValueError("业务类型不能重复，指标仅支持 bills / quantity / weight")
    if not isinstance(gaps, list) or not isinstance(report["rows"], list):
        raise ValueError("rows 和 gaps 都须为数组")
    target = report.get("targetUnit")
    if "targetUnit" in report:
        if metric != "weight":
            raise ValueError("只有明确的重量可以换算单位")
        target_power = mass_power(target)
    if "warehouseCode" in scope and not report["rows"]:
        # No row can confirm the selected warehouse. Require a scoped zero receipt.
        if (report.get("warehouseGuard") != WAREHOUSE_GUARD
                or not (report.get("code") == "OK" or report.get("status") == "ok")
                or window(report).get("totalCount") != 0
                or _scope_filters(normalize(report.get("appliedFilters", {}))) != _scope_filters(scope)):
            raise ValueError("暂时无法核实该仓库权限。")
    check_pages(report, len(report["rows"]), scope, evidence)
    checks = _scope_filters(scope)
    buckets = list(periods(start, end, report["grain"]))
    labels = [str(a) if a == b else f"{a} 至 {b}" for a, b in buckets]
    ends = [last for _, last in buckets]
    # Exact day labels are already validated in-range ISO dates. Reuse them
    # for dense daily reports instead of parsing both ends of every gap.
    dates = dict(zip(labels, ends)) if report["grain"] == "day" else {}
    totals = defaultdict(dict)
    seen = {}
    by_type, by_group = {}, {}
    aliases = {a[0]: a for a in evidence["fields"]}
    units = {"张"} if metric == "bills" else set()
    originals = set()
    required = {"date", "group", "id"} if metric == "bills" else {"date", "group", "id", "unit", "value"}
    for row in report["rows"]:
        check_source(row, row=True, **evidence)
        if not required.issubset(row) or not isinstance(row["date"], str) or not isinstance(row["group"], str):
            raise ValueError("缺少统计行的必要字段")
        day = dates.get(row["date"]) or calendar_date(row["date"])
        group, key = row["group"], row["id"]
        if group not in known or not start <= day <= end:
            raise ValueError("数据超出已确认的业务类型或期间，请先核实筛选")
        selected = check_row(row, scope, checks, aliases, row["date"])
        if "billtypeCode" in selected:
            code = selected["billtypeCode"].casefold()
            merge(by_type, code, group)
            merge(by_group, group, code)
        if not isinstance(key, str) or not key or key != key.strip():
            raise ValueError("缺少稳定的单头或明细唯一标识")
        unit, value = "张", Decimal(1)
        if metric != "bills":
            unit = row["unit"]
            validate_unit(unit, metric)
            value = amount(row["value"])
            if metric == "quantity" and unit == "卷" and value != value.to_integral_value():
                raise ValueError("请先核实单位和整卷数量")
        signature = day, group, unit, value, _scope_filters(selected)
        if key in seen:
            if seen[key] != signature:
                raise ValueError("相同标识的日期、业务、单位或数值冲突，请核对后重新统计")
            continue
        seen[key] = signature
        originals.add(unit)
        if target:
            value = value.scaleb(mass_power(unit) - target_power)
            unit = target
        units.add(unit)
        daily = totals[unit, group]
        daily[day] = daily.get(day, 0) + value

    if not units:
        raise ValueError("没有可核实单位的件重记录，请按实际查询范围报告空结果或缺数")
    # None denotes the whole dimension. Find each inclusive gap's clipped buckets
    # once, and keep only the farthest stop per start and scope.
    missing = defaultdict(dict)
    for gap in gaps:
        check_source(gap, **evidence)
        a = dates.get(gap["start"]) or calendar_date(gap["start"])
        b = dates.get(gap["end"]) or calendar_date(gap["end"])
        if not start <= a <= b <= end or ("group" in gap and gap["group"] not in known):
            raise ValueError("缺数期间或业务类型超出本次统计范围")
        if "unit" in gap and gap["unit"] not in originals:
            raise ValueError("缺数单位未出现在本次统计中，请核对原单位")
        spans = missing[target or gap.get("unit"), gap.get("group")]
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
            for day, subtotal in sorted(totals.get((unit, group), {}).items()):
                i = bisect_left(ends, day)
                if points[i] is not None:
                    points[i] += subtotal
            series[group] = points
        panels.append({"unit": unit, "labels": labels, "series": series})
    return panels
