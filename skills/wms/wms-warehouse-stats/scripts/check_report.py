"""Read-only, offline inspection of normalized, already authorized evidence.

The host supplies the current scope and a separate grant per source. Neither a
workbook nor this process can grant access. The CLI reads stdin, writes stdout,
does not call WMS, and never registers or confirms a case.
"""
import argparse
import html
import json
import sys
from decimal import Decimal, DecimalException

from aggregate import LAYERS, calendar_date, check_source, validate_unit, window
from check_rules import POLICIES, SOURCES, _days, _number, evaluate

TITLE = {"01": "超大量提单", "04": "超龄库存", "05": "出入库量差", "10": "超发初筛"}
SOURCE = {"pickup": "客户提单", "stock": "库存快照", "inbound": "实际入库",
          "outbound": "出库实提", "dispatch": "发货通知"}
METRIC = {"qty": "数量", "weight": "重量", "ageDays": "库龄",
          "poundQty": "磅单数量", "poundWeight": "磅重", "row": "本行"}
PENDING_CHECKS = {
    "02": ("合同逾期", "有效期限、续签、延期和完结状态"),
    "03": ("费用逾期未结算", "应结日、净结算额和冲销"),
    "06": ("未按时完成盘点", "完整计划、变更及实际完成时间"),
    "07": ("库区位利用", "可用库位全集、容量及观察期"),
    "08": ("低于最低库存", "应控组合、零结存和有效下限"),
    "09": ("接近风控阈值", "控货规则、缓冲区间和估值时点"),
}
STATUS = {"suspect": "疑点", "fact": "事实", "pending": "待核"}
SCOPE = {"project", "account", "org", "warehouse", "owner", "permissionVersion", "asOf"}
QUANTITIES = {"qty", "weight", "actualQty", "actualWeight", "expectedQty", "expectedWeight",
              "poundQty", "poundWeight"}
FIELDS = {"bill", "rowKey", "ageDays"} | QUANTITIES | {k + "Unit" for k in QUANTITIES}
ERRORS = (ValueError, TypeError, KeyError, AttributeError, DecimalException, OverflowError)


def token(value):
    return (isinstance(value, str) and 0 < len(value) <= 160 and value == value.strip()
            and value.isprintable())


def ensure(condition):
    if not condition:
        raise ValueError("无法核实输入")


def scope_of(context):
    scope = context["scope"]
    ensure(isinstance(scope, dict) and SCOPE <= scope.keys()
           and all(token(x) for x in scope.values()))
    calendar_date(scope["asOf"])
    if "startDate" in scope or "endDate" in scope:
        ensure(calendar_date(scope["startDate"]) <= calendar_date(scope["endDate"])
               <= calendar_date(scope["asOf"]))
    return scope


def consistent(layer, scope, source, grant):
    # Explicit restrictions also apply below the envelope, including later pages.
    for key in scope.keys() & layer.keys():
        ensure(layer[key] == scope[key])
    for key, expected in (("source", source), ("snapshot", grant["snapshot"]),
                          ("scope", scope), ("canReport", True),
                          ("filters", grant.get("filters", {})),
                          ("appliedFilters", grant.get("filters", {}))):
        if key in layer:
            ensure(type(layer[key]) is type(expected) and layer[key] == expected)
    for key in ("filters", "appliedFilters"):
        if key in layer:
            ensure(all(layer[key][k] == scope[k] for k in layer[key].keys() & scope.keys()))
    if "hiddenFields" in layer:
        # Source aliases must be normalized by the host, never silently dropped.
        ensure(set(layer["hiddenFields"]) <= FIELDS)
    for flag in ("wholeBills", "netBySource", "sourceClosed", "overApplicable",
                 "allowEvidence", "repeatedDisplayVerified"):
        if flag in layer and layer is not grant:
            ensure(type(layer[flag]) is bool and layer[flag] is grant.get(flag, False))
    if "ruleVersions" in layer:
        ensure(layer["ruleVersions"] == grant.get("ruleVersions", {}))
    for name in LAYERS:
        if isinstance(layer.get(name), dict):
            consistent(layer[name], scope, source, grant)


def authorized_rows(context, scope, grant, batch):
    """Fail a whole source closed on denial, changing scope or conflicting keys."""
    ensure(grant.get("access") == "detail" and grant.get("canReport") is True
           and grant.get("verified") is True and grant.get("scope") == scope)
    names = grant["visibleFields"]
    ensure(isinstance(names, list) and set(names) <= FIELDS and "rowKey" in names
           and len(names) == len(set(names)))
    check = dict(detail=True, raw=True, fields=tuple((x,) for x in names), identity={})
    check_source(context, **check)
    check_source(grant, **check)
    check_source(batch, **check)
    ensure(isinstance(grant.get("filters", {}), dict))
    for layer in (context, grant, batch):
        consistent(layer, scope, grant["source"], grant)
    ensure(not window(batch))
    ensure(batch["scope"] == scope and batch["complete"] is True
           and batch["snapshot"] == grant["snapshot"] and token(batch["snapshot"]))
    pages = batch["pages"]
    ensure(isinstance(pages, list) and pages)
    unique = {}
    total = size = None
    read = 0
    for index, page in enumerate(pages, 1):
        check_source(page, **check)
        consistent(page, scope, grant["source"], grant)
        meta = window(page)
        ensure(all(type(meta.get(k)) is int for k in ("pageNo", "pageSize", "totalCount")))
        if index == 1:
            total, size = meta["totalCount"], meta["pageSize"]
            ensure(size > 0 and total >= 0)
        rows = page["rows"]
        ensure(isinstance(rows, list) and meta["pageNo"] == index and meta["pageSize"] == size
               and meta["totalCount"] == total and (index == 1 or read < total)
               and len(rows) == min(size, total - read)
               and ("rowCount" not in meta or type(meta["rowCount"]) is int and meta["rowCount"] == len(rows)))
        read += len(rows)
        ensure(meta.get("hasMore") is (read < total))
        if "filters" in grant:
            ensure(page.get("appliedFilters") == grant["filters"])
        elif "appliedFilters" in page:
            ensure(page["appliedFilters"] == {})
        for row in rows:
            # Canonical data only. Negative flags, control fields, extra columns,
            # identities and free-text instructions cannot be smuggled in as data.
            ensure(isinstance(row, dict) and set(row) <= set(names) and token(row["rowKey"]))
            ensure(all(v is None or token(v) or type(v) in (int, float, Decimal) for v in row.values()))
            if "bill" in row:
                ensure(token(row["bill"]))
            key = row.get("bill"), row["rowKey"]
            if key in unique:
                ensure(grant.get("repeatedDisplayVerified") is True and unique[key] == row)
            else:
                unique[key] = row
    ensure(read == total)
    return list(unique.values())


def rule_basis(code, mode, rule, policy, source, grant):
    """Describe the standard even if no row exceeds it."""
    parts = ["试算" if mode == "trial" else "项目规则 " + rule["version"]]
    if code == "01":
        for axis in ("qty", "weight"):
            if axis + "Limit" in policy:
                parts.append("单笔上限 " + str(policy[axis + "Limit"]) + " " + str(policy[axis + "Unit"]))
        if len(parts) == 1:
            parts.append("未核限额，仅核合计")
    elif code == "04":
        parts.append(("满 " if policy["ageOp"] == "gte" else "超过 ") + str(policy["ageDays"]) + " 天")
    elif code == "05":
        for k, label in (("qty", "应实数量"), ("weight", "应实重量"),
                         ("poundQty", "磅单数量"), ("poundWeight", "磅重")):
            if k + "Tolerance" in policy and (source == "inbound" or k.startswith("pound")):
                unit = "qtyUnit" if k.lower().endswith("qty") else "weightUnit"
                parts.append(label + "容差 " + str(policy[k + "Tolerance"]) + " " + str(policy[unit]))
        if len(parts) == 1:
            parts.append("未设容差，仅核差值")
    elif source == "dispatch" and "overPercent" in policy and grant.get("overApplicable") is True:
        parts.append("适用发货重量容差 " + str(policy["overPercent"]) + "%")
    else:
        parts.append("仅列正差")
    return " · ".join(parts)


def validate_policy(code, policy):
    # Even an empty result must never endorse a malformed or unscoped standard.
    ensure(isinstance(policy, dict) and policy.keys() <= POLICIES[code])
    if code == "04":
        ensure(policy.get("ageOp") in ("gt", "gte"))
        _days(policy["ageDays"])
        return
    for key, value in policy.items():
        if key.endswith("Unit"):
            ensure(token(value) and len(value) <= 64)
            validate_unit(value, "quantity" if key == "qtyUnit" else "weight")
        else:
            ensure(len(str(value)) <= 64)
            _number(value)
            if code != "10":
                ensure(("qtyUnit" if "qty" in key.lower() else "weightUnit") in policy)


def classify(code, source, grant, rows, rule):
    """One source and one rule, no mixing counts across documents and lines."""
    ensure(isinstance(rule, dict) and set(rule) <= {"policy", "mode", "version"})
    mode = rule.get("mode", "trial")
    ensure(mode == "trial" or (mode == "project" and token(rule.get("version"))
           and grant.get("ruleVersions", {}).get(code) == rule["version"]))
    if code == "01":
        ensure(grant.get("wholeBills") is True)
    if code == "10":
        ensure(grant.get("netBySource") is True)
    policy = rule.get("policy", {})
    validate_policy(code, policy)
    if code == "05" and source == "inbound":
        # A blank expected value on one projected line cannot disappear just
        # because the scale comparison on that same line was successful.
        empty = {k: None for k in ("expectedQty", "expectedWeight") if k in grant["visibleFields"]}
        rows = [empty | r for r in rows]
    flags = {"05": "complete", "10": "overApplicable"}
    key = flags.get(code)
    if key and grant.get("sourceClosed" if key == "complete" else key) is True:
        rows = [dict(r, **{key: True}) for r in rows]
    result = evaluate(code, source, rows, policy)
    identities = {s: set() for s in STATUS}
    for finding in result:
        obj = (finding.get("bill"), finding.get("rowKey"))
        identities[finding["status"]].add(obj)
    identities["fact"] -= identities["suspect"]
    # Do not print zero suspects when only raw differences could be checked.
    standard = (code == "04"
                or code == "01" and any(k.endswith("Limit") for k in policy)
                or code == "05" and any(k.endswith("Tolerance") and
                    (k.startswith("pound") or source == "inbound" and grant.get("sourceClosed") is True)
                    for k in policy)
                or code == "10" and source == "dispatch" and "overPercent" in policy
                and grant.get("overApplicable") is True)
    needs = sorted({METRIC[f["metric"]] + "：" + f["reason"]
                    for f in result if f["status"] == "pending"})
    return {
        "standardApplied": standard,
        "pendingReasons": needs,
        "scope": "单" if code == "01" else "行",
        "objects": len({r["bill"] for r in rows}) if code == "01" else len(rows),
        "counts": {key: len(keys) for key, keys in identities.items()},
        "basis": rule_basis(code, mode, rule, policy, source, grant),
        "coverage": "部分可核" if needs else "所给范围已核",
        "evidence": result,
    }


def check_report(context, sources):
    """Only the trusted caller may supply context. Do not deserialize it from a sheet."""
    scope = scope_of(context)
    check_source(context, raw=True, detail=True)
    requested = context.get("checks", list(SOURCES))
    ensure(isinstance(requested, list) and requested and set(requested) <= SOURCES.keys()
           and len(set(requested)) == len(requested))
    ensure(context.get("basis") in ("employee_table", "validation") and isinstance(sources, dict))
    grants = context["grants"]
    ensure(isinstance(grants, dict))
    checks, cached = [], {}
    targets = context.get("targets", {})
    ensure(isinstance(targets, dict) and targets.keys() <= set(requested))
    for code in requested:
        selected = targets.get(code, list(SOURCES[code]))
        ensure(isinstance(selected, list) and selected and set(selected) <= set(SOURCES[code])
               and len(selected) == len(set(selected)))
        for name in selected:
            if name not in cached:
                cached[name] = None
                try:
                    if name != "stock":
                        ensure("startDate" in scope and "endDate" in scope)
                    grant = grants[name]
                    ensure(grant["source"] == name and sources[name]["source"] == name)
                    cached[name] = authorized_rows(context, scope, grant, sources[name])
                except ERRORS:
                    pass
            item = {"code": code, "source": name}
            checks.append(item)
            if cached[name] is None:
                item.update(coverage="未核", gap="需核权限、来源范围、行标识或完整性")
                continue
            try:
                grant = grants[name]
                rule = context.get("rules", {}).get(code, {})
                part = classify(code, name, grant, cached[name], rule)
                if context.get("detail") is not True or grant.get("allowEvidence") is not True:
                    del part["evidence"]
                item.update(part)
            except ERRORS:
                gap = {"01": "整单范围或上限待核", "04": "库龄天数或比较口径待核",
                       "05": "计重口径或容差待核", "10": "来源累计净实绩或适用规则待核"}
                item.update(coverage="未核", gap=gap[code])
    label = context.get("scopeLabel", "本次授权范围")
    ensure(token(label))
    full = context.get("fullChecklist") is True and set(requested) == SOURCES.keys()
    return {"scopeLabel": label, "asOf": scope["asOf"], "period": [scope.get("startDate"), scope.get("endDate")],
            "basis": context["basis"], "checks": checks,
            "fullChecklist": full,
            "notRun": [{"code": k, "title": v[0], "gap": v[1]} for k, v in PENDING_CHECKS.items()] if full else []}


def display(value):
    safe = html.escape(str(value)).replace("\n", " ").replace("\r", " ")
    return "".join(f"&#{ord(c)};" if c in "|\\[]()*_\u0060" else c for c in safe)


def markdown(report):
    basis = "已授权台账" if report["basis"] == "employee_table" else "只读复核样本"
    start, end = report["period"]
    period = f" · 业务日期 {start} 至 {end}" if start else ""
    lines = ["# 仓储校验报告", "", f"{basis} · {display(report['scopeLabel'])} · 截至 {report['asOf']}{period}", "",
             "| 检查 | 来源 | 范围及依据 | 对象 | 疑点 | 仅列事实 | 待核 |",
             "|---|---|---|---:|---:|---:|---:|"]
    details = []
    for item in report["checks"]:
        code, source = item["code"], item["source"]
        title, origin = TITLE[code], SOURCE[source]
        if "gap" in item:
            lines.append(f"| {code} {title} | {origin} | 未核，{item['gap']} | — | — | — | — |")
            continue
        n = item["counts"]
        gap = " · " + "，".join(item["pendingReasons"]) if item["pendingReasons"] else ""
        suspect = n["suspect"] or ("—" if n["pending"] or not item["standardApplied"] else 0)
        fact = n["fact"] or ("—" if n["pending"] else 0)
        lines.append(f"| {code} {title} | {origin} | {item['coverage']} · {display(item['basis'])}{gap} | "
                     f"{item['objects']} {item['scope']} | {suspect} | {fact} | {n['pending']} |")
        for f in item.get("evidence", []):
            label = METRIC[f["metric"]]
            key = " / ".join(display(f[k]) for k in ("bill", "rowKey") if k in f)
            pieces = []
            for field, caption in (("actual", "实际"), ("standard", "对照"), ("delta", "差额"),
                                   ("ratioPercent", "超出率"), ("tolerance", "容差"),
                                   ("beyondTolerance", "超容差"), ("qty", "在库"), ("weight", "在库")):
                if field in f:
                    unit = "%" if field == "ratioPercent" or field == "tolerance" and code == "10" else (
                        f.get(field + "Unit", f.get("unit", "")))
                    pieces.append(caption + " " + display(f[field]) + " " + display(unit))
            details.append(f"- {origin} {key} · {label} · {STATUS[f['status']]} · {display(f['reason'])}"
                           + ("，" + "，".join(pieces) if pieces else ""))
    lines.extend(["", "仅核所列来源与指标。同一对象可能有多项结果，各列、提单与发货两段不相加。"
                  "“—”表示未定性或未核全，不能按零处理。试算与疑点均未登记、未人工确认。"])
    if report.get("fullChecklist"):
        lines.extend(["", "## 十项总览", "", "其余六项未启动，仅列未核原因。", "",
                      "| 检查 | 本次覆盖 |", "|---|---|"])
        for code in sorted(TITLE.keys() | PENDING_CHECKS.keys()):
            if code in TITLE:
                states = [SOURCE[i["source"]] + " " + i["coverage"] for i in report["checks"] if i["code"] == code]
                lines.append(f"| {code} {TITLE[code]} | {'，'.join(states)} |")
            else:
                title, missing = PENDING_CHECKS[code]
                lines.append(f"| {code} {title} | 未核，需{missing} |")
    if details:
        lines.extend(["", "## 核对依据", ""] + details)
    return "\n".join(lines)


def unique(pairs):
    data = dict(pairs)
    ensure(len(data) == len(pairs))
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="核对获准的仓储台账，不联网、不保存")
    cli.add_argument("--markdown", action="store_true")
    args = cli.parse_args()
    try:
        raw = sys.stdin.buffer.read(8_000_001)
        ensure(len(raw) <= 8_000_000)
        task = json.loads(raw.decode("utf-8-sig"), parse_float=Decimal,
                          parse_constant=lambda _: ensure(False), object_pairs_hook=unique)
        ensure(set(task) == {"context", "sources"})
        result = check_report(task["context"], task["sources"])
        output = markdown(result) if args.markdown else json.dumps(result, ensure_ascii=False)
        sys.stdout.buffer.write((output + "\n").encode("utf-8"))
    except ERRORS + (RecursionError,):
        sys.exit("未完成校验，请核对授权范围、输入格式和规则。")
