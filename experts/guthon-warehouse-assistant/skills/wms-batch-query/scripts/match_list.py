"""Match complete bill codes to authorized LIST or FIND_MANY pages, without making requests."""
import argparse
import json
from collections import Counter
from datetime import date, datetime
from itertools import islice
from pathlib import Path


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
    if not isinstance(data, dict) or data.keys() != {"billCodes", "filters", "pages"}:
        raise ValueError("只接受 billCodes、filters 和 pages，额外条件请在原报表中核实")
    codes = data["billCodes"]
    if not isinstance(codes, list) or not codes or not all(
            isinstance(code, str) and code.strip() and code == code.strip() for code in codes):
        raise ValueError("请按原顺序提供完整单号字符串，保留前导零，核对首尾空格")
    hits = {code: [] for code in codes}
    filters = data["filters"]
    if isinstance(filters, str):
        filters = json.loads(filters)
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
    for page in pages:
        if page.get("code") not in ("OK", "PARTIAL") or page.get("mode") != mode:
            raise ValueError("清单未成功，按原返回原因处理；权限拒绝时停止该范围")
        coverage = page.get("coverage", {})
        if not isinstance(coverage, dict):
            raise ValueError("清单未返回有效的覆盖信息")
        if page["code"] == "PARTIAL" or coverage.get("unavailableTypes", []) != []:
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
        if (dimensions or "appliedFilters" in page) and page.get("appliedFilters") != filters:
            raise ValueError("清单回传的筛选范围不一致或缺失")
        paging = page["pagination"]
        number = integer(paging["pageNo"], 1)
        size = integer(paging["pageSize"], 1)
        count = integer(paging["totalCount"], 0)
        if size > 100:
            raise ValueError("页大小超出已支持范围")
        rows = page["items"]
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
        if not isinstance(rows, list) or number > page_count or len(rows) != min(size, count - (number - 1) * size):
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
                identity = json.dumps(row, sort_keys=True)
                if identity in prior:
                    blocks.add("有完全相同的单头记录，需核对重复页或单头身份")
                prior.add(identity)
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
        "逐行": [{"原序号": i, "单号": code, "状态": statuses[code], "页码与行号": hits[code].copy()}
               for i, code in enumerate(codes, 1)],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    source = parser.parse_args().input
    try:
        result = match_list(json.loads(source.read_text(encoding="utf-8-sig")))
    except (AttributeError, KeyError, TypeError, ValueError, OSError) as error:
        parser.error(f"请核对清单范围与分页。{error}")
    print(json.dumps(result, ensure_ascii=False))
