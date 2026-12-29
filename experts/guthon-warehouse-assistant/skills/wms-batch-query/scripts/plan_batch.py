"""Prepare read-only wms.queryReportByPage arguments offline, preserving input order."""
import argparse
import json
import re
from datetime import date
from pathlib import Path


def strict_json(text):
    def unique(pairs):
        item = dict(pairs)
        if len(item) != len(pairs):
            raise ValueError("存在重复字段，请核对输入")
        return item
    return json.loads(text, object_pairs_hook=unique)


def positive(value, name, maximum=None):
    if not re.fullmatch(r"[1-9][0-9]{0,5}", str(value)):
        raise ValueError(f"{name} 应为正整数，最多 6 位")
    number = int(value)
    if maximum is not None and number > maximum:
        raise ValueError(f"{name} 超过 {maximum}")
    return number


def permission_layers(item):
    """Walk all restrictions, including ones attached to the page and its scope."""
    if not isinstance(item, dict):
        raise ValueError("权限或覆盖信息无效")
    yield item
    for field in ("coverage", "permissions", "scope", "pagination"):
        if field in item:
            # FIND_MANY describes its paging mode here, not a result window.
            if field == "pagination" and item[field] == "GLOBAL" and item.get("operation") == "FIND_MANY":
                continue
            yield from permission_layers(item[field])


def verified_scope(item):
    return (item.get("scopeVerified", True) is True and item.get("filtersVerified", True) is True
            and all(item.get(k, False) is False for k in ("scopeIncomplete", "revoked", "expired")))


def incomplete(item):
    if "queriedTypes" in item or "visibleTypes" in item:
        queried, visible = item.get("queriedTypes"), item.get("visibleTypes")
        if type(queried) is not int or type(visible) is not int or queried < 1 or queried != visible:
            return True
    return (item.get("complete", True) is not True or item.get("partial") or item.get("truncated")
            or item.get("missingPages") or item.get("gaps")
            or item.get("unavailableTypes", []) != [] or str(item.get("status", "")).upper() == "PARTIAL"
            or str(item.get("code", "")).upper() == "PARTIAL")


def detail_restricted(item):
    return (item.get("detailHidden", False) is not False
            or any(item.get(key, True) is not True for key in ("canViewDetail", "detailAllowed", "detailVisible")))


def field_name(name):
    # Only normalize field identifiers. Codes, values and original filter keys stay exact.
    return name.replace("_", "").casefold()


def field_set(raw):
    if not isinstance(raw, list) or any(not isinstance(v, str) or not v or v.strip() != v for v in raw):
        raise ValueError("请核实本次字段范围")
    return frozenset(map(field_name, raw))


def header_fields(filters):
    required = {"BILL_CODE", "BILL_TYPE_CODE"}
    if filters and "warehouseCode" in filters:
        required.add("WAREHOUSE_CODE")
    if filters and "orgCode" in filters:
        required.add("ORG_CODE")
    return required


def require_fields(layer, fields):
    fields = set(map(field_name, fields))
    if (("visibleFields" in layer and not fields <= field_set(layer["visibleFields"]))
            or ("hiddenFields" in layer and fields & field_set(layer["hiddenFields"]))):
        raise ValueError("核对所需字段不可见")


def check_detail_fields(layer):
    # Detail allowlists often only describe detail columns. Explicit denials
    # on the header keys still prevent correlating a result to the request.
    require_fields(layer, {"DETAIL_ID"})
    if field_set(layer.get("hiddenFields", [])) & {"billcode", "billtypecode"}:
        raise ValueError("单头关联字段不可见")


def check_date_fields(layer, basis=None, source=None, projected=()):
    """A SYSTEM_DATE may be returned in BILL_DATE. Check both source and actual projection."""
    aliases = {field_name(basis)} if basis in ("BILL_DATE", "SYSTEM_DATE") else {"billdate", "systemdate"}
    aliases.update(map(field_name, projected))
    if source is not None:
        if not isinstance(source, str) or not source.strip() or source.strip() != source:
            raise ValueError("日期字段未核实")
        aliases.add(field_name(source))
    hidden = field_set(layer.get("hiddenFields", []))
    if (hidden & (aliases | {"datebasis"})
            or ("visibleFields" in layer and not aliases.intersection(field_set(layer["visibleFields"])))):
        raise ValueError("清单日期字段不可见")


def check_restrictions(layer, filters, *, capability=False):
    """A restriction is never a request argument. Refuse to drop unsupported criteria."""
    for key in ("filters", "appliedFilters"):
        if key in layer and compact(layer[key], sort_keys=True) != compact(filters, sort_keys=True):
            raise ValueError("页面筛选与请求不符")
    selectors = {"warehousecode", "orgcode", "ownercode", "companycode", "startdate",
                 "enddate", "billtypecode", "billcode", "billcodes", "grain"}
    for key, value in layer.items():
        if capability and key in ("warehouseCode", "orgCode") and type(value) is bool:
            continue
        if field_name(key) in selectors:
            actual = [v for k, v in filters.items() if field_name(k) == field_name(key)]
            if len(actual) != 1 or compact(actual[0], sort_keys=True) != compact(value, sort_keys=True):
                raise ValueError("限定范围与查询条件不一致")


def bill_requests(data):
    codes = data["billCodes"]
    operation = data.get("operation", "FIND")
    if not isinstance(codes, list) or operation not in ("FIND", "DETAIL"):
        raise ValueError("billCodes 要求单号数组和 FIND 或 DETAIL")
    requests = []
    for code in codes:
        filters = {"billCode": code}
        if "billtypeCode" in data:
            filters["billtypeCode"] = data["billtypeCode"]
        requests.append({"pageId": "BILLS", "operation": operation, "filters": filters})
    return requests


def utf16_length(text):
    return len(text.encode("utf-16-le")) // 2


def check_dates(start, end):
    for day in (start, end):
        if day is not None and (not isinstance(day, str) or date.fromisoformat(day).isoformat() != day):
            raise ValueError("日期须为有效的 yyyy-MM-dd")
    if start is not None and end is not None and start > end:
        raise ValueError("请核对查询日期和先后顺序")


def check_value(key, value):
    limit = 100 if key == "billtypeCode" else 128
    if not isinstance(value, str) or not value or value.strip() != value or utf16_length(value) > limit:
        raise ValueError(f"请核对 {key} 的有效长度和首尾空格")


def check_bill(operation, filters, cap):
    operations = cap.get("billOperations", ["FIND", "DETAIL", "LIST", "SUM"])
    if not isinstance(operations, list) or operation not in operations:
        raise ValueError("本连接未声明该批量单据操作")
    if operation in ("FIND", "DETAIL"):
        required, optional = {"billCode"}, {"billtypeCode"}
    elif operation in ("LIST", "SUM", "TREND"):
        required = {"billtypeCode", "startDate", "endDate"}
        optional = {"warehouseCode"} if cap.get("warehouseCode") is True else set()
        if cap.get("orgCode") is True and "warehouseCode" in filters:
            optional.add("orgCode")
        if operation == "TREND":
            required.add("grain")
            grain, grains = filters.get("grain"), cap.get("grains")
            if grain not in ("day", "week", "month") or not isinstance(grains, list) or grain not in grains:
                raise ValueError("当前批查不支持该趋势粒度")
    else:
        raise ValueError("不支持该单据操作")
    if not required <= filters.keys() <= required | optional:
        raise ValueError("单据条件缺失或有当前操作不支持的筛选")
    for key, value in filters.items():
        check_value(key, value)
    if "startDate" in required:
        check_dates(filters["startDate"], filters["endDate"])


def check_item(item, default_size, cap, page_limit):
    allowed = {"pageId", "operation", "filters", "pageNo", "pageSize"}
    if not isinstance(item, dict) or item.keys() - allowed:
        raise ValueError("批内存在不支持的字段")
    page = item.get("pageId")
    operation = item.get("operation")
    filters = item.get("filters", {})
    if not isinstance(page, str) or not page or page.strip() != page or not isinstance(filters, dict):
        raise ValueError("每项须指定页面，filters 须为对象")
    for layer in permission_layers(cap):
        check_restrictions(layer, filters, capability=layer is cap)
        access = str(layer.get("access", "DETAIL")).upper()
        summary = access == "SUMMARY" or layer.get("summaryOnly", False) is not False
        if ((operation in ("SUM", "TREND") and layer.get("canViewSummary", True) is not True)
                or (summary and operation not in ("SUM", "TREND"))
                or (operation not in ("SUM", "TREND") and layer.get("canViewHeader", True) is not True)
                or (operation in ("DETAIL", "REPORT", "QUERY") and
                    (access != "DETAIL" or detail_restricted(layer)))):
            raise ValueError("当前权限不支持该查询层级")
        if operation == "DETAIL":
            check_detail_fields(layer)
        elif operation in ("FIND", "LIST"):
            require_fields(layer, header_fields(filters))
            if operation == "LIST":
                check_date_fields(layer, cap.get("dateBasis"), cap.get("dateField"))
        elif operation in ("SUM", "TREND"):
            require_fields(layer, {"BILL_COUNT"} if operation == "SUM" else
                           {"PERIOD_START", "PERIOD_END", "BILL_COUNT"})
    if page == "BILLS":
        check_bill(operation, filters, cap)
    else:
        supported = cap.get("reportOperations", ["REPORT", "QUERY"])
        if (page.upper() in ("BATCH", "REPORTS", "SEARCH", "BILLS") or operation not in ("REPORT", "QUERY")
                or not isinstance(supported, list) or operation not in supported):
            raise ValueError("当前连接不支持该报表只读操作")
        # Only pair dates belonging to the same report field. Other fields may be snapshots.
        for key, value in filters.items():
            if key.endswith("_DATE_START_"):
                check_dates(value, filters.get(key[:-len("_DATE_START_")] + "_DATE_END_"))
            elif key.endswith("_DATE_END_"):
                check_dates(None, value)
    # Object key order is immaterial. Keep arrays, codes and filter value types exact.
    canonical = compact(filters, sort_keys=True)
    if utf16_length(canonical) > 4000:
        raise ValueError("单项筛选长度超过报表限制")
    number = positive(item.get("pageNo", 1), "pageNo")
    size = positive(item.get("pageSize", default_size), "pageSize", page_limit)
    return size, (page, operation, canonical, number, size)


def compact(value, *, sort_keys=False):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False, sort_keys=sort_keys)


def check_capability(cap):
    evidence = {}
    for layer in permission_layers(cap):
        for key in ("project", "connection", "account", "member", "org", "department", "role", "epoch",
                    "permissionVersion", "schemaVersion"):
            if key in layer:
                value = layer[key]
                if (not isinstance(value, str) or not value or value.strip() != value
                        or evidence.setdefault(key, value) != value):
                    raise ValueError("当前连接的身份或权限范围不一致")
        if (any(layer.get(k, True) is not True for k in
                ("allowed", "authorized", "permitted", "queryable", "canView", "verified", "success"))
                or not verified_scope(layer) or incomplete(layer) or layer.get("code", "OK") not in ("OK", "SUCCESS")
                or layer.get("denied") or layer.get("error")
                or str(layer.get("status", "OK")).upper() not in ("OK", "SUCCESS")
                or str(layer.get("access", "DETAIL")).upper() not in ("HEADER", "DETAIL", "SUMMARY")):
            raise ValueError("当前连接不允许批量查询")


def code_positions(codes):
    if not isinstance(codes, list) or not codes:
        raise ValueError("billCodes 要求非空单号数组")
    positions = {}
    for i, code in enumerate(codes, 1):
        if not isinstance(code, str):
            raise ValueError("请用字符串提供完整单号")
        positions.setdefault(code, []).append(i)
    return positions


def plan_headers(data):
    """One verified bill type and exact codes. Never fall back to an untyped search."""
    cap = data["findMany"]
    if (data.keys() - {"operation"} != {"findMany", "billCodes", "billtypeCode"}
            or data.get("operation", "FIND_MANY") != "FIND_MANY" or not isinstance(cap, dict)
            or cap.get("operation") != "FIND_MANY" or cap.get("pageId") != "BILLS"
            or cap.get("match") != "EXACT" or cap.get("pagination") != "GLOBAL"):
        raise ValueError("请核对单种、单号和 FIND_MANY 能力")
    check_capability(cap)
    for layer in permission_layers(cap):
        if (str(layer.get("access", "")).upper() == "SUMMARY" or layer.get("summaryOnly", False) is not False
                or layer.get("canViewHeader", True) is not True):
            raise ValueError("当前权限不可查单头")
        require_fields(layer, {"BILL_CODE", "BILL_TYPE_CODE"})
    limit = min(100, positive(cap.get("maxCodes"), "maxCodes"))
    size = min(100, positive(cap.get("pageSize"), "pageSize"))
    check_value("billtypeCode", data["billtypeCode"])
    positions = code_positions(data["billCodes"])
    codes = list(positions)
    for code in codes:
        check_value("billCode", code)
    batches = []
    for offset in range(0, len(codes), limit):
        group = codes[offset:offset + limit]
        criteria = {"billtypeCode": data["billtypeCode"], "billCodes": group}
        for layer in permission_layers(cap):
            check_restrictions(layer, criteria, capability=layer is cap)
        filters = compact(criteria)
        if "maxFilterLength" in cap and utf16_length(filters) > positive(cap["maxFilterLength"], "maxFilterLength"):
            raise ValueError("单头筛选长度超限，请按原单种缩小批次")
        args = {"pageId": "BILLS", "operation": "FIND_MANY", "filters": filters, "pageNo": "1", "pageSize": str(size)}
        entry = {"offset": offset, "arguments": args}
        if len(codes) < len(data["billCodes"]):
            entry["sourceIndices"] = [positions[code] for code in group]
        batches.append(entry)
    return batches


def prepare(data):
    if not isinstance(data, dict):
        raise ValueError("请提供批量参数对象")
    if "findMany" in data:
        return plan_headers(data)
    cap = data.get("batch")
    if not isinstance(cap, dict) or cap.get("pageId") != "BATCH" or cap.get("operation") != "BATCH":
        raise ValueError("当前连接未声明兼容的 BATCH")
    check_capability(cap)
    limit = min(50, positive(cap.get("maxRequests"), "maxRequests"))
    budget = min(1000, positive(cap.get("maxTotalPageSize"), "maxTotalPageSize"))
    page_limit = min(100, positive(cap.get("maxPageSize", 100), "maxPageSize"))
    text_limit = min(96000, positive(cap.get("maxFilterLength", 96000), "maxFilterLength"))
    default_size = positive(cap.get("defaultPageSize", 10), "defaultPageSize", page_limit)
    sources = {}
    by_code = "billCodes" in data
    if by_code:
        allowed = {"batch", "billCodes", "billtypeCode", "operation"}
        if data.keys() - allowed:
            raise ValueError("按单号组批有额外条件，请改用 requests 保留完整筛选")
        # All other criteria are shared. Validate and serialize each exact code only once.
        sources = code_positions(data["billCodes"])
        requests = bill_requests({**data, "billCodes": list(sources)})
    else:
        if data.keys() != {"batch", "requests"}:
            raise ValueError("请提供 batch 和 requests")
        requests = data["requests"]
    if not isinstance(requests, list) or not requests:
        raise ValueError("没有待查项")

    batches = []
    current = []
    size = 0
    wrapper_size = len('{"requests":[]}')
    chars = wrapper_size
    offset = 0
    for position, item in enumerate(requests, 1):
        cost, key = check_item(item, default_size, cap, page_limit)
        if not by_code:
            if key in sources:
                sources[key].append(position)
                continue
            sources[key] = [position]
        encoded = compact(item)
        # GSS checks Java string length in UTF-16 code units, including JSON punctuation.
        length = utf16_length(encoded)
        if length + wrapper_size > text_limit or cost > budget:
            raise ValueError("单项已超过批量限制")
        if current and (len(current) >= limit or size + cost > budget or chars + length + 1 > text_limit):
            batches.append(arguments(offset, current))
            offset += len(current)
            current = []
            size = 0
            chars = wrapper_size
        chars += length + int(bool(current))
        current.append(encoded)
        size += cost
    batches.append(arguments(offset, current))
    # A later input can refer back to an earlier batch. Map only after planning
    # and keep the legacy output unchanged when every request is unique.
    if len(sources) < len(data["billCodes"] if by_code else requests):
        indices = list(sources.values())
        stop = len(indices)
        for batch in reversed(batches):
            start = batch["offset"]
            batch["sourceIndices"] = indices[start:stop]
            stop = start
    return batches


def arguments(offset, encoded):
    filters = '{"requests":[' + ",".join(encoded) + ']}'
    return {"offset": offset, "arguments": {"pageId": "BATCH", "operation": "BATCH", "filters": filters}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    source = parser.parse_args().input
    try:
        plan = prepare(strict_json(source.read_text(encoding="utf-8-sig")))
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(compact(plan))
