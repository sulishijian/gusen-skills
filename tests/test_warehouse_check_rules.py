"""Synthetic, already scoped rows. These tests never access an employee system."""
import json
import runpy
import sys
import unittest
from copy import deepcopy
from decimal import Decimal, localcontext
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/wms/wms-warehouse-stats/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    evaluate = runpy.run_path(str(SCRIPTS / "check_rules.py"))["evaluate"]
finally:
    sys.path.pop(0)


def line(**values):
    return {"rowKey": "01", "bill": "A", "weight": "100", "weightUnit": "吨", **values}


def age(**values):
    return {"rowKey": "01", "ageDays": 90, "qty": 1, "qtyUnit": "卷", **values}


class CheckRulesTests(unittest.TestCase):
    def test_bad_input_does_not_leak_values(self):
        for args in (("10", "stock", [], {}), ("01", "pickup", [line(rowKey="")], {}),
                     ("05", "outbound", [line(bill=None)], {}), ("04", "stock", [None], {}),
                     ("01", "pickup", [line(), line(weight=20)], {}),
                     ("01", "pickup", [line()], {"weightLimitt": 1})):
            with self.assertRaises(ValueError):
                evaluate(*args)
        rows = [line(weight="PRIVATE", memo="PRIVATE")]
        result = evaluate("01", "pickup", rows, {"weightLimit": 90, "weightUnit": "吨"})
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertEqual(result[0]["status"], "pending")

    def test_single_bill_mixed_weight_units_and_equal_limit(self):
        rows = [line(weight=60), line(bill="B"), line(weight=45000, weightUnit="kg", rowKey="02")]
        before = deepcopy(rows)
        result = evaluate("01", "pickup", rows, dict(weightLimit="100", weightUnit="吨"))
        self.assertEqual(rows, before)
        self.assertEqual(result, [dict(bill="A", status="suspect", metric="weight",
                                       reason="提单超过单笔上限", unit="吨", actual="105",
                                       standard="100", delta="5")])

    def test_equal_rows_with_different_keys_remain_distinct(self):
        rows = [line(qty="3", qtyUnit="件"), line(rowKey="02", qty="3", qtyUnit="件")]
        hit, = evaluate("01", "pickup", rows, dict(qtyLimit=5, qtyUnit="件"))
        self.assertEqual((hit["metric"], hit["actual"], hit["delta"]), ("qty", "6", "1"))
        rows[1]["qtyUnit"] = "箱"
        hit, = evaluate("01", "pickup", rows, dict(qtyLimit=5, qtyUnit="件"))
        self.assertEqual(hit["status"], "pending")
        self.assertNotIn("actual", hit)

    def test_absent_limit_only_shows_total(self):
        hit, = evaluate("01", "pickup", [line()], {})
        self.assertEqual((hit["status"], hit["actual"]), ("fact", "100"))
        self.assertNotIn("standard", hit)
        for policy in (dict(weightLimit=0), dict(weightLimit=-10, weightUnit="吨")):
            hit, = evaluate("01", "pickup", [line()], policy)
            self.assertEqual(hit["status"], "pending")

    def test_exact_precision_under_small_ambient_context(self):
        with localcontext() as ctx:
            ctx.prec = 6
            hit, = evaluate("01", "pickup", [line(), line(rowKey="2", weight=Decimal("1e-18"),
                                                           weightUnit="克")],
                            dict(weightLimit=100, weightUnit="吨"))
            self.assertEqual(hit["delta"], "0." + "0" * 23 + "1")
            json.dumps(hit)

    def test_invalid_weight_never_causes_partial_sum(self):
        rows = [line(weight=101)]
        for v in (None, True, "-0.1", "NaN", "inf", "1e37", "1e-21", "1_000", " ", "1吨"):
            bad = line(rowKey="2", weight=v)
            hit, = evaluate("01", "pickup", rows + [bad], dict(weightLimit=100, weightUnit="吨"))
            self.assertEqual(hit["status"], "pending")
            self.assertNotIn("actual", hit)

    def test_age_at_boundary_and_first_day(self):
        rows = [age(rowKey=str(n), ageDays=str(n)) for n in (89, 90, 91)]
        def check(op):
            return [f["actual"] for f in evaluate("04", "stock", rows, dict(ageOp=op, ageDays=90))]
        self.assertEqual(check("gte"), ["90", "91"])
        self.assertEqual(check("gt"), ["91"])
        first, = evaluate("04", "stock", [age(ageDays=1)], dict(ageDays=1, ageOp="gte"))
        self.assertEqual(first["delta"], "0")

    def test_positive_balance_with_missing_other_dimension(self):
        policy = dict(ageOp="gte", ageDays=90)
        hit, = evaluate("04", "stock", [age()], policy)
        self.assertEqual((hit["qty"], hit["qtyUnit"]), ("1", "卷"))
        self.assertNotIn("weight", hit)
        hit, = evaluate("04", "stock", [age(qty=0, weight=1, weightUnit="kg")], policy)
        self.assertEqual((hit["qty"], hit["weight"], hit["weightUnit"]), ("0", "1", "kg"))
        hit, = evaluate("04", "stock", [age(qty=0)], policy)
        self.assertEqual(hit["status"], "pending")
        self.assertEqual(evaluate("04", "stock", [age(qty=0, weight=0, weightUnit="克")], policy), [])

    def test_age_unknown_baseline_is_not_zero(self):
        policy = dict(ageOp="gt", ageDays=30)
        for v in (None, -1, 0, 0.5, "较久", "一月", True, "2026-01-02"):
            hit, = evaluate("04", "stock", [age(ageDays=v)], policy)
            self.assertEqual(hit["status"], "pending")
        for incomplete in ({}, {"ageDays": 30}, dict(ageOp="ge", ageDays=30)):
            self.assertEqual(evaluate("04", "stock", [age()], incomplete)[0]["status"], "pending")

    def test_partial_receipt_is_not_a_mistake(self):
        policy = dict(weightTolerance=1, weightUnit="吨")
        for complete in (False, None, "True", 1, True):
            hit, = evaluate("05", "inbound", [line(expectedWeight=100, weight=60, complete=complete)], policy)
            self.assertEqual(hit["delta"], "-40")
            self.assertEqual(hit["status"], "suspect" if complete is True else "fact")
        self.assertEqual(evaluate("05", "inbound", [line(expectedWeight=99, complete=True)], policy), [])

    def test_scale_and_expected_weights_have_opposite_reference(self):
        row = line(expectedWeight=102000, expectedWeightUnit="kg", complete=True,
                   poundWeight="101500", poundWeightUnit="kg")
        policy = dict(weightTolerance=1, poundWeightTolerance=1, weightUnit="吨")
        hits = evaluate("05", "inbound", [row], policy)
        self.assertEqual([(x["metric"], x["delta"]) for x in hits],
                         [("weight", "-2"), ("poundWeight", "1.5")])
        hit, = evaluate("05", "outbound", [row], dict(poundWeightTolerance=1000, weightUnit="公斤"))
        self.assertEqual((hit["delta"], hit["standard"], hit["actual"]), ("1500", "100000", "101500"))

    def test_scale_without_tolerance_is_fact(self):
        hit, = evaluate("05", "outbound", [line(poundWeight=97)], {})
        self.assertEqual((hit["status"], hit["delta"]), ("fact", "-3"))

    def test_missing_scale_or_invalid_weight_means_no_scale_arithmetic(self):
        for v in (0, None, "", -2, "NaN"):
            row = line(expectedWeight=100, poundWeight=v, poundQty=12, qty=10, qtyUnit="件")
            hit, = evaluate("05", "inbound", [row], dict(poundWeightTolerance=0, weightUnit="吨"))
            self.assertEqual((hit["status"], hit["metric"]), ("pending", "poundWeight"))
            self.assertNotIn("delta", hit)
        for row in (line(weight=-1, expectedWeight=100), line(expectedWeight=-1)):
            hit, = evaluate("05", "inbound", [row], {})
            self.assertEqual(hit["status"], "pending")

    def test_dispatch_weight_tolerance_and_four_place_comparison(self):
        for actual, status in ((102, "fact"), ("102.0049", "fact"), ("102.005", "suspect"), (103, "suspect")):
            row = line(qty=2, actualQty=2, qtyUnit="箱", actualWeight=actual, overApplicable=True)
            hit, = evaluate("10", "dispatch", [row], dict(overPercent=2))
            self.assertEqual(hit["status"], status)
            self.assertEqual(hit["tolerance"], "2")
        self.assertEqual(hit["ratioPercent"], "3")
        self.assertEqual(hit["delta"], "3")

    def test_only_positive_deltas_considered_and_no_tolerance_on_other_dimensions(self):
        row = line(qty=2, actualQty=1, qtyUnit="箱", actualWeight=90, overApplicable=True)
        self.assertEqual(evaluate("10", "dispatch", [row], dict(overPercent=2)), [])
        row.update(actualQty=4, actualWeight=103)
        for source, applies, policy in (("pickup", True, dict(overPercent=2)),
                                        ("dispatch", 1, dict(overPercent=2)),
                                        ("dispatch", True, {})):
            hits = evaluate("10", source, [dict(row, overApplicable=applies)], policy)
            self.assertEqual([(x["status"], x["delta"]) for x in hits], [("fact", "2"), ("fact", "3")])
            self.assertTrue(all("tolerance" not in x for x in hits))

    def test_missing_dimension_zero_plan_and_malformed_threshold(self):
        for entity in (line(weight=0, actualWeight=3), line(weight=2, actualWeight=None),
                       line(weight=2, actualWeight=-1), line(actualWeight=103, overApplicable=True)):
            hits = evaluate("10", "dispatch", [entity], dict(overPercent=-1))
            self.assertEqual([x["status"] for x in hits], ["pending", "pending"])
            self.assertFalse(any("ratioPercent" in x for x in hits))

    def test_normalized_net_quantity_may_be_checked_independently(self):
        row = line(qty=20, actualQty=21, qtyUnit="包")
        hits = evaluate("10", "dispatch", [row], {})
        self.assertEqual([(x["metric"], x["status"]) for x in hits],
                         [("qty", "fact"), ("weight", "pending")])
        row = line(actualWeight=105000, actualWeightUnit="kg")
        hits = evaluate("10", "pickup", [row], {})
        self.assertEqual(hits[1]["delta"], "5")
        self.assertEqual(hits[0]["status"], "pending")


if __name__ == "__main__":
    unittest.main()
