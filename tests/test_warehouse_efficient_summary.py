"""Offline contracts for the model-facing query instructions, without a live WMS."""
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "skills/wms/wms-report-query"
BUNDLE = ROOT / "experts/guthon-warehouse-assistant/skills/wms-report-query"
# Release validation can be run against an extracted expert without the public tree.
SKILL = PUBLIC if PUBLIC.is_dir() else BUNDLE
DOC = (SKILL / "SKILL.md").read_text(encoding="utf-8")
BEFORE_SUMMARY, SUMMARY = DOC.split("## 报表请求格式", 1)


def examples(body):
    return [json.loads(s) for s in re.findall(r"`(\{[^`\n]*\})`", body)]


class EfficientSummary(unittest.TestCase):
    def test_summary_does_not_mix_protocols(self):
        samples = examples(SUMMARY)
        searches = [item for item in samples if item["operation"] == "SEARCH"]
        self.assertCountEqual([item["kind"] for item in searches], ["REPORT", "BILL"])
        for item in samples:
            with self.subTest(request=item):
                self.assertTrue(all(isinstance(v, str) and v.strip() for v in item.values()))
                self.assertFalse({"filters", "parameters", "where", "pageNo", "pageSize"} & item.keys())
                if item in searches:
                    self.assertEqual(set(item), {"operation", "keyword", "kind"})
                else:
                    self.assertLessEqual(item["startDate"], item["endDate"])
                    self.assertNotIn("kind", item)
        # SUM counts a single identified document type, not report rows.
        count, = (item for item in samples if item["operation"] == "SUM")
        self.assertEqual(set(count), {"operation", "billTypeCode", "startDate", "endDate"})

    def test_metric_selection_and_name_scope(self):
        single, = (s for s in examples(SUMMARY) if s.get("metric") == "weight")
        self.assertEqual(set(single), {"operation", "metric", "pageId", "startDate", "endDate"})
        scoped, = (s for s in examples(SUMMARY) if s.get("metric") == "all")
        self.assertEqual(set(scoped), set(single) | {"keyword", "warehouseName"})
        self.assertEqual(single["operation"], "ANALYZE")
        self.assertEqual(scoped["operation"], "ANALYZE")
        for evidence in ("ownerNameKey", "warehouseNameKey", "appliedFilters.ownerName",
                         "resolvedWarehouseCode", "SOURCE_UNIT", "MISSING_ROWS"):
            self.assertIn(evidence, SUMMARY)

    def test_two_metrics_share_one_legacy_request(self):
        request, = (s for s in examples(BEFORE_SUMMARY) if s.get("operation") == "ANALYZE")
        self.assertIsInstance(request["filters"], str)
        decoded = json.loads(request["filters"])
        self.assertEqual(set(decoded), {"where", "metrics"})
        self.assertEqual(len(decoded["where"]), 2)
        self.assertCountEqual(decoded["metrics"], ["quantity", "weight"])

    def test_everyday_query_stands_alone(self):
        direct = BEFORE_SUMMARY.split("## 核号和特殊查询", 1)[0]
        self.assertIn("wms.reportSummary", direct)
        self.assertIn("wms-table-query", direct)
        self.assertIn("wms.queryReportByPage", BEFORE_SUMMARY)
        for slow in ("references/", "searchOwners", "WAREHOUSES", "wms.orderEntry", "wms.personProfile"):
            self.assertNotIn(slow, direct + SUMMARY)
        # Legacy fallbacks stay reachable, but never part of the default execution path.
        compatibility = (SKILL / "references/query-bills.md").read_text(encoding="utf-8")
        self.assertIn("references/query-bills.md", BEFORE_SUMMARY)
        self.assertIn("searchOwners", compatibility)
        self.assertIn("WAREHOUSES", compatibility)
        self.assertIn("https://www.workbuddy.cn/", compatibility)


if __name__ == "__main__":
    unittest.main()
