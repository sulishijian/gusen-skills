"""Offline input rules shared by the two independent warehouse draft formats."""
import json
import sys

MAX_INPUT = 2 * 1024 * 1024
PLACEHOLDERS = frozenset(("", "-", "—", "/", "待定", "待核", "待确认", "未知",
                          "未提供", "暂无", "待补", "？", "?"))


def missing(value):
    return value is None or isinstance(value, str) and value.strip() in PLACEHOLDERS


def valid_metadata(item, scope):
    """Check just the service envelopes. Never interpret a field value as a grant."""
    if not isinstance(item, dict) or {"orderToken", "confirm"}.intersection(item):
        return False
    if (any(item.get(k, v) != v for k, v in scope.items())
            or any(item.get(k, scope) != scope for k in ("scope", "schemaScope"))):
        return False
    flags = ("allowed", "authorized", "permitted", "success", "canDraft", "canView", "scopeVerified",
             "filtersVerified", "canViewDetail", "detailVisible")
    if (any(item.get(k, True) is not True for k in flags)
            or any(item.get(k, False) is not False
                   for k in ("denied", "summaryOnly", "scopeIncomplete", "detailHidden"))
            or item.get("error") or item.get("errorCode")
            or str(item.get("code", "OK")).strip().upper() not in ("OK", "SUCCESS")
            or str(item.get("status", "OK")).strip().upper() not in ("OK", "SUCCESS", "SCHEMA_READY")
            or str(item.get("access", "")).strip().upper() in ("SUMMARY", "DENIED", "FORBIDDEN", "NONE")):
        return False
    return all(valid_metadata(item[k], scope)
               for k in ("permissions", "context", "coverage") if k in item)


def same_scope(job):
    scope = job.get("scope")
    schema = job.get("schema")
    return (isinstance(scope, dict) and set(scope) == {"project", "account", "org", "epoch"}
            and all(isinstance(s, str) and s.strip() for s in scope.values())
            and job.get("schemaScope") == scope and valid_metadata(schema, scope))


class Clarify(ValueError):
    """Only fixed, employee-facing questions. Never echo the supplied values."""


class Verify(ValueError):
    """The current service or original source must resolve a mapping first."""


def blank_question(numbers, label, prefix=""):
    """Group consecutive missing rows without claiming that filled gaps are blank."""
    ranges = []
    for number in sorted(numbers):
        if ranges and number == ranges[-1][1] + 1:
            ranges[-1][1] = number
        else:
            ranges.append([number, number])
    if len(ranges) > 6:
        return f"{prefix}有{len(numbers)}行没填{label}，要填什么？"
    spans = [str(a) if a == b else f"{a}至{b}" for a, b in ranges]
    return f"{prefix}第{'、'.join(spans)}行的{label}填什么？"


def take_edits(job, keys, limit):
    """A transaction has one column and explicit targets. No selectors or implicit fill."""
    base = dict(job)
    fill_only = "fillBlanksOnly" in base
    if fill_only and base.pop("fillBlanksOnly") is not True:
        raise ValueError("仅补空项标记无效")
    if ("edit" in base) == ("edits" in base):
        raise ValueError("请提供一组明确的修改")
    edits = [base.pop("edit")] if "edit" in base else base.pop("edits")
    if not (isinstance(edits, list) and 0 < len(edits) <= limit
            and all(isinstance(e, dict) and set(e) == keys for e in edits)):
        raise ValueError("修改范围或格式不正确")
    return base, edits, fill_only


def check_column(edits):
    # Ask nothing about the old draft before checking identity, form and variant.
    first = edits[0]
    if any(e["field"] != first["field"] or e.get("group") != first.get("group") for e in edits):
        raise Clarify("要统一修改哪个明细区的哪一项？")


def replace_cells(rows, indices, edits, allowed, fill_only=False):
    """Return only a complete private copy. A missing key is distinct from a blank value."""
    name = edits[0]["field"]
    if not isinstance(name, str) or name not in allowed:
        raise Clarify("要改的是哪一项可填写的内容？")
    if len(set(indices)) != len(edits):
        raise Clarify("行号重复，要改原单的哪几行？")
    updated = list(rows)
    for index, edit in zip(indices, edits):
        if type(index) is not int or not 0 <= index < len(rows) or not isinstance(rows[index], dict):
            raise Clarify("要改原单的哪一行？")
        before, value = edit["before"], edit["value"]
        if ((name not in rows[index] and before is not None)
                or (name in rows[index] and (not isinstance(before, str) or rows[index][name] != before))):
            raise Clarify("这项内容已经变化，要以哪一份草稿为准？")
        # An exact old value proves freshness, not permission to overwrite it.
        if fill_only and before is not None and before.strip():
            raise Verify("本次只补空项，目标中有已填或待核内容，未修改草稿，未保存。")
        if not isinstance(value, str) or missing(value) or value.strip() != value or "\0" in value:
            raise Clarify("这项需要改成什么值？")
        updated[index] = {**rows[index], name: value}
    return updated


def review_edit(job, inspect):
    # A correction invalidates an earlier confirmation even when it needs clarification.
    try:
        result = dict(inspect(job), editAccepted=True)
    except Clarify as exc:
        result = dict(status="needs_review", question=str(exc), message="未修改草稿，未保存。",
                      editAccepted=False)
    except Verify as exc:
        result = dict(status="needs_review", question="", message=str(exc), editAccepted=False,
                      requiresVerification=True)
    return dict(result, requiresPreview=True, confirmationValid=False)


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("字段重复")
    return result


def reject_constant(_value):
    raise ValueError("非标准数值")


def run_cli(handler):
    try:
        if len(sys.argv) != 1:
            raise ValueError
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            raise ValueError
        request = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique,
                             parse_constant=reject_constant)
        result = handler(request)
        sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    except (ValueError, TypeError, OverflowError, RecursionError):
        sys.exit("未完成核对，未保存。请核对当前权限、单据和字段格式，仅输入一份不超过 2 MiB 的 UTF-8 JSON。")
