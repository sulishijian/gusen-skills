"""Read planning is deterministic given verified, fictional facts."""
import json
import runpy
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "experts" / "guthon-warehouse-assistant"
SK = ROOT / "skills" / "wms-work-planning"
api = runpy.run_path(str(SK / "scripts" / "plan_work.py"))
plan = api["plan"]


def sample(*goals):
    request = json.loads((SK / "references" / "plan.md").read_text(encoding="utf8").split("```json")[1].split("```")[0])
    if goals:
        request["goals"] = list(goals)
    return request


def fact(status="待查", signal="", access="明细"):
    return dict(status=status, signal=signal, access=access)


class WorkPlanTests(unittest.TestCase):
    def test_stale_role_and_one_direct_personal_goal(self):
        job = sample("我还有啥")
        for scope in (job["scope"], job["snapshot"]["scope"]):
            scope["role"] = "审核"
        job["snapshot"].update(role="主管", tasks={"积压":fact(), "在途":fact()})
        with self.assertRaises(ValueError):
            plan(job)
        job["goals"] = ["待我审核"]
        job["snapshot"].update(role="审核", tasks={"待我审核":dict(fact("已核",access="本人待办汇总"),
                                                                counts=dict(total=3, unit="张"))})
        self.assertEqual(plan(job)["本人答复"], "你待审 3 张。")

    def test_only_mine_even_when_supervisor_can_see_all(self):
        job = sample("本人待办")
        job["brief"] = False
        tasks = {"积压":fact(), "待收":fact(), "待我审核":fact("已核", access="汇总")}
        job["snapshot"].update(role="主管", access="明细", tasks=tasks)
        result = plan(job)
        self.assertFalse(result["下一批"] or result["已核"] or result["建议"])
        self.assertEqual(result["待办提示"], "暂时无法核实你的待办。")
        tasks.update(待我审核=dict(fact("已核", access="本人待办汇总"), counts=dict(total=4, unit="张")),
                     待发=fact(access="本人待办汇总"))
        self.assertEqual(plan(job)["本人答复"], "你待审 4 张。")
        self.assertEqual(list(plan(job)["下一批"]), ["待发"])
        job["goals"].append("待发")
        self.assertNotIn("本人答复", plan(job))
        job["goals"].append("积压")
        with self.assertRaises(ValueError):
            plan(job)

    def test_assignment_context_changes_invalidate_snapshot(self):
        for key in api["CONTEXT"]:
            job = sample("库存")
            job["scope"][key] = "当前"
            job["snapshot"]["scope"][key] = "旧"
            with self.assertRaises(ValueError):
                plan(job)

    def test_example_is_runnable_and_uses_registered_skills(self):
        result = plan(sample())
        self.assertEqual(list(result["下一批"]), ["追溯", "发货"])
        self.assertEqual(result["停止或待核"], {"实提": "受限"})
        self.assertFalse(result["建议"])
        for skill in api["SKILL"].values():
            self.assertTrue((ROOT / "skills" / skill / "SKILL.md").is_file())

    def test_advice_is_opt_in_without_changing_planned_reads(self):
        job = sample()
        self.assertIs(job.pop("brief"), True)
        default = plan(job)
        self.assertFalse(default["建议"])
        self.assertNotIn("brief", job)
        self.assertEqual(default, plan(dict(job, brief=True)))
        expanded = plan(dict(job, brief=False))
        self.assertEqual(expanded.pop("建议"), ["查看锁定来源"])
        default.pop("建议")
        self.assertEqual(default, expanded)
        for bad in (None, 0, 1, "false", []):
            with self.assertRaises(ValueError):
                plan(dict(job, brief=bad))
        for key in job:
            with self.assertRaises(ValueError):
                plan({k: v for k, v in job.items() if k != key})
        with self.assertRaises(ValueError):
            plan(dict(job, extra=True))

    def test_only_assigned_summary_hides_other_visible_counts(self):
        job = sample("我还有啥", "我经办", "积压", "预警", "经营汇总", "状态")
        tasks = {k: fact("已核", access="汇总") for k in job["goals"][1:]}
        tasks["待我审核"] = fact("已核", access="本人待办汇总")
        job["snapshot"].update(role="审核", access="本人待办汇总", tasks=tasks)
        out = plan(job)
        self.assertEqual(out["已核"], ["待我审核"])
        self.assertFalse(out["下一批"] or out["建议"])
        self.assertEqual(set(out["停止或待核"]), set(job["goals"][1:]))

    def test_personal_reply_uses_only_authorized_counts(self):
        job = sample("我还有啥", "积压", "我经办")
        row = dict(fact("已核", access="本人待办汇总"), counts=dict(total=4, reminded=1, unit="张"))
        tasks = {"待我审核": row, "积压": fact("已核", access="汇总"), "我经办": fact(access="明细")}
        job["snapshot"].update(role="审核", access="本人待办汇总", tasks=tasks)
        self.assertEqual(plan(job)["本人答复"], "你待审 4 张，其中 1 张已进入提醒范围。")
        row["counts"]["reminded"] = 0
        self.assertEqual(plan(job)["本人答复"], "你待审 4 张，其中 0 张已进入提醒范围。")
        del row["counts"]["reminded"]
        self.assertEqual(plan(job)["本人答复"], "你待审 4 张。")
        job["exclude"].append("待我审核")
        self.assertNotIn("本人答复", plan(job))
        job["snapshot"]["access"] = "拒绝"
        self.assertNotIn("本人答复", plan(job))

    def test_multiple_personal_results_are_one_line_per_task(self):
        job = sample("我还有啥", "积压", "我经办", "待收")
        job["brief"] = False
        tasks = {"待收": dict(fact("已核", access="本人待办汇总"), counts=dict(total=0, unit="单")),
                 "待发": dict(fact("已核", access="本人待办汇总"), counts=dict(total=2, unit="批")),
                 "待上架": fact("受限", access="拒绝"),
                 "积压": fact("已核", access="汇总")}
        job["snapshot"].update(role="仓管", access="本人待办汇总", tasks=tasks)
        result = plan(job)
        self.assertEqual(result["本人答复"], "你待收 0 单。\n你待发 2 批。")
        self.assertFalse(result["建议"])
        job["exclude"].append("待收")
        self.assertEqual(plan(job)["本人答复"], "你待发 2 批。")

    def test_no_unapproved_or_invalid_count_in_personal_reply(self):
        for extra in ({"reminded": 4}, {"total": True}, {"unit": "张（附带其他数据）"}, {"history": 12}):
            job = sample("我还有啥")
            row = dict(fact("已核", access="本人待办汇总"), counts={"total": 2, "unit": "张", **extra})
            job["snapshot"].update(role="审核", access="本人待办汇总", tasks={"待我审核": row})
            with self.assertRaises(ValueError):
                plan(job)
        for k, access, status in (("待我审核", "汇总", "已核"), ("积压", "本人待办汇总", "已核"),
                                  ("待我审核", "本人待办汇总", "待查"), ("待我审核", "拒绝", "已核")):
            row = dict(fact(status, access=access), counts={"total": 3, "unit": "张"})
            job["snapshot"]["tasks"] = {k: row}
            with self.assertRaises(ValueError):
                plan(job)

    def test_personal_requires_assignment_not_general_summary(self):
        job = sample("我还有啥", "我经办")
        for access in ("汇总", "明细", "拒绝"):
            tasks = {"待我审核": fact(access=access), "我经办": fact(access="本人待办汇总")}
            job["snapshot"].update(role="审核", access="本人待办汇总", tasks=tasks)
            out = plan(job)
            self.assertFalse(out["下一批"] or out["已核"] or out["建议"])

    def test_distinct_role_assignment_not_authorization(self):
        for role, tasks in api["ROLES"].items():
            job = sample("我还有啥")
            job["snapshot"].update(role=role, tasks={})
            self.assertFalse(plan(job)["下一批"])
            self.assertEqual(list(plan(job)["停止或待核"]), tasks)
            job["snapshot"]["tasks"] = {k:fact() for k in tasks}
            self.assertEqual(list(plan(job)["下一批"]), tasks)
        self.assertEqual(len(plan(sample("我还有啥"))["追问"]), 1)

    def test_stale_snapshot_rejected_before_advice(self):
        for key in api["SCOPE"]:
            job = sample()
            job["scope"][key] = "other"
            with self.assertRaises(ValueError):
                plan(job)

    def test_denied_and_summary_never_suggest_detail(self):
        for access in ("拒绝", "汇总"):
            job = sample("库存", "差异追踪")
            job["brief"] = False
            job["snapshot"]["access"] = access
            result = plan(job)
            for k in ("建议", "已核", "下一批"):
                self.assertFalse(result[k])
        job["snapshot"]["tasks"]["库存"] = fact("已核", "有锁定", "汇总")
        self.assertEqual(plan(job)["已核"], ["库存"])
        self.assertFalse(plan(job)["建议"])

    def test_partial_and_refused_branches_never_trigger_dependent_reads(self):
        for status in ("查空", "不完整", "未接入", "受限"):
            job = sample("开不了", "差异追踪", "趋势")
            job["brief"] = False
            job["snapshot"]["tasks"].update(定位=fact(status), 状态=fact(), 对账=fact(status,"有差异"), 趋势=fact())
            self.assertEqual(list(plan(job)["下一批"]), ["趋势"])
            self.assertFalse(plan(job)["建议"])

    def test_reuse_cancel_and_optional_followup(self):
        job = sample("差异追踪", "对账", "差异追踪", "库存")
        job["brief"] = False
        job["exclude"] = ["锁定"]
        result = plan(job)
        self.assertEqual(list(result["下一批"]), ["追溯"])
        self.assertFalse(result["建议"])
        job.update(brief=True, exclude=[])
        self.assertFalse(plan(job)["建议"])
        job["snapshot"]["tasks"]["对账"] = fact("已核")
        self.assertFalse(plan(job)["下一批"])

    def test_disambiguate_first_do_not_guess_gate_or_retry(self):
        job = sample("车等货", "车出门")
        tasks = job["snapshot"]["tasks"]
        tasks.update(定位=fact(), 排队=fact(), 出门=fact())
        self.assertEqual(list(plan(job)["下一批"]), ["定位"])
        tasks["定位"] = fact("已核")
        self.assertEqual(list(plan(job)["下一批"]), ["排队", "发货"])
        self.assertNotIn("出门", plan(job)["停止或待核"])

    def test_no_downstream_reads_when_pickup_hidden(self):
        job = sample("车等货", "趋势")
        job["snapshot"]["tasks"].update(定位=fact("已核"), 排队=fact(), 提单=fact("受限"), 趋势=fact())
        self.assertEqual(list(plan(job)["下一批"]), ["排队", "趋势"])

    def test_diagnosis_does_not_release_or_attribute_a_shortage(self):
        job = sample("缺货查因")
        job["brief"] = False
        tasks = job["snapshot"]["tasks"]
        tasks["配货"] = fact("已核", "缺货")
        tasks["锁定"] = fact(access="拒绝")
        self.assertFalse(plan(job)["下一批"])
        self.assertFalse(plan(job)["建议"])
        tasks["锁定"] = fact()
        self.assertEqual(plan(job)["下一批"], {"锁定":"wms-report-query"})
        self.assertFalse(plan(job)["建议"])
        tasks["配货"] = fact("已核")
        self.assertFalse(plan(job)["下一批"])

    def test_recommendations_are_read_only_authorized_and_bounded(self):
        job = sample("库存", "对账", "提单")
        job["brief"] = False
        job["snapshot"]["tasks"].update(提单=fact("已核", "临期未提"), 预警=fact())
        self.assertEqual(plan(job)["建议"], ["查看锁定来源", "从差异行查最近一次变动"])
        job["snapshot"]["tasks"]["锁定"] = fact("未接入")
        self.assertEqual(plan(job)["建议"], ["从差异行查最近一次变动", "核对到期前还没提的数量"])
        job["snapshot"]["tasks"]["追溯"] = fact(access="汇总")
        self.assertEqual(len(plan(job)["建议"]), 1)

    def test_bad_input_and_write_requests(self):
        for name in ("saveOrder", "审核", "发送", "导出"):
            with self.assertRaises(ValueError):
                plan(sample(name))
        job = sample()
        job["snapshot"]["tasks"]["库存"]["denied"] = True
        with self.assertRaises(ValueError):
            plan(job)
        with self.assertRaises(ValueError):
            json.loads('{"access":false,"access":true}',object_pairs_hook=api["unique"])
