"""Exercise the shipped command with synthetic data and no live connector."""

import json
from pathlib import Path
import subprocess
import sys
import unittest


ENTRY = Path(__file__).resolve().parents[1] / (
    "experts/guthon-warehouse-assistant/skills/wms-table-query/scripts/table_query.py")
LINES = """仓库\t单据类型\t业务日期\t本单号\t行号\t数量\t数量单位\t重量\t重量单位
甲库\t代管调拨\t2026-03-04\t001\t1\t3\t件\t500\t千克
甲库\t代管调拨\t2026-03-04\t001\t2\t3\t件\t0.5\t吨
甲库\t代管调拨\t2026-03-06\t002\t1\t4\t件\t800\t千克
乙库\t代管调拨\t2026-03-07\t003\t1\t10\t件\t4000\t千克"""


def execute(data=LINES, *, rights=("stats", "daily"), **options):
    options.setdefault("action", "stats")
    options.setdefault("filters", {"warehouse": "甲库"})
    if options["action"] == "stats":
        options.setdefault("daily", True)
    task = dict(access=dict(basis="employee_table", wholeTable=True, allowed=list(rights)),
                source=dict(tsv=data), options=options)
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ENTRY)],
                          input=json.dumps(task), text=True, encoding="utf8",
                          capture_output=True, timeout=20)
    assert proc.returncode in (0, 2) and not proc.stderr, proc.stderr
    output = json.loads(proc.stdout)
    assert ("error" in output) == (proc.returncode == 2)
    return output


class TableGrain(unittest.TestCase):
    def test_equal_amounts_distinct_keys_and_exact_export_duplicates(self):
        extra = "\n" + LINES.splitlines()[1]
        got = execute(LINES + extra, summaryOnly=True)
        self.assertFalse(got["issues"])
        self.assertFalse(got["systemVerified"])
        cur = got["current"]
        self.assertEqual(cur["totals"], dict(bills=2, quantity={"件": "10"}, weight={"吨": "1.8"}))
        self.assertEqual(cur["peaks"]["weight"]["吨"], dict(value="1", dates=["2026-03-04"]))
        self.assertNotIn("daily", cur)

    def test_forced_head_must_not_silently_merge_equal_lines(self):
        got = execute(grain="bill")
        self.assertTrue(got["issues"])
        self.assertEqual(got["current"]["totals"], dict(bills=2, quantity=None, weight=None))
        self.assertNotIn("weight", got["current"]["peaks"])
        self.assertIsNone(got["current"]["daily"][0]["quantity"])

    def test_header_totals_and_mapped_line_amounts_are_independent(self):
        table = LINES.replace("行号", "子项").replace("重量\t重量单位", "整单总重\t重量单位")
        table = table.replace("2\t3\t件\t", "2\t3\t卷\t")
        got = execute(table, columns={"line": "子项"}, grain="line")
        self.assertEqual(got["current"]["totals"],
                         dict(bills=2, quantity={"件": "7", "卷": "3"}, weight={"吨": "1.3"}))
        self.assertFalse(got["issues"])

    def test_ambiguous_weight_does_not_hide_quantity(self):
        got = execute(LINES.replace("数量\t数量单位", "明细数量\t数量单位"), grain="bill")
        self.assertEqual(got["current"]["totals"], dict(bills=2, quantity={"件": "10"}, weight=None))

    def test_same_line_conflicts_and_dates(self):
        dup = LINES.splitlines()[1]
        changed = execute(LINES + "\n" + dup.replace("500", "999"))
        self.assertIsNone(changed["current"]["totals"]["weight"])
        dated = execute(LINES + "\n" + dup.replace("03-04", "03-08"))
        self.assertFalse(dated["current"]["peaks"])
        self.assertTrue(dated["issues"])

    def test_period_comparison_not_inferred_from_ambiguous_grain(self):
        prev = LINES.splitlines()[3].replace("03-06", "02-06").replace("002", "009")
        got = execute(LINES + "\n" + prev, grain="bill", summaryOnly=True, start="2026-03-01",
                      end="2026-03-31", compareStart="2026-02-01", compareEnd="2026-02-28")
        self.assertEqual(got["change"]["bills"]["percent"], "100")
        self.assertIsNone(got["change"]["weight"])
        self.assertNotIn("daily", got["comparison"])

    def test_ordered_answer_preserves_all_positions_without_row_details(self):
        options = dict(action="lookup", rights=["lookup"], ordered=True,
                       codes=["001", "01", "001", "002", "01", "003"])
        answer = execute(**options)
        self.assertEqual(answer["ordered"], [
            [1, "001", "表内有"], [2, "01", "表内未见"], [3, "001", "表内有", 1],
            [4, "002", "表内有"], [5, "01", "表内未见", 2], [6, "003", "表内未见"]])
        self.assertEqual(answer["summary"]["distinct"], 4)
        for field in ("items", "rows", "weight", "quantity", "4000", "乙库"):
            self.assertNotIn(field, str(answer))
        self.assertFalse(answer["systemVerified"])
        for changes in [dict(rights=["stats"]), dict(summaryOnly=True), dict(ordered="yes")]:
            self.assertIn("error", execute(**{**options, **changes}))
        self.assertIn("error", execute(ordered=True))

    def test_ordered_answer_keeps_unknowns_and_does_not_reinterpret_ids(self):
        got = execute(LINES.replace("001", ""), action="lookup", rights=["lookup"],
                      ordered=True, codes=["no-id", "no-id", "002"])
        self.assertEqual(got["ordered"], [[1, "no-id", "待核"], [2, "no-id", "待核", 1],
                                          [3, "002", "表内有"]])

    def test_compact_output_respects_daily_permission_and_lookup_scope(self):
        for opts in (dict(rights=["stats"], summaryOnly=True), dict(summaryOnly="true")):
            self.assertIn("error", execute(**opts))
        got = execute(rights=["lookup"], action="lookup", summaryOnly=True,
                      codes=["001", "01", "001", "003"])
        self.assertEqual(got["summary"], dict(size=4, distinct=3, matched=1, not_found=2, unverified=0))
        for key in ("items", "weight", "quantity", "001"):
            self.assertNotIn(key, str(got))


if __name__ == "__main__":
    unittest.main()
