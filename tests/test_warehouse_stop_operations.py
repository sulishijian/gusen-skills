"""Offline checks for conflicting retry instructions and actual table read counts."""
import json
from pathlib import Path
import re
import runpy
import sys
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1] / "skills/wms"


def read(skill, page="SKILL.md"):
    return (ROOT / ("wms-" + skill) / page).read_text("utf-8")


class StopOperations(unittest.TestCase):
    def test_old_retry_exceptions_cannot_override_entry_policy(self):
        for name in ("flow-entry", "bill-action", "ocr-order-entry", "document-ocr", "oxr",
                     "somark", "person-profile", "inbound-checklist", "table-query"):
            with self.subTest(name=name):
                entry = read(name)
                self.assertRegex(entry, r"跨技能[^。]*最多\s*3\s*个动作")
                self.assertRegex(entry, r"连续\s*2\s*次没有新业务证据即停")
                for doc in (ROOT / ("wms-" + name)).rglob("*.md"):
                    self.assertNotRegex(doc.read_text("utf-8"), r"重试一次|重查一次|修正一次|延长间隔")

    def test_polling_reuses_one_task_and_limits_are_consistent(self):
        for provider in ("oxr", "somark"):
            payload, = re.findall(r"`(\{[^\n`]+\})`", read(provider))
            self.assertEqual(set(json.loads(payload)), {"taskId"})
        for rules in (read("oxr"), read("somark"), read("document-ocr", "references/tools.md")):
            self.assertRegex(rules, r"每轮跨技能最多 3 次，连续 2 次进度不变即停")
            self.assertIn("仅问进度只查一次", rules)

    def test_privilege_check_precedes_file_and_bad_rows_do_not_trigger_rescan(self):
        folder = ROOT / "wms-table-query/scripts"
        with patch.object(sys, "path", [str(folder), *sys.path]), patch.dict(sys.modules):
            run = runpy.run_path(str(folder / "table_query.py"))["run"]
            reader = Mock(return_value="本单号,重量\n0001,1,2".encode())
            with patch.dict(run.__globals__, read_local_bytes=reader):
                task = {"access": {"basis": "employee_table", "wholeTable": True, "allowed": ["stats"]},
                        "source": {"path": "example.csv"},
                        "options": {"action": "lookup", "codes": ["0001"]}}
                with self.assertRaises(ValueError):
                    run(task)
                reader.assert_not_called()
                task["access"]["allowed"] = ["lookup"]
                with self.assertRaises(ValueError):
                    run(task)
                reader.assert_called_once_with("example.csv")
