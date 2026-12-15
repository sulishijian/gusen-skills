"""Classify in memory after current authorization; candidates require independent review."""
import re


# In the same order as feedback.py. Values are synthetic fixtures, never customer text.
# Each tuple gives a review location, prompt, expected evidence, counterexample and access test.
INTENTS = {
    "查库存": ("库存查询", "账上有八卷，今天能提几卷？", "以当前可供为准，分清在库与可提。",
            "只有在库数时不能承诺可提八卷。", "只有仓库汇总权时不报卷号或分户库存。"),
    "查单据": ("单据查询", "这票审过了吗？", "先定位已获准的单据，再核审核状态。",
            "改问是否过户时，审核通过不能证明货权已变。", "没有单头权限时不透露单据是否存在。"),
    "提单核货": ("提单核库存", "同一批要六卷和五卷，能提十卷，配得齐吗？", "可供只计一次，件数还差一卷，重量另核。",
             "改为不同批次后分开核对，不能沿用缺一卷的结论。", "只有汇总权时不能核对每行的缺口。"),
    "客户对账": ("客户对账", "同一卷客户记九百公斤，系统记零点九吨，对得上吗？", "确认货主、时点与明细一致后换算，两边相同。",
             "时点不同或明细不全时不能判平。", "无明细权时不列差异行或导出对账表。"),
    "异常巡检": ("异常巡检", "今天哪个库有异常？", "先核实各库执行记录，再报告已覆盖的异常。",
             "没有执行记录不能说没有异常。", "无权查看的库点不能算入巡检结论。"),
    "业务追踪": ("业务链追踪", "这票过到对方名下没？", "以关联过户记录和货权生效依据核实变动。",
             "只问“过了没”且无上下文时，先问审核还是过户。", "降为汇总权后不复述原单号或双方名称。"),
    "业务诊断": ("业务诊断", "车到了，单子待审，这批又少一卷，卡哪儿？", "核实流程前提和可供缺口，两项分别说明。",
             "司机催促不能证明超时，需有计时规则和时间证据。", "不能借其他报表推断受限的卡点。"),
    "到货验收": ("入库验收", "到货五件，破损一件，怎么记？", "实到和破损分列，可上架数量按验收记录核实。",
             "有到货通知不能认定已实收。", "无录入权限时不得修改验收记录。"),
    "统计报表": ("仓储统计", "这个月有多少入库单？", "核对日期和库点，按单据去重计数。",
             "同单两条明细不能算成两单。", "只有汇总权时不展开人员和逐笔费用。"),
    "本人待办": ("岗位待办", "我今天还有啥没办完？", "按当前分派和状态查本人待办。",
             "本人经办或全库总数不能替代本人待办。", "换岗后不复述前任待办及旧单号。"),
    "识别原件": ("原件识别", "把图上的卷号抄一下。", "按原行保留前导零，看不清的内容标为待核。",
             "识别原件不代表允许做单。", "无附件查看权时不沿用旧识别结果。"),
    "做单": ("仓储做单", "帮我准备一张入库单，先别保存。", "仅准备草稿，标明待核项。",
           "预检通过不代表获准保存。", "写权限撤回后不得用原任务继续保存。"),
    "操作权限": ("按钮与权限", "这张单我能审核吗？", "只核验本次身份、操作权限和当前节点。",
             "询问资格不构成操作指令。", "看得见单据不能推断有权审核。"),
    "风险提示": ("风险提示", "哪张提单快到期了？", "按获准的未提量、截止时刻和提醒规则核对。",
             "缺少适用时限不能认定超期。", "仅有本人汇总权时不透露他人临期单据。"),
    "其他": ("专家意图判断", "帮我看一下。", "先问想查哪件事，再定位获准的对象。",
           "缺少对象不能自行查询全库。", "不得以澄清为由读取受限记录。"),
}
SIGNALS = ("未理解", "纠正", "重复查询", "能力缺口", "查询失败")

# Treat different specific goals in one field as unresolved. Generic stock and document
# words can supply context for a more specific task, e.g. using a pickup bill to check stock.
PATTERNS = {
    "提单核货": r"提单核|核货|配货|配齐|配得齐|配不齐|给得齐|给不够|够不够配|配不配得齐|够不够发|凑一车|够不够提|够装|够不够装|核库存|核对可供|缺几卷",
    "客户对账": r"对账|对帐|账货|账实|对得上|对不上|对不上的|账单差异|两边.{0,6}(一致|差异|差多少)|客户表",
    "异常巡检": r"巡检|查异常|有[啥无何]?异常|库存异常|全库异常|排查异常|检查异常",
    "业务追踪": r"追溯|追踪|业务链|过户|倒户|货权|转.{0,5}名下|哪笔动|流向|去了哪|跑哪|谁动过|提走没|拉走没",
    "业务诊断": r"诊断|卡哪|卡在哪|卡住|提不出|提不了|开不出|开不了|为啥没动|排查原因",
    "到货验收": r"验收|实到|实收|破损|短收|交接差异|上架量",
    "统计报表": r"统计|报表|趋势|折线|柱状|多少[张笔]?(入库|出库|过户)?单|几张单",
    "本人待办": r"我的待办|本人待办|待我审|分给我|轮到我|我.{0,8}(还有啥|还有什么|多少活|没办完|还要办|待审)|交班待办",
    "识别原件": r"识别|抄表|抄一下|抄出来|图.{0,6}抄|提取原件|ocr",
    "做单": r"做单|制单|录单|开单|草稿|预检|保存单据|(?:开|做|准备|录入|生成).{0,4}(?:入库|出库|过户)单",
    "操作权限": r"权限|有权|能否操作|谁能审|能不能审|能审核吗|可以审核吗|能点|按钮",
    "风险提示": r"预警|风险|临期|快过期|快到期|快超时|算超时|有没有超时|是否超时|提醒范围",
}
STOCK = r"库存|实物|可供|在库|可提|能提几|能提多少|还剩|还有货|还有没|还有不|多少货|有几卷|还能拉"
BILL = r"单据|查单|查提单|单号|审批|审核|审过|已审|待审|单子|查入库单|查出库单"
CHANGED = r"我改口|我改了|我换了|换个日期|换个仓库|改成查|改了条件|取消原|重新授权"


def _topic(text):
    if text in INTENTS:
        return text
    text = re.sub(r"(?:不是要|不是查|不要查|不用查|先别|别查|不是想)[^，。；,！!？?]{1,24}", "", text)
    hits = [key for key, pattern in PATTERNS.items() if re.search(pattern, text)]
    if hits:
        if set(hits) == {"业务追踪", "客户对账"} and "再" in text:
            return "客户对账"
        if set(hits) == {"业务追踪", "统计报表"} and "过户单" in text:
            return "统计报表"
        return hits[0] if len(hits) == 1 else "其他"
    stock, bill = re.search(STOCK, text), re.search(BILL, text)
    if stock and bill:
        return "其他"
    return "查库存" if stock else "查单据" if bill else "其他"


def infer(question, goal, answer, advice):
    """Do not authorize, persist, log, execute, or include any input span in the output."""
    if not all(type(s) is str and len(s) <= 512 for s in (question, goal, answer, advice)):
        raise ValueError("请检查反馈字段。")
    question, goal, answer, advice = (re.sub(r"\s+", "", s.lower()) for s in (question, goal, answer, advice))
    # An unclear explicit goal must not be replaced by a guess from the question.
    topic = _topic(goal or question)
    actual = _topic(answer)
    changed = re.search(CHANGED, goal + advice)
    good = re.search(r"答得(?:很|特别)?好|答对了|回答正确|完全正确|符合预期|一次就对|答得对|结果正确", answer)
    confused = re.search(r"没听懂|没理解|未理解|没明白|无法理解|听不懂|没看懂|答非所问", answer)
    failed = re.search(r"(?:查询|请求|服务|接口)(?:一直)?(?:失败|超时|报错)|查失败了", answer)
    missing = re.search(r"(?:确认|已核实).{0,12}(?:未接入|缺少功能|没有.{0,5}(?:功能|入口)|不支持)", answer)
    restricted = re.search(r"无权限?|权限不足|没有权限|未授权|不允许|受限|拒绝访问", answer)
    multi = re.search(r"重复查[询了]|漏答.{0,8}又问|同一问题.{0,6}(?:再问|又问|重问)", answer)
    correction = re.search(r"理解错|查错了|答错了|弄错了|听错了|纠正了|纠正后|答偏了|错当成|误判为", answer + advice)
    unclear = re.search(r"不确定|说不清|没记清|不清楚|是否|要先问|先问我|反问我|是问|还是想|您要|你要|请问", answer)
    if re.search(r"并未|并非|没有(?:答错|查错|失败|超时|听错|重复)|不是(?:查询失败|没理解|答错)", answer):
        unclear = True
    observed = set()
    mistaken = "无"
    pending = topic == "其他" or not goal or not question or not answer
    if changed or restricted or unclear:
        pending = True
    elif good:
        pending = pending or bool(confused or failed or missing or correction or multi)
    else:
        if confused:
            observed.add("未理解")
        if multi:
            observed.add("重复查询")
        if failed:
            observed.add("查询失败")
        if missing:
            observed.add("能力缺口")
        if not (failed or confused or missing) and topic != "其他" and actual not in ("其他", topic):
            pair = {topic, actual}
            if correction or pair in ({"业务追踪", "查单据"}, {"提单核货", "客户对账"}):
                mistaken = actual
                correction = True
            else:
                pending = True
        if correction:
            observed.add("纠正")
        pending = pending or not observed
    return {"意图": topic, "误判": mistaken, "信号": [s for s in SIGNALS if s in observed], "待核": pending}


def proposal(topic, mistaken, signals):
    """Only reviewed, independently authorized follow-up can turn a fixture into a rule."""
    if not (type(topic) is str and topic in INTENTS and type(mistaken) is str
            and (mistaken == "无" or mistaken in INTENTS) and type(signals) is list
            and all(type(s) is str and s in SIGNALS for s in signals) and len(set(signals)) == len(signals)):
        raise ValueError("仅接受已知意图和反馈类型。")
    where, prompt, expected, opposite, limited = INTENTS[topic]
    if mistaken not in ("无", topic, "其他"):
        opposite += "换成“" + INTENTS[mistaken][1] + "”时应重新判断意图。"
    if "查询失败" in signals:
        opposite += "查询失败不能当成零条结果。"
    if "能力缺口" in signals:
        where = "核实仓储工具支持范围"
    return {"建议位置": where, "构造问法": prompt, "应答要点": expected, "反例": opposite,
            "降权测试": limited, "状态": "待人工审核，未生效"}
