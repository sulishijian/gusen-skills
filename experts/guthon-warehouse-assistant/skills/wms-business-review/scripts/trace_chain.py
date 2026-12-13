"""Connect previously authorized warehouse evidence. No I/O except the supplied file and stdout."""
import argparse
import json
from collections import defaultdict, deque
from datetime import datetime
from graphlib import CycleError, TopologicalSorter
from pathlib import Path


FIELDS = {"卷号", "炉批号", "入库批号", "码单号", "原始入库码单号", "库存码单号", "批号",
          "仓储号", "合同号", "提单号", "车牌号", "仓单号", "集装箱号", "客户", "货主"}
LINKS = {"来源行", "上级行", "原始入库行", "库存行", "发货行", "提单行", "调拨行", "拆并行", "冲销原行"}
STRONG = {"卷号", "码单号", "原始入库码单号", "库存码单号"}
DISPLAY = {"数量", "重量", "库位", "原库位", "新库位", "原货主", "新货主", "货主", "经办人", "金额"}
BLOCKED = {"denied": "无权", "summary": "仅汇总", "unavailable": "未接入", "failed": "查询失败"}


def label(value):
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError("标识和字段须为非空原文，保留前导零")
    return value


def identity(value, header=False):
    if not isinstance(value, list) or len(value) != (3 if header else 4):
        raise ValueError("核实仓库、类型、单号和明细身份")
    return tuple(map(label, value))


def clock(value):
    # All timestamps have already been converted to local business time.
    if not value:
        return ""
    if len(value) == 10:
        return datetime.strptime(value, "%Y-%m-%d").date().isoformat()
    point = datetime.fromisoformat(value)
    if point.tzinfo is not None:
        raise ValueError("请先统一为业务时区的本地时间")
    return point.isoformat(sep=" ")


def source_rights(source):
    status, code = (str(source.get(k, "OK")).upper() for k in ("status", "code"))
    if code in ("E_PERMISSION_DENIED", "FORBIDDEN", "403") or status in ("DENIED", "FORBIDDEN"):
        return "denied", False
    if (source.get("error") or {status, code} - {"OK", "SUCCESS", "PARTIAL"}
            or source.get("success", True) is not True or source.get("queryable", True) is not True):
        return "failed", False
    complete = (source.get("complete") is True and "PARTIAL" not in (status, code)
                and not source.get("partial") and not (source.get("coverage") or {}).get("unavailableTypes"))
    return source["access"], complete


def source_ids(warehouse, source):
    # A stale copy can have either the old page title or no page ID.
    return {(warehouse, key, label(source[key])) for key in ("pageId", "name") if key in source}


def auto_links(events, pending, incomplete, refs, gaps):
    # Lookup by the same warehouse, typed upstream number and original material identifier.
    index = defaultdict(set)
    for uid, (keys, _) in events.items():
        for key in STRONG & keys.keys():
            index[uid[:3], key, keys[key]].add(uid)
    for uid, link in pending:
        keys = events[uid][0]
        fields = link.get("match")
        if (link.get("by") not in LINKS or not isinstance(fields, list) or not fields
                or not set(fields) <= STRONG & keys.keys()
                or link.get("warehouse", uid[0]) != uid[0]):
            gaps.add("关联依据不足")
            continue
        bill = (uid[0], label(link["type"]), label(link["bill"]))
        groups = [index[bill, k, keys[k]] for k in fields]
        found = groups[0] if len(groups) == 1 else set.intersection(*groups)
        if len(found) != 1 or uid in found or uid in incomplete or incomplete & found:
            gaps.add("上游行缺失、重号或覆盖不全，关联待核")
            continue
        refs.add((next(iter(found)), uid, link["by"] + "按类型、单号及" + "、".join(fields)))


def read_sources(data):
    scope = data["scope"]
    for key in ("project", "account", "org", "warehouse"):
        label(scope[key])
    if (data.get("access", "detail") != "detail" or data.get("success", True) is not True
            or data.get("error") or data.get("code", "OK") not in ("OK", "ok")):
        raise ValueError("追踪任务未获授权或读取失败")
    others = data.get("otherWarehouses", [])
    if not isinstance(others, list):
        raise ValueError("须逐库确认调拨范围")
    allowed = {scope["warehouse"], *map(label, others)}
    events, refs, gaps = {}, set(), set()
    pending, skipped, incomplete, limited = [], set(), set(), set()
    if not isinstance(data["sources"], list) or not data["sources"]:
        raise ValueError("缺少已核实的取数范围")
    for source in data["sources"]:
        current = source["scope"]
        warehouse = current["warehouse"]
        if (warehouse not in allowed or current != dict(scope, warehouse=warehouse)
                or any(k in source and source[k] != v for k, v in current.items())):
            raise ValueError("范围变化，须按当前身份重新核实")
        access, complete = source_rights(source)
        ids = source_ids(warehouse, source)
        if access in BLOCKED:
            gaps.add(BLOCKED[access])
            skipped.update(ids or {(warehouse, None)})
            continue
        if access not in ("detail", "header"):
            raise ValueError("未核实访问级别")
        if access == "header":
            gaps.add("仅单头")
            limited.update(ids)
        if not complete:
            gaps.add("分页或覆盖未核实")
            incomplete.update(ids)

    partial_rows = set()
    for source in data["sources"]:
        warehouse = source["scope"]["warehouse"]
        ids = source_ids(warehouse, source)
        if skipped & ids or (warehouse, None) in skipped:
            continue
        header = source["access"] == "header"
        if limited & ids and not header:
            continue
        name = label(source["name"])
        if not isinstance(source["rows"], list):
            raise ValueError("缺少授权行")
        for row in source["rows"]:
            uid = identity(row["id"], header)
            if (uid[0] != warehouse or row.get("scope", source["scope"]) != source["scope"]
                    or any(k in row and row[k] != v for k, v in source["scope"].items())):
                raise ValueError("行与取数范围不一致")
            if (row.get("access", source["access"]) != source["access"]
                    or row.get("code", "OK") not in ("OK", "ok", "SUCCESS")
                    or row.get("success", True) is not True or row.get("error")):
                raise ValueError("行权限或读取状态异常")
            keys = {} if header else {k: label(v) for k, v in row.get("keys", {}).items() if k in FIELDS}
            sensitive = {"金额", "经办人", "原货主", "新货主", "货主"}
            permitted = DISPLAY - sensitive | (sensitive & set(source.get("permittedFacts", [])))
            facts = {} if header else {k: label(v) for k, v in row.get("facts", {}).items() if k in permitted}
            event = {"标识": list(uid), "来源": name, "时间": clock(row.get("at")),
                     "口径": label(source["basis"]), "状态": label(row.get("status", "待核")), **facts}
            if uid in events and events[uid] != (keys, event):
                raise ValueError("同一行证据冲突，请区分业务事件或重查")
            events[uid] = keys, event
            if header:
                continue
            if ids & incomplete:
                partial_rows.add(uid)
            pending.extend((uid, link) for link in row.get("links", []))
            for ref in row.get("parents", []):
                if ref["by"] not in LINKS:
                    gaps.add("关联依据不足")
                    continue
                upstream = identity(ref["id"])
                if upstream[0] != warehouse and ref["by"] != "调拨行":
                    gaps.add("跨库关联待核")
                    continue
                refs.add((upstream, uid, ref["by"]))
    if not any(s["scope"]["warehouse"] == scope["warehouse"] for s in data["sources"]):
        raise ValueError("缺少起点仓库的授权状态")
    if pending:
        auto_links(events, pending, partial_rows, refs, gaps)
    return events, refs, gaps


def walk(origin, edges):
    seen, todo = {origin}, deque([origin])
    while todo:
        for nxt in edges[todo.popleft()]:
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return seen


def trace(data):
    events, refs, gaps = read_sources(data)
    field, value = data["start"]["field"], label(data["start"]["value"])
    if field not in FIELDS | {"单号"}:
        raise ValueError("请核实追踪标识的业务含义")
    anchors = sorted(uid for uid, (keys, _) in events.items()
                     if uid[0] == data["scope"]["warehouse"]
                     and (uid[2] if field == "单号" else keys.get(field)) == value)
    result = {"时间线": [], "关联": [], "覆盖提示": sorted(gaps)}
    if "select" in data["start"]:
        selected = data["start"]["select"]
        anchors = [uid for uid in anchors if list(uid) == selected]
        if not anchors:
            raise ValueError("所选起点不在当前已核实候选中")
    if not anchors:
        return dict(result, 结果="未核实" if gaps else "本次可见范围未命中", 候选=[])

    parents, children = defaultdict(set), defaultdict(set)
    for a, b, _ in refs:
        if a in events:
            parents[b].add(a)
            children[a].add(b)
    # Never move from an ancestor into a sibling or through a missing intermediate row.
    path = walk(anchors[0], parents) | walk(anchors[0], children)
    if len(anchors) > 1 and (field not in STRONG or not set(anchors) <= path
                             or any(len(parents[i]) > 1 or len(children[i]) > 1 for i in path)
                             or all(parents[i] for i in path)):
        return dict(result, 结果="起点待选", 候选=[list(i) for i in anchors])
    edges = []
    for a, b, by in sorted(refs):
        if a in path and b in path:
            edges.append({"上游": list(a), "下游": list(b), "依据": by})
        elif b in path and a not in events:
            gaps.add("上游未核实")
    try:
        TopologicalSorter({b: parents[b] & path for b in path}).prepare()
    except CycleError:
        gaps.add("存在环路，勿推断因果")
    dates = [events[i][1] for i in path]
    if any(not e["时间"] for e in dates):
        gaps.add("部分时间未核实")
    if len({e["口径"] for e in dates}) > 1:
        gaps.add("时间口径不同，勿推断顺序")
    dates.sort(key=lambda e: (not e["时间"], e["时间"], e["标识"]))
    return {"结果": "可见证据", "时间线": dates, "关联": edges, "覆盖提示": sorted(gaps)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    try:
        answer = trace(json.loads(parser.parse_args().input.read_text(encoding="utf-8-sig")))
    except (KeyError, TypeError, AttributeError, ValueError, OSError):
        parser.error("请检查当前权限、仓库范围、行标识、时间格式及重复证据")
    print(json.dumps(answer, ensure_ascii=False))
