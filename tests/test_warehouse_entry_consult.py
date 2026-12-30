"""Check the shipped order skill's routing and wire examples without invoking WMS."""

import json
from pathlib import Path
import re
import unittest


FLOW = (Path(__file__).resolve().parents[1] /
        "experts/guthon-warehouse-assistant/skills/wms-flow-entry")


def examples(page):
    text = page.read_text(encoding="utf-8")
    blocks = re.findall(r"```json\n(.*?)\n```", text, re.S)
    blocks += re.findall(r"`(\{[^`\n]*\})`", text)
    for block in blocks:
        yield json.loads(block)


class ConsultContract(unittest.TestCase):
    def test_advice_precedes_any_system_work(self):
        text = (FLOW / "SKILL.md").read_text(encoding="utf-8")
        advice, online = text.split("## 已明确要核实或办理", 1)
        self.assertNotIn("wms.", advice)
        for rule in ("不调用工具", "不建草稿", "不预检", "按一般咨询处理", "只读", "不借咨询还原"):
            self.assertIn(rule, advice)
        for rule in ("首次即停", "不改写参数重试", "不换工具", "不并行补发", "原回执"):
            self.assertIn(rule, online)

    def test_requests_are_single_encoded_strings_even_for_schema_and_preview(self):
        for name in ("flow.md", "dynamic.md"):
            with self.subTest(page=name):
                operations = set()
                for args in examples(FLOW / "references" / name):
                    self.assertNotIn("operation", args, "Bare operation may be passed as an object")
                    if "request" not in args:  # Local edits are not MCP requests.
                        continue
                    self.assertEqual(set(args), {"request"})
                    self.assertIsInstance(args["request"], str)
                    payload = json.loads(args["request"])
                    self.assertIsInstance(payload, dict)
                    self.assertNotIn("request", payload)
                    operation = payload["operation"]
                    operations.add(operation)
                    if operation == "orderSchema":
                        self.assertNotIn("confirm", payload)
                        self.assertNotIn("orderToken", payload)
                    if operation == "saveOrder":
                        self.assertEqual(payload["confirm"], "YES")
                        self.assertTrue(payload["orderToken"])
                self.assertTrue({"orderSchema", "saveOrder"} <= operations)
                if name == "flow.md":
                    self.assertTrue({"previewOrder", "orderStatus", "resolve"} <= operations)
                else:
                    self.assertIn("checkDraft", operations)


if __name__ == "__main__":
    unittest.main()
