"""Compare matched pickup demand with each stock balance once. No WMS calls."""
import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path


def number(value):
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("缺少有效件数或重量") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError("件数或重量超出范围")
    return amount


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
            raise ValueError(f"{field} 与库存不符或缺少对应字段，请重新匹配")
    for field, column in (("warehouseCode", "WAREHOUSE_CODE"), ("companyCode", "COMPANY_CODE")):
        for expected in (data.get(field), line.get(field)):
            if expected and expected != stock.get(column):
                raise ValueError("库存货主或仓库与核对范围不符，请重新匹配")
    quantity, weight = number(line.get("quantity")), number(line.get("weight"))
    if weight == 0 or (unit or weight_unit(stock.get("PARTSNAME_WEIGHTUNIT"))) != weight_unit(line.get("weightUnit")):
        raise ValueError("重量或单位待核实")
    count_unit = stock.get("PARTSNAME_NUMUNIT")
    if quantity and (not isinstance(count_unit, str) or not count_unit.strip() or count_unit != line.get("quantityUnit")):
        raise ValueError("计数单位待核实")
    return quantity, weight


def availability(stock):
    flag = stock.get("GOODS_QUALITYFLAG")
    if isinstance(flag, bool) or flag not in (None, "", 0, "0"):
        raise ValueError("同一库存存在质量异议或状态未核实，请重新核对")
    for field in ("WAREHOUSE_CODE", "COMPANY_CODE"):
        if stock.get(field) is not None and not isinstance(stock[field], (str, int)):
            raise ValueError("货主或仓库编码待核实")
    return (number(stock.get("GOODS_SUPPLYNUM")), number(stock.get("GOODS_SUPPLYWEIGHT")),
            stock.get("PARTSNAME_NUMUNIT"), weight_unit(stock.get("PARTSNAME_WEIGHTUNIT")),
            stock.get("WAREHOUSE_CODE"), stock.get("COMPANY_CODE"))


def balance(stock):
    return (*availability(stock), stock.get("DATA_TIMESTAMP"), "GOODS_QUALITYFLAG" in stock,
            tuple(stock_value(field, stock.get(column)) for field, column in MATERIAL_FIELDS.items()))


def estimate_shortfall(related, lines, rows, data, stock, used_num, used_weight):
    # insufficient 通常不带库存余额。只按本次已选同一库存的基数试算。
    base = balance(stock)
    for i in related:
        other = rows[i].get("stock")
        if other is not None:
            if not isinstance(other, dict) or other.get("STOCK_KEY") != stock["STOCK_KEY"] or balance(other) != base:
                raise ValueError("待核行库存或快照不一致")
        num, mass = demand(lines[i], stock, data, base[3])
        used_num += num
        used_weight += mass
    quantity, weight, count_unit, unit = base[:4]
    if used_num <= quantity and used_weight <= weight:
        raise ValueError("件重复算与服务端不足结果不一致，需重新匹配")
    return {"数量": measure(used_num, quantity, count_unit), "重量": measure(used_weight, weight, unit)}


def check_access(item, scope):
    if not isinstance(item, dict):
        raise ValueError("原行或可供证据格式待核")
    code = str(item.get("code", "OK")).upper()
    status = str(item.get("status", "")).upper()
    flags = ("allowed", "authorized", "canView", "canViewDetail", "detailAllowed", "queryable", "success", "complete")
    if (code not in ("OK", "SUCCESS") or status in ("ERROR", "FAILED", "DENIED", "FORBIDDEN", "PARTIAL",
            "E_PERMISSION_DENIED", "PERMISSION_DENIED", "UNAUTHORIZED", "401", "403", "无权", "无权限")
            or any(item.get(key, True) is not True for key in flags)
            or any(item.get(key) for key in ("partial", "denied", "error", "truncated"))
            or item.get("access", "detail") != "detail" or item.get("scope", scope) != scope
            or any(item.get(k, v) != v for k, v in scope.items())):
        raise ValueError("明细权限、取数范围或返回状态已变化，请重新核对")


def reconcile(data):
    scope = data.get("scope", {})
    if not isinstance(scope, dict):
        raise ValueError("请核实当前范围")
    check_access(data, scope)
    if "stockType" in data and data["stockType"] not in ("现货发货", "明细发货", "汇总发货"):
        raise ValueError("请先核对发货方式")
    lines, rows = by_id(data["lines"]), by_id(data["rows"])
    if not lines or rows.keys() - lines.keys():
        raise ValueError("缺少原行或回包出现额外行号")
    pending, groups, by_stock = {}, {}, {}
    for row_id, line in lines.items():
        row = rows.get(row_id, {})
        check_access(line, scope)
        check_access(row, scope)
        if row.get("stock") is not None:
            check_access(row["stock"], scope)
        status = row.get("status")
        stock = row.get("stock") if status == "matched" else None
        actual = stock.get("STOCK_KEY") if isinstance(stock, dict) else None
        key = line.get("stockKey", actual)
        # 先按原单顺序索引选批，保留缺回包行和后续校验转为待核的行。
        if isinstance(key, str) and key.strip():
            by_stock.setdefault(key, []).append(row_id)
        if status != "matched":
            pending[row_id] = status or "未返回"
        elif not isinstance(actual, str) or not actual.strip() or key != actual:
            pending[row_id] = "库存标识缺失或与选批不一致，请重新匹配"
        else:
            groups.setdefault(key, stock)

    results = []
    scopes = set()
    for key, stock in groups.items():
        all_ids = by_stock[key]
        ids = [i for i in all_ids if i not in pending] if pending else all_ids
        try:
            if len(ids) == 1:
                base = availability(stock)
            else:
                base = balance(stock)
                if any(balance(rows[i]["stock"]) != base for i in ids[1:]):
                    raise ValueError("同一库存基数、口径或时点不同，请整组重新匹配")
        except ValueError as error:
            pending.update({i: str(error) for i in ids})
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
                    related, lines, rows, data, stock, used_num, used_weight)
            except ValueError as error:
                result["缺口待核原因"] = str(error)
        results.append(result)

    if len(scopes) > 1:
        status = "货主或仓库不一致，请分开核对"
    elif pending:
        status = "存在待核行，整单未核齐"
    elif any(item["已匹配行件重"] == "累计不足" for item in results):
        status = "所选库存累计不足"
    else:
        status = "已匹配行件重均可覆盖"
    return {"整单件重": status, "已匹配行复算": results, "待核行": pending}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    source = parser.parse_args().input
    try:
        result = reconcile(json.loads(source.read_text(encoding="utf-8-sig"), parse_float=Decimal))
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.error(f"无法复算，请核对原行与库存回包。{error}")
    print(json.dumps(result, ensure_ascii=False))
