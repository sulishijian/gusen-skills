"""Compare matched pickup demand with each stock balance once. No WMS calls."""
import argparse
import json
import re
from collections import defaultdict
from decimal import Decimal, localcontext
from pathlib import Path


def number(value):
    # Bound imported decimals before arithmetic. Keep source precision and leading zeroes.
    if not re.fullmatch(r"[0-9]{1,24}(?:\.[0-9]{1,12})?", str(value)):
        raise ValueError("件数或重量缺失、为负或格式待核")
    return Decimal(str(value))


WEIGHT_UNITS = {"t": "吨", "公吨": "吨", "kg": "千克", "公斤": "千克", "lb": "磅"}


def weight_unit(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("缺少重量单位")
    unit = value.strip().lower()
    return WEIGHT_UNITS.get(unit, unit)


def by_id(rows):
    if not isinstance(rows, list):
        raise ValueError("原行和匹配回包均须为数组")
    indexed = {}
    for row in rows:
        key = row.get("rowId") if isinstance(row, dict) else None
        if (not isinstance(key, str) or not key or key != key.strip()
                or len(key.encode("utf-16-le")) > 128 or key in indexed):
            raise ValueError("原行标识缺失、无效或重复，请先核对原行")
        indexed[key] = row
    return indexed


def measure(demand, supply, unit):
    return {"需求": str(demand), "可供": str(supply), "差额": str(supply - demand), "单位": unit}


MATERIAL_FIELDS = {
    "name": "PARTSNAME_NAME", "spec": "GOODS_SPEC", "grade": "GOODS_MATERIAL",
    "origin": "PRODUCTAREA_NAME", "entryBatch": "GOODS_ENTRYBATCHOLD",
    "summaryBatch": "SUMGOODS_BATCH", "coil": "GOODS_CODESTR2",
}
LABELS = dict(name="品名", spec="规格", grade="材质", origin="产地", entryBatch="原始批号",
              summaryBatch="汇总批号", coil="卷号")
REASONS = {
    "invalid_line": "请核对原行的品名、规格和件重", "missing_unit": "请补重量单位",
    "review_required": "原件或指定卷批待核", "multiple": "请选库存批次",
    "batch_not_found": "指定卷批未匹配", "product_not_found": "物资条件未匹配",
    "unit_mismatch": "重量单位不符，核对后重新匹配", "already_in_draft": "已在草稿中，勿重复选用",
    "none": "当前条件未匹配", "capacity_short": "没有单批同时满足件重",
    "insufficient": "扣除前行后不足", "未返回": "缺少本行回包",
}
SPEC_SYMBOLS = str.maketrans("×＊ｘＸxX", "******", " 　")


def stock_value(field, value):
    if field == "spec" and isinstance(value, str):
        return value.translate(SPEC_SYMBOLS).lower()
    return value


def demand(line, stock, data, unit=None):
    if any(line.get(k) for k in ("batchReview", "quantityReview", "weightReview", "coilReview", "afterStockKey")):
        raise ValueError("原行或选批尚待核实，请重新匹配")
    stock_type = data.get("stockType")
    if "coil" in line:
        coil = line["coil"]
        if not isinstance(coil, str) or not coil or coil.strip() != coil:
            raise ValueError("请核对原单卷号，保留前导零")
        if stock_type not in ("现货发货", "明细发货"):
            raise ValueError("指定卷号须核实现货或明细发货，不能按汇总库存配货")
    if stock_type in ("现货发货", "明细发货") and "GOODS_QUALITYFLAG" not in stock:
        raise ValueError("未返回库存质量状态，请先核实")
    for field, column in MATERIAL_FIELDS.items():
        expected = line.get(field)
        if expected not in (None, "") and stock_value(field, expected) != stock_value(field, stock.get(column)):
            raise ValueError(f"{LABELS[field]}与库存不符或未返回，请重新匹配")
    for field, column in (("warehouseCode", "WAREHOUSE_CODE"), ("companyCode", "COMPANY_CODE")):
        for expected in (data.get(field), line.get(field)):
            if expected and expected != stock.get(column):
                raise ValueError("库存货主或仓库与核对范围不符，请重新匹配")
    quantity, weight = number(line.get("quantity")), number(line.get("weight"))
    if weight == 0 or (unit or weight_unit(stock.get("PARTSNAME_WEIGHTUNIT"))) != weight_unit(line.get("weightUnit")):
        raise ValueError("重量或单位待核实")
    count_unit = stock.get("PARTSNAME_NUMUNIT")
    if (quantity or line.get("quantityUnit")) and (
            not isinstance(count_unit, str) or not count_unit.strip() or count_unit != line.get("quantityUnit")):
        raise ValueError("计数单位待核实")
    if count_unit == "卷" and quantity != quantity.to_integral_value():
        raise ValueError("请核对整卷数量")
    return quantity, weight


def availability(stock):
    flag = stock.get("GOODS_QUALITYFLAG")
    if isinstance(flag, bool) or flag not in (None, "", 0, "0"):
        raise ValueError("同一库存存在质量异议或状态未核实，请重新核对")
    for field in ("WAREHOUSE_CODE", "COMPANY_CODE"):
        if stock.get(field) is not None and not isinstance(stock[field], (str, int)):
            raise ValueError("货主或仓库编码待核实")
    available = number(stock.get("GOODS_SUPPLYNUM"))
    if stock.get("PARTSNAME_NUMUNIT") == "卷" and available != available.to_integral_value():
        raise ValueError("请核对可供整卷数量")
    return (available, number(stock.get("GOODS_SUPPLYWEIGHT")),
            stock.get("PARTSNAME_NUMUNIT"), weight_unit(stock.get("PARTSNAME_WEIGHTUNIT")),
            stock.get("WAREHOUSE_CODE"), stock.get("COMPANY_CODE"))


def balance(stock):
    return (*availability(stock), stock.get("DATA_TIMESTAMP"), "GOODS_QUALITYFLAG" in stock,
            stock.get("GOODS_METERING"), stock.get("GOODS_ID"), stock.get("SUMGOODS_ID"),
            tuple(stock_value(field, stock.get(column)) for field, column in MATERIAL_FIELDS.items()))


def estimate_shortfall(related, lines, data, stock, base, used_num, used_weight):
    # insufficient 通常不带库存余额。只按本次已选且核对过的库存基数试算。
    for i in related:
        num, mass = demand(lines[i], stock, data, base[3])
        used_num += num
        used_weight += mass
    quantity, weight, count_unit, unit = base[:4]
    if used_num <= quantity and used_weight <= weight:
        raise ValueError("件重复算与服务端不足结果不一致，需重新匹配")
    return {"数量": measure(used_num, quantity, count_unit), "重量": measure(used_weight, weight, unit)}


def check_access(item, scope, *, nested=False, candidates=False):
    if not isinstance(item, dict):
        raise ValueError("原行或可供证据格式待核")
    code = str(item.get("code", "OK")).strip().upper()
    status = str(item.get("status", "")).strip().upper()
    for key in ("permissions", "coverage", "pagination"):
        if key in item:
            if nested:
                raise ValueError("权限或覆盖层级无法核实")
            check_access(item[key], scope, nested=True, candidates=key == "pagination" and status == "MULTIPLE")
    flags = ("allowed", "authorized", "permitted", "canView", "canViewDetail", "detailAllowed", "queryable",
             "success", "complete", "verified")
    if (item.get("unavailableTypes") or (item.get("hasMore") and not candidates and status != "MULTIPLE")
            or "tool" in item and not re.fullmatch(r"wms\.[A-Za-z][A-Za-z0-9_]*", str(item["tool"]))):
        raise ValueError("取数范围或来源待核，不能复用本次匹配")
    if (code not in ("OK", "SUCCESS") or status in ("ERROR", "FAILED", "DENIED", "FORBIDDEN", "PARTIAL",
            "E_PERMISSION_DENIED", "PERMISSION_DENIED", "UNAUTHORIZED", "401", "403", "无权", "无权限",
            "SUMMARY", "仅汇总", "权限不足", "UNAVAILABLE", "FAIL")
            or any(item.get(key, True) is not True for key in flags)
            or any(item.get(key) for key in ("partial", "denied", "error", "truncated", "summaryOnly"))
            or item.get("access", "detail") not in ("DETAIL", "detail") or item.get("scope", scope) != scope
            or any(item.get(k, v) != v for k, v in scope.items() if not (candidates and k == "current"))):
        raise ValueError("明细权限、取数范围或返回状态已变化，请重新核对")


def check_groups(lines, rows, data, scope):
    pending, groups, by_stock = {}, {}, {}
    stale, same_coil = set(), defaultdict(set)
    excluded = data.get("existingStockKeys", [])
    if not isinstance(excluded, list) or not all(isinstance(k, str) and k.strip() == k and k for k in excluded):
        raise ValueError("请核实草稿已用库存")
    excluded = set(excluded)
    for row_id, line in lines.items():
        row = rows.get(row_id, {})
        check_access(line, scope)
        check_access(row, scope)
        stock = row.get("stock")
        if stock is not None:
            check_access(stock, scope)
        status = row.get("status")
        actual = stock.get("STOCK_KEY") if isinstance(stock, dict) else None
        key = line.get("stockKey", actual if status == "matched" else None)
        if isinstance(key, str) and key.strip():
            by_stock.setdefault(key, []).append(row_id)
        selected = status == "matched" or (status == "insufficient" and key and stock is not None)
        if selected and (not isinstance(actual, str) or not actual or actual.strip() != actual or key != actual):
            # A changed selection and its previous stock can both have stale shared balances.
            stale.update(k for k in (key, actual) if isinstance(k, str))
            pending[row_id] = "库存标识缺失或与选批不一致，请重新匹配"
        elif status != "matched":
            pending[row_id] = status if isinstance(status, str) and status in REASONS else (
                "未返回" if not row else "本行结果待核")
        elif key in excluded:
            pending[row_id] = "already_in_draft"
        else:
            groups.setdefault(key, stock)
            coil = stock.get("GOODS_CODESTR2")
            if isinstance(coil, str) and coil.strip() and (
                    stock.get("PARTSNAME_NUMUNIT") == "卷" or line.get("coil") == coil):
                same_coil[coil].add(key)
    for key in stale:
        for i in by_stock.get(key, ()):
            pending[i] = "换批前后回包不一致，请整单重查"
    for keys in same_coil.values():
        if len(keys) > 1:
            for key in keys:
                for i in by_stock[key]:
                    pending[i] = "同一卷号对应多条库存，请核对货主、产地和码单"
    return pending, groups, by_stock


def reconcile(data):
    with localcontext() as context:
        context.prec = 64
        return _reconcile(data)


def _reconcile(data):
    scope = data.get("scope", {})
    if not isinstance(scope, dict) or scope.get("current", True) is not True:
        raise ValueError("请核实当前范围")
    check_access(scope, scope)
    check_access(data, scope)
    if data.get("status", "OK") not in ("OK", "SUCCESS", "ok", "success", "stock_matched"):
        raise ValueError("匹配结果未核实或尚未取齐，请重新核对")
    if "stockType" in data and data["stockType"] not in ("现货发货", "明细发货", "汇总发货"):
        raise ValueError("请先核对发货方式")
    lines, rows = by_id(data["lines"]), by_id(data["rows"])
    if not lines or rows.keys() - lines.keys():
        raise ValueError("缺少原行或回包出现额外行号")
    pending, groups, by_stock = check_groups(lines, rows, data, scope)

    results, shortages = [], []
    scopes = set()
    for key, stock in groups.items():
        all_ids = by_stock[key]
        ids = [i for i in all_ids if i not in pending] if pending else all_ids
        if not ids:
            continue
        try:
            if len(all_ids) == 1:
                base = availability(stock)
            else:
                base = balance(stock)
                # A conflicting insufficient snapshot invalidates the matched subtotal too.
                for i in all_ids:
                    if i in pending and pending[i] != "insufficient":
                        continue
                    other = rows[i].get("stock")
                    if other is not None and other is not stock and balance(other) != base:
                        raise ValueError("同一库存基数、口径或时点不同，请整组重新匹配")
        except ValueError as error:
            pending.update({i: str(error) for i in all_ids})
            continue
        quantity, weight, count_unit, unit = base[:4]
        matched = []
        used_num = used_weight = Decimal(0)
        for i in ids:
            try:
                num, mass = demand(lines[i], stock, data, unit)
            except ValueError as error:
                pending[i] = str(error)
                continue
            matched.append(i)
            used_num += num
            used_weight += mass
        if not matched:
            continue
        scopes.add(base[4:6])
        enough = used_num <= quantity and used_weight <= weight
        result = {"库存标识": key, "原行": matched,
                  "数量": measure(used_num, quantity, count_unit),
                  "重量": measure(used_weight, weight, unit),
                  "已匹配行件重": "可供覆盖" if enough else "累计不足"}
        related = [i for i in all_ids if i in pending] if len(matched) < len(all_ids) else []
        if related:
            result["同批待核行"] = related
        if related and all(pending[i] == "insufficient" for i in related):
            try:
                result["含待核行的缺口试算"] = estimate_shortfall(
                    related, lines, data, stock, base, used_num, used_weight)
            except ValueError as error:
                result["缺口待核原因"] = str(error)
        # A shared deficit belongs to the whole selected batch, never to an arbitrary last row.
        estimate = result.get("含待核行的缺口试算")
        amounts = estimate or result
        gaps = {}
        for dim in ("数量", "重量"):
            delta = Decimal(amounts[dim]["差额"])
            if delta < 0:
                gaps[dim] = format((-delta).normalize(), "f") + " " + amounts[dim]["单位"]
        if gaps:
            shortages.append({"原行": all_ids if estimate else matched, "缺口": gaps,
                              "口径": "含待核行试算" if estimate else "已匹配行"})
        results.append(result)

    if len(scopes) > 1:
        status = "货主或仓库不一致，请分开核对"
    elif pending:
        status = "存在待核行，整单未核齐"
    elif any(item["已匹配行件重"] == "累计不足" for item in results):
        status = "所选库存累计不足"
    else:
        status = "已匹配行件重均可覆盖"
    return {"整单件重": status, "已匹配行复算": results, "待核行": pending, "缺口清单": shortages,
            "待核原因": {i: REASONS.get(pending[i], pending[i]) for i in lines if i in pending}}


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("输入存在重复字段")
    return obj


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    source = parser.parse_args().input
    try:
        result = reconcile(json.loads(source.read_text(encoding="utf-8-sig"), parse_float=Decimal,
                                      object_pairs_hook=unique))
    except (KeyError, TypeError, ValueError, OSError):
        parser.error("无法复算，请核对原行、库存回包及当前授权")
    print(json.dumps(result, ensure_ascii=False))
