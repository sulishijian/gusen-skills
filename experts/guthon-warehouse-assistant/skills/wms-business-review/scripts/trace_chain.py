"""Connect previously authorized warehouse evidence. No I/O except the supplied file and stdout."""
import argparse
import json
import re
from collections import defaultdict, deque
from datetime import datetime
from graphlib import CycleError, TopologicalSorter
from pathlib import Path


FIELDS = {"卷号", "炉批号", "入库批号", "码单号", "原始入库码单号", "库存码单号", "批号",
          "仓储号", "合同号", "提单号", "车牌号", "仓单号", "集装箱号", "客户", "货主"}
LINKS = {"来源行", "上级行", "原始入库行", "库存行", "发货行", "提单行", "调拨行", "拆并行", "冲销原行"}
STRONG = {"卷号", "码单号", "原始入库码单号", "库存码单号"}
DISPLAY = {"数量", "重量", "库位", "原库位", "新库位", "原货主", "新货主", "货主", "经办人", "金额"}
PRIVATE_KEYS = {"货主", "客户", "车牌号"}
PRIVATE = PRIVATE_KEYS | {"金额", "经办人", "原货主", "新货主"}
VISIBLE = FIELDS | DISPLAY | {"单号", "行号", "状态", "时间", "来源行"}
BLOCKED = {"denied": "无权", "summary": "仅汇总", "unavailable": "未接入", "failed": "查询失败"}


def unique(pairs):
    item = dict(pairs)
    if len(item) != len(pairs):
        raise ValueError("输入存在重复字段")
    return item


def read_evidence(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def restrictions(item):
    for field in ("permissions", "coverage", "pagination"):
        if field in item:
            meta = item[field]
            if not isinstance(meta, dict) or meta.keys() & {"permissions", "coverage", "pagination"}:
                raise ValueError("权限或分页信息无法核实")
            yield meta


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


def check_scope(item, scope):
    for meta in restrictions(item):
        check_scope(meta, scope)
    if (item.get("scope", scope) != scope or any(item.get(k, v) != v for k, v in scope.items())
            or any(k in item and k not in scope for k in ("role", "member", "department", "connection", "epoch"))
            or "tool" in item and not re.fullmatch(r"wms\.[A-Za-z][A-Za-z0-9_]*", label(item["tool"]))):
        raise ValueError("范围或工具不符，须按当前身份重新核实")


def rights(item, default_access=None, *, row=False):
    # Row.status normally describes business state; transport errors still take precedence.
    status, code = (str(item.get(k, "OK")).strip().upper() for k in ("status", "code"))
    denied = {"E_PERMISSION_DENIED", "PERMISSION_DENIED", "FORBIDDEN", "DENIED", "403", "401", "无权", "无权限", "权限不足"}
    access = item.get("access", default_access)
    if ({status, code} & denied or item.get("denied") or item.get("summaryOnly")
            or any(item.get(k, True) is not True for k in
                   ("authorized", "allowed", "canView", "permitted", "canViewHeader", "scopeVerified"))
            or access == "detail" and any(item.get(k, True) is not True for k in ("canViewDetail", "detailAllowed"))):
        return "denied", False
    if (item.get("error") or code not in ("OK", "SUCCESS", "PARTIAL")
            or (not row and status not in ("OK", "SUCCESS", "PARTIAL"))
            or status in ("ERROR", "FAILED", "FAIL", "UNAUTHORIZED", "查询失败", "仅汇总", "SUMMARY")
            or any(item.get(k, True) is not True for k in ("success", "queryable", "verified"))):
        return "failed", False
    complete = (item.get("complete", default_access is not None) is True and "PARTIAL" not in (status, code)
                and not any(item.get(k) for k in ("partial", "truncated", "hasMore", "unavailableTypes",
                                                  "scopeIncomplete", "missingPages")))
    for meta in restrictions(item):
        nested, covered = rights(meta, access)
        if nested != access:
            return (nested if nested in BLOCKED else "denied"), False
        complete = complete and covered
    return access, complete


def grants(item, limit, *, source=False):
    for meta in restrictions(item):
        limit = grants(meta, limit)
    if "permittedFacts" not in item:
        return set() if source else limit
    requested = item["permittedFacts"]
    if not isinstance(requested, list) or not all(isinstance(f, str) for f in requested):
        raise ValueError("敏感字段授权格式不明")
    return limit.intersection(requested)


def visible(item, limit):
    """Intersect page visibility at each level, independently of sensitive-field grants."""
    for meta in restrictions(item):
        limit = visible(meta, limit)
    for key in ("visibleFields", "hiddenFields"):
        if key not in item:
            continue
        fields = item[key]
        if not isinstance(fields, list):
            raise ValueError("请核实当前字段范围")
        fields = set(map(label, fields))
        limit = limit.intersection(fields) if key == "visibleFields" else limit.difference(fields)
    return limit


def source_groups(sources):
    # A renamed page can bridge a title-only cache to a newer, restricted page ID.
    aliases = {}

    def root(key):
        while key in aliases:
            if aliases[key] in aliases:
                aliases[key] = aliases[aliases[key]]
            key = aliases[key]
        return key

    refs = []
    for source in sources:
        warehouse = label(source["scope"]["warehouse"])
        ids = [(warehouse, key, label(source[key])) for key in ("pageId", "name") if key in source]
        if len(ids) == 2:
            a, b = map(root, ids)
            if a != b:
                aliases[b] = a
        refs.append(ids)
    return [{root(k) for k in ids} for ids in refs]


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
        upstream = next(iter(found))
        owner = events[upstream][0].get("货主")
        if owner and keys.get("货主") and keys["货主"] != owner:
            gaps.add("货主不同，请核对过户或来源行")
            continue
        refs.add((upstream, uid, link["by"] + "按类型、单号及" + "、".join(fields)))


def read_sources(data):
    scope = data["scope"]
    for key in ("project", "account", "org", "warehouse"):
        label(scope[key])
    check_scope(data, scope)
    access, task_complete = rights(data, "detail")
    if access != "detail":
        raise ValueError("追踪任务未获授权或读取失败")
    task_grants = grants(data, PRIVATE)
    task_visible = visible(data, VISIBLE)
    start_field = data["start"]["field"]
    others = data.get("otherWarehouses", [])
    if not isinstance(others, list):
        raise ValueError("须逐库确认调拨范围")
    allowed = {scope["warehouse"], *map(label, others)}
    events, refs, gaps = {}, set(), set()
    if not task_complete:
        gaps.add("分页或覆盖未核实")
    pending, skipped, incomplete, limited = [], set(), set(), set()
    masks, columns = {}, {}
    if not isinstance(data["sources"], list) or not data["sources"]:
        raise ValueError("缺少已核实的取数范围")
    groups = source_groups(data["sources"])
    for source, ids in zip(data["sources"], groups):
        current = source["scope"]
        warehouse = current["warehouse"]
        if warehouse not in allowed or current != dict(scope, warehouse=warehouse):
            raise ValueError("范围变化，须按当前身份重新核实")
        check_scope(source, current)
        access, complete = rights(source)
        if access in BLOCKED:
            gaps.add(BLOCKED[access])
            skipped.update(ids or {(warehouse, None)})
            continue
        if access not in ("detail", "header"):
            raise ValueError("未核实访问级别")
        for ref in ids:
            columns[ref] = visible(source, columns.get(ref, task_visible))
        if access == "header":
            gaps.add("仅单头")
            limited.update(ids)
        else:
            available = grants(source, task_grants, source=True)
            for ref in ids:
                masks[ref] = masks.get(ref, task_grants) & available
        if not complete:
            gaps.add("分页或覆盖未核实")
            incomplete.update(ids)

    partial_rows, masks_by_row, entries = set(), {}, []
    for source, ids in zip(data["sources"], groups):
        warehouse = source["scope"]["warehouse"]
        if skipped & ids or (warehouse, None) in skipped:
            continue
        header = source["access"] == "header"
        if limited & ids and not header:
            continue
        name = label(source["name"])
        page_fields = set.intersection(*(columns[ref] for ref in ids))
        allowed_fields = set() if header else set.intersection(*(masks[ref] for ref in ids))
        if not {"单号", start_field} <= page_fields or start_field in PRIVATE_KEYS - allowed_fields:
            gaps.add("起点字段权限未核实")
        if not header and "行号" not in page_fields:
            gaps.add("起点字段权限未核实")
        if not isinstance(source["rows"], list):
            raise ValueError("缺少授权行")
        for row in source["rows"]:
            uid = identity(row["id"], header)
            check_scope(row, source["scope"])
            if (uid[0] != warehouse or ("pageId" in row and row["pageId"] != source.get("pageId"))
                    or ("tool" in row and "tool" in source and row["tool"] != source["tool"])):
                raise ValueError("行与取数范围不一致")
            row_access, row_complete = rights(row, source["access"], row=True)
            if row_access != source["access"]:
                raise ValueError("行权限或读取状态异常")
            if not row_complete:
                gaps.add("分页或覆盖未核实")
            hidden = (PRIVATE - grants(row, allowed_fields)) | (VISIBLE - visible(row, page_fields))
            if not task_complete or not row_complete or ids & incomplete:
                partial_rows.add(uid)
            # Repeated joins can carry different permissions. Intersect before reading any facts.
            masks_by_row.setdefault(uid, set()).update(hidden)
            entries.append((uid, header, name, source, row))

    for uid, header, name, source, row in entries:
        warehouse = uid[0]
        hidden = masks_by_row[uid]
        if "单号" in hidden or (not header and "行号" in hidden):
            gaps.add("单据标识不可用")
            continue
        if start_field in hidden:
            gaps.add("起点字段权限未核实")
        keys = {} if header else {k: label(v) for k, v in row.get("keys", {}).items() if k in FIELDS - hidden}
        facts = {} if header else {k: label(v) for k, v in row.get("facts", {}).items() if k in DISPLAY - hidden}
        if "货主" in facts and keys.setdefault("货主", facts["货主"]) != facts["货主"]:
            raise ValueError("同一行的货主信息不一致，请重新核实")
        event = {"标识": list(uid), "来源": name, "时间": "" if "时间" in hidden else clock(row.get("at")),
                 "口径": label(source["basis"]),
                 "状态": "待核" if "状态" in hidden else label(row.get("status", "待核")), **facts}
        if uid in events and events[uid] != (keys, event):
            raise ValueError("同一行证据冲突，请区分业务事件或重查")
        events[uid] = keys, event
        if header:
            continue
        if "来源行" in hidden and (row.get("links") or row.get("parents")):
            gaps.add("来源关系待核")
            continue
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
    if "owner" in data["start"]:
        owner = label(data["start"]["owner"])
        if any("货主" not in events[i][0] for i in anchors):
            gaps.add("部分起点货主未核实")
        anchors = [i for i in anchors if events[i][0].get("货主") == owner]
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
        answer = trace(read_evidence(parser.parse_args().input))
    except (KeyError, TypeError, AttributeError, ValueError, OSError):
        parser.error("请检查当前权限、仓库范围、行标识、时间格式及重复证据")
    print(json.dumps(answer, ensure_ascii=False))
