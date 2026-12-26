"""Compute independent ceilings for one ticket line using the authorized snapshot only."""
import argparse
import json
from collections import defaultdict
from decimal import Decimal, localcontext
from pathlib import Path

from trace_chain import read_evidence
from verify_chain import Review, add, evidence, identity, label, measure, require, show

BLOCKS = {"pledged": "质押", "frozen": "冻结", "disputed": "质量异议",
          "pdaBusy": "PDA 在办", "otherHold": "其他限制"}


def calculate(data):
    units = data["units"]
    require(isinstance(units, dict) and units and set(units) <= {"数量", "重量"})
    for unit in units.values():
        label(unit)
    scope = data["scope"]
    label(scope["method"])
    require(len(scope["asOf"]) > 10 and scope["current"] is True, "需核当前业务时点")
    records = evidence(data, ("提单", "库存"), set(units))
    require(len(records["提单"]) == 1 and records["库存"], "请核实一个提单行及其对应库存")
    ticket_id, ticket = next(iter(records["提单"].items()))
    require(ticket["state"] == "有效" and ticket.get("valid") is True and ticket.get("netVerified") is True,
            "有效期、执行状态或该行净未提量待核")
    remaining = measure(ticket["remaining"], units)
    total, seen = defaultdict(Decimal), set()
    for row in records["库存"].values():
        require(identity(row["parent"]) == ticket_id and row["state"] == "有效" and
                row.get("eligibleVerified") is True and row.get("balanceForTicket") is True,
                "指定批次、发货方式或本单占用口径待核")
        key = label(row["stockKey"])
        require(key not in seen, "库存明细重复展开，请先核对唯一库存键")
        seen.add(key)
        for flag, name in BLOCKS.items():
            require(row.get(flag) is not True, "该批有" + name + "，暂不能按普通可供量安排提货")
            require(row.get(flag) is False, name + "限制未排除，请核实后再安排提货")
        # The WMS balance already reflects locks and this ticket's reservation.
        add(total, measure(row["available"], units))
    cap = {k: min(remaining[k], total[k]) for k in units}
    short = {k: remaining[k] - total[k] for k in units if remaining[k] > total[k]}
    return {"结果": "仅为分项上限，仍须核实选批与放货条件", "该行未提": show(remaining, units),
            "该行可用": show(total, units), "上限": show(cap, units),
            "按未提量尚缺": show(short, {k: units[k] for k in short})}


def verify_pickup(data):
    try:
        with localcontext() as context:
            context.prec = 64
            return calculate(data)
    except Review as exc:
        return {"结果": "待核", "原因": str(exc)}
    except (ValueError, TypeError, AttributeError, ArithmeticError, KeyError, IndexError):
        return {"结果": "待核", "原因": "请核实提单、权限、库存时点及单位"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    try:
        payload = read_evidence(parser.parse_args().input)
    except (OSError, ValueError):
        parser.error("请核对输入文件")
    print(json.dumps(verify_pickup(payload), ensure_ascii=False))
