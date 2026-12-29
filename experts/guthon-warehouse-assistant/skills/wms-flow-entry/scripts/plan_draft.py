"""Plan questions from a freshly authorized WMS form. Never sends or saves data."""
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
import re
from runpy import run_path

# Resolve only our adjacent module, including when WorkBuddy uses run_path.
shared = run_path(str(Path(__file__).with_name("draft_common.py")))
missing = shared["missing"]
MAX_ROWS = 200
MAX_ITEMS = 50
DEFAULT_CHECK = "有默认配置，需核实实际带出值"

# Field identities and machine flags come from the live contract, never from attachments.
KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,127}")
NUMBER = re.compile(r"-?[0-9]{1,30}(?:\.[0-9]{1,18})?")
FLAGS = {"required", "editable", "visible", "generated", "linked", "hasDefault"}
LABEL = re.compile(r"[\u3400-\u9fffA-Za-z0-9 %（）()·./_-]{1,40}")
BLOCKED = {"__proto__", "prototype", "constructor"}
BINDING = re.compile(r"[一-鿿A-Za-z0-9_ （）()、./%+-]{1,80}")
# Rank the type of control, never a bill name or a business field.
PRIORITY = {name: rank for rank, name in enumerate(
    ("reference", "choice", "value", "number", "date", "system"))}


def require(condition):
    if not condition:
        raise ValueError("字段或授权范围不一致，请重新取得当前单据配置")


def key(value):
    require(isinstance(value, str) and KEY.fullmatch(value) and value.lower() not in BLOCKED)
    return value


def valid(value, field):
    if not isinstance(value, str) or value != value.strip() or '\0' in value:
        return False
    units = len(value.encode('utf-16-le')) // 2
    if units > 8192:
        return False
    # Compare display names, not stored code types. Linked choices still require verification.
    if "choices" in field and (not field.get("linked") or field.get("inputKind") == "choice"):
        return value in field["choices"]
    length = field.get("maxLength")
    if length is not None:
        require(type(length) is int and length > 0)
        if units > length:
            return False
    kind = str(field.get("DATA_TYPE") or "").upper()
    if kind in {"DATE", "DATETIME", "TIMESTAMP"}:
        if not re.match(r"[1-9][0-9]{3}-", value):
            return False
        try:
            if kind == "DATE":
                return date.fromisoformat(value).isoformat() == value
            return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d\d:\d\d(?::\d\d)?", value)
                        and datetime.fromisoformat(value))
        except ValueError:
            return False
    if kind in {"NUMERIC", "DECIMAL", "NUMBER", "INT", "INTEGER", "BIGINT", "SMALLINT", "DOUBLE", "FLOAT"}:
        if not NUMBER.fullmatch(value):
            return False
        if kind in {"INT", "INTEGER", "BIGINT", "SMALLINT"} and not re.fullmatch(r"-?[0-9]{1,18}", value):
            return False
        if kind == "SMALLINT" and not -32768 <= int(value) <= 32767:
            return False
        if kind in {"INT", "INTEGER"} and not -2147483648 <= int(value) <= 2147483647:
            return False
        scale = field.get("scale")
        if scale is not None:
            require(type(scale) is int and 0 <= scale <= 18)
            if -Decimal(value).as_tuple().exponent > scale:
                return False
            precision = field.get("precision")
            if precision is not None:
                require(type(precision) is int and max(1, scale) <= precision <= 30)
                if len(value.lstrip("-0").partition(".")[0]) > precision - scale:
                    return False
    return True


def validate_scope(job):
    require(isinstance(job, dict) and set(job) == {"scope", "schemaScope", "schema", "draft"})
    schema, draft = job["schema"], job["draft"]
    require(shared["same_scope"](job))
    require(isinstance(schema, dict) and schema.get("status") == "schema_ready")
    require(isinstance(draft, dict) and set(draft) <= {"billType", "version", "variant", "header", "lines", "sections", "fieldMode"})
    require(isinstance(draft.get("billType"), str) and draft["billType"].strip() and
            draft["billType"] == schema.get("billType") and draft.get("version") == schema.get("version"))
    rich = schema.get("protocol") == "WMS_FORM1"
    require(rich or not schema.get("protocol"))
    if "fieldMode" in draft:
        require(rich and schema.get("acceptLabels") is True and draft["fieldMode"] == "labels")
    limits = schema.get("constraints", [])
    require(isinstance(limits, list) and all(isinstance(item, str) and item for item in limits))
    if "variant" in schema or "variant" in draft:
        choice = schema.get("variant")
        require(rich and isinstance(choice, str) and not missing(choice)
                and len(choice) <= 100 and draft.get("variant") == choice)
    if rich:
        require(isinstance(schema.get("version"), str) and schema["version"].strip() and
                schema.get("canDraft") is True and type(schema.get("partial", False)) is bool)
    else:
        require(schema.get("ocrEnabled") is True)
    return schema, draft, rich


def sections(schema, draft, rich):
    extra = draft.get("sections", {})
    definitions = schema.get("sections", [])
    require(isinstance(extra, dict) and isinstance(definitions, list) and
            len(definitions) <= 39 and (rich or not definitions))
    yield "header", schema.get("headerFields"), [draft.get("header", {})], 0
    yield "lines", schema.get("lineFields", []), draft.get("lines", []), schema.get("minLines", 0) if rich else 0
    seen = {"header", "lines"}
    for section in definitions:
        require(isinstance(section, dict))
        name = key(section.get("id"))
        require(name not in seen)
        seen.add(name)
        yield name, section.get("fields"), extra.get(name, []), section.get("minRows", 0)
    require(set(extra) <= seen - {"header", "lines"})


def editable(field):
    return (field["visible"] and field["editable"] and not field.get("generated")
            and field.get("inputKind") != "system")


def priority(field):
    # Linked inputs can change subsequent choices even without a reference control.
    return 0 if field.get("linked") else PRIORITY[field.get("inputKind", "value")]


def manual_text(field):
    """A plain header text value is copied only from checked employee input."""
    return (field.get("inputKind", "value") == "value" and not field.get("linked")
            and "choices" not in field and str(field.get("DATA_TYPE") or "").upper()
            in {"", "CHAR", "VARCHAR", "NCHAR", "NVARCHAR", "TEXT", "STRING"})


def unresolved(field):
    kind = field.get("inputKind")
    if field.get("linked") or kind == "reference":
        return True
    if kind == "choice":
        return not field.get("choices")
    if kind == "number":
        return field.get("DATA_TYPE") not in {
            "SMALLINT", "INT", "INTEGER", "BIGINT", "DECIMAL", "NUMBER", "NUMERIC", "DOUBLE", "FLOAT"}
    if kind == "date":
        return field.get("DATA_TYPE") not in {"DATE", "DATETIME", "TIMESTAMP"}
    return False


class FieldIndex:
    """Use a separate, version-local name index for every authorized section."""

    def __init__(self, fields, rich):
        self.catalog, self.labels = {}, {}
        self.required, self.defaults = [], []
        self.can_fill = False
        for field in fields:
            require(isinstance(field, dict))
            kind = field.get("inputKind", "value")
            require(isinstance(kind, str) and kind in PRIORITY)
        ordered = sorted(fields, key=priority)
        for position, field in enumerate(ordered):
            ident = key(field.get("FIELD_ID"))
            require(ident not in self.catalog)
            self.catalog[ident] = (position, field)
            if rich:
                require({"editable", "visible", "required"} <= field.keys())
                require(all(type(field.get(flag, False)) is bool for flag in FLAGS))
                label = field.get("FIELD_NAME")
                if isinstance(label, str) and BINDING.fullmatch(label) and label not in BLOCKED:
                    self.labels[label] = ident if editable(field) and label not in self.labels else None
                if "choices" in field:
                    values = field["choices"]
                    require(isinstance(values, list) and 0 < len(values) <= 48
                            and all(isinstance(x, str) and x.strip() and len(x) <= 48 for x in values)
                            and len(set(values)) == len(values))
                if editable(field):
                    self.can_fill = True
                    caption = (ident, label, priority(field))
                    if field.get("hasDefault"):
                        self.defaults.append(caption)
                    elif field["required"]:
                        self.required.append(caption)
        self.automatic = {ident for ident, _, _ in self.required + self.defaults}

    def bind(self, row):
        values = {}
        for name, value in row.items():
            ident = self.labels.get(name)
            if ident is None or ident in values or not isinstance(value, str):
                return None
            values[ident] = value
        return values

    def relevant(self, row):
        wanted = self.automatic.union(self.catalog.keys() & row.keys())
        if len(wanted) == len(self.catalog):
            return self.catalog
        return sorted(wanted, key=lambda i: self.catalog[i][0])

    def opening_label(self, required_only):
        """Offer one clear starting point, without presenting an optional field as mandatory."""
        for ident, (_, field) in self.catalog.items():
            label = field.get("FIELD_NAME")
            if (not isinstance(label, str) or not LABEL.fullmatch(label)
                    or self.labels.get(label) != ident or field.get("hasDefault")):
                continue
            if required_only:
                if field["required"]:
                    return label
            elif field.get("inputKind") == "reference" or field.get("linked"):
                return label
        return ""


def blank_rows(rows, name, start=1):
    return [i for i, row in enumerate(rows, start)
            if name not in row or isinstance(row[name], str) and not row[name].strip()]


def prompt(item, label):
    """Use only the visible field caption. Never copy a value, code or hidden label."""
    if not item:
        return ""
    if item["issue"] == "缺少明细":
        area = "明细" if item["group"] == "lines" else "附加明细"
        if label:
            return f"还需至少{item['shortage']}行{area}，下一行的{label}填什么？"
        return f"还需至少{item['shortage']}行{area}，要补哪些？"
    where = "" if item["group"] == "header" else f"第{item['row']}行的"
    if item["issue"] == "本行没有有效值":
        return f"{where}明细还需要填写吗？"
    if not isinstance(label, str) or not LABEL.fullmatch(label):
        return ""
    if item["issue"] == "核对选项":
        return f"{where}{label}选哪一项？"
    if item["issue"] == "核对格式":
        return f"{where}{label}格式需要核对，正确的值是多少？"
    return f"{where}{label}填什么？"


class Review:
    """Count all findings and cap the preview. A draft never authorizes a write."""

    def __init__(self):
        self.items = {k: [] for k in ("missingOrInvalid", "unmapped", "verify", "defaults")}
        self.counts = dict.fromkeys(self.items, 0)
        self.first, self.rank, self.question = None, 3, ""
        self.has_content = False
        self.header_defaults = []
        self.opening = ""
        self.needed = []
        self.more_needed = False

    def add(self, bucket, group, row, field, issue, label=None, order=2, ask=True, **info):
        self.counts[bucket] += 1
        # Preserve a leading error. Only a required selector can outrank an earlier blank.
        rank = 3
        if bucket == "missingOrInvalid" and self.rank:
            if issue in ("必填", "缺少明细", "本行没有有效值"):
                rank = min(order, 2)
            elif self.first is None:
                rank = 0
        if self.counts[bucket] > MAX_ITEMS and rank >= self.rank:
            return
        item = dict(group=group, row=row, field=field, issue=issue, **info)
        if rank < self.rank:
            self.first, self.rank, self.question = item, rank, prompt(item, label) if ask else ""
        if self.counts[bucket] <= MAX_ITEMS:
            self.items[bucket].append(item)

    def add_blanks(self, group, number, fields):
        for bucket, pending, reason in (("missingOrInvalid", fields.required, "必填"),
                                        ("defaults", fields.defaults, DEFAULT_CHECK)):
            space = MAX_ITEMS - len(self.items[bucket])
            # FieldIndex orders selectors first. Even a full preview needs just one candidate.
            if not space and bucket == "missingOrInvalid" and self.rank:
                space = 1
            for ident, label, order in pending[:space]:
                self.add(bucket, group, number, ident, reason, label, order)
            self.counts[bucket] += max(0, len(pending) - space)
        if group != "header" and not fields.required:
            self.add("missingOrInvalid", group, number, "", "本行没有有效值", ask=fields.can_fill)

    def collect_needed(self, group, rows, fields, by_name, minimum):
        """Collect visible blanks per field, including required rows not yet entered."""
        shortage = max(0, minimum - len(rows))
        if self.counts["unmapped"] or self.more_needed or not (rows or shortage):
            return
        for ident, label, _ in fields.required:
            if not (isinstance(label, str) and LABEL.fullmatch(label) and fields.labels.get(label) == ident):
                continue
            name = label if by_name else ident
            empty = blank_rows(rows, name, 0 if group == "header" else 1)
            if not empty and not shortage:
                continue
            if len(self.needed) >= MAX_ITEMS:
                self.more_needed = True
                return
            self.needed.append(dict(group=group, label=label, rows=empty, extraRows=shortage))

    def group_question(self, group, rows, fields, by_name):
        """Use the full section, even when the preview stopped at 50 findings."""
        item = self.first
        if (not item or item["group"] != group or not item["field"] or not self.question
                or self.counts["unmapped"]):
            return
        ident = item["field"]
        label = fields.catalog[ident][1]["FIELD_NAME"]
        if fields.labels.get(label) != ident:
            self.question = ""
            return
        if group == "header" or item["issue"] != "必填":
            return
        name = label if by_name else ident
        empty = blank_rows(rows, name)
        if len(empty) > 1:
            self.question = shared["blank_question"](empty, label)

    def result(self, complete):
        if not self.has_content:
            for ident in self.header_defaults:
                self.add("verify", "header", 0, ident, "只有可自动带出的单头值，需核实本次内容")
        # A misbound value may already answer the apparent missing-field question.
        unmapped = self.items["unmapped"]
        first = unmapped[0] if unmapped else self.first
        checked = complete and self.has_content and not self.counts["verify"]
        empty = not self.has_content and not first and not self.counts["verify"]
        if empty and self.opening:
            self.question = f"这次有对应的{self.opening}吗？"
        status = "draft_checked" if checked else "draft_only"
        return dict(self.items, status="needs_review" if first else status,
                    counts=self.counts, truncated=self.more_needed or any(n > MAX_ITEMS for n in self.counts.values()),
                    needed=[] if unmapped else self.needed,
                    first=first, question="" if unmapped else self.question,
                    pageRulesKnown=complete,
                    message="还没有本次录入的内容，草稿未保存。" if empty else "草稿未保存。")


def inspect_row(review, group, number, row, compiled, rich, by_name):
    require(isinstance(row, dict) and len(row) <= 1024)
    if by_name:
        row = compiled.bind(row)
        if row is None:
            review.add("unmapped", group, number, "", "字段名称未匹配或不唯一")
            return
    if not row:
        review.add_blanks(group, number, compiled)
        return
    entered = template = False
    for ident in row:
        if key(ident) not in compiled.catalog:
            review.add("unmapped", group, number, ident, "未映射")
    # Iterate in the trusted form order regardless of how the employee worded the request.
    for ident in compiled.relevant(row):
        field = compiled.catalog[ident][1]
        value = row.get(ident)
        supplied = not missing(value)
        if not rich:
            if supplied:
                review.add("verify", group, number, ident, "待核页面规则")
            continue
        if not editable(field):
            if ident in row:
                review.add("unmapped", group, number, ident, "不可由员工填写")
            continue
        if ident in row and not isinstance(value, str):
            review.add("missingOrInvalid", group, number, ident, "核对格式", field.get("FIELD_NAME"))
        elif supplied:
            if "choices" in field and value not in field["choices"]:
                review.add("missingOrInvalid", group, number, ident, "核对选项", field.get("FIELD_NAME"))
            elif not valid(value, field):
                review.add("missingOrInvalid", group, number, ident, "核对格式", field.get("FIELD_NAME"))
            else:
                needs_check = unresolved(field)
                if not field.get("hasDefault") or group == "header" and manual_text(field):
                    entered = True
                elif group != "header":
                    template = True
                elif not needs_check:
                    review.header_defaults.append(ident)
                if needs_check:
                    review.add("verify", group, number, ident, "核对选项或来源")
        elif value and value.strip():
            review.add("missingOrInvalid", group, number, ident, "待核实", field.get("FIELD_NAME"))
        elif field.get("hasDefault"):
            review.add("defaults", group, number, ident, DEFAULT_CHECK)
        elif field["required"]:
            review.add("missingOrInvalid", group, number, ident, "必填", field.get("FIELD_NAME"),
                       priority(field))
    if entered:
        review.has_content = True
    elif template:
        # hasDefault does not identify the actual default or prove who supplied a value.
        review.add("verify", group, number, "", "本行只填了有默认配置的字段，需核实本次明细")
    elif group != "header" and not compiled.required and all(isinstance(v, str) and not v.strip() for v in row.values()):
        review.add("missingOrInvalid", group, number, "", "本行没有有效值", ask=compiled.can_fill)


def revise(job):
    """Revise explicit cells in one visible column of the current form."""
    base, edits, fill_only = shared["take_edits"](job, {"group", "row", "field", "before", "value"}, MAX_ROWS)
    schema, draft, rich = validate_scope(base)
    shared["check_column"](edits)
    group, name = edits[0]["group"], edits[0]["field"]
    require(rich and isinstance(group, str) and all(type(e["row"]) is int for e in edits))
    groups = {name: (fields, rows) for name, fields, rows, _ in sections(schema, draft, rich)}
    if group not in groups:
        raise shared["Clarify"]("要改哪个明细区的内容？")
    fields, rows = groups[group]
    require(isinstance(fields, list) and isinstance(rows, list)
            and len(fields) <= 1024 and len(rows) <= MAX_ROWS)
    index = FieldIndex(fields, True)
    by_name = draft.get("fieldMode") == "labels"
    allowed = ({label for label, ident in index.labels.items() if ident} if by_name else
               {ident for ident, (_, field) in index.catalog.items() if editable(field)})
    start = 0 if group == "header" else 1
    positions = [e["row"] - start for e in edits]
    updated = shared["replace_cells"](rows, positions, edits, allowed, fill_only)
    field = index.catalog[index.labels[name] if by_name else name][1]
    if fill_only and field.get("hasDefault"):
        raise shared["Verify"]("本次只补空项，须先核对系统默认值，未修改草稿，未保存。")
    for pos in positions:
        if ((by_name and index.bind(updated[pos]) is None) or
                (not by_name and not updated[pos].keys() <= allowed)):
            raise shared["Verify"]("原稿有未匹配的内容，未修改草稿，未保存。")
    for e in edits:
        value = e["value"]
        if ("choices" in field and value not in field["choices"]) or not valid(value, field):
            label = field.get("FIELD_NAME")
            if isinstance(label, str) and index.labels.get(label) is None:
                raise shared["Verify"]("需先核对字段归属，未修改草稿，未保存。")
            item = dict(group=group, row=e["row"], issue="核对选项" if "choices" in field else "核对格式")
            raise shared["Clarify"](prompt(item, label) or "这项的正确值是什么？")
    if len(edits) > 1 and unresolved(field):
        raise shared["Verify"]("需要核对各行的来源或可选值，未修改草稿，未保存。")
    revised = dict(draft)
    if group == "header":
        revised["header"] = updated[0]
    elif group == "lines":
        revised["lines"] = updated
    else:
        revised["sections"] = {**draft["sections"], group: updated}
    return dict(base, draft=revised)


def plan(job):
    if isinstance(job, dict) and ("edit" in job or "edits" in job):
        return shared["review_edit"](job, lambda current: plan(revise(current)))
    schema, draft, rich = validate_scope(job)
    review = Review()
    row_count = field_count = 0
    for group, fields, rows, minimum in sections(schema, draft, rich):
        require(type(minimum) is int and 0 <= minimum <= MAX_ROWS and isinstance(rows, list)
                and isinstance(fields, list) and len(fields) <= 1024)
        if group != "header":
            row_count += len(rows)
            require(row_count <= MAX_ROWS and (not rows or fields))
        field_count += len(fields)
        compiled = FieldIndex(fields, rich)
        if rich and group == "header" and not schema.get("partial"):
            review.opening = compiled.opening_label(required_only=False)
        if len(rows) < minimum:
            review.add("missingOrInvalid", group, 0, "", "缺少明细", minimum=minimum,
                       shortage=minimum - len(rows), ask=compiled.can_fill,
                       label=compiled.opening_label(required_only=True))
        by_name = draft.get("fieldMode") == "labels"
        for number, row in enumerate(rows, 0 if group == 'header' else 1):
            inspect_row(review, group, number, row, compiled, rich, by_name)
        review.collect_needed(group, rows, compiled, by_name, minimum)
        review.group_question(group, rows, compiled, by_name)
    require(field_count)
    return review.result(rich and "variant" not in schema and not schema.get("partial", False)
                         and not schema.get("constraints"))


if __name__ == "__main__":
    shared["run_cli"](plan)
