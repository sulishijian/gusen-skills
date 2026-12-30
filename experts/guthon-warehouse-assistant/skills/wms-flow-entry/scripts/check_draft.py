"""Local checks for the FLOW1 adapter only. No network, permissions or storage."""
from datetime import date
from decimal import Decimal, localcontext
from pathlib import Path
import re
from runpy import run_path

shared = run_path(str(Path(__file__).with_name("draft_common.py")))
missing = shared["missing"]
MAX_LINES = 50

# Stage names belong to the FLOW1 protocol. Bill type codes are project specific.
UPSTREAM = {
    "FORECAST": ("", ""),
    "RECEIVING": ("FORECAST", "入库预报"),
    "ENTER": ("RECEIVING", "收货通知"),
    "OCONSIGN": ("OFORECAST", "客户提单"),
    "OWNEROUT": ("OCONSIGN", "发货通知"),
}
SOURCE = {stage: label for stage, (_, label) in UPSTREAM.items()}
ACTUAL = {"ENTER", "OWNEROUT"}
INBOUND = {"FORECAST", "RECEIVING", "ENTER"}
ENTRY_TYPES = {"RECEIVING": "预报入库", "ENTER": "收货入库"}
EVIDENCE = {"过磅单", "签收单", "实提凭据", "员工确认实绩"}
APPLIED = ("sourceQuantity", "sourceWeight")
MEASURE_UNIT = dict(quantity="quantityUnit", weight="weightUnit",
                    sourceQuantity="quantityUnit", sourceWeight="weightUnit")
HEAD = ("paperNo", "billDate", "company", "warehouse", "companyCode", "warehouseCode")
LINE = ("rowId", "quantity", "weight", "quantityUnit", "weightUnit", "product",
        "material", "spec", "origin", "metering")
LIMITS = dict(paperNo=30, companyCode=64, warehouseCode=64, company=180, warehouse=120,
              sourceNo=64, rowId=40, sourceBatch=64, coil=64, product=120, material=120,
              spec=160, origin=120, metering=32, quantityUnit=16, weightUnit=16)
LABELS = dict(paperNo="本次独立凭据号", billDate="业务日期", billTime="业务时间", company="货主", warehouse="仓库",
              quantity="数量", weight="重量", quantityUnit="数量单位", weightUnit="重量单位",
              product="品名", material="材质", spec="规格", origin="产地", metering="计量方式",
              sourceBatch="来源批次", sourceQuantity="核销数量", sourceWeight="核销重量", coil="卷号")
MASS = {"吨", "千克", "公斤", "克", "斤", "磅", "公吨", "t", "kg", "g", "lb"}
COUNT = {"卷", "件", "根", "张", "支", "捆", "箱", "包", "台", "只", "个", "托", "块", "袋", "桶", "米", "套"}


def business_day(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{3}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("业务日期格式不符")
    return date.fromisoformat(value)


def bill_time(value):
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?", value):
        raise ValueError("业务时间格式不符")
    return value + ":00" if len(value) == 5 else value


def ordinary_receiving(data):
    return (data["stage"] == "RECEIVING" and isinstance(data["header"], dict)
            and data["header"].get("entryType") == "普通入库")


def contract(stage, ordinary=False):
    linked = SOURCE[stage] and not ordinary
    header = HEAD + (("sourceNo",) if linked else ())
    line = LINE + (("sourceBatch",) if linked else ())
    # note is private scratch text. Never forward it as an adapter parameter.
    allowed_head = set(header) | {"note"}
    allowed_line = set(line) | {"coil"}
    if stage in ENTRY_TYPES:
        allowed_head.update(("entryType", "complete"))
    if stage in ACTUAL:
        allowed_head.add("evidence")
    if stage == "ENTER":
        allowed_line.update(("zone", "location", "layer", *APPLIED))
    return (header, allowed_head), (line, allowed_line)


def question_for(issues, stage, lines):
    """Ask for one business fact. Technical mapping and identity checks stay internal."""
    if stage in ENTRY_TYPES and any(i["field"] == "entryType" for i in issues):
        return "这次收货按什么方式办？" if stage == "RECEIVING" else "这批货按什么方式入库？"
    # The upstream document can supply the owner, warehouse and available batches.
    if SOURCE[stage] and any(i["field"] == "sourceNo" and i["row"] == 0
                             and i["reason"] == "缺失或待核" for i in issues):
        # A stage alone cannot establish that the employee has an upstream bill.
        if stage in ("OCONSIGN", "OWNEROUT") and not any(
                isinstance(row, dict) and not missing(row.get("sourceBatch")) for row in lines):
            action = "发货" if stage == "OCONSIGN" else "实提"
            return f"这次{action}是按已有单据办，还是直接选库存？"
        return f"这次按哪张{SOURCE[stage]}办理？"
    # Keep issue positions for programmatic edits. Only a unique, unambiguous
    # numeric rowId can stand for an original line in an employee question.
    numbers = []
    for line in lines if len(lines) <= MAX_LINES else ():
        raw = line.get("rowId", "")
        numbers.append(int(raw) if re.fullmatch(r"[0-9]{1,4}", raw) else None)

    def label(position):
        number = numbers[position - 1]
        if number and numbers.count(number) == 1:
            return f"第{number}行"
        return f"本次列表第{position}行"

    for issue in issues:
        key, row, reason = issue["field"], issue["row"], issue["reason"]
        prefix = f"{label(row)}的" if row else ""
        if key == "lines":
            return ("这张单超过 50 行，本次要合在一单的是哪些行？" if "50" in reason
                    else "这次要办哪些货？")
        if "otherRow" in issue:
            if key == "coil":
                return f"{label(issue['otherRow'])}和{label(row)}是同一卷，是分切、分批还是重复录入？"
            return f"{label(issue['otherRow'])}和{label(row)}是两笔不同的货，还是重复录入了？"
        if reason == "按卷计数不能有小数":
            return f"{prefix}数量含小数，分切后按什么单位计量？"
        if reason == "实绩日期不能在未来":
            action = "收货" if stage == "ENTER" else "提货"
            return f"这笔货实际是哪天{action}的？"
        if reason == "本环节不接收此字段" or key in ("companyCode", "warehouseCode", "rowId"):
            continue
        if key == "sourceNo":
            return f"这次按哪张{SOURCE[stage]}办理？"
        if key == "evidence":
            action = "收货" if stage == "ENTER" else "提货"
            return f"本次实际{action}以什么凭据或现场确认为准？"
        if key == "complete":
            return "这张收货通知要按未完成办理吗？" if stage == "RECEIVING" else "这张来源单已经完结了吗？"
        if reason == "整单单位不一致":
            return f"{prefix}{LABELS[key]}与前面不同，整单按什么单位核对？"
        if key in LABELS:
            if row and reason in ("缺失或待核", "请提供本次核销的正数"):
                blank = [x["row"] for x in issues if x["row"] and x["field"] == key
                         and x["reason"] == reason and not lines[x["row"] - 1].get(key, "").strip()]
                if row in blank and len(blank) > 1:
                    if key in MEASURE_UNIT:
                        unit = MEASURE_UNIT[key]
                        values = {lines[i - 1].get(unit) for i in blank}
                        if len(values) != 1 or any(missing(v) for v in values):
                            return f"这几行的{LABELS[unit]}怎么核对？"
                    ids = [numbers[i - 1] for i in blank]
                    original = all(n and numbers.count(n) == 1 for n in ids)
                    return shared["blank_question"](ids if original else blank, LABELS[key],
                                                    "" if original else "本次列表")
            return f"{prefix}{LABELS[key]}填什么？"
    return ""


def positive(value):
    return (len(value) <= 64 and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value)
            and Decimal(value) > 0)


class Draft:
    def __init__(self, stage, ordinary=False, project_day=None):
        self.stage = stage
        self.ordinary = ordinary
        self.header, self.line = contract(stage, ordinary)
        self.project_day = project_day
        if project_day is not None:
            self.header[1].add("billTime")
        self.issues = []
        self.handoff = []
        self.totals = {"quantity": {}, "weight": {}}
        self.seen = {}
        self.same_reference = False

    def flag(self, row, key, reason, **extra):
        self.issues.append(dict(row=row, field=key, reason=reason, **extra))

    def validate_fields(self, row, values, rules):
        if not isinstance(values, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                  for k, v in values.items()):
            raise ValueError("单头与明细字段须为字符串")
        required, allowed = rules
        for key, value in values.items():
            if key not in allowed:
                self.flag(row, key if key in LABELS or key in {"sourceNo", "sourceType", "evidence"} else "",
                          "本环节不接收此字段")
            elif key in LIMITS and not missing(value):
                if value.strip() != value or len(value.encode("utf-16-le")) > 2 * LIMITS[key]:
                    self.flag(row, key, "长度或空格不符合本次要求")
        for key in required:
            if missing(values.get(key)):
                self.flag(row, key, "待匹配档案" if key in ("companyCode", "warehouseCode") else "缺失或待核")

    def check_header(self, head):
        self.validate_fields(0, head, self.header)
        # Do not steer another method to this adapter's upstream document.
        self.other_method = (not self.ordinary and not missing(head.get("entryType"))
                             and head["entryType"] != ENTRY_TYPES.get(self.stage))
        if self.stage in ENTRY_TYPES:
            if not self.ordinary and head.get("entryType") != ENTRY_TYPES[self.stage]:
                self.flag(0, "entryType", "请核对业务类别")
            if head.get("complete") != "0":
                self.flag(0, "complete", "当前流程只接受未完结的来源")
        when = head.get("billDate", "")
        if not missing(when):
            try:
                business_date = business_day(when)
            except ValueError:
                self.flag(0, "billDate", "请核实业务日期，格式为 YYYY-MM-DD")
            else:
                # Old date-only drafts keep the offline hint. A timed flow uses
                # the current project's business date, never the workstation clock.
                today = self.project_day or date.today()
                if self.stage in ACTUAL and business_date > today:
                    self.flag(0, "billDate", "实绩日期不能在未来")
                elif self.project_day is not None and business_date != today and "billTime" not in head:
                    self.flag(0, "billTime", "补录或计划日期需核实业务时间")
        if self.project_day is not None and "billTime" in head:
            try:
                bill_time(head["billTime"])
            except ValueError:
                self.flag(0, "billTime", "请核实业务时间，格式为 HH:mm:ss 或 HH:mm")
        paper = head.get("paperNo", "")
        self.same_reference = bool(not self.ordinary and SOURCE[self.stage] and not missing(paper)
                                   and paper == head.get("sourceNo"))
        if not missing(paper) and not re.fullmatch(r"[A-Za-z0-9一-龥_./-]+", paper):
            self.flag(0, "paperNo", "凭据号有不支持的字符")
        evidence = head.get("evidence")
        if self.stage in ACTUAL and (evidence not in EVIDENCE or
                                     self.stage == "ENTER" and evidence == "实提凭据"):
            self.flag(0, "evidence", "缺少本次实绩依据，不能沿用计划、通知或累计值")

    def check_number(self, row, key, value):
        if not positive(value):
            self.flag(row, key, "请提供本次核销的正数" if key in APPLIED else "应为不带单位的正数")
            return False
        if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,6})?", value):
            self.handoff.append(dict(row=row, field=key, reason="数值超出专用流程的位数或小数精度"))
        elif key in ("quantity", "sourceQuantity") and self.stage in INBOUND and not re.fullmatch(r"[1-9][0-9]*", value):
            reason = "本次核销数量须为正整数" if key == "sourceQuantity" else "本次收货数量须为正整数"
            self.handoff.append(dict(row=row, field=key, reason=reason))
        return True

    def add_measure(self, i, row, key):
        unit_key = key + "Unit"
        value, unit = row.get(key, ""), row.get(unit_key, "")
        valid = not missing(value) and self.check_number(i, key, value)
        if not missing(unit) and (not re.fullmatch(r"[A-Za-z一-鿿]{1,16}", unit)
                                  or unit.lower() in (MASS if key == "quantity" else COUNT)):
            self.flag(i, unit_key, "请分别核对数量单位与重量单位")
            return
        if not valid or missing(unit):
            return
        if key == "quantity" and unit == "卷" and self.stage not in INBOUND and Decimal(value) % 1:
            self.flag(i, key, "按卷计数不能有小数")
            return
        bucket = self.totals[key]
        if bucket and unit not in bucket:
            self.handoff.append(dict(row=i, field=unit_key, reason="整单单位不一致"))
        bucket[unit] = bucket.get(unit, Decimal(0)) + Decimal(value)

    def check_line(self, i, row):
        self.validate_fields(i, row, self.line)
        for key in ("rowId", "sourceBatch", "coil"):
            value = row.get(key, "")
            if missing(value):
                continue
            ident = value if key == "rowId" else value.upper()
            first = self.seen.setdefault((key, ident), i)
            if first != i:
                self.flag(i, key, "与前行重复，请核实是否分批或重复录入", otherRow=first)
        if self.stage == "ENTER":
            for key in APPLIED:
                self.check_number(i, key, row.get(key, ""))
        for key in self.totals:
            self.add_measure(i, row, key)

    def result(self, lines):
        # Keep exact unit buckets for mixed units and excess precision, but block handoff.
        issues = self.issues + self.handoff
        totals = {} if self.issues else {k: {u: format(n, "f") for u, n in values.items()}
                                         for k, values in self.totals.items()}
        out = dict(stage=self.stage, status="needs_review" if issues else "draft_checked",
                   issues=issues, question=question_for(issues, self.stage, lines), totals=totals,
                   message="仅作本地草稿核对，未核实档案、来源余量、权限或系统预检，未保存。")
        if self.ordinary:
            out["message"] = "仅供普通收货草稿核对，须由当前系统明确开放普通入库后才能预检，未保存。"
        if self.other_method:
            out.update(question="", methodReview=True,
                       message="请按员工指定的方式核对原单和本次系统能力，保留原稿，不改用其他方式，未保存。")
        if self.same_reference:
            out["warning"] = "凭据号与来源单号相同，办理前请核对原件和当前项目规则。"
        return out


def scoped_draft(base):
    """Bind the draft to the current permission context and any explicit upstream number."""
    if set(base) - {"expectedSourceNo"} != {"scope", "schemaScope", "schema", "draft"} or not shared["same_scope"](base):
        raise ValueError("请重新核对本次草稿范围")
    schema, data = base["schema"], base["draft"]
    if not (schema.get("protocol") == "FLOW1" and "variant" not in schema
            and schema.get("status") == "schema_ready"
            and isinstance(schema.get("billType"), str) and not missing(schema["billType"])
            and isinstance(data, dict) and set(data) == {"stage", "header", "lines"}
            and isinstance(data["header"], dict)
            and isinstance(data["stage"], str) and data["stage"] in SOURCE and data["stage"] == schema.get("stage")
            and isinstance(data["lines"], list) and len(data["lines"]) <= MAX_LINES):
        raise ValueError("请先核对当前环节、明细和原始凭据")
    parent, _ = UPSTREAM[data["stage"]]
    source = schema.get("sourceType")
    invalid_source = "sourceType" in schema and (
        not isinstance(source, str) or source != source.strip()
        or (missing(source) if parent else source != ""))
    if schema.get("sourceStage", parent) != parent or invalid_source:
        raise shared["Verify"]("请先核对本单的来源和业务环节，未修改草稿，未保存。")
    ordinary = ordinary_receiving(data)
    if ordinary and schema.get("ordinaryReceiving") is not True:
        raise shared["Verify"]("当前未核实普通收货入口，已保留原稿，未保存。")
    if "expectedSourceNo" in base:
        expected = base["expectedSourceNo"]
        if (not parent or ordinary or not isinstance(expected, str) or missing(expected)
                or expected != expected.strip() or expected != data["header"].get("sourceNo")):
            raise shared["Verify"]("未核对上指定的来源单，请核实原单号。未改用其他单据，未保存。")
    return data


def project_day(schema, data):
    if schema.get("billTimeSupported") is True:
        try:
            return business_day(schema.get("businessDate"))
        except ValueError:
            raise shared["Verify"]("当前项目业务日未核实，已保留原稿，未保存。") from None
    if isinstance(data.get("header"), dict) and "billTime" in data["header"]:
        raise shared["Verify"]("当前入口未核实能保留业务时间，已保留原稿，未保存。")
    return None


def checked_edit(job):
    """Correct one column of existing FLOW1 lines, never a source or row identity."""
    base, edits, fill_only = shared["take_edits"](job, {"rowId", "field", "before", "value"}, MAX_LINES)
    data = scoped_draft(base)
    ordinary = ordinary_receiving(data)
    shared["check_column"](edits)
    by_id = {}
    for i, row in enumerate(data["lines"]):
        target = row.get("rowId") if isinstance(row, dict) else None
        if (not isinstance(target, str) or missing(target) or target != target.strip()
                or len(target.encode("utf-16-le")) > 2 * LIMITS["rowId"] or target in by_id):
            raise shared["Clarify"]("要改原单第几页的哪一行？")
        by_id[target] = i
    if any(not isinstance(e["rowId"], str) or e["rowId"] not in by_id for e in edits):
        raise shared["Clarify"]("要改原单第几页的哪一行？")
    positions = [by_id[e["rowId"]] for e in edits]
    allowed = contract(data["stage"], ordinary)[1][1] - {"rowId", "sourceBatch"}
    lines = shared["replace_cells"](data["lines"], positions, edits, allowed, fill_only)
    candidate = dict(data, lines=lines)
    key = edits[0]["field"]
    touched = {i + 1 for i in positions}
    result = check_fields(candidate, project_day(base["schema"], candidate))
    if ordinary and any(i["reason"] == "本环节不接收此字段" for i in result["issues"]):
        raise shared["Verify"]("普通收货草稿包含不适用的字段，已保留原稿，未保存。")
    unit = MEASURE_UNIT.get(key)
    if unit and len(edits) > 1:
        values = {lines[i].get(unit) for i in positions}
        if len(values) != 1 or any(missing(v) for v in values):
            raise shared["Clarify"](f"这几行的{LABELS[unit]}怎么核对？")
    for issue in result["issues"]:
        # Changing the first unit or coil may produce a conflict on a later, untouched line.
        if ((issue["field"] == key and (issue["row"] in touched or issue.get("otherRow") in touched))
                or (issue["field"] == unit and issue["row"] in touched and len(edits) > 1)
                or (issue["reason"] == "整单单位不一致" and issue["field"] in (key, unit))
                or (key == "quantityUnit" and issue["row"] in touched and issue["reason"] == "按卷计数不能有小数")):
            raise shared["Clarify"](question_for([issue], data["stage"], lines) or "这项的正确值是什么？")
    return candidate, result


def revise(job):
    return checked_edit(job)[0]


def check(data):
    if isinstance(data, dict) and ("edit" in data or "edits" in data):
        return shared["review_edit"](data, lambda job: checked_edit(job)[1])
    schema = {}
    try:
        if isinstance(data, dict) and ("expectedSourceNo" in data or "schema" in data):
            schema = data.get("schema")
            data = scoped_draft(data)
        return check_fields(data, project_day(schema, data) if isinstance(data, dict) else None)
    except shared["Verify"] as exc:
        return dict(status="needs_review", requiresVerification=True, question="",
                    message=str(exc), totals={}, issues=[])


def check_fields(data, day):
    if not isinstance(data, dict) or set(data) != {"stage", "header", "lines"}:
        raise ValueError("只接收一份含环节、单头和明细的草稿")
    stage, lines = data["stage"], data["lines"]
    if not isinstance(stage, str) or stage not in SOURCE or not isinstance(lines, list):
        raise ValueError("环节或明细格式有误")
    draft = Draft(stage, ordinary_receiving(data), day)
    draft.check_header(data["header"])
    if not lines:
        draft.flag(0, "lines", "缺少明细")
    elif len(lines) > MAX_LINES:
        draft.flag(0, "lines", "每单最多 50 行，不能截取或自动拆单")
    else:
        with localcontext() as ctx:
            ctx.prec = 144
            for i, row in enumerate(lines, 1):
                draft.check_line(i, row)
    return draft.result(lines)


if __name__ == "__main__":
    shared["run_cli"](check)
