"""Classify a consented feedback card or summarize approved anonymous counts in memory."""
import json
import sys
from collections import Counter


# Each prompt is a question for review, never an active operational rule.
INTENTS = {
    "查库存": "是否区分实物、可提和单据未提量？",
    "查单据": "是否把开单、审核和实际完成分开核对？",
    "提单核货": "是否按同一批次合并需求、只计一次可供？",
    "客户对账": "是否核对同一货主、仓库、时点和计量单位？",
    "异常巡检": "是否区分无执行记录与已核实无异常？",
    "业务追踪": "每段关联是否有来源行或唯一标识？",
    "业务诊断": "是否区分有凭据的卡点与未核实的可能原因？",
    "到货验收": "是否分别核实实收、破损和可上架量？",
    "统计报表": "是否分清张数、件数、吨数和缺数的时段？",
    "本人待办": "是否区分本人经办、当前待办和可见范围？",
    "识别原件": "是否保留原行并区分抄表和办理？",
    "做单": "是否区分草稿、预检、明确授权和保存结果？",
    "操作权限": "是否区分询问资格与授权执行？",
    "风险提示": "是否有当前适用的阈值及生效依据？",
    "其他": "能否用不含业务数据的构造案例界定需求？",
}
SIGNALS = {
    "未理解": "补充口语及澄清问题",
    "纠正": "核实更正原因及正反例",
    "重复查询": "核实是否遗漏上下文或可合并查询",
    "能力缺口": "核实现有入口和权限后再提需求",
    "查询失败": "用构造数据复核失败原因",
}
SCOPE = {"项目", "机构", "范围", "会话"}
LIMIT = 1_000_000


def require(condition, message="仅接受规定的匿名类别与计数，已停止处理"):
    if not condition:
        raise ValueError(message)


def exact(obj, fields):
    require(type(obj) is dict and obj.keys() == fields)


def category(card):
    exact(card, {"意图", "信号", "次数"})
    topic, signals, count = card["意图"], card["信号"], card["次数"]
    require(type(topic) is str and topic in INTENTS)
    require(type(signals) is list and all(type(x) is str and x in SIGNALS for x in signals))
    require(len(set(signals)) == len(signals))
    require(type(count) is int and 1 <= count <= LIMIT)
    return topic, tuple(x for x in SIGNALS if x in signals), count


def process(current, source):
    """The host verifies consent, access and scope. Data must never supply this authority."""
    exact(current, {"操作", "已明确同意", "权限", "绑定"})
    mode = current["操作"]
    require(mode in ("单次反馈", "维护统计") and current["已明确同意"] is True
            and current["权限"] == mode, "未核实本次同意和对应权限，停止处理")
    exact(current["绑定"], SCOPE)
    require(all(type(x) is int and 0 < x < 256 for x in current["绑定"].values()))
    exact(source, {"绑定", "完整", "总次数", "分组"})
    exact(source["绑定"], SCOPE)
    require(all(type(x) is int for x in source["绑定"].values())
            and source["绑定"] == current["绑定"], "来源与本次授权范围不符，停止处理")
    rows, total = source["分组"], source["总次数"]
    require(source["完整"] is True, "覆盖未确认，不能统计")
    require(type(total) is int and 0 <= total <= LIMIT)
    require(type(rows) is list and len(rows) <= len(INTENTS) * 2 ** len(SIGNALS))
    if mode == "单次反馈":
        require(total == 1 and len(rows) == 1)
        topic, signals, count = category(rows[0])
        require(count == 1)
        return {"意图": topic, "信号": list(signals), "次数": 1}

    frequencies, problems, affected = Counter(), Counter(), Counter()
    seen = set()
    for row in rows:
        topic, signals, count = category(row)
        require((topic, signals) not in seen, "有重复分组，先核实是否重复计入")
        seen.add((topic, signals))
        frequencies[topic] += count
        if signals:
            affected[topic] += count
            for signal in signals:
                problems[topic, signal] += count
    require(sum(frequencies.values()) == total, "分组与总数不符，不能统计")
    if not total:
        return {"状态": "样本不足，未收到可统计的反馈"}
    queue = []
    for topic in sorted(affected, key=lambda x: (-affected[x], x)):
        counts = {s: problems[topic, s] for s in SIGNALS if problems[topic, s]}
        queue.append({"意图": topic, "涉及次数": affected[topic], "信号": counts,
                      "业务核验": INTENTS[topic], "建议复核": [SIGNALS[s] for s in counts],
                      "状态": "待人工审核，未生效"})
    return {"总次数": total, "意图频次": dict(sorted(frequencies.items(), key=lambda x: (-x[1], x[0]))),
            "出现任一信号": sum(affected.values()),
            "信号次数": {s: sum(problems[t, s] for t in frequencies) for s in SIGNALS},
            "经验候选": queue,
            "说明": "仅反映本次授权样本，信号可重叠。不能据此认定故障、员工人数或全部使用情况。"}


def unique_keys(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def main():
    try:
        raw = sys.stdin.buffer.read(131073)
        require(len(raw) <= 131072)
        job = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
        exact(job, {"当前", "来源"})
        report = process(job["当前"], job["来源"])
    except (ValueError, TypeError, RecursionError, OSError):
        print("未能确认授权、范围或匿名分组，未生成结果。", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
