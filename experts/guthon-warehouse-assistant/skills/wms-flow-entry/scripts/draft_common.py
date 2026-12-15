"""Offline input rules shared by the two independent warehouse draft formats."""
import json
import sys

MAX_INPUT = 2 * 1024 * 1024
PLACEHOLDERS = frozenset(("", "-", "—", "/", "待定", "待核", "待确认", "未知",
                          "未提供", "暂无", "待补", "？", "?"))


def missing(value):
    return value is None or isinstance(value, str) and value.strip() in PLACEHOLDERS


def same_scope(job):
    scope = job.get("scope")
    return (isinstance(scope, dict) and set(scope) == {"project", "account", "org", "epoch"}
            and all(isinstance(s, str) and s.strip() for s in scope.values())
            and job.get("schemaScope") == scope)


class Clarify(ValueError):
    """Only fixed, employee-facing questions. Never echo the supplied values."""


def replace_cell(rows, index, edit, allowed):
    """Use the previously observed value to detect stale single-cell edits."""
    if type(index) is not int or not 0 <= index < len(rows):
        raise Clarify("要改原单的哪一行？")
    name, before, value = edit["field"], edit["before"], edit["value"]
    if not isinstance(name, str) or name not in allowed or not isinstance(rows[index], dict):
        raise Clarify("要改的是哪一项可填写的内容？")
    if not isinstance(before, str) or rows[index].get(name) != before:
        raise Clarify("这项内容已经变化，要以哪一份草稿为准？")
    if not isinstance(value, str) or missing(value) or value.strip() != value:
        raise Clarify("这项需要改成什么值？")
    updated = list(rows)
    updated[index] = {**rows[index], name: value}
    return updated


def review_edit(job, revise, inspect):
    # A correction invalidates an earlier confirmation even when it needs clarification.
    try:
        result = inspect(revise(job))
    except Clarify as exc:
        result = dict(status="needs_review", question=str(exc), message="未修改草稿，未保存。")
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
