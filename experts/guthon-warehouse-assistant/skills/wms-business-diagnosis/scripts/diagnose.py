"""Assess one employee-authorized target using normalized facts; no I/O beyond the job."""
import json
import re
import sys
from datetime import datetime
from decimal import Decimal, localcontext
from pathlib import Path

SCOPE = {"project", "account", "org", "warehouse", "owner", "target", "asOf", "revision"}
CONTEXT = {"connection", "member", "department", "role"}
GUARD = {"scope", "access", "complete", "status"}
REPORT = "wms.queryReportByPage"
MATCH = {"wms.orderEntry", "wms.imageOrderEntry"}
COUNT = {"卷", "件", "箱", "包", "张", "根", "块", "捆", "个", "支", "台", "套"}
MASS = {"吨": 1, "t": 1, "T": 1, "千克": 1000, "公斤": 1000, "kg": 1000, "KG": 1000}
STOCK = {"quantity", "weight"}
FLOW = {"pending", "approvalRequired", "frozen", "expired", "lockPresent"}
CHECKS = {
    "开不了单": FLOW | STOCK,
    "车到提不出": FLOW | STOCK | {"arrived", "queued", "picked", "exited", "wait"},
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
    count = Decimal(value)
    check(unit != "卷" or count == count.to_integral_value())
    return count, unit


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


def waiting(data, scope):
    """Elapsed whole minutes for one active queue. Only apply a verified minute rule."""
    rule = {"pausedMinutes", "limitMinutes", "operator"}
    check(isinstance(data, dict) and data.keys() in ({"start"}, {"start"} | rule))
    start, end = data["start"], scope["asOf"]
    for value in (start, end):
        check(text(value) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}([+-][0-9]{2}:[0-9]{2}|Z)", value))
    try:
        diff = datetime.fromisoformat(end.replace("Z", "+00:00")) - datetime.fromisoformat(start.replace("Z", "+00:00"))
    except ValueError:
        check(False)
    minutes = (diff.days * 86400 + diff.seconds) // 60
    check(minutes >= 0)
    line = f"已排队 {minutes} 分钟"
    if "operator" not in data:
        return line + "，暂时无法确认是否超时"
    paused, limit, op = data["pausedMinutes"], data["limitMinutes"], data["operator"]
    check(type(paused) is int and 0 <= paused <= minutes and type(limit) is int and limit > 0 and op in (">", ">="))
    active = minutes - paused
    overdue = active > limit if op == ">" else active >= limit
    if paused:
        line += f"，扣除暂停后计时 {active} 分钟"
    return line + ("，已超时" if overdue else "，未超时")


def diagnose(job):
    check(isinstance(job, dict))
    scope = job.get("scope")
    check(isinstance(scope, dict) and SCOPE <= scope.keys() <= SCOPE | CONTEXT and all(map(text, scope.values())))
    authorize(job, {"scenario", "sources"}, scope)
    scenario, sources = job["scenario"], job["sources"]
    check(text(scenario) and scenario in CHECKS and isinstance(sources, list))
    values, refs, conflicts = {}, {}, set()
    elapsed = None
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
            elif key == "wait":
                elapsed = waiting(value, scope)
            else:
                check(type(value) is bool)
            if key in values and values[key] != value:
                conflicts.add(key)
            values[key] = value
            refs.setdefault(key, []).append(index)

    if "weight" in values and None in values["weight"][3].values():
        check("quantity" in values)
    result = {key: [] for key in ("已证实", "可能原因", "待核", "下一步")}
    brief = []

    def answer(fallback="原因还没查实"):
        result["员工答复"] = ("，".join(brief) or fallback) + "。"
        return result

    if conflicts:
        result["待核"].append("同一范围的证据相互矛盾，暂停判断。")
        result["下一步"].append("核对同一对象、截点、状态和冲销后重查。")
        return answer("记录不一致，暂不能判断")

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
            return answer("两边口径尚未核齐，暂不能比较")
        if get("different") is None:
            note("待核", "还没有完整的差异结论。")
        elif get("different"):
            brief.append("两边有差异，原因还没查实")
            note("已证实", "同一口径下有差异，原因尚未确定。", "aligned", "different")
            if get("pendingPosting"):
                note("可能原因", "有关联业务尚未入账，需核差额是否吻合。", "pendingPosting")
            if get("reversal"):
                note("可能原因", "关联记录有冲销，需核双方是否都已扣回。", "reversal")
        else:
            note("已证实", "本次核对范围内没有差异。", "aligned", "different")
            return answer("本次核对范围内没有差异")
        note("下一步", "按原行核入账时间、过户和冲销记录。")
        return answer("差额还没核实")

    if scenario == "车到提不出":
        if "wait" in values:
            if get("arrived") and get("queued") and get("exited") is False and get("picked") is False:
                brief.append(elapsed)
                note("已证实", elapsed + "。", "wait", "arrived", "queued", "exited", "picked")
            else:
                brief.append("当前排队状态未核实，暂不能计时")
                note("待核", "须确认同一趟车仍在排队，且未实提、未出门。")
        elif get("queued") and (get("exited") or get("picked")):
            brief.append("排队和后续记录需按车次复核")
        elif get("exited"):
            brief.append("已查到出门记录，提货是否完成还需核实")
        elif get("picked"):
            brief.append("已有实提记录，剩余量待核")
        elif get("arrived") and get("queued"):
            brief.append("已到场，有待调度记录")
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
        brief.append({True: "单据待审", False: "单据待审，本环节无需先审核",
                      None: "单据待审，尚未证实影响办理"}[get("approvalRequired")])
        if get("approvalRequired"):
            note("已证实", "这一环节要求先审核，当前仍待审。", "pending", "approvalRequired")
        else:
            note("已证实", "单据仍待审。", "pending")
            if get("approvalRequired") is None:
                note("待核", "尚不确定待审是否阻挡所问步骤。")
    elif get("pending") is None:
        note("待核", "单据审核状态未核实。")
    if get("expired"):
        brief.append("关联提单已过期")
        note("已证实", "关联提单已过期，是否影响本次办理需核项目规则。", "expired")
    if get("frozen"):
        brief.append("有冻结记录，影响范围待核")
        note("已证实", "所选货物有冻结记录，实际限制范围需核实。", "frozen")
    if get("lockPresent"):
        note("可能原因", "存在关联占用，需分清本单预留和其他占用。", "lockPresent")
    if scenario != "单据卡住":
        if STOCK <= values.keys():
            q, w = values["quantity"], values["weight"]
            if q[0] != w[0] or q[3].keys() != w[3].keys():
                note("待核", "件数和重量对应的库存或原行不同，不能合并判断。")
                note("下一步", "对齐库存标识和原行后再核件重。")
                brief.append("件数和重量未对齐，暂不能判断缺口")
                return answer()
        for key, label in (("quantity", "件数"), ("weight", "重量")):
            if key not in values:
                note("待核", label + "可供与需求未核实。")
                continue
            _, unit, delta, _ = values[key]
            diff = format(delta.copy_abs(), "f")
            if "." in diff:
                diff = diff.rstrip("0").rstrip(".")
            brief.append(f"这批还差 {diff} {unit}" if delta < 0 else label + "够")
            state = f"缺 {diff} {unit}" if delta < 0 else "满足本次需求"
            note("已证实", f"所选库存按{label}{state}。", key)
        shortages = [key for key in ("quantity", "weight") if key in values and values[key][2] < 0]
        if len(STOCK & values.keys()) == 1:
            brief.append("重量待核" if "quantity" in values else "件数待核")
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
    if get("lockPresent") and not brief:
        brief.append("有占用记录，是否影响本单还没查实")
    return answer()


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
