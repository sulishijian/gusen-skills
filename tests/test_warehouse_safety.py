"""Employee-facing regression checks for material validation and release consistency."""
import json
from pathlib import Path
import runpy
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'experts' / 'guthon-warehouse-assistant'
REVIEW = ROOT / "skills/wms-business-review"
splitter = runpy.run_path(str(REVIEW / "scripts/split_material.py"))
terms = splitter["read_terms"](REVIEW / "references/material-terms.json")


class EmployeeSafety(unittest.TestCase):
    def test_release_label(self):
        manifest = json.loads((ROOT / ".codebuddy-plugin/plugin.json").read_text("utf-8"))
        agent = (ROOT / manifest["agents"][0]).read_text("utf-8")
        self.assertIn("本包版本 " + manifest["version"], agent)

    def test_spec_is_not_usable_when_dimensions_are_invalid(self):
        for line in ("钢卷Φ0×0×C", "钢卷1×０．０×Ｃ", "钢卷0.00×1250", "钢卷1×C×2", "钢卷-1×1250"):
            with self.subTest(line=line):
                result = splitter["parse"](line, terms)
                self.assertEqual(result["原文"], line)
                self.assertNotIn("字段", result)
                self.assertNotEqual(result["状态"], "已拆分")

    def test_identifiers_and_decimal_dimensions_keep_original_spelling(self):
        line = "钢卷０．８０×１２５０×Ｃ卷号0007"
        item = splitter["parse"](line, terms)["字段"]
        self.assertEqual(item["标识"], ["卷号0007"])
        self.assertEqual(item["规格"], "０．８０×１２５０×Ｃ")
