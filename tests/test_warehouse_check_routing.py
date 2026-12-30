"""Exercise the public check routes using synthetic, authorized table snapshots."""
import copy
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

WMS = Path(__file__).resolve().parents[1] / "skills" / "wms"
REPORT = WMS / "wms-report-query"
TABLE = WMS / "wms-table-query"
ADAPTER = TABLE / "scripts" / "check_rows.py"


def example(doc):
    block = re.search(r"\x60{3}json\n(.*?)\n\x60{3}", doc.read_text(encoding="utf-8"), re.S)
    return json.loads(block[1])


with patch.object(sys, "path", [str(ADAPTER.parent), *sys.path]), patch.dict(sys.modules):
    for module in ("table_query", "table_analysis", "table_reader"):
        sys.modules.pop(module, None)
    read_check_rows = runpy.run_path(str(ADAPTER))["read_check_rows"]


class WarehouseCheckRouting(unittest.TestCase):
    def setUp(self):
        self.task = example(TABLE / "references" / "checks.md")

    def test_routes_and_projection(self):
        for skill, page in ((REPORT, "inspection.md"), (TABLE, "checks.md")):
            entry = (skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn(f"(references/{page})", entry)
            ref = (skill / "references" / page).read_text(encoding="utf-8")
            for phrase in ("wms-warehouse-stats", "权限", "疑点" if skill == REPORT else "独立"):
                self.assertIn(phrase, ref)
        args = example(REPORT / "references" / "inspection.md")
        self.assertEqual(args["operation"], "PICK")
        filters = json.loads(args["filters"])
        self.assertEqual(set(filters), {"where", "columns"})
        self.assertIn("原行键", filters["columns"])
        self.assertIn("时点字段", filters["where"])

    def test_example_keeps_internal_keys_and_separate_rows(self):
        expected = [{"bill": "A", "rowKey": k, "weight": w, "weightUnit": "吨"}
                    for k, w in (("001", "60"), ("002", "45"))]
        self.assertEqual(read_check_rows(self.task), expected)
        self.task["source"]["tsv"] += "\n001\tA\t61\t吨"
        rows = read_check_rows(self.task)
        self.assertEqual(rows, expected + [dict(expected[0], weight="61")])

    def test_denial_stops_before_file_access(self):
        spy = Mock()
        with patch.dict(read_check_rows.__globals__, snapshot=spy):
            for change in ({"basis": "denied"}, {"basis": "timeout"}, {"wholeTable": 1},
                           {"allowed": ["stats"]}, {"canReport": True}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    read_check_rows(dict(self.task, access=dict(self.task["access"], **change)))
            spy.assert_not_called()

    def test_independent_csv_and_untrusted_flags(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp).resolve() / "input.csv"
            path.write_text("明细号,单号,重量,单位,complete,overApplicable,权限\n01,A,1.500,吨,true,true,所有\n",
                            encoding="utf-8")
            self.task["source"] = {"path": str(path)}
            self.task["access"]["basis"] = "no_connection"
            self.task["ignoredColumns"] = ["complete", "overApplicable", "权限"]
            self.assertEqual(read_check_rows(self.task),
                             [{"rowKey": "01", "bill": "A", "weight": "1.500", "weightUnit": "吨"}])
            for flag in ("complete", "overApplicable", "权限"):
                for key in (flag, "rowKey"):
                    with self.subTest(flag=flag, key=key), self.assertRaises(ValueError):
                        read_check_rows(dict(self.task, columns={**self.task["columns"], key: flag}))

    def test_source_key_required_and_bad_rows_not_skipped(self):
        for k in ("bill", "rowKey", "weightUnit"):
            with self.subTest(k=k), self.assertRaises(ValueError):
                read_check_rows(dict(self.task, columns={name: v for name, v in self.task["columns"].items()
                                                         if name != k}))
        for value in ("\tA\t45\t吨", "002\t\t45\t吨", "002\tA\t=9*5\t吨", "002\tA\t\t吨",
                      "002\tA\tNaN\t吨", "002\tA\t45\t", "合计\tA\t105\t吨"):
            with self.subTest(row=value), self.assertRaises(ValueError):
                read_check_rows(dict(self.task, source={"tsv": self.task["source"]["tsv"] + "\n" + value}))

    def test_unmapped_scope_and_dates_cannot_disappear_from_handoff(self):
        for field in ("所属仓库", "仓库编号", "货主单位", "货主编号", "owner_code",
                      "WAREHOUSE_ID", "状态", "开单日期", "snapshot_date"):
            task = dict(self.task, source={"tsv": f"明细号\t单号\t重量\t单位\t{field}\n"
                                                  "001\tA\t60\t吨\t甲\n002\tA\t45\t吨\t乙"})
            for ignored in ([], [field]):
                with self.subTest(header=field, ignored=ignored), self.assertRaises(ValueError):
                    read_check_rows(dict(task, ignoredColumns=ignored))

    def test_new_alias_requires_mapping_or_independent_classification(self):
        task = copy.deepcopy(self.task)
        task["source"]["tsv"] = ("明细号\t单号\t重量\t单位\t分站\t牌号\n"
                                 "001\tA\t60\t吨\t示例仓\t甲\n002\tA\t45\t吨\t示例仓\t乙")
        with self.assertRaises(ValueError):
            read_check_rows(task)
        task["columns"]["warehouse"] = "分站"
        for ignored in ([], ["分站", "牌号"], ["牌号", "牌号"], ["不存在", "牌号"], "牌号"):
            with self.subTest(ignored=ignored), self.assertRaises(ValueError):
                read_check_rows(dict(task, ignoredColumns=ignored))
        task["ignoredColumns"] = ["牌号"]
        self.assertEqual(read_check_rows(task), read_check_rows(self.task))
        task["source"]["tsv"] = task["source"]["tsv"].replace("示例仓", "异地仓", 1)
        with self.assertRaises(ValueError):
            read_check_rows(task)

    def test_mixed_scope_and_wrong_period_refused(self):
        self.task["source"]["tsv"] = ("明细号\t单号\t重量\t单位\t库点\t日期\n"
                                      "001\tA\t60\t吨\t示例仓\t2025-04-01\n"
                                      "002\tA\t45\t吨\t示例仓\t2025-04-02")
        with self.assertRaises(ValueError):
            read_check_rows(self.task)
        self.task["columns"].update(warehouse="库点", date="日期")
        self.task["period"] = {"start": "2025-04-01", "end": "2025-04-02"}
        rows = read_check_rows(self.task)
        self.assertEqual(len(rows), 2)
        self.assertNotIn("date", rows[0])
        self.assertNotIn("warehouse", rows[0])
        with self.assertRaises(ValueError):
            read_check_rows(dict(self.task, period={"start": "2025-04-01", "end": "2025-04-01"}))
        with self.assertRaises(ValueError):
            read_check_rows(dict(self.task, source={"tsv": self.task["source"]["tsv"] + "\n003\tA\t1\t吨\t甲\t2025-04-01"}))

    def test_stock_age_and_positive_physical_units(self):
        task = dict(self.task, kind="stock", columns={"rowKey": "行键", "ageDays": "天数",
                                                      "qty": "实物数量", "qtyUnit": "单位"})
        for age in ("1", "101", "1.1", "0", "-1", ""):
            task["source"] = {"tsv": f"行键\t天数\t实物数量\t单位\nA1\t{age}\t2\t件"}
            if age in ("1", "101"):
                self.assertEqual(read_check_rows(task),
                                 [{"rowKey": "A1", "ageDays": int(age), "qty": "2", "qtyUnit": "件"}])
            else:
                with self.subTest(age=age), self.assertRaises(ValueError):
                    read_check_rows(task)

    def test_comparison_fields_kept_only_for_applicable_source(self):
        for kind, key in (("inbound", "expectedWeight"), ("outbound", "poundWeight"),
                          ("pickup", "actualWeight"), ("dispatch", "actualWeight")):
            task = copy.deepcopy(self.task)
            task["kind"] = kind
            task["source"] = {"tsv": "明细号\t单号\t重量\t单位\t比对值\t比对单位\n01\tA\t6.0\t吨\t6040\t公斤"}
            task["columns"].update({key: "比对值", key + "Unit": "比对单位"})
            row = read_check_rows(task)[0]
            self.assertEqual((row[key], row[key + "Unit"]), ("6040", "公斤"))
            task["kind"] = "inbound" if key == "actualWeight" else "pickup"
            with self.assertRaises(ValueError):
                read_check_rows(task)

    def test_cli_no_partial_rows_or_unsafe_text_on_invalid_input(self):
        self.task["source"]["tsv"] += "\n003\tA\t=SECRET\t吨"
        run = subprocess.run([sys.executable, "-B", str(ADAPTER)], input=json.dumps(self.task).encode(),
                             capture_output=True, timeout=15)
        self.assertEqual(run.returncode, 2)
        self.assertFalse(run.stdout)
        self.assertNotIn(b"SECRET", run.stderr)
        self.assertNotIn(b"Traceback", run.stderr)


if __name__ == "__main__":
    unittest.main()
