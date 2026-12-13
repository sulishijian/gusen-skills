"""Assess one employee-authorized target using normalized facts; no I/O beyond the job."""
import json
import re
import sys
from decimal import Decimal, localcontext
from pathlib import Path

SCOPE = {"project", "account", "org", "warehouse", "owner", "target", "asOf", "revision"}
GUARD = {"scope", "access", "complete", "status"}
REPORT = "wms.queryReportByPage"
MATCH = {"wms.orderEntry", "wms.imageOrderEntry"}
COUNT = {"卷", "件", "箱", "包", "张", "根", "块", "捆", "个", "支", "台", "套"}
MASS = {"吨": 1, "t": 1, "T": 1, "千克": 1000, "公斤": 1000, "kg": 1000, "KG": 1000}
STOCK = {"quantity", "weight"}
FLOW = {"pending", "approvalRequired", "frozen", "expired", "lockPresent"}
CHECKS = {
    "开不了单": FLOW | STOCK,
    "车到提不出": FLOW | STOCK | {"arrived", "queued", "picked", "exited"},
    "单据卡住": FLOW,
    "账货不符": {"aligned", "different", "pendingPosting", "reversal"},
}


def check(condition):
    if not condition:
        raise ValueError("范围、明细授权或证据不完整，停止诊断，请按当前身份复核。")


def text(value):
    return isinstance(value, str) and value and value == value.strip()


def authorize(item, extra, scope):
    # The adapter must drop unneeded fields and retain the strictest access for each input.
    check(isinstance(item, dict) and item.keys() == GUARD | extra)
    check(item["scope"] == scope and item["access"] == "DETAIL"
          and item["complete"] is True and item["status"] == "OK")


def amount(pair, kind):
    check(isinstance(pair, list) and len(pair) == 2)
    value, unit = pair
    check(text(value) and re.fullmatch(r"[0-9]{1,18}(?:\.[0-9]{1,9})?", value))
    check(text(unit) and unit in (MASS if kind == "weight" else COUNT))
    if kind == "weight":
        return Decimal(value) / MASS[unit], "吨"
    return Decimal(value), unit


def balance(data, kind):
    check(isinstance(data, dict) and text(data.get("stock")))
    total = kind == "weight" and data.keys() == {"stock", "supply", "total", "covers"}
    if total:
        rows = data["covers"]
        check(isinstance(rows, list) and rows and all(map(text, rows)) and len(set(rows)) == len(rows))
    else:
        check(data.keys() == {"stock", "supply", "lines"})
        lines = data["lines"]
        check(isinstance(lines, dict) and lines and all(map(text, lines)))
    with localcontext() as ctx:
        ctx.prec = 50
        supply, unit = amount(data["supply"], kind)
        if total:
            demand, u = amount(data["total"], kind)
            check(u == unit and demand > 0)
            return data["stock"], unit, supply - demand, dict.fromkeys(rows)
        needs = {}
        for row, pair in lines.items():
            n, u = amount(pair, kind)
            check(u == unit and n > 0)
            needs[row] = n
        return data["stock"], unit, supply - sum(needs.values()), needs


def diagnose(job):
    check(isinstance(job, dict))
    scope = job.get("scope")
    check(isinstance(scope, dict) and scope.keys() == SCOPE and all(map(text, scope.values())))
    authorize(job, {"scenario", "sources"}, scope)
    scenario, sources = job["scenario"], job["sources"]
    check(text(scenario) and scenario in CHECKS and isinstance(sources, list))
    values, refs, conflicts = {}, {}, set()
    for index, source in enumerate(sources, 1):
        authorize(source, {"tool", "operation", "facts"}, scope)
        tool, op, facts = source["tool"], source["operation"], source["facts"]
        check(text(tool) and text(op) and isinstance(facts, dict) and facts
              and facts.keys() <= CHECKS[scenario])
        check((tool == REPORT and op in {"REPORT", "QUERY", "query"})
              or (tool in MATCH and op == "matchStock" and facts.keys() <= STOCK))
        for key, value in facts.items():
            if key in STOCK:
                value = balance(value, key)
            else:
                check(type(value) is bool)
            if key in values and values[key] != value:
                conflicts.add(key)
            values[key] = value
            refs.setdefault(key, []).append(index)

    if "weight" in values and None in values["weight"][3].values():
        check("quantity" in values)
    result = {key: [] for key in ("已证实", "可能原因", "待核", "下一步")}
    if conflicts:
        result["待核"].append("同一范围的证据相互矛盾，暂停判断。")
        result["下一步"].append("核对同一对象、截点、状态和冲销后重查。")
        return result

    def note(group, message, *keys, first=False):
        ids = sorted({n for key in keys for n in refs.get(key, [])})
        tail = "（依据 " + "、".join(map(str, ids)) + "）" if ids else ""
        items = result[group]
        items.insert(0 if first else len(items), message + tail)

    get = values.get
    if scenario == "账货不符":
        if not get("aligned"):
            note("待核", "两边暂不能直接比较。", "aligned")
            note("下一步", "先核对时点、实物或可供、批次、单位和重复行。")
            return result
        if get("different") is None:
            note("待核", "还没有完整的差异结论。")
        elif get("different"):
            note("已证实", "同一口径下有差异，原因尚未确定。", "aligned", "different")
            if get("pendingPosting"):
                note("可能原因", "有关联业务尚未入账，需核差额是否吻合。", "pendingPosting")
            if get("reversal"):
                note("可能原因", "关联记录有冲销，需核双方是否都已扣回。", "reversal")
        else:
            note("已证实", "本次核对范围内没有差异。", "aligned", "different")
            return result
        note("下一步", "按原行核入账时间、过户和冲销记录。")
        return result

    if scenario == "车到提不出":
        if get("arrived") and get("queued") and not get("exited") and not get("picked"):
            note("已证实", "同一车次有到场和待调度记录。", "arrived", "queued")
        if get("arrived") is not True:
            note("待核", "尚未证实这趟车已到场。", "arrived")
        if get("picked"):
            note("已证实", "已有实提记录，仍需核对剩余量。", "picked")
        if get("exited") is None:
            note("待核", "出门情况未核实。")
        elif get("exited"):
            note("已证实", "有该车次的出门记录，不能据此认定提货完成。", "exited")
        if get("queued") and (get("exited") or get("picked")):
            note("待核", "排队与实提或过门状态需按车次和时间复核。", "queued", "picked", "exited")
        if not (get("arrived") and get("queued")) or get("exited") or get("picked"):
            note("下一步", "核同一车次的签到、调度、实提和过门记录。")

    if get("pending"):
        if get("approvalRequired"):
            note("已证实", "这一环节要求先审核，当前仍待审。", "pending", "approvalRequired")
        else:
            note("已证实", "单据仍待审。", "pending")
            if get("approvalRequired") is None:
                note("待核", "尚不确定待审是否阻挡所问步骤。")
    elif get("pending") is None:
        note("待核", "单据审核状态未核实。")
    if get("expired"):
        note("已证实", "关联提单已过期，是否影响本次办理需核项目规则。", "expired")
    if get("frozen"):
        note("已证实", "所选货物有冻结记录，实际限制范围需核实。", "frozen")
    if get("lockPresent"):
        note("可能原因", "存在关联占用，需分清本单预留和其他占用。", "lockPresent")
    if scenario != "单据卡住":
        if STOCK <= values.keys():
            q, w = values["quantity"], values["weight"]
            if q[0] != w[0] or q[3].keys() != w[3].keys():
                note("待核", "件数和重量对应的库存或原行不同，不能合并判断。")
                note("下一步", "对齐库存标识和原行后再核件重。")
                return result
        for key, label in (("quantity", "件数"), ("weight", "重量")):
            if key not in values:
                note("待核", label + "可供与需求未核实。")
                continue
            _, unit, delta, _ = values[key]
            diff = format(delta.copy_abs(), "f")
            state = f"缺 {diff} {unit}" if delta < 0 else "满足本次需求"
            note("已证实", f"所选库存按{label}{state}。", key)
        shortages = [key for key in ("quantity", "weight") if key in values and values[key][2] < 0]
        if shortages:
            if get("pending") and get("approvalRequired"):
                note("已证实", "审核条件尚未满足，本批也无法配齐。即使审核通过，本批缺口仍在。",
                     "pending", "approvalRequired", *shortages, first=True)
            note("下一步", "核本单可用的批次、件重和占用范围。", first=True)
        elif get("lockPresent") or get("frozen") or not STOCK <= values.keys():
            note("下一步", "核本单可用的批次、件重和占用范围。")
    if not (get("pending") and get("approvalRequired")):
        note("下一步", "核本单当前流程节点和所问操作的前置条件。")
    del result["下一步"][2:]
    return result


def unique(pairs):
    check(len(dict(pairs)) == len(pairs))
    return dict(pairs)


if __name__ == "__main__":
    try:
        check(len(sys.argv) == 2)
        job = json.loads(Path(sys.argv[1]).read_text(encoding="utf8"), object_pairs_hook=unique)
        print(json.dumps(diagnose(job), ensure_ascii=False))
    except (OSError, ValueError, RecursionError, TypeError):
        sys.exit("未完成诊断，请复核本次范围、授权和证据。")
