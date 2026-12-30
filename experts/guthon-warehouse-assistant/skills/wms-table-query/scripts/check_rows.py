"""Project one independently authorized, single-scope ledger into check_report rows.

The trusted caller establishes visibility, provenance and coverage. This adapter never
issues a WMS query, grants permissions, writes a file or attests source completeness.
"""
import json
import re
import sys
import unicodedata
from datetime import date
from decimal import Decimal

from table_query import snapshot, text, unique


_BASE = {"qty", "weight"}
_EXTRA = {
    "pickup": {"actualQty", "actualWeight"},
    "dispatch": {"actualQty", "actualWeight"},
    "inbound": {"expectedQty", "expectedWeight", "poundQty", "poundWeight"},
    "outbound": {"poundQty", "poundWeight"},
    "stock": set(),
}
_SCOPE = {
    "project": "项目 项目名 项目名称 项目编号 项目编码 所属项目 租户 租户名称 project projectid tenant tenantid",
    "org": "机构 机构名称 机构编码 操作机构 所属机构 业务机构 org orgcode",
    "warehouse": ("库点 仓库 库名 仓库名称 库点名称 仓库编码 库点编码 仓库编号 库点编号 所属仓库 所属库点 "
                  "warehouse warehousename warehousecode warehouseid"),
    "owner": ("货主 货主名称 货主编码 货主单位 货主编号 货权单位 所属货主 "
              "owner ownername ownercode ownerid companyname companycode companyid"),
    "billType": "单种 单据类型 单据种类 单据名称 业务类型 billtype billtypecode",
    "status": "状态 单据状态 业务状态 生效状态 status dataoptstate",
}
_CORE_SCOPE = {"project", "org", "warehouse", "owner"}
_PRIVATE = re.compile(
    r"手机|电话|证件|身份证|姓名|联系方式|地址|备注|司机|车牌|车号|经办人|操作员|密码|令牌|密钥|邮箱|授权|权限|"
    r"phone|mobile|contact|email|idcard|identity|credential|password|token|secret|remark|"
    r"driver|operator|employee|permission|access|complete|overapplicable")


def _check(ok):
    if not ok:
        raise ValueError("请核实台账授权、单一范围、原行键、字段及单位")


def _key(name):
    return unicodedata.normalize("NFKC", name).casefold().replace(" ", "").replace("_", "")


def _mapping(kind, columns, period):
    required = {"rowKey", "ageDays" if kind == "stock" else "bill"}
    names = _BASE | _EXTRA[kind]
    allowed = names | {k + "Unit" for k in names} | required | _SCOPE.keys()
    if period is not None:
        _check(isinstance(period, dict) and period.keys() == {"start", "end"})
        start, end = (_day(period[k]) for k in ("start", "end"))
        _check(start <= end and (kind != "stock" or start == end))
        required.add("date")
        allowed.add("date")
    _check(isinstance(columns, dict) and required <= columns.keys() <= allowed)
    _check(all(text(h) and not _PRIVATE.search(_key(h)) for h in columns.values()))
    _check(len(set(columns.values())) == len(columns) and columns.keys() & _BASE)
    for k in _BASE:
        _check((k in columns) == (k + "Unit" in columns))
    for k in _EXTRA[kind]:
        _check(k + "Unit" not in columns or k in columns)
        _check(k not in columns or ("qty" if k.endswith("Qty") else "weight") in columns)


def _day(value):
    _check(isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value))
    return date.fromisoformat(value)


def _value(k, v):
    if k in ("bill", "rowKey") or k.endswith("Unit"):
        _check(text(v) and not v.startswith(("=", "+", "-", "@")))
        _check(not re.fullmatch(r"(?:本页|本组|本期)?(?:小计|合计|总计|汇总)[:：]?", v))
        return v
    _check(type(v) in (int, float, str))
    raw = str(v)
    _check(len(raw) <= 80 and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,3})?", raw))
    n = Decimal(raw)
    _check(abs(n.as_tuple().exponent) <= 80 and n.adjusted() <= 80)
    if k == "ageDays":
        _check(n == n.to_integral_value() and 1 <= n <= 99999999)
        return int(n)
    return format(n, "f")


def _check_headers(headers, columns, ignored):
    # Classify every original column, including unfamiliar local aliases. An
    # independently supplied list may exclude only verified non-scope columns.
    _check(isinstance(ignored, list) and all(text(h) for h in ignored))
    _check(len(set(ignored)) == len(ignored) and not set(ignored) & set(columns.values()))
    _check(set(headers) == set(columns.values()) | set(ignored))
    for k, aliases in _SCOPE.items():
        matches = [h for h in headers if _key(h) in aliases.split()]
        _check(not matches or matches == [columns.get(k)])
    for h in headers:
        if _key(h).endswith(("日期", "时间", "业务日", "快照日", "date", "time")):
            _check(h == columns.get("date"))


def read_check_rows(task):
    """Return mapped rows, including duplicates. The report layer checks stable keys."""
    _check(isinstance(task, dict) and set(task) <= {
        "access", "source", "kind", "columns", "scope", "period", "ignoredColumns"})
    access = task.get("access")
    _check(isinstance(access, dict) and set(access) == {"basis", "wholeTable", "allowed"}
           and access["basis"] in ("employee_table", "no_connection")
           and access["wholeTable"] is True and access["allowed"] == ["check_rows"])
    kind, scope = task.get("kind"), task.get("scope")
    _check(isinstance(kind, str) and kind in _EXTRA)
    _check(isinstance(scope, dict) and _CORE_SCOPE <= scope.keys() <= _SCOPE.keys()
           and all(text(value) for value in scope.values()))
    columns, period = task.get("columns"), task.get("period")
    _mapping(kind, columns, period)
    _check(columns.keys() & _SCOPE.keys() <= scope.keys())
    headers, rows = snapshot(task.get("source"))
    _check_headers(headers, columns, task.get("ignoredColumns", []))
    positions = {k: headers.index(h) for k, h in columns.items()}
    result = []
    for row in rows:
        for key in positions.keys() & _SCOPE.keys():
            _check(row[positions[key]] == scope[key])
        if period is not None:
            _check(period["start"] <= _day(row[positions["date"]]).isoformat() <= period["end"])
        result.append({k: _value(k, row[i]) for k, i in positions.items()
                       if k not in _SCOPE and k != "date"})
    return result


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(2_000_001)
        _check(len(raw) <= 2_000_000)
        task = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique,
                          parse_constant=lambda _: _check(False))
        out = read_check_rows(task)
    except Exception:
        # No partial rows, local paths, original cells or parser exceptions on failure.
        sys.stderr.buffer.write("无法核实该表的可见范围、原行键或校验列，已停止。\n".encode("utf-8"))
        sys.exit(2)
    sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
