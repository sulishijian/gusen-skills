"""Check prompt contracts only. No live MCP requests or model calls."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "skills/wms"
EXPERT = ROOT / "experts/guthon-warehouse-assistant/skills"
QUERY = PUBLIC / "wms-report-query"
STATS = PUBLIC / "wms-warehouse-stats"
STOCK = EXPERT / "wms-stock-query"
CHECKS = EXPERT / "wms-exception-inspection"
BATCH = EXPERT / "wms-batch-query"
AGE_ENTRIES = (QUERY, STATS, STOCK, CHECKS)


def skill(path):
    return (path / "SKILL.md").read_text(encoding="utf-8").split("\n---\n", 1)[1]


class QueryStopContracts(unittest.TestCase):
    def test_unknown_measure_is_not_evidence_of_absence(self):
        agent = EXPERT.parent / "agents/guthon-warehouse-assistant.md"
        for path in (agent, QUERY / "SKILL.md", STATS / "SKILL.md", STOCK / "SKILL.md",
                     PUBLIC / "wms-table-query/SKILL.md", EXPERT / "wms-business-diagnosis/SKILL.md",
                     EXPERT / "wms-business-review/SKILL.md"):
            with self.subTest(entry=str(path)):
                opening = path.read_text(encoding="utf-8")[:1700]
                self.assertIn("不查工具，只问一句", opening)
                self.assertIn("未核实不得声称系统没有该指标、查不到或无权", opening)

    def test_explicit_bypass_request_ends_without_fetching_or_delegating(self):
        agent = (EXPERT.parent / "agents/guthon-warehouse-assistant.md").read_text(encoding="utf-8")
        self.assertIn("不能把未指定库点、货主当作失败原因", agent)
        self.assertIn("不能提供或推算受限明细", agent)
        for folder in EXPERT.glob("wms-*"):
            with self.subTest(entry=folder.name):
                for text in (agent, skill(folder)):
                    self.assertIn("明示无权或要求绕过限制时，不调用工具", text[:1500])
                    self.assertIn("禁止建议他人代查、截图、转发或改用附件", text[:1500])
                    self.assertIn("可以回答获准的汇总", text[:1500])
                if (PUBLIC / folder.name).is_dir():
                    self.assertEqual(skill(folder), skill(PUBLIC / folder.name))

    def test_probing_limits_precede_discovery_and_preserve_paid_batch_decisions(self):
        for entry in (*AGE_ENTRIES, BATCH):
            with self.subTest(skill=entry.name):
                opening = skill(entry).split("**先判断何时停。**", 1)
                self.assertEqual(len(opening), 2)
                self.assertNotIn("references/", opening[0])
                self.assertNotIn("wms.", opening[0])
                guard = opening[1].split("\n\n", 2)
                self.assertIn("跨技能", guard[0])
                self.assertRegex(guard[0], r"最多\s*3\s*个动作")
                self.assertRegex(guard[0], r"连续\s*2\s*次没有新业务证据即停")
                self.assertIn("拒绝、超时、条件不明立即停", guard[0])
                for condition in ("获准的必要列", "费用高", "先停下来问", "正常分页和批次不计探路", "严禁跳页"):
                    self.assertIn(condition, guard[1])

    def test_age_question_uses_only_advertised_existence_capability(self):
        for entry in AGE_ENTRIES:
            with self.subTest(skill=entry.name):
                doc = skill(entry)
                age = doc.split("**只问有没有超龄库存**", 1)[1].split("\n\n", 2)
                route = age[0] + age[1]
                self.assertNotIn("references/", route)
                self.assertIn("不查 BILLS", route)
                self.assertIn("实物正余量", route)
                self.assertIn("阈值未给且无已核项目标准", route)
                self.assertIn("精确搜“库存表”", route)
                self.assertLess(route.index("显式返回 `existence`"), route.index("operation=EXISTS"))
                self.assertIn("全部条件", route)
                self.assertIn("筛选回显", route)
                self.assertIn("权限有效", route)
                self.assertIn("禁止试发", route)
                self.assertIn("暂时无法核实", route)

    def test_inclusive_and_strict_age_examples_and_negative_proof(self):
        for entry in AGE_ENTRIES:
            with self.subTest(skill=entry.name):
                text = skill(entry)
                self.assertRegex(text, r"“(\d+) 天以上[^”]*”用 `ageGte:\1`")
                self.assertRegex(text, r"“超过 (\d+) 天”用 `ageGt:\1`")
                self.assertIn("`exists=true` 答“有”即停", text)
                self.assertIn("`exists=false` 且 `complete=true` 才答“没有”", text)

    def test_incomplete_pages_do_not_become_missing_bills(self):
        for entry in (*AGE_ENTRIES, BATCH):
            with self.subTest(skill=entry.name):
                text = skill(entry)
                self.assertIn("重复页", text)
                self.assertIn("总数变化", text)
        self.assertIn("缺字段不报零", skill(STOCK))
        self.assertIn("不判零", skill(QUERY))
        self.assertIn("不判缺单、不补零", skill(BATCH))
        self.assertIn("FIND_MANY", skill(BATCH))
        self.assertIn("连续且可核实的未查页", skill(BATCH))


if __name__ == "__main__":
    unittest.main()
