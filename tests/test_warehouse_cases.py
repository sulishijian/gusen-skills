"""No customer data is used to test the fixed offline review vocabulary."""
import json
from pathlib import Path
import runpy
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'experts' / 'guthon-warehouse-assistant'
SCRIPTS = ROOT / "skills/wms-service-feedback/scripts"
base = runpy.run_path(str(SCRIPTS / "feedback.py"))
cases = runpy.run_path(str(SCRIPTS / "cases.py"))
infer, proposal = cases["infer"], cases["proposal"]


class CandidateTests(unittest.TestCase):
    def test_static_vocabulary_and_access_cases(self):
        self.assertEqual(list(cases["INTENTS"]), list(base["INTENTS"]))
        self.assertEqual(list(cases["SIGNALS"]), list(base["SIGNALS"]))
        for topic in base["INTENTS"]:
            row = proposal(topic, "无", [])
            for key in ("建议位置", "构造问法", "应答要点", "反例", "降权测试"):
                self.assertTrue(type(row[key]) is str and row[key].strip())
            self.assertIn("未生效", row["状态"])
            self.assertEqual(infer("问法", topic, "回答正确", "")["意图"], topic)

    def test_ambiguous_request_after_correction(self):
        result = infer("那票过了没？", "想知道货权有没有转到对方名下。", "它说单据审过了。", "先问我说的是审核还是过户。")
        self.assertEqual(result, {"意图": "业务追踪", "误判": "查单据", "信号": ["纠正"], "待核": False})
        for goal, reply, intent, actual in (
            ("同批提单核货", "做了客户对账", "提单核货", "客户对账"),
            ("对账", "查了配货", "客户对账", "提单核货"),
            ("单据审核状态", "查了货权", "查单据", "业务追踪"),
        ):
            item = infer("给我查一下", goal, reply, "")
            self.assertEqual((item["意图"], item["误判"], item["信号"]), (intent, actual, ["纠正"]))

    def test_colloquial_or_insufficient(self):
        for prompt, expected in [
            ("车到了怎么还提不出来", "业务诊断"), ("我今天还有啥没办完", "本人待办"),
            ("对不上的再帮我查哪笔动的", "客户对账"), ("热卷某钢还有不", "查库存"),
            ("凑一车够吗？", "提单核货"), ("司机催了能算超时吗", "风险提示"),
            ("这票过了没", "其他"), ("货权和配货都想查", "其他"),
        ]:
            r = infer(prompt, prompt, "结果不确定", "")
            self.assertEqual(r, {"意图": expected, "误判": "无", "信号": [], "待核": True})

    def test_uncertainty_does_not_count_as_error(self):
        for reply, advice in [
            ("没有权限查过户", ""), ("答复是先问我审核还是过户", ""),
            ("查了过户", "我改口了"), ("没有查错", ""), ("查询为空", ""),
            ("功能不支持", ""), ("只说车超时", ""), ("未授权", ""),
            ("暂时无法确认", ""), ("它没给出编号", ""),
        ]:
            r = infer("那票过了没", "查单据", reply, advice)
            self.assertEqual(r["信号"], [])
            self.assertTrue(r["待核"])
        self.assertEqual(infer("还有多少货", "查库存", "答对了", ""),
                         {"意图": "查库存", "误判": "无", "信号": [], "待核": False})

    def test_signal_combinations(self):
        for answer, expected in [
            ("没听懂", ["未理解"]), ("服务超时", ["查询失败"]),
            ("纠正了，又重复查询", ["纠正", "重复查询"]),
            ("已核实没有相关功能", ["能力缺口"]),
            ("查询失败，重复查询", ["重复查询", "查询失败"]),
        ]:
            self.assertEqual(infer("仓里有多少货", "查库存", answer, "")["信号"], expected)

    def test_no_user_text_or_invalid_labels_in_templates(self):
        result = infer("隐私样本", "查库存隐私样本", "查询失败隐私样本", "隐私样本")
        self.assertEqual(set(result), {"意图", "误判", "信号", "待核"})
        fixture = proposal(result["意图"], result["误判"], result["信号"])
        self.assertNotIn("隐私样本", json.dumps([result, fixture], ensure_ascii=False))
        for args in [("隐私样本", "无", []), ("查库存", "隐私样本", []),
                     ("查库存", "无", ["隐私样本"]), ("查库存", "无", ["纠正", "纠正"]),
                     ("查库存", "无", [True]), ("查库存", {}, []), ("查库存", "无", "纠正")]:
            with self.assertRaises(ValueError) as err:
                proposal(*args)
            self.assertNotIn("隐私样本", str(err.exception))
        for bad in (None, [], "隐私样本" * 300):
            with self.assertRaises(ValueError):
                infer(bad, "目标", "回复", "")
