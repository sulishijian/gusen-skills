"""Reconciliation regression tests with fictional records only."""
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'experts' / "guthon-warehouse-assistant"
SCRIPT = ROOT / "skills/wms-reconciliation/scripts/reconcile.py"
mod = runpy.run_path(str(SCRIPT))
reconcile = mod["reconcile"]
load_customer = mod["load_customer"]


def row(code, weight="1.2", unit="吨"):
    return {"钢卷号": code, "重量": weight, "重量单位": unit, "材质": "A",
            "数量": "1", "数量单位": "卷", "电话": "不应出现在结果中"}


def task(*items):
    s = dict(project="测试", org="一", account="甲", warehouse="A", owner="乙", asOf="月末", basis="库存")
    page = dict(status="ok", pageId="P", pageNo=1, pageSize=100, totalCount=len(items), rows=list(items))
    system = dict(tool="wms.queryReportByPage", pageId="P", access="DETAIL", status="OK",
                  complete=True, scope=s.copy(), pages=[page])
    return dict(scope=s, customerScope=s.copy(), system=system, keys=["钢卷号"], compare=["重量", "数量", "材质"])


class ReconciliationTests(unittest.TestCase):
    def test_mismatched_per_row_units_never_cancel(self):
        left = [row("A","1"), dict(row("B","2"), 数量单位="件")]
        right = [dict(row("A","2"), 数量单位="件"), row("B","1")]
        result = reconcile(task(*right), left)["汇总"]
        self.assertEqual(result["差异中另有待核"], 2)
        self.assertIn("有差异 2 行", result["核对结论"])
        self.assertIn("待核", result["核对结论"])
        self.assertNotIn("合计相同", result["核对结论"])

    def test_scope_columns_unknown_unit_and_outer_page_total(self):
        for name in ("warehouse", " 仓库 ", " warehouse_name ", "owner", "asOf", "货主名称 "):
            with self.subTest(name=name), self.assertRaises(ValueError):
                reconcile(task(row("A")), [dict(row("A"), **{name:"其他"})])
        for meta in (dict(totalCount=2), dict(coverage=dict(totalCount=2)), dict(totalCount=True)):
            job = task(row("A"))
            job["system"].update(meta)
            with self.assertRaises(ValueError):
                reconcile(job, [row("A")])
        for col in ("TEL_NUM","PLATE_NO","车号","签收人","can_export"):
            with self.assertRaises(ValueError):
                reconcile(dict(task(dict(row("A"), **{col:"文本"})), systemColumns={"材质":col}), [row("A")])
        for field, unit in (("数量", "未知"), ("金额", "不清楚")):
            a = dict(row("A"), 数量单位=unit, 金额="1", 币种=unit)
            self.assertIn("待核", reconcile(dict(task(a), compare=[field]), [a])["汇总"])

    def test_row_and_nested_veto_win_even_when_the_totals_match(self):
        for change in (dict(canViewDetail=False), dict(detailAllowed=1), dict(authorized=False),
                       dict(allowed=False), dict(denied=True), dict(hasMore=True), dict(summaryOnly=True),
                       dict(coverage={"complete":False}), dict(permissions={"canViewDetail":False}),
                       dict(coverage={"partial":True}), dict(role="另一个岗位"), dict(truncated=True)):
            for layer in range(4):
                job = task(row("002"))
                source = job["system"]
                page = source["pages"][0]
                [job, source, page, page["rows"][0]][layer].update(change)
                with self.subTest(change=change, layer=layer), self.assertRaises(ValueError):
                    reconcile(job, [row("002")])
        with tempfile.TemporaryDirectory() as d:
            job = task(dict(row("002"), permissions=dict(canExport=False)))
            job["system"]["exportAllowed"] = True
            target = Path(d) / "result.xlsx"
            with self.assertRaises(ValueError):
                reconcile(job, [row("002")], output=target)
            self.assertFalse(target.exists())

    def test_net_zero_is_not_a_match_and_scope_must_be_current(self):
        client = [row("001", "1000", "kg"), row("002", "2")]
        job = task(row("001", "2"), row("002", "1"))
        for item in (job["scope"], job["customerScope"], job["system"]["scope"]):
            item.update(member="m", department="D", role="R", epoch="1")
        result = reconcile(job, client)["汇总"]["核对结论"]
        self.assertIn("有差异 2 行", result)
        self.assertIn("重量合计相同", result)
        r = job["system"]["pages"][0]["rows"][0]
        r["重量"] = "1.95"
        self.assertIn("少 0.05 吨", reconcile(job, client)["汇总"]["核对结论"])
        r["数量"] = "1.5"
        self.assertIn("暂不报", reconcile(job, client)["汇总"]["核对结论"])
        r.update(epoch="0")
        with self.assertRaises(ValueError):
            reconcile(job, client)

    def test_explicit_detail_block(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "client.csv"
            path.write_text("库存表\n卷号,重量,重量单位\n0003,1200,公斤\n合计,1.2,吨\n", encoding="utf8")
            job = dict(task(row("0003")), compare=["重量"], headerRow=2, lastRow=3)
            with self.assertRaises(ValueError):
                load_customer(path, job)
            job["customerComplete"] = True
            self.assertEqual(reconcile(job, load_customer(path, job))["汇总"]["一致"], 1)
            job["lastRow"] = 9
            with self.assertRaises(ValueError):
                load_customer(path, job)

    def test_shift_handover_and_downgrade(self):
        client = [row("0017", "1200", "千克"), row("17", "2"), row("0088", "3")]
        job = task(row("0017"), row("17", "1.9"), row("0088", "1.5"), row("0088", "1.5"))
        job["compare"] = ["重量"]
        report = reconcile(job, client)
        self.assertEqual(report["汇总"]["一致"], 1)
        self.assertEqual([(r["钢卷号"], r["结论"]) for r in report["差异"]],
                         [("17", "有差异"), ("0088", "重复待核")])
        self.assertIn("-0.1 吨", report["差异"][0]["差异或待核原因"])
        self.assertIn("暂不合计", report["汇总"]["系统合计"])
        # The current restriction overrides the previously valid detail source.
        job["access"] = "SUMMARY"
        with self.assertRaisesRegex(ValueError, "仅获汇总权限") as error:
            reconcile(job, client)
        for secret in ("17", "0088", "0.1"):
            self.assertNotIn(secret, str(error.exception))

    def test_exact_identity_decimal_order_and_units(self):
        client = [row("001", "1200", "千克"), row("AB"), row("1"), row("Q")]
        job = task(row("1", "1.201"), row("001"), row("ab"), dict(row("Q"), 材质="B"))
        output = reconcile(job, client)
        self.assertEqual(output["汇总"]["一致"], 1)
        self.assertEqual([r["钢卷号"] for r in output["差异"]], ["AB", "1", "Q", "ab"])
        self.assertIn("+0.001 吨", output["差异"][1]["差异或待核原因"])
        self.assertEqual(output["差异"][2]["差异或待核原因"], "材质 A → B")
        self.assertNotIn("不应出现在结果中", str(output))

    def test_permission_source_and_scope(self):
        for change in ({"tool": "proxy.wms.queryReportByPage"}, {"complete": False},
                       {"status": "PARTIAL"}, {"access": "SUMMARY"}, {"access": "DENIED"}):
            job = task(row("秘密"))
            job["system"].update(change)
            with self.assertRaises(ValueError) as exc:
                reconcile(job, [row("001")])
            self.assertNotIn("秘密", str(exc.exception))
        for key in task()["scope"]:
            job = task(row("001"))
            job["customerScope"][key] = "不同"
            with self.assertRaises(ValueError):
                reconcile(job, [row("001")])
        with self.assertRaises(ValueError):
            reconcile(task(dict(row("001"), COMPANY_NAME="另一家")), [row("001")])

    def test_pagination_and_partial(self):
        for change in ({"pageNo": 2}, {"totalCount": 2}, {"pageId": "Q"}, {"hasMore": True},
                       {"status": "error"}, {"code": "PARTIAL"}, {"omittedColumns": ["重量"]}):
            job = task(row("001"))
            job["system"]["pages"][0].update(change)
            with self.assertRaises(ValueError):
                reconcile(job, [row("001")])

    def test_nested_access_and_scope(self):
        for level in ("job", "source", "page", "row"):
            for change in ({"org": "不同"}, {"account": "不同"}, {"warehouse": "不同"},
                           {"scope": dict(task()["scope"], asOf="昨天")}, {"access": "DENIED"},
                           {"access": "SUMMARY"}, {"status":"error"}, {"code":"403"}, {"code":403},
                           {"tool": "proxy.wms.queryReportByPage"},
                           {"success": False}, {"queryable": False}, {"partial": True}, {"complete": False}):
                job = task(row("隐私单号"))
                source = job["system"]
                page = source["pages"][0]
                target = {"job":job, "source": source, "page": page, "row": page["rows"][0]}[level]
                target.update(change)
                with self.subTest(level=level, change=change), self.assertRaises(ValueError) as error:
                    reconcile(job, [row("001")])
                self.assertNotIn("隐私单号", str(error.exception))
        with self.assertRaisesRegex(ValueError, "客户表"):
            reconcile(dict(task(row("001")), customerComplete=False), [row("001")])

    def test_no_export_on_conflicting_scope_or_negative_authorization(self):
        job = task(row("001"))
        source = job["system"]
        source["exportAllowed"] = True
        page = source["pages"][0]
        record = page["rows"][0]
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "差异.xlsx"
            for layer in (job, page, record):
                for field, value in (("pageId","其他"), ("exportAllowed", False), ("account", "其他"),
                                     ("code", "403"), ("status", "error"), ("complete",False),
                                     ("access","DENIED"), ("tool","other.query")):
                    original = layer.copy()
                    layer[field] = value
                    with self.subTest(field=field), self.assertRaises(ValueError):
                        reconcile(job, [row("A")], output=dest)
                    self.assertFalse(dest.exists())
                    layer.clear()
                    layer.update(original)
            del source["exportAllowed"]
            job["exportAllowed"] = True
            with self.assertRaises(ValueError):
                reconcile(job, [row("A")], output=dest)
            self.assertFalse(dest.exists())

    def test_sensitive_fields_are_never_mapped(self):
        for name in ("手机号", "客户电话", "证件号码", "ＭＯＢＩＬＥ", "CONTACT_NAME",
                     "e-mail", "P.h_O ne", "EMPLOYEE_NAME", "司机姓名", "车牌号", "account", "货主"):
            for mapping in ("systemColumns", "customerColumns"):
                for field in ("钢卷号", "材质", "重量单位"):
                    r = dict(row("S"), **{name: "隐私文本"})
                    job = task(r)
                    job[mapping] = {field: name}
                    with self.subTest(name=name, mapping=mapping, field=field), self.assertRaises(ValueError) as exc:
                        reconcile(job, [r])
                    self.assertNotIn("隐私文本", str(exc.exception))
        job = task(dict(row("A"), GOODS_CODEBILL="00012"))
        job["keys"] = ["码单号"]
        job["systemColumns"] = {"码单号": "GOODS_CODEBILL"}
        result = reconcile(job, [dict(row("A"), 入库码单号="00012")])
        self.assertEqual(result["汇总"]["一致"], 1)

    def test_duplicate_authorization_is_not_last_write_wins(self):
        with self.assertRaises(ValueError):
            json.loads('{"system":{"access":"DENIED","access":"DETAIL"}}', object_pairs_hook=mod["task_object"])

    def test_static_failure_reasons(self):
        cases = [("汇总", {"access": "SUMMARY"}), ("权限", {"access": "DENIED"}),
                 ("页码", {"pages": []}), ("覆盖", {"complete": False}),
                 ("不一致", {"org": "二"})]
        for reason, change in cases:
            job = task(row("001"))
            job["system"].update(change)
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                reconcile(job, [row("001")])

    def test_excel_daily_scope_and_export_veto(self):
        try:
            import openpyxl
        except ImportError:
            self.skipTest("openpyxl unavailable")
        with tempfile.TemporaryDirectory() as d:
            src, dest = Path(d) / "client.xlsx", Path(d) / "output.xlsx"
            config = Path(d) / "job.json"
            book = openpyxl.Workbook()
            sheet = book.active
            sheet.append(["钢卷号", "重量", "重量单位", "联系人"])
            for line in [[17, 1200, "公斤"], ["17", 3, "吨", "无关信息"], ["0003", 220, "kg"],
                         ["0088", 1500, "kg"], ["0088", 1200, "kg"]]:
                sheet.append(line)
            sheet["A2"].number_format = "0000"
            book.save(src)
            book.close()
            job = task(row("0088", "2.7"), row("17", "2900", "公斤"), row("0017"), row("0004"))
            job["compare"] = ["重量"]
            for scope in (job["scope"], job["system"]["scope"], job["customerScope"]):
                scope.update(account="敏感账号", asOf="2026-12-12日结")
            job["system"]["exportAllowed"] = True
            page = job["system"]["pages"][0]
            argv = [sys.executable, "-B", "-X", "utf8", SCRIPT, config, src, "--output", dest]
            for level in (page, page["rows"][0]):
                level["exportAllowed"] = False
                config.write_text(json.dumps(job))
                self.assertNotEqual(subprocess.run(argv, capture_output=True).returncode, 0)
                self.assertFalse(dest.exists())
                del level["exportAllowed"]
            config.write_text(json.dumps(job))
            subprocess.run(argv, capture_output=True, check=True)
            out = openpyxl.load_workbook(dest)
            summary = dict(out["核对汇总"].values)
            delta = list(out["差异与待核"].values)
            out.close()
            self.assertEqual([summary[k] for k in ("一致", "有差异", "仅客户表", "重复待核", "仅系统")],
                             [1, 1, 1, 2, 1])
            self.assertEqual([summary[k] for k in ("截点或期间", "仓库", "货主", "口径")],
                             ["2026-12-12日结", "A", "乙", "库存"])
            self.assertNotIn("敏感账号", str((summary, delta)))
            self.assertNotIn("无关信息", str((summary, delta)))
            self.assertEqual([r[3] for r in delta[1:]], ["17", "0003", "0088", "0088", "0004"])
            self.assertIn("-0.1 吨", delta[1][4])

    def test_omissions_and_page_identity(self):
        job = task(row("001"))
        page = job["system"]["pages"][0]
        page["omittedColumns"] = [{"name": "OTHER", "label": "提交"}]
        self.assertEqual(reconcile(job, [row("001")])["汇总"]["一致"], 1)
        for label in ["重量单位", "材质", "货主"]:
            page["omittedColumns"] = [{"name": "FIELD", "label": label}]
            with self.assertRaises(ValueError):
                reconcile(job, [row("001")])
        page["omittedColumns"] = []
        job["system"]["pages"] = [
            dict(page, pageNo=i, pageSize=1, totalCount=3, rows=[row(k)])
            for i, k in enumerate(("A", "B", "A"), 1)]
        with self.assertRaises(ValueError):
            reconcile(job, [row("A")])

    def test_ambiguity_and_missing(self):
        result = reconcile(task(row("A"), row("A"), row("B", unit="未知")), [row("A"), row("B")])
        self.assertEqual(result["汇总"]["重复待核"], 1)
        self.assertEqual(result["汇总"]["待核"], 1)
        self.assertNotIn("一致", result["汇总"])
        with self.assertRaises(ValueError):
            reconcile(task(row("B")), [row(None)])

    def test_csv_and_example(self):
        source = SCRIPT.parents[1] / "references/input.md"
        job = json.loads(source.read_text(encoding="utf-8").split("```json")[1].split("```")[0])
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "test.csv"
            path.write_text("客户码单,重量,重量单位,材质\n0017,1200,kg,Q235B\n", encoding="utf-8-sig")
            self.assertEqual(reconcile(job, load_customer(path, job))["汇总"]["一致"], 1)

    def test_spreadsheet_and_formulas(self):
        try:
            import openpyxl
        except ImportError:
            self.skipTest("openpyxl unavailable")
        with tempfile.TemporaryDirectory() as d:
            src, dest = Path(d) / "input.xlsx", Path(d) / "output.xlsx"
            book = openpyxl.Workbook()
            book.active.append(["钢卷号", "重量", "重量单位", "材质", "数量", "数量单位"])
            book.active.append([1, 2, "吨", "A", 1, "卷"])
            book.active["A2"].number_format = "000"
            book.save(src)
            job = task(row("001"), row("=1+1"))
            rows = load_customer(src, job)
            self.assertEqual(rows[0]["钢卷号"], "001")
            with self.assertRaises(ValueError):
                reconcile(job, rows, output=dest)
            self.assertFalse(dest.exists())
            approved = dict(job, system=dict(job["system"], exportAllowed=True))
            reconcile(approved, rows, output=dest)
            out = openpyxl.load_workbook(dest)
            self.assertEqual(out["差异与待核"]["D3"].value, "=1+1")
            self.assertEqual(out["差异与待核"]["D3"].data_type, "s")
            out.close()
            book.active["A2"].number_format = "General"
            book.save(src)
            with self.assertRaises(ValueError):
                reconcile(job, load_customer(src, job))
            book.active["A2"] = "001"
            book.save(src)
            config = Path(d) / "test.json"
            export = Path(d) / "permitted.xlsx"
            argv = [sys.executable, "-B", "-X", "utf8", SCRIPT, config, src, "--output", export]
            config.write_text(json.dumps(job))
            denied = subprocess.run(argv, capture_output=True)
            self.assertNotEqual(denied.returncode, 0)
            self.assertFalse(export.exists())
            job["system"]["exportAllowed"] = True
            config.write_text(json.dumps(job))
            subprocess.run(argv, check=True, capture_output=True)
            self.assertTrue(export.exists())
            book.active["B2"] = "=1+1"
            book.save(src)
            with self.assertRaises(ValueError):
                load_customer(src, job)


if __name__ == "__main__":
    unittest.main()
