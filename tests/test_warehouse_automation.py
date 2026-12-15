"""Run the feedback pipeline on synthetic labels and in-memory fixtures only."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / 'experts' / 'guthon-warehouse-assistant'
SCRIPT = ROOT / "skills/wms-service-feedback/scripts/automation.py"
with patch.object(sys, "path", [str(SCRIPT.parent), *sys.path]), patch.dict(sys.modules):
    for name in ("cases", "feedback", "read_form"):
        sys.modules.pop(name, None)
    api = runpy.run_path(str(SCRIPT))
run = api["run"]
CARD = {"意图": "业务追踪", "误判": "查单据", "信号": ["重复查询", "纠正"], "说法": "那票过了没"}


def context(*rights):
    return dict(code="OK", protocol="GXC1", rights=list(rights), topics=list(api["INTENTS"]),
                scopeToken="a" * 64)


def preview(card=None):
    return run({"操作": "预览", "当前": context("SUBMIT"), "卡片": deepcopy(CARD if card is None else card)})


def confirm(draft, consent=True, **changes):
    s = context("SUBMIT")
    s.update(changes)
    return run({"操作": "确认", "当前": s, "预览": draft, "本次明确同意": consent})


def row(i=0, **changes):
    data = dict(TOPIC=list(api["INTENTS"])[i // 16], MISTAKEN="无", SIGNAL_BITS="00000",
                CASE_CODE=f"Q{i % 16:02d}", FB_STATUS="PENDING", SAMPLE_COUNT=1)
    return dict(data, **changes)


def pages(rows):
    return [dict(code="OK", mode="REPORT", scopeToken="a" * 64,
                 items=rows[start:start + 100], totalCount=len(rows), pageNo=start // 100 + 1,
                 pageSize=100) for start in range(0, max(1, len(rows)), 100)]


def report(parts, *rights):
    return run({"操作": "汇总", "当前": context(*(rights or ("REPORT",))), "分页": parts})


class AutomationTests(unittest.TestCase):
    def test_strict_types_and_unique_roles(self):
        with self.assertRaises(ValueError):
            confirm(preview(), rights=["SUBMIT", "SUBMIT"])
        with self.assertRaises(ValueError):
            preview(dict(CARD, 误判=[]))
        with self.assertRaises(ValueError):
            report([dict(pages([])[0], pageSize=100.0)])

    def test_preview_confirm_and_retry(self):
        draft = preview()
        self.assertEqual(set(draft), {"卡片", "requestId", "核对码"})
        self.assertNotIn("a"*64, str(draft))
        self.assertNotEqual(draft["requestId"], preview()["requestId"])
        self.assertEqual(draft["卡片"]["信号"], ["纠正", "重复查询"])
        body = confirm(draft)
        self.assertEqual(body, {"mode": "SUBMIT", "scopeToken": "a"*64, "requestId": draft["requestId"],
                                "topic": "业务追踪", "mistaken": "查单据", "signals": "01100",
                                "caseCode": "Q01", "confirm": "YES"})
        self.assertEqual(confirm(draft), body)
        self.assertEqual(api["decode"](row(TOPIC=body["topic"], MISTAKEN=body["mistaken"],
                                           SIGNAL_BITS=body["signals"], CASE_CODE=body["caseCode"])),
                         draft["卡片"])

    def test_permission_is_not_consent(self):
        draft = preview()
        for consent in (None, 0, False, 1, "YES", "true", []):
            with self.subTest(consent=consent), self.assertRaises(ValueError):
                confirm(draft, consent)
        for rights in ([], ["REPORT"], ["MAINTAIN", "BUSINESS"], ["SUBMIT", "ADMIN"], "SUBMIT"):
            with self.subTest(rights=rights), self.assertRaises(ValueError):
                run({"操作": "预览", "当前": dict(context(), rights=rights), "卡片": CARD})
        for other in ("SUBMIT", "BUSINESS", "MAINTAIN"):
            with self.assertRaises(ValueError):
                report(pages([]), other)

    def test_scope_role_and_protocol_rechecked_on_submit(self):
        draft = preview()
        for change in ({"rights": ["REPORT"]}, {"code": "DENIED"}, {"protocol": "GXC2"},
                       {"scopeToken": "b"*64}, {"scopeToken": "g"*64}, {"scopeToken": "a"*63},
                       {"topics": list(reversed(list(api["INTENTS"])))}, {"raw": "untouched"}):
            with self.subTest(change=list(change)), self.assertRaises(ValueError):
                confirm(draft, **change)
        for edit in ({"requestId": preview()["requestId"]}, {"核对码": "0"*64},
                     {"卡片": dict(CARD, 说法="这卷去哪了")}, {"备注": "untouched"}):
            with self.assertRaises(ValueError):
                confirm(dict(draft, **edit))

    def test_extra_fields_and_disallowed_actions(self):
        for change in ({"意图": "未登记"}, {"误判": "业务追踪"}, {"信号": ["重复查询"]},
                       {"误判": "未登记"}, {"说法": "用户填写的非标文本"}, {"客户": "私密字段"},
                       {"信号": ["纠正", "纠正"]}, {"信号": ["纠正", "错误"]}):
            with self.subTest(field=list(change)), self.assertRaises(ValueError):
                preview(dict(CARD, **change))
        for action in ("发布", "自动审批", "导出", "确认并写库"):
            with self.assertRaises(ValueError):
                run({"操作": action, "当前": context("MAINTAIN")})
        with self.assertRaises(ValueError):
            run({"操作": "预览", "当前": context("SUBMIT"), "卡片": CARD, "本次明确同意": True})

    def test_classification_requires_prior_approval_and_never_echoes(self):
        job = {"操作": "初筛", "文件": "not-opened.xlsx", "已核实本次授权": True}
        synthetic = [(10, "脱敏标识那票过了没", "看过户", "只说单据审过了", ""),
                     (11, "司机一直催，帮我对一下", "脱敏标识", "不清楚", "待确认")]
        calls = []
        with patch.dict(run.__globals__, {"read_form": lambda path: calls.append(path) or synthetic}):
            for unauthorized in (False, None, 1, "YES"):
                with self.assertRaises(ValueError):
                    run(dict(job, 已核实本次授权=unauthorized))
            self.assertEqual(calls, [])
            result = run(job)
        self.assertEqual(calls, ["not-opened.xlsx"])
        self.assertNotIn("脱敏标识", str(result))
        self.assertNotIn("not-opened.xlsx", str(result))
        self.assertIn("未入库", result["状态"])
        known, uncertain = result["候选"]
        self.assertEqual(known["说法"], "那票过了没")
        self.assertIn("复测建议", known)
        self.assertTrue(uncertain["待核"])
        self.assertEqual(uncertain["说法"], "未分类说法")
        self.assertNotIn("复测建议", uncertain)

    def test_multi_page_grouping_and_overlapping_signals(self):
        rows = [row(i) for i in range(100)]
        rows[0].update(SIGNAL_BITS="01100", SAMPLE_COUNT=3)
        rows.append(dict(rows[0], FB_STATUS="VERIFIED", SAMPLE_COUNT=2))
        rows.append(dict(rows[0], FB_STATUS="ACCEPTED", SAMPLE_COUNT=1))
        result = report(pages(rows))
        self.assertEqual(result["反馈次数"], 105)
        self.assertEqual(result["有问题的次数"], 6)
        self.assertEqual(result["按阶段"], {"PENDING": 102, "VERIFIED": 2, "ACCEPTED": 1})
        self.assertEqual(len(result["复测清单"]), 100)
        self.assertEqual(result["复测清单"][0]["次数"], 6)
        self.assertEqual(result["复测清单"][0]["信号"], ["纠正", "重复查询"])
        self.assertNotIn("a"*64, str(result))
        self.assertNotIn("scopeToken", str(result))
        self.assertEqual(report(pages([]))["反馈次数"], 0)
        self.assertEqual(report(pages(rows[:100]))["反馈次数"], 102)

    def test_duplicate_missing_reordered_and_mixed_pages(self):
        pair = pages([row(i) for i in range(101)])
        for broken in ([], pair[:1], pair[::-1], pair + pair[1:], pages([row(), row()])):
            with self.assertRaises(ValueError):
                report(broken)
        for patch2 in ({"totalCount": 102}, {"items": []}, {"items": [row()]}, {"pageNo": True},
                       {"pageSize": 99}, {"scopeToken": "b"*64}, {"code": "DENIED"},
                       {"mode": "SUBMIT"}, {"extra": "secret"}):
            with self.subTest(edit=list(patch2)), self.assertRaises(ValueError):
                report([pair[0], dict(pair[1], **patch2)])

    def test_bad_aggregates_are_not_silently_dropped(self):
        for edit in ({"SAMPLE_COUNT": True}, {"SAMPLE_COUNT": 0}, {"SAMPLE_COUNT": 1.5},
                     {"FB_STATUS": "REJECTED"}, {"FB_STATUS": "WITHDRAWN"}, {"OWNER": "secret"},
                     {"SIGNAL_BITS": "01200"}, {"SIGNAL_BITS": "00"}, {"SIGNAL_BITS": 1},
                     {"CASE_CODE": "Q16"}, {"CASE_CODE": "Q9"}, {"MISTAKEN": "查单据"}):
            with self.subTest(field=list(edit)), self.assertRaises(ValueError):
                report(pages([row(), row(1, **edit)]))
        with self.assertRaises(ValueError):
            report(pages([row(SAMPLE_COUNT=api["LIMIT"]), row(1)]))

    def test_cli_demo_and_refused_payloads(self):
        def send(body=b"", *args):
            return subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT), *args],
                                  input=body, capture_output=True, timeout=15)
        trial = send(b"", "--demo")
        self.assertEqual(trial.returncode, 0)
        self.assertEqual(json.loads(trial.stdout), api["demo"]())
        self.assertEqual(api["demo"]()["结果"]["有问题的次数"], 1)
        for body in (b"secret", b"\xff", b'{"secret":1,"secret":2}', b"secret" * 350000):
            result = send(body)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(result.stdout)
            self.assertNotIn(b"secret", result.stderr)
            self.assertNotIn(b"Traceback", result.stderr)
