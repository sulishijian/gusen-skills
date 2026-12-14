"""Only synthetic, consented counts enter these offline tests."""
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'experts' / 'guthon-warehouse-assistant'
SKILL = ROOT / "skills/wms-service-feedback"
SCRIPT = SKILL / "scripts/feedback.py"
process = runpy.run_path(str(SCRIPT))["process"]


def sample():
    reference = (SKILL / "references/review.md").read_text(encoding="utf-8")
    data = json.loads(reference.split("```json")[1].split("```")[0])
    return data["当前"], data["来源"]


class FeedbackTests(unittest.TestCase):
    def test_single_card_has_no_binding_or_metadata(self):
        current, source = sample()
        current["操作"] = current["权限"] = "单次反馈"
        source["总次数"] = 1
        source["分组"] = [{"意图": "查库存", "信号": ["未理解"], "次数": 1}]
        self.assertEqual(process(current, source), source["分组"][0])
        source["分组"][0]["次数"] = 2
        with self.assertRaises(ValueError):
            process(current, source)
        with self.assertRaises(ValueError):
            process(current, sample()[1])

    def test_overlap_does_not_double_count(self):
        result = process(*sample())
        self.assertEqual(result["总次数"], 5)
        self.assertEqual(list(result["意图频次"].items()), [("查库存", 3), ("提单核货", 2)])
        self.assertEqual(result["出现任一信号"], 2)
        self.assertEqual(result["信号次数"]["纠正"], 2)
        self.assertEqual(result["信号次数"]["重复查询"], 2)
        self.assertEqual(len(result["经验候选"]), 1)
        self.assertIn("未生效", result["经验候选"][0]["状态"])
        self.assertNotIn("绑定", str(result))

    def test_all_signals_and_affected_sort(self):
        current, source = sample()
        source["分组"][1]["信号"] = ["未理解", "查询失败", "能力缺口"]
        result = process(current, source)
        self.assertEqual(list(result["信号次数"].values()), [3, 2, 2, 3, 3])
        self.assertEqual(result["出现任一信号"], 5)
        self.assertEqual(result["经验候选"][0]["意图"], "查库存")

    def test_consent_and_permissions_are_separate(self):
        for changes in ({"已明确同意": False}, {"已明确同意": 1}, {"权限": "单次反馈"},
                        {"权限": "主管"}, {"操作": "自动发布"}, {"导出": True}):
            current, source = sample()
            current.update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                process(current, source)

    def test_mismatched_binding_rejected(self):
        for field in ("项目", "机构", "范围", "会话"):
            for bad in (2, True, "名字", 1.0):
                current, source = sample()
                source["绑定"][field] = bad
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    process(current, source)
        current, source = sample()
        source["权限"] = "维护统计"
        with self.assertRaises(ValueError):
            process(current, source)

    def test_rejects_raw_data_invalid_counts_and_signals(self):
        for change in ({"意图": "秘密编号"}, {"信号": ["秘密编号"]}, {"备注": "秘密编号"},
                       {"信号": ["纠正", "纠正"]}, {"信号": [[]]}, {"次数": True},
                       {"次数": 0}, {"次数": -1}, {"次数": 2.0}, {"次数": 1000001}):
            current, source = sample()
            source["分组"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError) as err:
                process(current, source)
            self.assertNotIn("秘密编号", str(err.exception))

    def test_insufficient_and_duplicate_counts(self):
        current, source = sample()
        for bad in ({"完整": False}, {"总次数": 4}, {"完整": 1}):
            with self.assertRaises(ValueError):
                process(current, dict(source, **bad))
        source["分组"][1].update(意图="提单核货", 信号=["重复查询", "纠正"])
        with self.assertRaises(ValueError):
            process(current, source)
        self.assertEqual(set(process(current, dict(source, 分组=[], 总次数=0))), {"状态"})

    def test_stdin_no_files_or_echo_on_rejection(self):
        current, source = sample()
        raw = json.dumps({"当前": current, "来源": source}, ensure_ascii=False)
        with tempfile.TemporaryDirectory() as tmp:
            def run(data):
                return subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT)],
                                      input=data, capture_output=True, cwd=tmp)
            self.assertEqual(json.loads(run(raw.encode()).stdout), process(current, source))
            for bad in (raw.replace('"当前":', '"当前":"secret","当前":').encode(),
                        b'{"secret":', b'secret' * 30000, b'\xff'):
                call = run(bad)
                self.assertNotEqual(call.returncode, 0)
                self.assertFalse(call.stdout)
                self.assertNotIn(b"secret", call.stderr)
                self.assertNotIn(b"Traceback", call.stderr)
            self.assertFalse(list(Path(tmp).iterdir()))


if __name__ == "__main__":
    unittest.main()
