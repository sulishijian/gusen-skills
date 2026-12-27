"""Reconcile authorized warehouse rows locally. Never query or change the WMS."""
import argparse
import json
import re
from collections import defaultdict
from decimal import Decimal, localcontext
from pathlib import Path

from trace_chain import check_scope, clock, grants, identity, label, read_evidence, restrictions, rights, visible

PATHS = {"inbound": ("预报", "收货", "入库"), "outbound": ("提单", "发货", "实提")}
KG = {"t": 1000, "T": 1000, "吨": 1000, "公斤": 1, "千克": 1, "kg": 1, "KG": 1}
PENDING = {"草稿", "已预检", "已保存", "已提交", "已审核", "已退回", "手动结束", "部分执行", "执行完成"}
GAP = "请核实当前授权、取数范围和覆盖"


class Review(ValueError):
    """Fixed review messages, with no raw scope or input data."""


def require(ok, message=GAP):
    if not ok:
        raise Review(message)


def permit(item, scope, dimensions, default=None):
    check_scope(item, scope)
    require(rights(item, default) == ("detail", True))
    require(grants(item, dimensions) == dimensions)
    require(item.get("verified", True) is True)
    for guard in (item, *restrictions(item)):
        require(all(guard.get(k, True) is True for k in ("basisVerified", "linksVerified", "effectVerified"))
                and guard.get("stateConflict", False) is False, "数量口径、原行或生效证据待核")


def stage_path(data):
    """Extra linear paths must be tied to authorized pages, never inferred from row order."""
    if data["mode"] != "linked":
        require("stages" not in data)
        return PATHS[data["mode"]]
    steps = data["stages"]
    require(isinstance(steps, list) and len(steps) >= 2)
    path = []
    for step in steps:
        name = label(step["name"])
        require(name not in path)
        source = data["sources"][name]
        permit(step, data["scope"], set(data["units"]), "detail")
        require(all(k not in step or step[k] == source.get(k)
                    for k in ("menuId", "variant", "schemaVersion", "permissionVersion", "tool")))
        require(source["pageId"] == label(step["pageId"]) and
                source["billType"] == label(step["billType"]) and source["scopeVerified"] is True)
        require(source["basisVerified"] is True and source["linksVerified"] is True)
        path.append(name)
    require(len({a + "至" + b for a, b in zip(path, path[1:])}) == len(path) - 1)
    return path


def evidence(data, path, dimensions):
    scope = data["scope"]
    for key in ("project", "account", "member", "org", "department", "role", "warehouse",
                "owner", "batch", "basis", "asOf"):
        label(scope[key])
    clock(scope["asOf"])
    permit(data, scope, dimensions, "detail")
    required = dimensions | {"单号", "行号", "状态"}
    allowed = visible(data, required | {"来源行"})
    require(set(data["sources"]) == set(path))
    unique, stages = {}, {}
    linked = data.get("mode") == "linked"
    for position, step in enumerate(path):
        source = data["sources"][step]
        require(source["scope"] == scope and source["verified"] is True)
        label(source["tool"])
        permit(source, scope, dimensions)
        fields = visible(source, allowed)
        if linked:
            fields = visible(data["stages"][position], fields)
        needed = required if step == path[0] else required | {"来源行"}
        require(needed <= fields, "当前可见字段不足以核对完整业务链")
        require(isinstance(source["rows"], list))
        stages[step] = {}
        for row in source["rows"]:
            permit(row, scope, dimensions, "detail")
            require(needed <= visible(row, fields))
            for k in ("tool", "pageId", "menuId", "variant", "billType", "schemaVersion", "permissionVersion"):
                require(k not in row or row[k] == source.get(k))
            uid = identity(row["id"])
            if linked:
                require(uid[1] == source["billType"])
            if row.get("state") in ("有效", "冲减生效"):
                require(row.get("effective", True) is True, "生效证据不一致，请核对当前单据及冲销状态")
            require(uid[0] == scope["warehouse"])
            if uid in unique:
                require(unique[uid] == (step, row), "同一明细出现不同证据，请核对原行")
            unique[uid] = step, row
            stages[step][uid] = row
    return stages


def measure(fields, units):
    values = {}
    for key, unit in units.items():
        match = re.fullmatch(r"([0-9]{1,24}(?:\.[0-9]{1,12})?) *([^\s0-9.]+)", fields[key])
        require(match, "数重或单位待核")
        raw, given = match.groups()
        amount = Decimal(raw)
        if key == "重量":
            require(given in KG and unit in KG, "重量单位待核")
            amount = amount * KG[given] / KG[unit]
        else:
            require(given == unit and unit not in KG, "数量单位不一致")
            require(unit != "卷" or amount == amount.to_integral_value(), "整卷数待核")
        values[key] = amount
    return values


def add(target, amounts, sign=1):
    for key, amount in amounts.items():
        target[key] += amount * sign


def effective(rows, units, upstream):
    actual, applied, parents, reversals = {}, {}, {}, []
    for uid, row in rows.items():
        state = row["state"]
        if state in PENDING:
            raise Review("仅凭“" + state + "”不能核算有效数重，请核实际执行记录")
        if state in ("已作废", "已撤销", "已全额冲销"):
            require(row.get("netVerified") is True, "撤销或冲销生效情况待核")
            continue
        require(state in ("有效", "冲减生效"), "业务状态待核")
        require(type(row.get("netVerified")) is bool, "请区分已核净额与原始发生额")
        amounts = measure(row["facts"], units)
        offsets = {}
        if upstream is not None:
            if "applied" in row:
                offsets = measure(row["applied"], units)
                require(row.get("sameBasis") is not True or offsets == amounts, "核销口径矛盾")
            else:
                require(row.get("sameBasis") is True, "实绩与上游核销量未证实同口径")
                offsets = amounts.copy()
        if state == "冲减生效":
            require(row["netVerified"] is False and "parent" not in row, "冲减记录口径待核")
            reversals.append((identity(row["reverses"]), amounts, offsets))
            continue
        require("reverses" not in row and "parents" not in row and "links" not in row, "请核对唯一来源行")
        if upstream is not None:
            parent = identity(row["parent"])
            require(parent in upstream, "未找到唯一有效的上游行")
            parents[uid] = parent
        else:
            require("parent" not in row, "请核实起点范围")
        actual[uid], applied[uid] = amounts, offsets
    # Corrections may occur on an earlier page than the row being corrected.
    for original, amounts, offsets in reversals:
        require(original in actual and rows[original]["netVerified"] is False, "冲减原行缺失或已取净额")
        for target, delta in ((actual[original], amounts), (applied[original], offsets)):
            add(target, delta, -1)
            require(all(n >= 0 for n in target.values()), "冲减量超过原行")
    return actual, applied, parents


def show(amounts, units):
    return {k: format(amounts[k].normalize(), "f") + " " + unit for k, unit in units.items()}


def compare(expected, values, parents, units):
    totals = defaultdict(lambda: defaultdict(Decimal))
    for uid, amounts in values.items():
        add(totals[parents[uid]], amounts)
    under, over, differences = defaultdict(Decimal), defaultdict(Decimal), []
    for uid, amounts in expected.items():
        delta = {k: amounts[k] - totals[uid][k] for k in units}
        if any(delta.values()):
            differences.append({"来源行": list(uid), "应减实": show(delta, units)})
        for k, value in delta.items():
            (under if value > 0 else over)[k] += abs(value)
    return {"欠": show(under, units), "超": show(over, units), "差异行": differences}


def reconcile(data):
    path, units = stage_path(data), data["units"]
    require(isinstance(units, dict) and units and set(units) <= {"数量", "重量"})
    for unit in units.values():
        label(unit)
    stages = evidence(data, path, set(units))
    totals, comparisons = {}, {}
    previous = None
    for step in path:
        actual, applied, parents = effective(stages[step], units, previous)
        total = defaultdict(Decimal)
        for values in actual.values():
            add(total, values)
        totals[step] = show(total, units)
        if previous is None:
            require(actual, "没有可核对的有效起点")
            roots = actual
            origins = {uid: uid for uid in roots}
        else:
            comparisons[last + "至" + step] = {
                "按实绩": compare(previous, actual, parents, units),
                "按核销": compare(previous, applied, parents, units)}
            origins = {uid: origins[parent] for uid, parent in parents.items()}
        previous, last = actual, step
    return {"结果": "已核对", "各环节": totals, "分段": comparisons,
            "首末实绩": compare(roots, previous, origins, units)}


def verify(data):
    try:
        with localcontext() as context:
            context.prec = 64
            return reconcile(data)
    except Review as exc:
        return {"结果": "待核", "原因": str(exc)}
    except (ValueError, TypeError, AttributeError, ArithmeticError, KeyError, IndexError):
        return {"结果": "待核", "原因": "请核实授权、来源行、单位及必要字段"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    try:
        payload = read_evidence(parser.parse_args().input)
    except (OSError, ValueError):
        parser.error("请核对输入文件")
    print(json.dumps(verify(payload), ensure_ascii=False))
