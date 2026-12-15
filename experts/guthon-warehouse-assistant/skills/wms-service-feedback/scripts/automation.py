"""Event-driven intake. Only a verified WorkBuddy host can call the warehouse connector."""
from collections import Counter
import hashlib
import json
import re
import secrets
import sys

import cases
from feedback import INTENTS, SIGNALS, LIMIT, category, exact, require, unique_keys
from read_form import read_form

# Labels are public, controlled examples. They never contain a substring supplied by a customer.
PHRASES = (
    "未分类说法", "那票过了没", "帮我对一下", "一车够不够", "这卷去哪了",
    "车到了怎么提不出", "今天还有啥", "手上压了几单", "账上有怎么开不了",
    "还欠多少货", "司机一直催", "帮我弄一下", "品名规格连写",
    "等一下先别做", "只追有差异的", "说说上一班的单",
)
STATES = ("PENDING", "VERIFIED", "ACCEPTED")
RIGHTS = ("SUBMIT", "REPORT", "BUSINESS", "MAINTAIN")
FIELDS = {"TOPIC", "MISTAKEN", "SIGNAL_BITS", "CASE_CODE", "FB_STATUS", "SAMPLE_COUNT"}


def hx(value, size):
    require(type(value) is str and re.fullmatch("[a-f0-9]{" + str(size) + "}", value))
    return value


def authorized(s, right):
    exact(s, {"code", "protocol", "rights", "topics", "scopeToken"})
    require(s["code"] == "OK" and s["protocol"] == "GXC1" and s["topics"] == list(INTENTS))
    rights = s["rights"]
    require(type(rights) is list and right in rights and all(x in RIGHTS for x in rights)
            and len(set(rights)) == len(rights))
    return hx(s["scopeToken"], 64)


def clean_card(card):
    exact(card, {"意图", "误判", "信号", "说法"})
    topic, signals, _ = category({"意图": card["意图"], "信号": card["信号"], "次数": 1})
    wrong, phrase = card["误判"], card["说法"]
    require(type(wrong) is str and (wrong == "无" or (wrong in INTENTS and wrong != topic and "纠正" in signals)))
    require(phrase in PHRASES)
    return {"意图": topic, "误判": wrong, "信号": list(signals), "说法": phrase}


def form_rows(path):
    output = []
    for number, question, goal, answer, advice in read_form(path):
        result = cases.infer(question, goal, answer, advice)
        labels = [name for name in PHRASES[1:] if name in re.sub(r"\s+", "", question)]
        phrase = labels[0] if len(labels) == 1 else PHRASES[0]
        item = {"行": number, "说法": phrase, **result}
        if not result["待核"]:
            item["复测建议"] = cases.proposal(result["意图"], result["误判"], result["信号"])
        output.append(item)
    return {"状态": "仅本地初筛，未入库，逐项人工复核", "候选": output}


def stamp(scope, rid, card):
    raw = json.dumps([scope, rid, card], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf8")).hexdigest()


def prepare(s, card):
    scope = authorized(s, "SUBMIT")
    card = clean_card(card)
    rid = secrets.token_hex(16)
    return {"卡片": card, "requestId": rid, "核对码": stamp(scope, rid, card)}


def submit(s, draft, consent):
    scope = authorized(s, "SUBMIT")
    exact(draft, {"卡片", "requestId", "核对码"})
    rid, card = hx(draft["requestId"], 32), clean_card(draft["卡片"])
    require(consent is True and draft["核对码"] == stamp(scope, rid, card))
    return {"mode": "SUBMIT", "scopeToken": scope, "requestId": rid,
            "topic": card["意图"], "mistaken": card["误判"],
            "signals": "".join("1" if x in card["信号"] else "0" for x in SIGNALS),
            "caseCode": "Q%02d" % PHRASES.index(card["说法"]), "confirm": "YES"}


def decode(row):
    bits, code = row["SIGNAL_BITS"], row["CASE_CODE"]
    require(type(bits) is str and re.fullmatch("[01]{5}", bits))
    require(type(code) is str and re.fullmatch("Q(0[0-9]|1[0-5])", code))
    return clean_card({"意图": row["TOPIC"], "误判": row["MISTAKEN"],
                       "信号": [key for key, bit in zip(SIGNALS, bits) if bit == "1"],
                       "说法": PHRASES[int(code[1:])]})


def report(s, pages):
    scope = authorized(s, "REPORT")
    require(type(pages) is list and 0 < len(pages) <= 10000)
    seen, grouped, statuses = set(), Counter(), Counter()
    total = None
    for i, page in enumerate(pages, 1):
        exact(page, {"code", "mode", "scopeToken", "items", "totalCount", "pageNo", "pageSize"})
        require(page["scopeToken"] == scope and page["mode"] == "REPORT" and page["code"] == "OK")
        require(type(page["pageNo"]) is int and page["pageNo"] == i
                and type(page["pageSize"]) is int and page["pageSize"] == 100)
        n = page["totalCount"]
        require(type(n) is int and 0 <= n <= LIMIT and (total is None or n == total))
        total = n
        require(len(pages) == max(1, (n + 99) // 100))
        require(type(page["items"]) is list and len(page["items"]) == min(n - (i-1)*100, 100))
        for row in page["items"]:
            exact(row, FIELDS)
            sample, state = row["SAMPLE_COUNT"], row["FB_STATUS"]
            require(type(sample) is int and 1 <= sample <= LIMIT and state in STATES)
            card = decode(row)
            key = (card["意图"], card["误判"], tuple(card["信号"]), card["说法"])
            require((key, state) not in seen)
            seen.add((key, state))
            grouped[key] += sample
            statuses[state] += sample
    count = sum(grouped.values())
    require(len(seen) == total and count <= LIMIT)
    result = []
    for (topic, wrong, signals, phrase), freq in sorted(grouped.items(), key=lambda x: (-x[1], x[0])):
        result.append({"说法": phrase, "意图": topic, "误判": wrong, "信号": list(signals),
                       "次数": freq, **cases.proposal(topic, wrong, list(signals))})
    return {"反馈次数": count, "有问题的次数": sum(v for k,v in grouped.items() if k[2]),
            "按阶段": dict(statuses), "复测清单": result,
            "说明": "只含获准的主动反馈。每个任务只计一次，撤回和驳回已排除。题目均为构造样例，未自动发布。"}


def run(job):
    op = job["操作"]
    if op == "预览":
        exact(job, {"操作", "当前", "卡片"})
        return prepare(job["当前"], job["卡片"])
    if op == "确认":
        exact(job, {"操作", "当前", "预览", "本次明确同意"})
        return submit(job["当前"], job["预览"], job["本次明确同意"])
    if op == "汇总":
        exact(job, {"操作", "当前", "分页"})
        return report(job["当前"], job["分页"])
    if op == "初筛":
        exact(job, {"操作", "文件", "已核实本次授权"})
        require(job["已核实本次授权"] is True)
        return form_rows(job["文件"])
    raise ValueError()


def demo():
    s = {"code":"OK", "protocol":"GXC1", "rights":["SUBMIT","REPORT"],
         "topics":list(INTENTS), "scopeToken":"a"*64}
    draft = prepare(s, {"意图":"业务追踪","误判":"查单据","信号":["纠正","重复查询"],"说法":"那票过了没"})
    body = submit(s, draft, True)
    row = {"TOPIC":body["topic"],"MISTAKEN":body["mistaken"],"SIGNAL_BITS":body["signals"],
           "CASE_CODE":body["caseCode"],"FB_STATUS":"PENDING","SAMPLE_COUNT":1}
    data = report(s,[{"code":"OK","mode":"REPORT","scopeToken":s["scopeToken"],"totalCount":1,
                      "pageNo":1,"pageSize":100,"items":[row]}])
    return {"演练":"仅虚构样例，未连接仓储或提交", "卡片":draft["卡片"], "结果":data}


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--demo"]:
            result = demo()
        else:
            require(len(sys.argv) == 1)
            raw = sys.stdin.buffer.read(2097153)
            require(len(raw) <= 2097152)
            result = run(json.loads(raw.decode("utf8"), object_pairs_hook=unique_keys))
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, KeyError, TypeError, RecursionError, OSError):
        sys.exit("未完成反馈处理，请核实授权、范围、匿名卡、分页或表格，未自动提交。")
