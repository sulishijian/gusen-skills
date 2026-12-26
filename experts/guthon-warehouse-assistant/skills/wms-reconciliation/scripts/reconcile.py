"""Reconcile one permitted detail scope offline. Never look up or change WMS data."""
import argparse
import csv
import hashlib
import io
import json
import re
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal, localcontext
from pathlib import Path

SCOPE = {"project", "org", "account", "owner", "warehouse", "asOf", "basis"}
CONTEXT = {"connection", "department", "member", "role", "epoch"}
DETAIL_FLAGS = {"allowed", "authorized", "canView", "canViewDetail", "detailAllowed", "permitted", "verified"}
EXPORT_FLAGS = {"exportAllowed", "canExport"}
BLOCKERS = {"denied", "partial", "truncated", "summaryOnly", "restricted"}
IDS = {"钢卷号", "码单号", "批号", "单号", "行号", "库位", "合同号", "箱号", "费用项目"}
METRICS = {"数量": "数量单位", "重量": "重量单位", "金额": "币种"}
ATTRS = {"品名", "材质", "产地", "规格", "库位"}
FIELDS = IDS | ATTRS | set(METRICS) | set(METRICS.values()) | {"货主", "仓库"}
ALIASES = {"卷号": "钢卷号", "入库码单号": "码单号", "入库批号": "批号",
           "单据号": "单号", "件数": "数量", "件数单位": "数量单位",
           "货主名称": "货主", "仓库名称": "仓库", "COMPANY_NAME": "货主", "WAREHOUSE_NAME": "仓库"}
KG = {"千克", "公斤", "kg", "KG"}
TON = {"吨", "t", "T"}
TOOL = "wms.queryReportByPage"
PRIVATE_COLUMN = re.compile(
    r"电话|手机|联系|证件|身份证|护照|驾驶证|车牌|住址|地址|电邮|邮箱|姓名|账号|密码|令牌|银行卡|收款账户|"
    r"经办人|司机|收货人|提货人|操作员|业务员|制单人|审核人|签收人|车号|备注|"
    r"phone|mobile|contact|email|mailbox|address|identity|idcard|idnumber|passport|licenseplate|"
    r"account|password|secret|token|bankcard|driver|operator|employee|person|username|remark|"
    r"tel(?:no|number|num)?$|plateno|platenum|^name$|carnum|signer|receiver")
RESERVED = SCOPE | CONTEXT | DETAIL_FLAGS | EXPORT_FLAGS | BLOCKERS | {
    "access", "scope", "pageId", "tool", "status", "code", "coverage", "permissions", "complete",
    "success", "queryable", "hasMore", "error", "omittedColumns", "totalCount", "pageSize", "pageNo"}


def canonical(raw):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", raw).casefold())


RESERVED_NAMES = {canonical(k) for k in RESERVED}
SCOPE_NAMES = {canonical(k): k for k in SCOPE | CONTEXT}
SCOPE_NAMES.update({"货主": "owner", "仓库": "warehouse"})
SCOPE_NAMES.update({canonical(k): {"货主": "owner", "仓库": "warehouse"}[v]
                    for k, v in ALIASES.items() if v in ("货主", "仓库")})


class ReconciliationError(ValueError):
    """Only safe, static messages may reach the employee."""


def require(ok, message="当前范围未获完整明细授权或来源未核实，暂停对账"):
    if not ok:
        raise ReconciliationError(message)


RANGE_ERROR = "来源与本次项目、身份、机构、货主、仓库、截点或口径不一致，暂停对账"
PAGE_ERROR = "页码、总数或本页条数不一致，请按同一条件补齐明细"


def check_scope(data, scope):
    require(data.get("scope", scope) == scope and not (data.keys() & (CONTEXT - scope.keys()))
            and all(data.get(k, v) == v for k, v in scope.items()),
            RANGE_ERROR)


def check_access(data, scope, page_id, export, needed):
    require(isinstance(data, dict))
    require(data.get("tool", TOOL) == TOOL and data.get("pageId", page_id) == page_id,
            "工具或报表来源不一致，暂停对账")
    access = data.get("access", "DETAIL")
    require(access != "SUMMARY", "仅获汇总权限，不能逐行对账")
    require(access == "DETAIL" and data.get("code") != "E_PERMISSION_DENIED"
            and all(data.get(k, True) is True for k in DETAIL_FLAGS),
            "没有当前范围的明细权限，暂停对账")
    require(not export or all(data.get(k, True) is True for k in EXPORT_FLAGS),
            "当前范围不允许导出，未生成文件")
    require(data.get("success", True) is True and data.get("queryable", True) is True and
            not data.get("error"), "来源不可查询或读取失败，暂停对账")
    require(data.get("complete", True) is True and all(data.get(k, False) is False for k in BLOCKERS)
            and not data.get("unavailableTypes"),
            "系统明细覆盖不完整，暂停对账")
    for key in ("coverage", "permissions"):
        if key in data:
            sub = data[key]
            require(isinstance(sub, dict) and not (sub.keys() & {"coverage", "permissions"})
                    and sub.get("hasMore", False) is False)
            check_access(sub, scope, page_id, export, needed)
    check_scope(data, scope)
    require(data.get("code", "OK") == "OK" and data.get("status", "OK") in ("ok", "OK"),
            "明细未完整返回，暂停对账")
    omitted = data.get("omittedColumns", [])
    require(isinstance(omitted, list))
    for column in omitted:
        require(isinstance(column, dict) and all(isinstance(column.get(k), str) and column[k].strip()
                                                 for k in ("name", "label")))
        require(all(column[k] not in needed and ALIASES.get(column[k]) not in needed
                    for k in ("name", "label")), "对账所需字段未返回，暂不计算差额")


def safe_mapping(mapping):
    require(isinstance(mapping, dict) and mapping.keys() <= FIELDS, "请核对字段映射")
    for target, raw in mapping.items():
        require(isinstance(raw, str) and raw.strip(), "请核对字段映射")
        compact = canonical(raw)
        known = ALIASES.get(raw, raw)
        require(compact and not PRIVATE_COLUMN.search(compact)
                and (known not in FIELDS or known == target)
                and compact not in RESERVED_NAMES,
                "敏感列、权限字段或其他业务字段不能改名用于对账")


def eligible_rows(job, export=False):
    scope, source = job["scope"], job["system"]
    require(isinstance(scope, dict) and SCOPE <= scope.keys() <= SCOPE | CONTEXT
            and all(isinstance(x, str) and x and x.strip() == x for x in scope.values()))
    require(job.get("customerComplete", True) is True, "客户表未确认完整，暂停对账")
    require(scope == job["customerScope"] == source["scope"], RANGE_ERROR)
    require(source.get("tool") == TOOL and "access" in source and "complete" in source)
    page_id = source.get("pageId")
    require(isinstance(page_id, str) and page_id and page_id == page_id.strip())
    safe_mapping(job.get("systemColumns", {}))
    safe_mapping(job.get("customerColumns", {}))
    needed = set(job["keys"] + job["compare"]) | {"货主", "仓库"} | set(job.get("systemColumns", {}).values())
    needed.update(METRICS[k] for k in job["compare"] if k in METRICS)
    for layer in (job, source):
        check_access(layer, scope, page_id, export, needed)
        require(layer.get("hasMore", False) is False, PAGE_ERROR)
    require(source.get("status") == "OK", "系统明细查询未成功，暂停对账")
    require(not export or source.get("exportAllowed") is True, "未核实本次导出权限，不生成文件")
    pages = source["pages"]
    seen = set()
    require(isinstance(pages, list) and pages, PAGE_ERROR)
    rows = []
    total = size = None
    for i, page in enumerate(pages, 1):
        check_access(page, scope, page_id, export, needed)
        require("pageId" in page and "status" in page, "缺少分页来源或状态，暂停对账")
        number, count, limit = (page.get(k) for k in ("pageNo", "totalCount", "pageSize"))
        require(all(type(x) is int for x in (number, count, limit)) and number == i
                and count >= 0 and 1 <= limit <= 100, PAGE_ERROR)
        if i == 1:
            total, size = count, limit
        more = i * size < total
        require((count, limit) == (total, size) and more == (i < len(pages))
                and page.get("hasMore", more) is more and isinstance(page.get("rows"), list)
                and len(page["rows"]) == min(size, total - len(rows)), PAGE_ERROR)
        for row in page["rows"]:
            check_access(row, scope, page_id, export, needed)
            require(row.get("hasMore", False) is False, PAGE_ERROR)
        if len(pages) > 1:
            token = hashlib.sha256(json.dumps(page["rows"], sort_keys=True, default=str).encode()).digest()
            require(token not in seen, "分页内容重复，暂停对账")
            seen.add(token)
        rows.extend(page["rows"])
    require(len(rows) == total, PAGE_ERROR)
    for layer in (job, source, *pages):
        for obj in (layer, layer.get("coverage", {})):
            count = obj.get("totalCount", total)
            require(type(count) is int and count == total, PAGE_ERROR)
    return rows


def field_map(headers, mapping):
    safe_mapping(mapping)
    require(all(k in headers for k in mapping.values()),
            "请核对字段映射和原表表头")
    result = {}
    for col in headers:
        field = ALIASES.get(col, col)
        if field in FIELDS and field not in mapping and col not in mapping.values():
            require(field not in result, "同一字段有多列，请明确映射")
            result[field] = col
    result.update(mapping)
    require(len(set(result.values())) == len(result), "同一列不能对应多个业务字段")
    return result


def prepare(records, mapping, keys, scope):
    if not records:
        return []
    headers = set().union(*(r.keys() for r in records))
    fields = field_map(headers, mapping)
    bound = {key: SCOPE_NAMES.get(canonical(key)) for key in headers}
    result = []
    for n, record in enumerate(records, 1):
        check_scope(record, scope)
        for column, value in record.items():
            key = bound[column]
            if key:
                require(key in scope and value == scope[key], RANGE_ERROR)
        row = {k: record.get(c) for k, c in fields.items()}
        for k, v in [("货主", "owner"), ("仓库", "warehouse")]:
            if k in row:
                require(row[k] == scope[v], RANGE_ERROR)
        identity = tuple(row.get(k) for k in keys)
        require(all(isinstance(x, str) and x and x == x.strip() and len(x) <= 128
                    and x not in ("总计", "小计", "合计") for x in identity),
                "标识为空、非文本或含合计，请核对静态明细及前导零")
        result.append((identity, n, row))
    return result


def measure(row, field):
    raw = str(row.get(field, "")).strip()
    unit = row.get(METRICS[field])
    if not (isinstance(unit, str) and unit.strip() and re.fullmatch(r"[+-]?\d{1,15}(\.\d{1,9})?", raw)):
        return None
    value = Decimal(raw)
    if field == "重量":
        if unit in KG:
            return value / 1000, "吨"
        if unit in TON:
            return value, "吨"
        return None
    if (unit != unit.strip() or len(unit) > 16 or unit.isnumeric() or
            unit.casefold() in {"未知", "不明", "不清楚", "无", "未填", "待核", "待定", "未确认",
                                "未指定", "其他", "na", "nan", "none", "null", "unknown", "undefined"} or
            not (unit.isalnum() or unit in ("¥", "￥", "$", "€"))):
        return None
    if field == "数量" and unit == "卷" and value != value.to_integral_value():
        return None
    return value, unit


def totals(rows, fields):
    amounts = defaultdict(Decimal)
    for _, _, row in rows:
        for k in fields:
            if k in METRICS:
                item = measure(row, k)
                if item is None:
                    return None
                value, unit = item
                amounts[k, unit] += value
    return dict(amounts)


def summarize(summary, left, right, fields, repeated):
    if repeated:
        summary["客户合计"] = summary["系统合计"] = "重复标识待核，暂不合计"
        summary["核对结论"] = "有重复标识，先核对原行，暂不报总差额。"
        return
    # Keep opposite line differences visible even when their net sum is zero.
    with localcontext() as ctx:
        ctx.prec = 50
        a, b = totals(left, fields), totals(right, fields)
        if a is None or b is None or (b and a.keys() != b.keys()) or summary.get("差异中另有待核"):
            summary["客户合计"] = summary["系统合计"] = "有缺值或单位待核，暂不合计"
            diff = summary.get("有差异", 0)
            prefix = f"有差异 {diff} 行，" if diff else ""
            summary["核对结论"] = prefix + "存在缺值或单位待核，暂不报总差额。"
            return
        for label, amounts in (("客户", a), ("系统", b)):
            summary[label + "合计"] = "，".join(
                f"{k} {v:f} {u}" for (k, u), v in sorted(amounts.items())) or "—"
        clauses = [f"{k} {summary[k]} 行" for k in ("有差异", "待核", "仅客户表", "仅系统") if summary.get(k)]
        if not clauses:
            summary["核对结论"] = f"{len(left)} 行在本次核对字段上一致。"
            return
        if b and not any(k in summary for k in ("仅客户表", "仅系统", "待核")):
            for k, u in sorted(a):
                delta = b[k, u] - a[k, u]
                if delta:
                    word = "多" if delta > 0 else "少"
                    clauses.append(f"{k}系统比客户表{word} {abs(delta).normalize():f} {u}")
                else:
                    clauses.append(f"{k}合计相同（{u}）")
        summary["核对结论"] = "，".join(clauses) + "。"


def compare(a, b, fields):
    changes, unknown = [], []
    for k in fields:
        if k in METRICS:
            x, y = measure(a, k), measure(b, k)
            if x is None or y is None or x[1] != y[1]:
                unknown.append(k)
            elif x[0] != y[0]:
                changes.append(f"{k} {x[0]:f} → {y[0]:f}，差 {y[0]-x[0]:+f} {x[1]}")
        elif not all(isinstance(r.get(k), str) and r[k].strip() for r in (a, b)):
            unknown.append(k)
        elif a[k] != b[k]:
            changes.append(f"{k} {a[k]} → {b[k]}")
    status = "有差异" if changes else "待核" if unknown else "一致"
    if unknown:
        changes.append("缺值或单位待核 " + "、".join(unknown))
    return status, "；".join(changes), bool(unknown)


def reconcile(job, records, *, output=None):
    source = eligible_rows(job, export=output is not None)
    require(isinstance(records, list) and records, "请提供有明细的客户表")
    keys, fields = job["keys"], job["compare"]
    for selected, allowed in ((keys, IDS), (fields, ATTRS | set(METRICS))):
        require(isinstance(selected, list) and selected and set(selected) <= allowed
                and len(set(selected)) == len(selected), "请核实匹配键与比对字段")
    require(not set(keys) & set(fields) and set(keys) - {"库位", "行号", "费用项目"}, "请指定业务标识")
    left = prepare(records, job.get("customerColumns", {}), keys, job["scope"])
    right = prepare(source, job.get("systemColumns", {}), keys, job["scope"])
    a, b = [Counter(key for key, _, _ in rows) for rows in (left, right)]
    index = {key: (n, row) for key, n, row in right if b[key] == 1}
    stats, details = Counter(), []

    def emit(key, customer, system, status, note="", unknown=False):
        stats[status] += 1
        if status == "有差异" and unknown:
            stats["差异中另有待核"] += 1
        if status != "一致":
            details.append({"结论": status, "客户序号": customer, "系统序号": system,
                            **dict(zip(keys, key)), "差异或待核原因": note})

    for key, n, row in left:
        if a[key] > 1 or b[key] > 1:
            emit(key, n, "", "重复待核", f"客户 {a[key]} 行，系统 {b[key]} 行")
        elif key not in b:
            emit(key, n, "", "仅客户表")
        else:
            pos, other = index[key]
            emit(key, n, pos, *compare(row, other, fields))
    for key, n, _ in right:
        if key not in a:
            emit(key, "", n, "仅系统" if b[key] == 1 else "系统重复待核")
    repeated = len(left) != len(a) or len(right) != len(b)
    scope = job["scope"]
    summary = {"货主": scope["owner"], "仓库": scope["warehouse"], "截点或期间": scope["asOf"],
               "口径": scope["basis"], "覆盖": "本次已核范围，系统明细已取齐，客户侧按本次提供的明细",
               "客户行数": len(left), "系统行数": len(right), "核对字段": "、".join(fields),
               **stats, "差额方向": "系统减客户，明细按客户值 → 系统值展示"}
    summarize(summary, left, right, fields, repeated)
    result = {"汇总": summary, "差异": details}
    if output is not None:
        _write_excel(result, output)
    return result


def excel():
    try:
        import openpyxl
    except ImportError:
        raise ReconciliationError("本地缺少 openpyxl，请使用 CSV 输入和 JSON 结果") from None
    return openpyxl


def load_customer(path, job):
    start, stop = job.get("headerRow", 1), job.get("lastRow")
    require(type(start) is int and start >= 1 and (stop is None or type(stop) is int and stop > start),
            "请核对表头及末行行号")
    if start != 1 or stop is not None:
        require(job.get("customerComplete") is True, "请先核实客户表明细区完整")
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = [row for i, row in enumerate(csv.reader(stream, strict=True), 1)
                    if i >= start and (stop is None or i <= stop)]
    else:
        require(path.suffix.lower() == ".xlsx", "仅支持 UTF-8 CSV 或 xlsx")
        book = excel().load_workbook(path, read_only=True, keep_links=False, data_only=False)
        try:
            require("sheet" in job or len(book.sheetnames) == 1, "请指定客户工作表")
            sheet = book[job["sheet"]] if "sheet" in job else book.worksheets[0]
            rows = []
            sheet.reset_dimensions()
            for cells in sheet.iter_rows(min_row=start, max_row=stop):
                require(not any(c.data_type in ("f", "e") for c in cells), "存在公式或错误单元格，须先核对静态值")
                values = [c.value for c in cells]
                if not rows:
                    mapping = field_map(values, job.get("customerColumns", {}))
                    require(all(k in mapping for k in job["keys"]), "请核对表头和匹配键")
                    id_cols = {values.index(mapping[k]) for k in job["keys"]}
                else:
                    # Excel omits empty trailing cells. Keep their positions as missing values.
                    values.extend([None] * (len(rows[0]) - len(values)))
                    for col in id_cols:
                        require(col < len(cells), "缺少匹配键，核实客户表")
                        cell = cells[col]
                        if (type(cell.value) is int and 0 <= cell.value < 10**15
                                and re.fullmatch("0{2,128}", cell.number_format)):
                            values[col] = str(cell.value).zfill(len(cell.number_format))
                rows.append(values)
        finally:
            book.close()
    require(stop is None or len(rows) == stop - start + 1, "客户表末行不完整")
    require(rows and rows[0] and all(isinstance(k, str) and k.strip() for k in rows[0])
            and len(set(rows[0])) == len(rows[0]), "请核对表头，不能有空列名或重复列名")
    require(all(len(row) == len(rows[0]) for row in rows[1:]), "客户表列数不一致")
    return [dict(zip(rows[0], row)) for row in rows[1:]]


def _write_excel(result, path):
    require(path.suffix.lower() == ".xlsx", "请指定新的 xlsx 文件")
    book = excel().Workbook()
    book.active.title = "核对汇总"
    diff = book.create_sheet("差异与待核")
    for key, value in result["汇总"].items():
        book.active.append([key, value])
    if result["差异"]:
        diff.append(list(result["差异"][0]))
        for row in result["差异"]:
            diff.append(list(row.values()))
        diff.auto_filter.ref = diff.dimensions
        diff.freeze_panes = "A2"
    else:
        diff.append(["本次已核明细无差异或待核项"])
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    navy = PatternFill("solid", fgColor="153553")
    band = PatternFill("solid", fgColor="EEF5F9")
    label = Font(name="Microsoft YaHei", bold=True, color="FFFFFF")
    normal = Font(name="Microsoft YaHei", color="17324C")
    for sheet in book:
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.sheet_properties.tabColor = "117975" if sheet is diff else "153553"
        for i in range(1, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(i)].width = 62 if i == sheet.max_column else 21
        for j, cells in enumerate(sheet.rows, 1):
            for cell in cells:
                if isinstance(cell.value, str):
                    cell.data_type = "s"  # Identifiers and input text must never become formulas.
                heading = j == 1 if sheet is diff else cell.column == 1
                cell.font = label if heading else normal
                if heading or j % 2 == 0:
                    cell.fill = navy if heading else band
                cell.alignment = Alignment(vertical="center", wrap_text=True)
            sheet.row_dimensions[j].height = min(300, 25 + 18 * (len(str(cells[-1].value)) // 29))
    buf = io.BytesIO()
    book.save(buf)
    with path.open("xb") as f:
        f.write(buf.getvalue())


def task_object(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "任务含重复字段，无法确认权限或数据范围")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument("customer", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        job = json.loads(args.job.read_text(encoding="utf-8-sig"), parse_float=Decimal,
                         object_pairs_hook=task_object)
        eligible_rows(job, export=args.output is not None)
        result = reconcile(job, load_customer(args.customer, job), output=args.output)
        print(json.dumps(result["汇总"] if args.output else result, ensure_ascii=False))
    except ReconciliationError as error:
        parser.error(str(error))
    except FileExistsError:
        parser.error("输出文件已存在，请指定新文件名")
    except Exception:
        parser.error("范围、回包或工作簿不符合要求，未能完成对账")
