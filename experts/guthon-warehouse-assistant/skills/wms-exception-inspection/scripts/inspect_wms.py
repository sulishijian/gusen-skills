"""Inspect already authorized report pages locally. No network or state changes."""
import argparse
import json
import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

# Optional templates apply only after the caller confirms current Schema and meanings.
TEMPLATES = {
    "stock": ("SNAPSHOT_DATE", "GOODS_NUM", "GOODS_WEIGHT"),
    "warning": ("MESSAGE_DATE", "HAND_STATE_STR"),
    "receiving": ("RECEIVING_DATE", "ENTER_STATUSSTR"),
    "dispatch": ("OCONSIGN_DATE", "OCONSIGN_DETAIL_NNUM", "OCONSIGN_DETAIL_NWEIGHT"),
    "pickup": ("OFORECAST_DATE", "OFORECAST_DETAIL_OUTNUM", "OFORECAST_DETAIL_OUTWEIGHT"),
    "count": ("INVENTOR_DATE", "HAND_NUM", "HAND_WEIGHT"),
    "ledger": ("RECONCILIATION_DATE", "DIFFER_NUM", "DIFFER_WEIGHT"),
    "transfer": ("TFORECAST_DATE", "TFORECAST_DETAIL_ONUM", "TFORECAST_DETAIL_OWEIGHT"),
    "transit": ("ALLOTOUT_DATE", "ALLOTOUT_DETAIL_NUM", "ALLOTOUT_DETAIL_WEIGHT"),
    "vehicle": ("APPOINTMENT_DATE", "QUEUE_STATE_STR"),
    "fee": ("FEE_DATE", "DATAS_DETAIL_INMONEY"),
    "approval": ("BILL_DATE", "DATA_OPTSTATE"),
}
STATE = {"warning": "预警待处理", "receiving": "收货待入库", "vehicle": "车辆待调度", "approval": "待审核"}
RECHECK = {"warning": "核对预警是否已处理", "receiving": "核对验收和实际入库记录",
           "vehicle": "核对本趟签到、排队和调度状态", "approval": "核对单据最新状态和当前流程节点"}
KILOGRAMS = {"吨": 1000, "t": 1000, "T": 1000, "千克": 1, "公斤": 1, "kg": 1, "KG": 1}
GAPS = {"dispatch": ("已安排未实提", "实提超安排"), "pickup": ("提单未提完", "实提超需求"),
        "transfer": ("过户预报待执行", "过户量超预报"), "transit": ("调拨到库待核", "实入超实拨")}
DIMENSIONS = ("project", "account", "org", "warehouse")
IDENTITY = ("member", "department", "role", "connection", "epoch")
ERRORS = (ValueError, KeyError, TypeError, AttributeError, InvalidOperation, OverflowError)
DENY = {"DENIED", "FORBIDDEN", "E_PERMISSION_DENIED", "PERMISSION_DENIED", "UNAUTHORIZED", "401", "403",
        "无权", "无权限", "权限不足"}
WMS_TOOL = re.compile(r"wms\.[A-Za-z][A-Za-z0-9_]*")
PRIVATE = re.compile(
    r"手机|电话|证件|身份证|联系方式|地址|备注|司机|车牌|车号|经办人|操作员|姓名|联系人|提货人|密码|令牌|密钥|邮箱|"
    r"PHONE|MOBILE|CONTACT|TEL(?:EPHONE)?(?:NO|NUM|NUMBER)?$|EMAIL|IDCARD|IDNUMBER|IDNO$|"
    r"DRIVER|PLATENO|CARNUM|CARNO|REMARK|PASSWORD|TOKEN|SECRET|EMPLOYEE|OPERATOR|ADDRESS")
MONEY = re.compile(r"金额|应收|单价|价格|费率|MONEY|AMOUNT|PRICE|COST")


def require(valid):
    if not valid:
        raise ValueError("缺少有效证据")


def text(value):
    require(isinstance(value, str) and value and value == value.strip())
    return value


def safe_field(name, allow_money=False):
    normalized = "".join(c for c in unicodedata.normalize("NFKC", text(name)).upper() if c.isalnum())
    require(normalized and not PRIVATE.search(normalized) and (allow_money or not MONEY.search(normalized)))


def unique(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result))
    return result


def evidence(data, source):
    yield data
    yield source
    for page in source.get("pages", []):
        yield page
        yield from page.get("rows", page.get("items", []))


def limits(data, source, scope):
    # An explicit restriction on a job, page or row overrides old detail on that page.
    flags = set()
    for item in checked_layers(data, source):
        access = str(item.get("access", "detail")).strip().lower()
        code, status = (str(item.get(k, "OK")).strip().upper() for k in ("code", "status"))
        if ({access.upper(), code, status} & DENY or item.get("denied", False) is not False
                or any(item.get(k, True) is not True for k in ("canView", "authorized", "permitted", "allowed"))):
            return {"无权"}
        if (item.get("summaryOnly", False) is not False or
                any(item.get(k, True) is not True for k in ("canViewDetail", "detailAllowed"))):
            flags.add("仅汇总")
        if source["rule"] == "fee" and access != "summary" and "permittedFacts" in item:
            facts = item["permittedFacts"]
            if not isinstance(facts, list) or "金额" not in facts:
                flags.add("仅汇总")
        if access == "summary" or status in ("SUMMARY", "仅汇总"):
            flags.add("仅汇总")
        elif access == "unavailable":
            flags.add("未接入")
        elif access != "detail":
            flags.add("待核")
        if (item.get("scope", scope) != scope or any(item.get(k, v) != v for k, v in scope.items())
                or any(k in item and k not in scope for k in IDENTITY) or item.get("verified", True) is not True
                or item.get("pageId", source.get("pageId")) != source.get("pageId")
                or item.get("success", True) is not True or item.get("error") or item.get("queryable", True) is not True
                or code not in ("OK", "SUCCESS", "PARTIAL") or status in ("ERROR", "FAILED", "FAILURE", "FAIL", "查询失败")
                or ((item is data or item is source) and status not in ("OK", "SUCCESS", "PARTIAL"))
                or ("tool" in item and not WMS_TOOL.fullmatch(text(item["tool"])))):
            flags.add("待核")
        if (item.get("complete", True) is not True or item.get("partial") or "PARTIAL" in (status, code)
                or item.get("unavailableTypes") or item.get("truncated")
                or (item is data or item is source) and item.get("hasMore")):
            flags.add("未取齐")
    return flags


def checked_layers(data, source):
    for item in evidence(data, source):
        yield item
        for field in ("coverage", "permissions"):
            if field in item:
                meta = item[field]
                require(isinstance(meta, dict) and not meta.keys() & {"permissions", "coverage"})
                yield meta


def number(value):
    result = Decimal(str(value))
    require(result.is_finite() and len(result.as_tuple().digits) <= 38 and -38 <= result.as_tuple().exponent <= 38)
    return result


def day(value):
    stamp = datetime.fromisoformat(text(value))
    require(stamp.tzinfo is None)
    return stamp.date()


def local_time(value):
    # Day-only dates must never be interpreted as a midnight time limit.
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2})?", text(value)))
    return datetime.fromisoformat(value)


def deadline_risk(source, get, end):
    columns = fields_for(source)
    require(columns["deadline"] not in {columns["value"], columns["date"], TEMPLATES[source["rule"]][0]})
    now, due = local_time(source["asOf"]), local_time(get("deadline"))
    require(now.date() == end)
    minutes = source.get("noticeMinutes", 0)
    require(type(minutes) is int and minutes >= 0)
    remaining = due - now
    if remaining > timedelta(minutes=minutes):
        return []
    label = "已超时" if due < now else "已到截止时间" if due == now else "即将到时"
    return [{"issue": STATE[source["rule"]] + "，" + label, "asOf": now.isoformat(),
             "deadline": due.isoformat(), "noticeMinutes": minutes, "nextCheck": RECHECK[source["rule"]]}]


def converted(value, unit, target, kind):
    if unit == target:
        return value
    require(kind == "weight" and unit in KILOGRAMS and target in KILOGRAMS)
    return value * KILOGRAMS[unit] / KILOGRAMS[target]


def demand_risk(source, get, kind, free):
    # Compare once per authorized balance, never sum copies of that balance.
    require(source.get("demandVerified") is True and source["demandAsOf"] == source["asOf"])
    field = "demand" + kind.title()
    unit = text(get(kind + "Unit"))
    with localcontext() as ctx:
        ctx.prec = 120
        need = converted(number(get(field)), text(get(field + "Unit")), unit, kind)
        require(need >= 0 and 0 <= free <= number(get(kind)))
        if need <= free:
            return []
        return [{"issue": "本批可供不足", "metric": kind, "value": str(need - free), "unit": unit,
                 "demand": str(need), "available": str(free), "asOf": source["asOf"],
                 "nextCheck": "核对共用批次需求、已有占用和允许替代的批次"}]


def page_number(value):
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    require(type(value) is int)
    return value


def fields_for(source):
    rule = source["rule"]
    stamp, *values = TEMPLATES[rule]
    columns = dict(date=stamp, warehouse="WAREHOUSE_NAME", org="ORG_NAME", expiry="VALIDITY_DATE", differences="DIFFER_COUNT",
                   qtyUnit="PARTSNAME_NUMUNIT", weightUnit="PARTSNAME_WEIGHTUNIT")
    columns.update(zip(("qty", "weight") if len(values) == 2 else ("value",), values))
    if rule in ("pickup", "transfer"):
        columns.update(planQty="GOODS_NUM", planWeight="GOODS_WEIGHT")
    if rule == "stock":
        columns.update(qtyFree="GOODS_SUPPLYNUM", weightFree="GOODS_SUPPLYWEIGHT",
                       qtyLock="GOODS_SLOCKNUM", weightLock="GOODS_SLOCKWEIGHT")
        if source.get("duplicateCoils"):
            columns.update(coil="GOODS_CODESTR2", stockCode="GOODS_CODEBILL",
                           ownerCode="COMPANY_CODE", origin="PRODUCTAREA_NAME")
    if rule == "vehicle":
        columns["warehouse"] = "QUEUE_WAREHOUSENAME"
    if rule == "transit":
        columns.update(inQty="actualInboundQty", inWeight="actualInboundWeight",
                       inQtyUnit="actualInboundQtyUnit", inWeightUnit="actualInboundWeightUnit")
    columns.update(source.get("fields", {}))
    return columns


def stock_metric(source, get, kind, missing, incomplete):
    # 可供缺失仍可用已核实的同口径总锁定与实物核对，分项锁定绝不相加。
    physical, unit = number(get(kind)), text(get(kind + "Unit"))
    results, amounts = [], {}
    with localcontext() as ctx:
        ctx.prec = 120
        for suffix, label in (("", "实物"), ("Free", "可供"), ("Lock", "总锁定")):
            field = kind + suffix
            try:
                current = physical if not suffix else number(get(field))
                if suffix and field + "Unit" in source.get("fields", {}):
                    current = converted(current, text(get(field + "Unit")), unit, kind)
                amounts[field] = current
            except ERRORS:
                missing.append(field)
                continue
            if current < 0 or (physical >= 0 and current > physical):
                issue = label + ("为负待核" if current < 0 else "超实物待核")
                finding = {"issue": issue, "metric": kind, "value": str(current),
                           "physical": str(physical), "unit": unit}
                if 0 <= physical < current:
                    finding["excess"] = str(current - physical)
                results.append(finding)
        demand = "demand" + kind.title()
        if demand in source.get("fields", {}):
            try:
                require(not incomplete and not results and len(amounts) == 3)
                results.extend(demand_risk(source, get, kind, amounts[kind + "Free"]))
            except ERRORS:
                missing.append(demand)
    return results


def inspect_metric(rule, get, kind, plan_unit=False):
    value = number(get(kind))
    if rule != "ledger":
        text(get(kind + "Unit"))
    if rule in ("pickup", "transfer", "transit"):
        with localcontext() as ctx:
            ctx.prec = 120
            if rule == "transit":
                prefix = "in" + kind.title()
                planned, actual = value, number(get(prefix))
                measured, target = text(get(prefix + "Unit")), text(get(kind + "Unit"))
                actual = converted(actual, measured, target, kind)
            else:
                planned, actual = number(get("plan" + kind.title())), value
                if plan_unit:
                    planned = converted(planned, text(get("plan" + kind.title() + "Unit")),
                                        text(get(kind + "Unit")), kind)
            require(planned >= 0 and actual >= 0)
            value = planned - actual
    if not value:
        return []
    if rule in GAPS:
        issue = GAPS[rule][value < 0]
    else:
        issue = "盘点差异" if rule == "count" else "库存台账差异"
    item = {"issue": issue, "metric": kind, "value": str(value)}
    if rule == "dispatch" and value < 0:
        # A signed remainder is a handover clue, not proof of a policy breach.
        item.update(basis="未实提余量", nextCheck="按来源行核对安排量、累计净实提和适用容差")
    if rule != "ledger":
        item["unit"] = text(get(kind + "Unit"))
    return [item]


def live_balance(get):
    qty, weight = number(get("qty")), number(get("weight"))
    require(qty >= 0 and weight >= 0)
    text(get("qtyUnit"))
    text(get("weightUnit"))
    return qty > 0 or weight > 0


def stock_age(source, get, end, results, missing):
    """Age is one-based. Keep elapsed calendarDays for older handover clients."""
    limit = source["backlogDays"]
    operator = source.get("ageOp", "gte")
    native = "ageDays" in source["fields"]
    timing = {}
    try:
        # Fallback is allowed only for a verified date-only source. Never replace a
        # withheld, invalid or partially populated age column with an inferred value.
        if native:
            age = number(get("ageDays"))
        else:
            start = day(get("waitSince"))
            timing["since"] = start.isoformat()
            age = (end - start).days + 1
        require(1 <= age <= end.toordinal() and age == int(age))
    except ERRORS:
        missing.append("ageDays" if native else "waitSince")
        return
    if age > limit or (operator == "gte" and age == limit):
        results.append({"issue": "库龄达到提醒阈值", "ageDays": int(age),
                        "calendarDays": int(age) - 1, "thresholdDays": limit,
                        "ageOp": operator, "asOf": end.isoformat(), **timing})


def timing_checks(source, get, end, results, missing):
    """Only called for unresolved work or confirmed live balances."""
    rule = source["rule"]
    fields = source.get("fields", {})
    if rule == "pickup" or rule in ("stock", "dispatch") and ("noticeDays" in source or "expiry" in fields):
        try:
            require(rule == "pickup" or "expiry" in fields)
            expiry = day(get("expiry"))
            remaining = (expiry - end).days
            if remaining <= source.get("noticeDays", 0):
                name, check = {
                    "pickup": ("提单", "核对有效期变更、已安排和实际提走量"),
                    "dispatch": ("发货通知", "核对延期、取消及实提记录"),
                    "stock": ("在库物资", "核对批次、保质期及最新质检记录"),
                }[rule]
                label = "已过期" if remaining < 0 else "今日到期" if remaining == 0 else "临期"
                results.append({"issue": name + label, "remainingDays": remaining, "expiry": expiry.isoformat(),
                                "asOf": end.isoformat(), "nextCheck": check})
        except ERRORS:
            missing.append("expiry")
    if "backlogDays" not in source and "backlogMinutes" not in source:
        return
    if rule == "stock" and "backlogDays" in source:
        stock_age(source, get, end, results, missing)
        return
    try:
        # 进入待办的时间独立于开单时间。库龄另按已核实的在库起算日。
        since = get("waitSince")
        if "backlogMinutes" in source:
            now, start = local_time(source["asOf"]), local_time(since)
            require(now.date() == end and start <= now)
            elapsed, limit = (now - start) // timedelta(minutes=1), source["backlogMinutes"]
            timing = dict(waitingMinutes=elapsed, thresholdMinutes=limit, asOf=now.isoformat(), since=start.isoformat())
        else:
            start = day(since)
            require(start <= end)
            elapsed, limit = (end - start).days, source["backlogDays"]
            timing = dict(calendarDays=elapsed, thresholdDays=limit, asOf=end.isoformat(), since=start.isoformat())
        if elapsed >= limit:
            label = "库龄达到提醒阈值" if rule == "stock" else "未结积压待核"
            results.append({"issue": label, **timing})
    except ERRORS:
        missing.append("waitSince")


def inspect_row(source, get, end, missing=None, partial=False):
    if missing is None:
        missing = []
    rule = source["rule"]
    if rule in STATE:
        state = text(get("value"))
        waiting, done = source["pending"], source["clear"]
        require(isinstance(waiting, list) and isinstance(done, list) and not set(waiting).intersection(done))
        require(state in waiting or state in done)
        if state in done:
            return []
        results = [{"issue": STATE[rule]}]
        if "deadline" in source.get("fields", {}) or "noticeMinutes" in source:
            try:
                results.extend(deadline_risk(source, get, end))
            except ERRORS:
                missing.append("deadline")
        timing_checks(source, get, end, results, missing)
        return results
    if rule == "fee":
        value = number(get("value"))
        return [{"issue": "未收费金额待核", "value": str(value),
                 "unit": text(source["currency"])}] if value else []
    results = []
    for kind in ("qty", "weight"):
        try:
            if rule == "stock":
                metrics = stock_metric(source, get, kind, missing, partial)
            else:
                metrics = inspect_metric(rule, get, kind, "plan" + kind.title() + "Unit" in source.get("fields", {}))
            results.extend(metrics)
        except ERRORS:
            missing.append(kind)
    if rule == "ledger":
        try:
            discrepancies = page_number(get("differences"))
            require(discrepancies >= 0)
            if discrepancies:
                results.append({"issue": "台账明细差异待核", "value": discrepancies, "unit": "条"})
        except ERRORS:
            missing.append("differences")
    if rule in GAPS and results and all(Decimal(item["value"]) > 0 for item in results):
        timing_checks(source, get, end, results, missing)
    if rule == "stock" and ("expiry" in source.get("fields", {}) or any(
            k in source for k in ("noticeDays", "backlogDays", "backlogMinutes"))):
        try:
            if live_balance(get):
                timing_checks(source, get, end, results, missing)
        except ERRORS:
            missing.append("physical")
    return results


def get_pages(source, scope):
    seen, signature = {}, None
    incomplete = (source.get("complete", True) is not True or bool(source.get("partial"))
                  or bool((source.get("coverage") or {}).get("unavailableTypes")))
    for page in source["pages"]:
        require(page.get("scope", scope) == scope and page.get("pageId", source["pageId"]) == source["pageId"])
        require(all(page.get(k, v) == v for k, v in scope.items()))
        require(page.get("status", "ok") == "ok" and page.get("code", "OK") in ("OK", "PARTIAL"))
        require(page.get("access", "detail") == "detail" and page.get("queryable", True) is True)
        require(page.get("success", True) is True and not page.get("error"))
        incomplete |= (page.get("code") == "PARTIAL" or bool(page.get("coverage", {}).get("unavailableTypes"))
                       or bool(page.get("partial")) or page.get("complete") is False)
        info = page.get("pagination", page)
        no, size, count = (page_number(info[key]) for key in ("pageNo", "pageSize", "totalCount"))
        require(no > 0 and size > 0 and count >= 0)
        require(signature is None or signature == (size, count))
        signature = size, count
        n = max(1, (count + size - 1) // size)
        rows = page.get("rows", page.get("items"))
        require(no <= n and isinstance(rows, list) and len(rows) == min(size, count - size * (no - 1)))
        require(info.get("hasMore", no < n) is (no < n))
        require(no not in seen or rows == seen[no])
        seen[no] = rows
    require(seen)
    return seen, incomplete or len(seen) != n


def check_scope(row, columns, scope, verified):
    require(row.get("scope", scope) == scope and row.get("access", "detail") == "detail")
    for dim in (*DIMENSIONS, *IDENTITY):
        if dim not in scope:
            continue
        require(row.get(dim, scope[dim]) == scope[dim])
        # A caller-supplied alias or filter cannot hide a conflicting native dimension.
        native = {"warehouse": ("WAREHOUSE_NAME", "QUEUE_WAREHOUSENAME", "仓库", "仓库名称"),
                  "org": ("ORG_NAME", "机构", "机构名称")}.get(dim, ())
        require(all(row[n] == scope[dim] for n in native if n in row))
        key = columns.get(dim, dim)
        if key in row:
            require(row[key] == scope[dim])
        elif dim in ("warehouse", "org"):
            require(dim in verified)
    key = columns["date"]
    if key in row:
        require(date.fromisoformat(scope["start"]) <= day(row[key]) <= date.fromisoformat(scope["end"]))
    else:
        require("date" in verified)


def validate_checks(source, columns, end):
    rule = source["rule"]
    if "ageOp" in source:
        require(rule == "stock" and "backlogDays" in source and source["ageOp"] in ("gt", "gte"))
    if "asOf" in source and (rule in GAPS or "backlogDays" in source):
        require(day(source["asOf"]) == end)
    if "noticeDays" in source:
        require(rule in ("pickup", "dispatch", "stock"))
        require(type(source["noticeDays"]) is int and source["noticeDays"] >= 0)
    if "noticeDays" in source or "expiry" in source.get("fields", {}):
        require(rule == "pickup" or rule in ("stock", "dispatch") and "expiry" in source.get("fields", {}))
        require(columns["expiry"] not in (columns["date"], TEMPLATES[rule][0], columns.get("waitSince")))
    backlog = [k for k in ("backlogDays", "backlogMinutes") if k in source]
    if backlog:
        require(len(backlog) == 1 and (rule in STATE or rule in GAPS or rule == "stock"))
        threshold = source[backlog[0]]
        require(type(threshold) is int and threshold >= 0)
        if "ageDays" in columns and rule == "stock" and "backlogDays" in source:
            require(all(name != columns["ageDays"] for k, name in columns.items() if k != "ageDays"))
        else:
            require(columns["waitSince"] not in {columns["date"], TEMPLATES[rule][0], columns.get("deadline")})
    if "duplicateCoils" in source:
        require(rule == "stock" and type(source["duplicateCoils"]) is bool)
    if rule == "stock":
        metrics = [columns[k + suffix] for k in ("qty", "weight") for suffix in ("", "Free", "Lock")]
        if source.get("duplicateCoils"):
            metrics.extend(columns[k] for k in ("ownerCode", "origin", "coil", "stockCode"))
        require(len(set(metrics)) == len(metrics))


def record_coil(get, key, identities, groups):
    if not live_balance(get):
        return
    # 空余量和负库存不作重复在库证据；件重一边为零时先核实实物状态。
    require(number(get("qty")) > 0 and number(get("weight")) > 0)
    owner, origin, coil, stock = (text(get(k)) for k in ("ownerCode", "origin", "coil", "stockCode"))
    require(identities.setdefault((owner, stock), (origin, coil)) == (origin, coil))
    groups.setdefault((owner, origin, coil), {}).setdefault(stock, key)


def inspect_source(source, scope, incomplete=False, job=None, omitted=None):
    rule = source["rule"]
    require(rule in TEMPLATES and source["scope"] == scope)
    for dim in scope:
        require(source.get(dim, scope[dim]) == scope[dim])
    access = source["access"]
    if access == "denied":
        return {"status": "无权"}
    if access == "unavailable":
        return {"status": "未接入"}
    require(source.get("success", True) is True and not source.get("error")
            and source.get("queryable", True) is True)
    if "tool" in source:
        require(WMS_TOOL.fullmatch(text(source["tool"])))
    if access == "summary":
        result = {"status": "仅汇总"}
        count = source.get("exceptionCount")
        if (type(count) is int and count >= 0 and source.get("complete") is True
                and not source.get("pages") and source.get("status", "ok") == "ok"
                and not source.get("partial") and not (source.get("coverage") or {}).get("unavailableTypes")
                and source.get("code", "OK") == "OK"):
            result["exceptionCount"] = count
        return result
    require(access == "detail" and source.get("effective") is True and source.get("code", "OK") == "OK"
            and source.get("status", "ok") == "ok")
    text(source["pageId"])
    if rule == "stock":
        # 库存记录的入库日不能用作余额快照日。
        require(day(source["asOf"]) == date.fromisoformat(scope["end"]))
    keys = source["keys"]
    require(isinstance(keys, list) and keys and all(text(k) for k in keys))
    for key in keys:
        safe_field(key)
    for kind, field in source.get("fields", {}).items():
        safe_field(field, allow_money=rule == "fee" and kind == "value")
    verified = source.get("filtered", [])
    require(isinstance(verified, list) and set(verified) <= {"warehouse", "org", "date"})
    pages, partial = get_pages(source, scope)
    omitted = omitted if omitted is not None else omissions(job or {}, source)
    if rule == "stock" and "backlogDays" in source:
        # Resolve one age basis for the entire snapshot, including sparse pages.
        fields = source.get("fields", {})
        if ("storage_days" in omitted or "waitSince" not in fields or
                any("STORAGE_DAYS" in row for rows in pages.values() for row in rows)):
            source = dict(source, fields={"ageDays": "STORAGE_DAYS", **fields})
        if "storage_days" in omitted:
            omitted = omitted | {source["fields"]["ageDays"].casefold()}
    columns = fields_for(source)
    end = date.fromisoformat(scope["end"])
    validate_checks(source, columns, end)
    if rule == "stock":
        declared = {k for k in ("demandQty", "demandWeight") if k in columns}
        if declared or "demandVerified" in source or "demandAsOf" in source:
            require(declared)
            used = {columns[k] for k in ("qty", "weight", "qtyFree", "weightFree", "qtyLock", "weightLock")}
            require(len({columns[k] for k in declared} - used) == len(declared))
        verified = [*verified, "date"]
    by_key, alerts, unknown = {}, {}, 0
    snapshot = None
    for page_no in sorted(pages):
        for row in pages[page_no]:
            # A mismatched dimension invalidates the whole source, including prior hits.
            check_scope(row, columns, scope, verified)
            if rule == "stock":
                for field in {"SNAPSHOT_DATE", columns["date"]} & row.keys():
                    actual, expected = row[field], source["asOf"]
                    require(day(actual) == end)
                    if len(actual) > 10:
                        observed = datetime.fromisoformat(actual)
                        require(snapshot is None or observed == snapshot)
                        snapshot = observed
                    if min(len(actual), len(expected)) > 10:
                        require(datetime.fromisoformat(actual) == datetime.fromisoformat(expected))
            try:
                key = tuple(row[k] if type(row[k]) is int else text(row[k]) for k in keys)
            except ERRORS:
                unknown += 1
                continue
            if key in by_key:
                partial = True
                if row != by_key[key]:
                    by_key[key] = None
            else:
                by_key[key] = row
    require(not omitted.intersection(k.casefold() for k in keys))
    if omitted.intersection(k.casefold() for k in columns.values()):
        partial = True
    demand_incomplete = partial or incomplete or bool(unknown)
    identities, groups, incomplete_fields = {}, {}, {}
    check_coils = source.get("duplicateCoils") and not demand_incomplete
    coil_incomplete = False
    for key, row in by_key.items():
        try:
            require(row is not None)
            def value(field):
                require(columns[field].casefold() not in omitted)
                return row[columns[field]]
            missing = []
            findings = inspect_row(source, value, end, missing, demand_incomplete)
            if check_coils:
                try:
                    record_coil(value, key, identities, groups)
                except ERRORS:
                    missing.append("duplicateCoils")
                    coil_incomplete = True
            if missing:
                unknown += 1
                incomplete_fields[key] = missing
            if findings:
                alerts[key] = {"key": list(key), "findings": findings}
        except ERRORS:
            unknown += 1
            coil_incomplete = True
    if check_coils and not coil_incomplete:
        for stocks in groups.values():
            if len(stocks) < 2:
                continue
            first, *other = stocks.values()
            alert = alerts.setdefault(first, {"key": list(first), "findings": []})
            alert["findings"].append({"issue": "同卷号多码单在库待核", "stockCount": len(stocks),
                                      "relatedKeys": [list(k) for k in other],
                                      "nextCheck": "核对分切、分批、过户和原码单，不直接合并或判重入库"})
    for key in alerts.keys() & incomplete_fields.keys():
        alerts[key]["unverified"] = incomplete_fields[key]
    return {"status": "未取齐" if partial else "待核" if unknown else "已查全", "alerts": list(alerts.values()),
            "unresolved": unknown}


def omissions(data, source):
    omitted = set()
    for part in checked_layers(data, source):
        items = part.get("omittedColumns", [])
        require(isinstance(items, list))
        omitted.update(text(x.get("name") if isinstance(x, dict) else x).casefold() for x in items)
        if "permittedFacts" in part:
            facts = part["permittedFacts"]
            require(isinstance(facts, list))
            if "货主" not in facts:
                owner = source.get("fields", {}).get("ownerCode", "COMPANY_CODE")
                omitted.update(("company_code", "company_name", "货主", "货主编码", text(owner).casefold()))
    return omitted


def inspect_reports(data):
    scope = data["scope"]
    required = {*DIMENSIONS, "start", "end"}
    require(required <= set(scope) <= required.union(IDENTITY) and all(text(v) for v in scope.values()))
    require(date.fromisoformat(scope["start"]) <= date.fromisoformat(scope["end"]))
    require(isinstance(data["sources"], list) and data["sources"])
    reports, used, restrictions, withheld = [], set(), {}, {}
    for source in data["sources"]:
        if not isinstance(source, dict):
            continue
        page_id = source.get("pageId")
        if not isinstance(page_id, str) or not page_id.strip():
            page_id = (source.get("rule"),)
            if not isinstance(page_id[0], str):
                continue
        try:
            flags = limits(data, source, scope)
            if not flags.intersection({"无权", "仅汇总", "未接入", "待核"}):
                withheld.setdefault(page_id, set()).update(omissions(data, source))
        except ERRORS:
            flags = {"待核"}
        restrictions.setdefault(page_id, set()).update(flags)
    for i, source in enumerate(data["sources"], 1):
        try:
            flags = restrictions.get(source.get("pageId"), set()) | restrictions.get((source["rule"],), set())
            blocked = next((x for x in ("无权", "未接入", "待核") if x in flags), None)
            if blocked:
                result = {"status": blocked}
            elif "仅汇总" in flags and source.get("access") != "summary":
                result = {"status": "仅汇总"}
            else:
                omitted = withheld.get(source.get("pageId"), set()) | withheld.get((source["rule"],), set())
                result = inspect_source(source, scope, "未取齐" in flags, data, omitted)
                if "未取齐" in flags:
                    result.pop("exceptionCount", None)
                    if "alerts" in result:
                        result["status"] = "未取齐"
            identity = (source["rule"], source.get("pageId"))
            if "alerts" in result:
                if identity in used:
                    result = {"status": "重复来源待核"}
                used.add(identity)
        except ERRORS:
            result = {"status": "待核"}
        reports.append({"source": i, **result})
    return reports


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path)
    try:
        payload = json.loads(cli.parse_args().input.read_text(encoding="utf-8-sig"),
                             parse_float=Decimal, object_pairs_hook=unique)
        print(json.dumps(inspect_reports(payload), ensure_ascii=False))
    except ERRORS + (OSError,):
        cli.error("核对输入范围、数据结构和来源授权")
