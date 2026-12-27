"""Reconcile local BATCH/DETAIL replies and plan only outstanding pages. No network."""
import argparse
import json
from collections import Counter
from pathlib import Path

from match_list import BASE, check_access, integer
from plan_batch import compact, prepare, strict_json


ERRORS = {"E_PERMISSION_DENIED": "无权", "E_BILL_NOT_UNIQUE": "同号待选",
          "E_BILL_NOT_FOUND": "本范围未命中", "DETAIL_NOT_CONFIGURED": "明细未配置"}
DETAIL_COLUMNS = {"DETAIL_ID", "PARTSNAME_NAME", "GOODS_SPEC", "GOODS_MATERIAL",
                  "GOODS_NUM", "GOODS_WEIGHT", "PARTSNAME_WEIGHTUNIT"}


def checked(item, identity, **options):
    check_access(item, detail=True, identity=identity, **options)


def record(result, request, job, size, identity):
    """Accept a complete page once. If a later page fails, withhold the whole bill."""
    page = request.get("pageNo", 1)
    code = result["code"]
    if code == "E_PERMISSION_DENIED":
        job["status"] = "无权"
        return
    if code != "OK":
        # The service uses status=error for both terminal and per-item failures.
        if str(result.get("status", "error")).lower() != "error":
            raise ValueError("子项状态不一致")
        checked({k: v for k, v in result.items() if k not in ("code", "status")}, identity, filters=request["filters"])
        if code == "E_BILL_NOT_FOUND" and {"bill", "items", "pagination", "candidates"} & result.keys():
            raise ValueError("未命中状态与返回内容不符")
        if code == "E_BATCH_ITEM_FAILED" and page not in job["retried"] and not (
                {"bill", "items", "pagination", "coverage", "candidates"} & result.keys()):
            job["retried"].add(page)
            return
        # A later miss contradicts the verified first page. Never turn it into an absent bill.
        job["status"] = "待核" if job["done"] else ERRORS.get(code, "待核")
        return

    filters = request["filters"]
    checked(result, identity, filters=filters)
    bill, window, rows = result["bill"], result["pagination"], result["items"]
    checked(bill, identity, row=True, filters=filters)
    checked(window, identity, filters=filters)
    kind = bill["BILL_TYPE_CODE"]
    if (result.get("mode") != "DETAIL" or bill["BILL_CODE"] != filters["billCode"]
            or not isinstance(kind, str) or not kind or kind.strip() != kind
            or kind != filters.get("billtypeCode", kind)
            or not isinstance(rows, list)):
        raise ValueError("单号或单据类型未核实")
    count = integer(window["totalCount"], 0)
    pages = max(1, (count + size - 1) // size)
    signature = (compact(bill, sort_keys=True), count)
    if (integer(window["pageNo"], 1) != page or integer(window["pageSize"], 1) != size
            or page > pages or pages > 999999 or page in job["done"]
            or job.get("signature", signature) != signature
            or len(rows) != min(size, count - (page - 1) * size)
            or window.get("hasMore", page < pages) is not (page < pages)):
        raise ValueError("单头或分页不一致")
    present = set()
    for row in rows:
        checked(row, identity, row=True, filters=filters)
        key = row["DETAIL_ID"]
        present.update(DETAIL_COLUMNS.intersection(row))
        if (type(key) not in (str, int) or not str(key).strip() or str(key).strip() != str(key)
                or str(key) in job["ids"] or row.get("BILL_CODE", bill["BILL_CODE"]) != bill["BILL_CODE"]
                or ("ORG_CODE" in bill and row.get("ORG_CODE", bill["ORG_CODE"]) != bill["ORG_CODE"])
                or row.get("BILL_TYPE_CODE", kind) != kind):
            raise ValueError("明细身份或归属不一致")
        job["ids"].add(str(key))
    if (not present <= identity.get("visibleFields", present)
            or present.intersection(identity.get("hiddenFields", ()))):
        raise ValueError("明细字段未核实")
    job.update(signature=signature, pages=pages)
    job["done"].add(page)
    if len(job["done"]) == pages:
        job["status"] = "已取齐" if count else "零行"


def collect(batch, response, jobs, size, context):
    if (not isinstance(response, dict) or response.get("mode") != "BATCH"
            or response.get("code") not in ("OK", "PARTIAL")):
        raise ValueError("批量返回缺项或协议不符")
    shared = context.copy()
    # Only the outer BATCH code may describe mixed item outcomes. Coverage stays strict.
    checked({key: value for key, value in response.items() if key != "code"}, shared)
    requests = json.loads(batch["arguments"]["filters"])["requests"]
    items = response.get("items")
    if not isinstance(items, list) or len(items) != len(requests):
        raise ValueError("批量返回缺项或协议不符")
    # Correlate by the service's one-based index, never by reply order.
    indices = {}
    for item in items:
        index = integer(item["index"], 1)
        if index > len(requests) or index in indices:
            raise ValueError("批内序号重复或越界")
        indices[index] = item
    for index, request in enumerate(requests, 1):
        job = jobs[request["filters"]["billCode"]]
        item = indices[index]
        try:
            identity = shared.copy()
            checked(item, identity, filters=request["filters"])
            result = item["result"]
            if response["code"] == "OK" and result.get("code") not in ("OK", "E_PERMISSION_DENIED"):
                raise ValueError("整批状态与子项不符")
            if job["status"] == "待续查" or result.get("code") == "E_PERMISSION_DENIED":
                record(result, request, job, size, identity)
                if job["status"] != "无权" and job.setdefault("identity", identity) != identity:
                    raise ValueError("续页入口或字段权限变化")
        except (ValueError, TypeError, AttributeError, KeyError):
            if job["status"] != "无权":
                job["status"] = "待核"


def pending(cap, jobs, size):
    requests = []
    for job in jobs.values():
        if job["status"] == "待续查":
            for number in range(1, job["pages"] + 1):
                if number not in job["done"]:
                    requests.append({**job["request"], "pageNo": number, "pageSize": size})
                    # Bound work even if a reply claims a very large number of pages.
                    if len(requests) == 50:
                        break
        if len(requests) == 50:
            break
    return prepare({"batch": cap, "requests": requests}) if requests else []


def resume_details(data):
    scope, query, rounds = data["scope"], data["query"], data["rounds"]
    if (not isinstance(scope, dict) or not BASE <= scope.keys()
            or query.get("operation") != "DETAIL" or "billCodes" not in query or not isinstance(rounds, list)):
        raise ValueError("仅支持同一任务、员工、权限及连接下的精确单号明细查询")
    batches = prepare(query)
    cap = query["batch"]
    size = int(cap.get("defaultPageSize", 10))
    base = {}
    # The capability's pageId identifies the BATCH transport, not the employee's source page.
    for item in (data, query, {k: v for k, v in cap.items() if k != "pageId"}):
        checked(item, base)
    jobs = {}
    for batch in batches:
        for request in json.loads(batch["arguments"]["filters"])["requests"]:
            jobs[request["filters"]["billCode"]] = dict(request=request, pages=1, ids=set(), done=set(),
                                                       retried=set(), status="待续查")
    prior = None
    for turn in rounds:
        context = base.copy()
        checked(turn, context)
        replies = turn["responses"]
        if ("scope" not in turn or (prior is not None and prior != context)
                or not batches or not isinstance(replies, list) or len(replies) != len(batches)):
            raise ValueError("权限或批次变化，暂停续查")
        prior = context
        for batch, reply in zip(batches, replies):
            collect(batch, reply, jobs, size, context)
        batches = pending(cap, jobs, size)

    lines = []
    for i, code in enumerate(query["billCodes"], 1):
        job = jobs[code]
        line = {"原序号": i, "状态": job["status"]}
        if job["status"] in ("已取齐", "零行"):
            line["明细行数"] = len(job["ids"])
        lines.append(line)
    totals = Counter(job["status"] for job in jobs.values())
    return {"按不同单号统计": dict(totals), "逐行": lines, "续查": [batch["arguments"] for batch in batches]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    try:
        report = resume_details(strict_json(parser.parse_args().input.read_text(encoding="utf-8-sig")))
    except (ValueError, TypeError, AttributeError, KeyError, OSError):
        parser.error("本批未能核实，请检查当前身份、权限、单号和回包序号")
    print(compact(report))
