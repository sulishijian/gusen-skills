"""No network. Exercise the public instructions and the standalone statistics engine."""
import json
from pathlib import Path
from runpy import run_path
import unittest


PUBLIC = Path(__file__).resolve().parents[1] / "skills/wms"
STATS = PUBLIC / "wms-warehouse-stats"
aggregate = run_path(str(STATS / "scripts/aggregate.py"))["aggregate"]
DENIED = "当前账号无该仓库权限。"
UNKNOWN = "暂时无法核实该仓库权限。"


def skill(name):
    return (PUBLIC / name / "SKILL.md").read_text(encoding="utf-8")


def empty_trend():
    text = (STATS / "references/chart-input.md").read_text(encoding="utf-8")
    data = json.loads(text.split("```json", 1)[1].split("```", 1)[0])
    page = data["trendPages"][0]["pages"][0]
    page["items"].clear()
    page["pagination"]["totalCount"] = 0
    return data, page


class PublicWarehouseGuard(unittest.TestCase):
    def test_stopping_rules_precede_data_or_zero_instructions(self):
        for name in ("wms-person-profile", "wms-report-query", "wms-warehouse-stats"):
            with self.subTest(skill=name):
                text = skill(name)[:1500]
                for phrase in (DENIED, UNKNOWN, "`E_WAREHOUSE_DENIED`", "`WAREHOUSE_DENIED`",
                               "`E_WAREHOUSE_UNVERIFIED`", "`WAREHOUSE_UNVERIFIED`", "不查业务数据",
                               "不换日期", "不补零", "不展示编码", "不猜账号"):
                    self.assertIn(phrase, text)
                if name != "wms-person-profile":
                    self.assertIn('warehouseGuard="WMS_SCOPE1"', text)
                    self.assertIn("同一工具先核权再取数", text)
                    self.assertIn("不查画像、不翻库点", text)
                    self.assertIn("未点名仅查当前授权范围", text)

    def test_no_unverified_warehouse_listing_in_any_entry(self):
        profile = skill("wms-person-profile")
        for phrase in ("每页成功且顶层", "布尔真", "旧服务缺标志", "不展示任何库点",
                       "不为猜名遍历库点", "完整授权范围为空", "同名多码", "缺页"):
            self.assertIn(phrase, profile)
        for page in PUBLIC.rglob("*.md"):
            text = page.read_text(encoding="utf-8")
            if "WAREHOUSES" in text:
                with self.subTest(page=str(page.relative_to(PUBLIC))):
                    self.assertIn("scopeVerified=true", text)
        for name in ("wms-flow-entry", "wms-ocr-order-entry"):
            self.assertIn(DENIED, skill(name))
            self.assertIn(UNKNOWN, skill(name))

    def test_empty_trend_requires_top_level_guard_on_the_actual_page(self):
        report, page = empty_trend()
        self.assertEqual(aggregate(report)[0]["series"]["入库"], [0, 0, 0])
        page.pop("warehouseGuard")
        page["permissions"] = dict(scopeVerified=True, warehouseGuard="WMS_SCOPE1")
        with self.assertRaisesRegex(ValueError, UNKNOWN):
            aggregate(report)
        for marker in (True, "true", "WMS_SCOPE0", None, "", ["WMS_SCOPE1"]):
            page["warehouseGuard"] = marker
            with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, UNKNOWN):
                aggregate(report)

    def test_warehouse_denial_overrides_zero_success_and_nested_results(self):
        for error in ("WAREHOUSE_DENIED", "WAREHOUSE_UNVERIFIED"):
            message = DENIED if error.endswith("DENIED") else UNKNOWN
            for code in (error, "E_" + error):
                for key in ("code", "status", "errorCode", "error"):
                    report, page = empty_trend()
                    page["permissions"] = {"scope": {key: code}}
                    with self.subTest(code=code, key=key), self.assertRaisesRegex(ValueError, message):
                        aggregate(report)

    def test_scoped_zero_requires_exact_scope_not_only_a_warehouse_label(self):
        report = dict(metric="bills", start="2026-01-01", end="2026-01-01", grain="day",
                      groups=["入库"], rows=[], gaps=[], warehouseCode="007", orgCode="O")
        for evidence in ({}, dict(scopeVerified=True), dict(warehouseGuard="WMS_SCOPE1"),
                         dict(warehouseGuard="WMS_SCOPE1", appliedFilters=dict(warehouseCode="007")),
                         dict(warehouseGuard="WMS_SCOPE1", appliedFilters=dict(warehouseCode="7", orgCode="O"))):
            with self.subTest(evidence=evidence), self.assertRaises(ValueError):
                aggregate({**report, **evidence})
        report.update(warehouseGuard="WMS_SCOPE1", appliedFilters=dict(warehouseCode="007", orgCode="O"))
        with self.assertRaises(ValueError):
            aggregate(report)
        report.update(status="ok", pagination=dict(pageNo=1, pageSize=1, totalCount=0, hasMore=False))
        self.assertEqual(aggregate(report)[0]["series"]["入库"], [0])
        with self.assertRaises(ValueError):
            aggregate(dict(report, mode="WAREHOUSES", scopeVerified=True))
        for key in ("warehouseName", "WAREHOUSE_NAME", "resolvedWarehouseCode"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                aggregate({**report, key: "另一仓"})


if __name__ == "__main__":
    unittest.main()
