"""Schedule only the next permitted reads of one request. No network or persistence."""
import json
import sys
from pathlib import Path

# A role chooses a starting question, never the scope or permission.
ROLES = {
    "仓管": ["待收", "待发", "待上架"],
    "理货": ["待验", "待上架"],
    "开单": ["待制单"],
    "审核": ["待我审核"],
    "财务": ["待结算"],
    "主管": ["积压", "在途"],
    "管理层": ["经营汇总"],
}
ROUTES = {
    "report-query": "定位 提单 发货 实提 排队 出门 锁定 待制单",
    "stock-query": "库存",
    "pickup-stock-check": "配货",
    "reconciliation": "对账",
    "business-review": "追溯 状态 过户 权限",
    "warehouse-stats": "趋势 经营汇总",
    "exception-inspection": "预警 待收 待发 待上架 待验 待我审核 待结算 积压 在途",
    "person-profile": "我经办",
}
SKILL = {task: "wms-" + route for route, names in ROUTES.items() for task in names.split()}
# Conditions refer to a confirmed result of the preceding task. Other branches wait.
DEEP = {
    "车等货": ("定位", "排队", "提单", "发货", "实提"),
    "车出门": ("定位", "出门"),
    "开不了": ("定位", "状态", "权限", "库存", "配货"),
    "单卡住": ("定位", "状态", "权限"),
    "提货进度": ("提单", "发货", "实提"),
    "查少货": ("定位", "库存"),
    "交班": ("积压", "预警"),
    "忙在哪": ("趋势", "积压"),
}
FOLLOW = {
    ("配货", "缺货"): ("锁定", "核对这批货有哪些占用"),
    ("库存", "有锁定"): ("锁定", "查看锁定来源"),
    ("库存", "有差异"): ("追溯", "从差异行查最近一次变动"),
    ("提单", "临期未提"): ("预警", "核对到期前还没提的数量"),
    ("对账", "有差异"): ("追溯", "从差异行查最近一次变动"),
    ("实提", "已提"): ("出门", "核实同一趟车的出门记录"),
    ("状态", "待处理"): ("权限", "看看这张单现在能办什么"),
}
PERSONAL = "本人待办汇总"
PERSONAL_TASKS = {"待收", "待发", "待上架", "待验", "待制单", "待我审核", "待结算"}
ACCESS = {"明细", "汇总", "拒绝", PERSONAL}
MODES = {"待查", "已核", "查空", "受限", "未接入", "不完整"}
SUMMARY = {"经营汇总", "趋势", "库存", "积压", "预警", "待结算", "待收", "待发",
           "待上架", "待验", "待我审核", "待制单", "在途", "我经办"}
SCOPE = {"project", "account", "org", "epoch", "target"}
CONTEXT = {"connection", "department", "member", "role"}


def require(ok):
    if not ok:
        raise ValueError("计划所需的范围、权限或证据不一致，请重新核实")


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def valid_list(values, names):
    return (isinstance(values, list) and all(isinstance(v, str) and v in names for v in values))


def personal_line(key, data):
    counts = data["counts"]
    require(key in PERSONAL_TASKS and data["access"] == PERSONAL and data["status"] == "已核")
    require(isinstance(counts, dict) and set(counts) in ({"total", "unit"}, {"total", "reminded", "unit"}))
    n, unit = counts["total"], counts["unit"]
    require(type(n) is int and n >= 0 and unit in ("张", "单", "项", "笔", "件", "条", "批", "票", "个"))
    label = "待审" if key == "待我审核" else key
    line = f"你{label} {n} {unit}"
    if "reminded" in counts:
        m = counts["reminded"]
        require(type(m) is int and 0 <= m <= n)
        line += f"，其中 {m} {unit}已进入提醒范围"
    return line + "。"


def plan(job):
    require(isinstance(job, dict) and set(job) - {"brief"} == {"scope", "snapshot", "goals", "exclude"})
    brief = job.get("brief", True)
    scope, snap, goals = job["scope"], job["snapshot"], job["goals"]
    require(isinstance(scope, dict) and SCOPE <= scope.keys() <= SCOPE | CONTEXT and
            all(isinstance(v, str) and v.strip() == v and v for v in scope.values()))
    require(isinstance(snap, dict) and set(snap) == {"scope", "role", "access", "tasks"} and
            snap["scope"] == scope and isinstance(snap["access"], str) and snap["access"] in ACCESS)
    tasks, role = snap["tasks"], snap["role"]
    require(isinstance(role, str) and role in (*ROLES, "未确定"))
    if scope.get("role") in ROLES:
        require(scope["role"] == role)
    require(isinstance(tasks, dict) and tasks.keys() <= SKILL.keys())
    require(goals and valid_list(goals, set(SKILL) | set(DEEP) | {"我还有啥", "本人待办", "差异追踪", "缺货查因"}))
    require(type(brief) is bool and valid_list(job["exclude"], SKILL))
    exclusions = set(job["exclude"])
    mine = "本人待办" in goals or (set(goals) == {"待我审核"} and
            isinstance(tasks.get("待我审核"), dict) and tasks["待我审核"].get("access") == PERSONAL)
    if mine:
        require(set(goals) <= PERSONAL_TASKS | {"本人待办"})
    reads, stops, checked, questions = {}, {}, {}, []
    if snap["access"] == "拒绝":
        return {"下一批": {}, "停止或待核": {"本次范围": "受限"}, "已核": [], "追问": [], "建议": []}
    replies = {}
    for key, data in tasks.items():
        require(isinstance(data, dict) and set(data) - {"counts"} == {"access", "status", "signal"} and
                isinstance(data["access"], str) and data["access"] in ACCESS and data["status"] in MODES and
                isinstance(data["signal"], str) and
                (not data["signal"] or (key, data["signal"]) in FOLLOW))

        if "counts" in data:
            require(snap["access"] == PERSONAL or mine)
            replies[key] = personal_line(key, data)

    def state(key):
        if key in exclusions:
            return "已排除"
        data = tasks.get(key)
        if data is None:
            return "待核权限"
        if data["access"] == "拒绝" or data["status"] == "受限":
            return "受限"
        if mine or PERSONAL in (snap["access"], data["access"]):
            if key not in PERSONAL_TASKS or data["access"] != PERSONAL:
                return "受限"
            return data["status"]
        summary = "汇总" in (snap["access"], data["access"])
        if summary and (key not in SUMMARY or data["access"] != "汇总"):
            return "仅汇总，不能用此来源"
        return data["status"]

    def schedule(key):
        status = state(key)
        if status == "待查":
            reads[key] = SKILL[key]
        elif status == "已核":
            checked[key] = tasks[key]["signal"] if tasks[key]["access"] == "明细" else ""
        elif status != "已排除":
            stops[key] = status
        return status

    for goal in dict.fromkeys(goals):
        if goal == "本人待办" or (goal == "我还有啥" and snap["access"] == PERSONAL):
            specific = [k for k in goals if k in PERSONAL_TASKS] if mine else []
            assigned = [k for k in tasks if k in PERSONAL_TASKS and tasks[k]["access"] == PERSONAL]
            for item in specific or assigned or [k for k in ROLES.get(role, []) if k in PERSONAL_TASKS]:
                schedule(item)
        elif goal == "我还有啥":
            if role not in ROLES:
                questions.append("你想看自己要办的事，还是库里的积压？")
            for item in ROLES.get(role, []):
                schedule(item)
        elif goal in ("差异追踪", "缺货查因"):
            key, signal = ("对账", "有差异") if goal == "差异追踪" else ("配货", "缺货")
            if schedule(key) == "已核" and checked[key] == signal:
                schedule(FOLLOW[key, signal][0])
        else:
            sequence = DEEP.get(goal, (goal,))
            for item in sequence:
                # A trip's gate state, actual pickup and dispatch may be independent.
                status = schedule(item)
                if item == "定位" or (item == "提单" and goal in ("提货进度", "车等货")):
                    if status != "已核":
                        break
                if goal == "查少货" and item == "库存" and status == "已核" and checked[item] == "有差异":
                    schedule("追溯")
                if goal in ("开不了", "单卡住") and status != "已核":
                    break
    tips = []
    if not mine and not brief and snap["access"] == "明细":
        for item in checked.items():
            if item in FOLLOW:
                target, hint = FOLLOW[item]
                if (target not in reads and state(target) == "待查" and
                        tasks[target]["access"] == "明细" and hint not in tips):
                    tips.append(hint)
    result = {"下一批": reads, "停止或待核": stops, "已核": list(checked), "追问": questions, "建议": tips[:2]}
    if snap["access"] == PERSONAL or mine:
        lines = [replies[key] for key in checked if key in replies]
        if lines:
            result["本人答复"] = "\n".join(lines)
        elif not reads and (stops or not (exclusions & PERSONAL_TASKS)):
            result["待办提示"] = "暂时无法核实你的待办。"
    return result


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 2)
        request = json.loads(Path(sys.argv[1]).read_bytes(), object_pairs_hook=unique)
        print(json.dumps(plan(request), ensure_ascii=False))
    except (ValueError, TypeError, KeyError, OSError, IndexError, RecursionError):
        sys.exit("未生成计划，请核实当前授权范围和任务状态")
