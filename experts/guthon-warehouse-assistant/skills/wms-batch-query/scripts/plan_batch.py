"""Prepare read-only wms.queryReportByPage arguments offline, preserving input order."""
import argparse
import json
import re
from pathlib import Path


def positive(value, name, maximum=None):
    if not re.fullmatch(r"[1-9][0-9]{0,5}", str(value)):
        raise ValueError(f"{name} 应为正整数，最多 6 位")
    number = int(value)
    if maximum is not None and number > maximum:
        raise ValueError(f"{name} 超过 {maximum}")
    return number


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


def check_item(item, default_size):
    allowed = {"pageId", "operation", "filters", "pageNo", "pageSize"}
    if not isinstance(item, dict) or item.keys() - allowed:
        raise ValueError("批内存在不支持的字段")
    page = item.get("pageId")
    operation = item.get("operation")
    filters = item.get("filters", {})
    if not isinstance(page, str) or not page.strip() or not isinstance(filters, dict):
        raise ValueError("每项须指定页面，filters 须为对象")
    if page == "BILLS":
        if operation in ("FIND", "DETAIL"):
            required = {"billCode"}
        elif operation in ("LIST", "SUM"):
            required = {"billtypeCode", "startDate", "endDate"}
        else:
            raise ValueError("不支持该单据操作")
        if not required <= filters.keys() <= required | {"billtypeCode"}:
            raise ValueError("单据条件缺失或有当前操作不支持的筛选")
        if any(not isinstance(v, str) or not v.strip() or len(v) > 128 for v in filters.values()):
            raise ValueError("单号及筛选值须保留为非空原文，最长 128 字符")
    elif page.strip().upper() in ("BATCH", "REPORTS", "SEARCH", "BILLS") or operation not in ("REPORT", "QUERY"):
        raise ValueError("原生报表只支持只读取数")
    positive(item.get("pageNo", 1), "pageNo")
    return positive(item.get("pageSize", default_size), "pageSize", 100)


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def prepare(data):
    if not isinstance(data, dict):
        raise ValueError("请提供批量参数对象")
    cap = data.get("batch")
    if not isinstance(cap, dict) or cap.get("pageId") != "BATCH" or cap.get("operation") != "BATCH":
        raise ValueError("当前连接未声明兼容的 BATCH")
    limit = min(50, positive(cap.get("maxRequests"), "maxRequests"))
    budget = min(1000, positive(cap.get("maxTotalPageSize"), "maxTotalPageSize"))
    default_size = positive(cap.get("defaultPageSize", 10), "defaultPageSize", 100)
    if "billCodes" in data:
        allowed = {"batch", "billCodes", "billtypeCode", "operation"}
        if data.keys() - allowed:
            raise ValueError("按单号组批有额外条件，请改用 requests 保留完整筛选")
        requests = bill_requests(data)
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
    for item in requests:
        cost = check_item(item, default_size)
        encoded = compact(item)
        # GSS checks Java string length in UTF-16 code units, including JSON punctuation.
        length = len(encoded.encode("utf-16-le")) // 2
        if length + wrapper_size > 96000 or cost > budget:
            raise ValueError("单项已超过批量限制")
        if current and (len(current) >= limit or size + cost > budget or chars + length + 1 > 96000):
            batches.append(arguments(offset, current))
            offset += len(current)
            current = []
            size = 0
            chars = wrapper_size
        chars += length + int(bool(current))
        current.append(encoded)
        size += cost
    batches.append(arguments(offset, current))
    return batches


def arguments(offset, encoded):
    filters = '{"requests":[' + ",".join(encoded) + ']}'
    return {"offset": offset, "arguments": {"pageId": "BATCH", "operation": "BATCH", "filters": filters}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    source = parser.parse_args().input
    try:
        plan = prepare(json.loads(source.read_text(encoding="utf-8-sig")))
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(compact(plan))
