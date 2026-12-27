"""Match complete bill codes to authorized LIST or FIND_MANY pages, without making requests."""
import argparse
import json
from collections import Counter
from datetime import date, datetime
from itertools import islice
from pathlib import Path

from plan_batch import (detail_restricted, field_set, permission_layers, require_fields, strict_json,
                        verified_scope)


BASE = {"project", "account", "org", "epoch"}
ROUTE = BASE | {"connection", "member", "role", "department", "pageId", "menuId", "variant",
                "schemaVersion", "permissionVersion"}
FIELDS = {"visibleFields", "hiddenFields"}
VERIFIED = {"scopeVerified", "filtersVerified"}


def check_identity(item, identity, detail):
    """Local evidence only. Never add these fields to the MCP request."""
    sources = [item]
    if "scope" in item:
        scope = item["scope"]
        if (not isinstance(scope, dict) or not scope or scope.keys() - ROUTE - FIELDS - VERIFIED
                or not verified_scope(scope)):
            raise ValueError("回包权限范围变化")
        if identity.setdefault("scope", frozenset(scope)) != scope.keys():
            raise ValueError("回包权限范围变化")
        sources.append(scope)
    for source in sources:
        for key in VERIFIED.intersection(source):
            identity[key] = source[key]
        for key in ROUTE.intersection(source):
            value = source[key]
            if (not isinstance(value, str) or not value or value != value.strip()
                    or identity.setdefault(key, value) != value):
                raise ValueError("回包身份或权限范围变化")
        for key in FIELDS.intersection(source):
            fields = field_set(source[key])
            if identity.setdefault(key, fields) != fields:
                raise ValueError("可见字段范围变化")
        require_fields(source, {"DETAIL_ID"} if detail else {"BILL_CODE", "BILL_TYPE_CODE"})


def check_access(item, *, row=False, partial=False, detail=False, identity=None, filters=None):
    """Reject explicit denials before using any cached fields or duplicate rows."""
    if not isinstance(item, dict):
        raise ValueError("单据回包格式错误")
    if identity is not None:
        check_identity(item, identity, detail)
    if filters is not None:
        for key in ("filters", "appliedFilters"):
            if key in item:
                if item[key] != filters:
                    raise ValueError("页面筛选与请求不符")
                if identity is not None:
                    identity[key] = True
    flags = ("canView", "canViewHeader", "allowed", "authorized", "permitted", "queryable", "verified", "success")
    access = str(item.get("access", "detail")).strip().lower()
    header_only = access == "header" or detail_restricted(item)
    status = str(item.get("status", "OK")).strip().upper()
    success = ("OK", "SUCCESS", "PARTIAL") if partial else ("OK", "SUCCESS")
    if (not verified_scope(item) or any(item.get(k, True) is not True for k in flags)
            or access not in ("header", "detail") or (detail and header_only) or item.get("denied") or item.get("error")
            or item.get("summaryOnly", False) is not False
            or item.get("code", "OK") not in success or (not row and status not in success)
            or status in ("ERROR", "FAILED", "DENIED", "FORBIDDEN", "UNAUTHORIZED", "E_PERMISSION_DENIED",
                          "PERMISSION_DENIED", "401", "403", "无权限", "无权",
                          "REPORT_SCOPE_UNAVAILABLE", "E_REPORT_SCOPE")
            or (not partial and incomplete(item))):
        raise ValueError("单据可见范围或回包状态未核实，停止该范围")
    for layer in ("coverage", "permissions"):
        if layer in item:
            header_only |= check_access(item[layer], detail=detail, partial=partial, identity=identity, filters=filters)
    return header_only


def incomplete(item):
    return (item.get("complete", True) is not True or item.get("partial") or item.get("truncated")
            or item.get("queriedTypes") != item.get("visibleTypes")
            or item.get("unavailableTypes", []) != [] or str(item.get("status", "")).upper() == "PARTIAL"
            or item.get("code") == "PARTIAL")


def integer(value, minimum):
    if isinstance(value, str) and value.isascii() and value.isdigit():
        value = int(value)
    if type(value) is not int or value < minimum:
        raise ValueError("分页元数据无效")
    return value


def check_date(row, basis, start, end):
    if row.get("DATE_BASIS", basis) != basis:
        raise ValueError("单头与清单的日期口径不一致")
    if basis not in ("BILL_DATE", "SYSTEM_DATE"):
        return
    # 系统日期也可投影为 BILL_DATE。两个值都出现时须为同一天。
    value = row.get("BILL_DATE", row.get(basis))
    if not isinstance(value, str):
        raise ValueError("清单缺少日期")
    day = datetime.fromisoformat(value).date()
    if basis == "SYSTEM_DATE" and "BILL_DATE" in row and "SYSTEM_DATE" in row:
        system = row["SYSTEM_DATE"]
        if not isinstance(system, str) or day != datetime.fromisoformat(system).date():
            raise ValueError("系统日期与清单日期冲突")
    if not start <= day <= end:
        raise ValueError("清单日期超出原查询期间")


def match_list(data):
    if not isinstance(data, dict) or data.keys() - {"scope"} != {"billCodes", "filters", "pages"}:
        raise ValueError("只接受 billCodes、filters、pages 和本地 scope，额外条件请在原报表中核实")
    base = {}
    if "scope" in data:
        check_access(data, identity=base)
        if not BASE <= data["scope"].keys():
            raise ValueError("缺少当前查询身份或权限范围")
    codes = data["billCodes"]
    if not isinstance(codes, list) or not codes or not all(
            isinstance(code, str) and code.strip() and code == code.strip() for code in codes):
        raise ValueError("请按原顺序提供完整单号字符串，保留前导零，核对首尾空格")
    hits = {code: [] for code in codes}
    filters = data["filters"]
    if isinstance(filters, str):
        filters = strict_json(filters)
    if not isinstance(filters, dict):
        raise ValueError("请提供实际清单筛选对象")
    many = "billCodes" in filters
    dimensions = {}
    mode = "FIND_MANY" if many else "LIST"
    bill_type = filters.get("billtypeCode")
    if not many or "billtypeCode" in filters:
        if not isinstance(bill_type, str) or not bill_type.strip() or bill_type != bill_type.strip():
            raise ValueError("请核对类型编码")
    if many:
        batch = filters["billCodes"]
        if (filters.keys() - {"billCodes", "billtypeCode"} or not isinstance(batch, list)
                or not 1 <= len(batch) <= 100 or not all(isinstance(c, str) for c in batch)
                or set(batch) != hits.keys()):
            raise ValueError("FIND_MANY 仅核对本批完整单号及可选的同一类型")
    else:
        for key, column in (("warehouseCode", "WAREHOUSE_CODE"), ("orgCode", "ORG_CODE")):
            if key in filters:
                value = filters[key]
                if not isinstance(value, str) or not value or value.strip() != value or "warehouseCode" not in filters:
                    raise ValueError("请核对仓库及所属机构编码")
                dimensions[column] = value
        if filters.keys() - {"warehouseCode", "orgCode"} != {"billtypeCode", "startDate", "endDate"}:
            raise ValueError("清单须限定一种类型和起止日期，含其他筛选的请求请按原报表核对")
        start, end = date.fromisoformat(filters["startDate"]), date.fromisoformat(filters["endDate"])
        if start > end or start.isoformat() != filters["startDate"] or end.isoformat() != filters["endDate"]:
            raise ValueError("请核对查询起止日期")
    pages = data["pages"]
    if not isinstance(pages, list) or not pages:
        raise ValueError("请提供同一查询的清单回包")
    seen_pages, seen_rows = {}, {}
    blocks = set()
    scope = None
    counts = None
    headers = set()
    identity = None
    header_only = False
    for page in pages:
        # Older pages sometimes repeat only part of the account context. Retain
        # that binding, but require route and field proofs on every scoped page.
        observed = base.copy()
        observed.update((k, v) for k, v in (identity or {}).items() if k in BASE or k == "scope")
        header_only |= check_access(page, partial=True, identity=observed, filters=filters)
        if page.get("code") not in ("OK", "PARTIAL") or page.get("mode") != mode:
            raise ValueError("清单未成功，按原返回原因处理；权限拒绝时停止该范围")
        coverage = page.get("coverage", {})
        if not isinstance(coverage, dict):
            raise ValueError("清单未返回有效的覆盖信息")
        if any(incomplete(layer) for layer in permission_layers(page)):
            blocks.add("数据覆盖不完整")
        # A partial response can hide restricted types entirely, even when unavailableTypes is empty.
        current = (coverage.get("visibleTypes"), coverage.get("queriedTypes"))
        if "visibleTypes" in coverage or "queriedTypes" in coverage:
            visible, queried = current
            if (any(type(v) is not int or v < 1 for v in current)
                    or queried != visible or (bill_type and visible != 1)):
                blocks.add("单据类型覆盖待核")
        if counts is not None and counts != current:
            blocks.add("跨页覆盖范围变化")
        counts = current
        if dimensions and page.get("appliedFilters") != filters:
            raise ValueError("清单回传的筛选范围不一致或缺失")
        paging = page["pagination"]
        header_only |= check_access(paging, identity=observed, filters=filters)
        number = integer(paging["pageNo"], 1)
        size = integer(paging["pageSize"], 1)
        count = integer(paging["totalCount"], 0)
        if size > 100:
            raise ValueError("页大小超出已支持范围")
        rows = page["items"]
        if not isinstance(rows, list):
            raise ValueError("单头列表格式无效")
        for row in rows:
            if check_access(row, row=True, identity=observed, filters=filters):
                headers.add(row["BILL_CODE"])
        if identity is not None and identity != observed:
            raise ValueError("跨页身份、入口或可见字段变化，暂停合并")
        identity = observed
        basis = None if many else page.get("dateBasis")
        if not many:
            if basis is None and rows and all("DATE_BASIS" in r for r in rows):
                basis = rows[0]["DATE_BASIS"]
            if basis not in ("BILL_DATE", "SYSTEM_DATE"):
                blocks.add("日期口径待核")
        signature = (size, count, basis, None if many else page.get("dateField"))
        if scope is not None and scope != signature:
            raise ValueError("页大小、总数或日期口径变化，暂停合并")
        scope = signature
        if number in seen_pages:
            if seen_pages[number] != page:
                raise ValueError("同一页多次返回的内容不同，暂停合并")
            continue
        seen_pages[number] = page
        page_count = max(1, (count + size - 1) // size)
        if number > page_count or len(rows) != min(size, count - (number - 1) * size):
            raise ValueError("页码或本页条数与总数不一致，暂缓判断未命中")
        if "hasMore" in paging and paging["hasMore"] is not (number < page_count):
            raise ValueError("后续页标记与总数冲突")
        for position, row in enumerate(rows, 1):
            code = row["BILL_CODE"]
            kind = row["BILL_TYPE_CODE"]
            if (not isinstance(kind, str) or not kind.strip() or (bill_type and kind != bill_type)
                    or not isinstance(code, str) or not code.strip() or code != code.strip()):
                raise ValueError("清单类型或单号格式不符")
            if many:
                if code not in hits:
                    raise ValueError("返回单号不在本批范围内")
            else:
                check_date(row, basis, start, end)
                if any(row.get(column) != expected for column, expected in dimensions.items()):
                    raise ValueError("返回单头不属于已选仓库或机构")
            # 只在出现同号候选时序列化，保留原始字段和类型的精确比对。
            if code not in seen_rows:
                seen_rows[code] = row
            else:
                prior = seen_rows[code]
                if isinstance(prior, dict):
                    prior = seen_rows[code] = {json.dumps(prior, sort_keys=True)}
                row_key = json.dumps(row, sort_keys=True)
                if row_key in prior:
                    blocks.add("有完全相同的单头记录，需核对重复页或单头身份")
                prior.add(row_key)
            if code in hits:
                hits[code].append([number, position])

    missing = page_count - len(seen_pages)
    unseen = (n for n in range(1, page_count + 1) if n not in seen_pages)
    next_pages = list(islice(unseen, 50)) if missing and not blocks else []
    complete = not blocks and not missing
    statuses = {}
    for code, locations in hits.items():
        locations.sort()
        if not complete:
            statuses[code] = "有候选待核" if locations else "待核"
        elif len(locations) > 1:
            statuses[code] = "同号待选"
        elif locations:
            statuses[code] = "已定位"
        else:
            statuses[code] = "本范围未命中"
    return {
        "输入行数": len(codes), "不同单号数": len(hits), "按不同单号统计": dict(Counter(statuses.values())),
        "清单取齐": complete, "日期口径": basis, "待核原因": sorted(blocks),
        "缺页数": missing, "下一组页码": next_pages, "每页条数": size,
        "逐行": [{"原序号": i, "单号": code, "状态": statuses[code], "页码与行号": hits[code].copy(),
                 **({"仅单头": True} if code in headers or (header_only and hits[code]) else {})}
               for i, code in enumerate(codes, 1)],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    source = parser.parse_args().input
    try:
        result = match_list(strict_json(source.read_text(encoding="utf-8-sig")))
    except (AttributeError, KeyError, TypeError, ValueError, OSError):
        parser.error("请核对清单权限、查询范围和分页")
    print(json.dumps(result, ensure_ascii=False))
