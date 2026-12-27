"""Behavioral checks for the offline trace assembler, with fictitious records."""
import json
import runpy
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'experts' / 'guthon-warehouse-assistant'
trace = runpy.run_path(str(ROOT / "skills/wms-business-review/scripts/trace_chain.py"))["trace"]


def event(kind, number, day, *parents, key="卷号", value="001", warehouse="东"):
    return {"id": [warehouse, kind, number, "01"], "keys": {key: value},
            "at": f"2026-11-{day:02d}", "status": "已核",
            "parents": [{"id": e["id"], "by": reason} for e, reason in parents]}


def source(*rows, warehouse="东", access="detail"):
    return {"scope": dict(project="甲", account="乙", org="丙", warehouse=warehouse),
            "name": "授权流水", "access": access, "basis": "业务日期", "complete": True, "rows": list(rows)}


def request(*sources):
    return {"scope": source()["scope"], "start": {"field": "单号", "value": "001"}, "sources": list(sources)}


class TraceTests(unittest.TestCase):
    def test_repeated_event_cannot_restore_hidden_columns_or_links(self):
        for mask in ("单号", "行号", "来源行"):
            restricted = dict(self.transfer, hiddenFields=[mask])
            for pair in ((restricted, self.transfer), (self.transfer, restricted)):
                result = trace(request(source(self.inbound, *pair)))
                self.assertEqual(len(result["时间线"]), 1)
                self.assertFalse(result["关联"])

    def test_empty_hidden_source_and_partial_parent(self):
        data = request(dict(source(), hiddenFields=["卷号"]))
        data["start"]["field"] = "卷号"
        self.assertEqual(trace(data)["结果"], "未核实")
        up = dict(self.transfer, hiddenFields=["来源行"], complete=False)
        down = dict(self.inbound, links=[dict(by="来源行", type="过户", bill="转", match=["卷号"])])
        self.assertFalse(trace(request(source(up, down)))["关联"])

    def test_masked_fields_not_used_as_private_or_ordinary_keys(self):
        entry = dict(self.inbound, facts={"重量": "秘密重量", "金额": "秘密金额"}, status="秘密状态")
        src = dict(source(entry), pageId="p", permittedFacts=["金额"])
        newer = dict(source(), pageId="p", name="新名", permissions={"hiddenFields": ["卷号", "重量", "状态", "金额"]})
        plan = request(src, newer)
        self.assertNotIn("秘密", str(trace(plan)))
        plan["start"]["field"] = "卷号"
        self.assertEqual(trace(plan)["结果"], "未核实")
        for change in (dict(permissions=dict(visibleFields=[])), dict(canViewHeader=False),
                       dict(scopeVerified=False), dict(hiddenFields=["单号"])):
            self.assertNotIn("001", str(trace(request(src, dict(newer, **change)))))

    def test_hidden_reference_blocks_traversal(self):
        self.transfer["permissions"] = {"hiddenFields": ["来源行"]}
        result = trace(request(source(self.inbound, self.transfer)))
        self.assertEqual(len(result["时间线"]), 1)
        self.assertIn("来源关系待核", result["覆盖提示"])

    def test_nested_access_is_not_weaker_than_top_level(self):
        for meta in (dict(permissions=dict(canViewDetail=False)), dict(coverage=dict(denied=True)),
                     dict(pagination=dict(allowed=False)), dict(verified=False)):
            result = trace(request(dict(source(self.inbound), **meta)))
            self.assertNotIn("001", str(result))
        self.inbound["permissions"] = dict(access="summary")
        with self.assertRaises(ValueError):
            trace(self.data)

    def setUp(self):
        self.inbound = event("入库", "001", 1)
        self.transfer = event("过户", "转", 2, (self.inbound, "原始入库行"))
        self.lock = event("提单锁定", "锁", 3, (self.transfer, "库存行"))
        self.undo = event("冲销", "冲", 5, (self.lock, "冲销原行"))
        self.undo["status"] = "已冲销"
        self.other = event("库内调整", "调", 4, (self.inbound, "拆并行"))
        self.data = request(source(self.undo, self.other, self.lock, self.inbound, self.transfer, self.lock))

    def test_branches_reverse_and_reversal(self):
        r = trace(self.data)
        self.assertEqual([e["标识"][2] for e in r["时间线"]], ["001", "转", "锁", "调", "冲"])
        self.assertEqual(len(r["关联"]), 4)
        self.assertEqual(r["时间线"][-1]["状态"], "已冲销")
        self.data["start"]["value"] = "锁"
        self.assertEqual([e["标识"][2] for e in trace(self.data)["时间线"]], ["001", "转", "锁", "冲"])

    def test_disambiguate_and_preserve_zero(self):
        self.data["start"] = {"field": "卷号", "value": "1"}
        self.assertEqual(trace(self.data)["时间线"], [])
        self.data["start"]["value"] = "001"
        self.assertEqual(trace(self.data)["结果"], "起点待选")
        self.data["start"]["select"] = self.transfer["id"]
        self.assertEqual(len(trace(self.data)["时间线"]), 4)
        collision = request(source(self.inbound, event("出库", "001", 1)))
        self.assertEqual(trace(collision)["结果"], "起点待选")

    def test_no_traversal_via_denied_or_missing_row(self):
        for access in ["denied", "summary", "failed", "unavailable"]:
            middle = event("保密", "秘密单", 1, (self.inbound, "上级行"))
            data = request(source(self.inbound, event("发货", "发", 3, (middle, "提单行"))),
                           dict(source(middle, access=access), name="保密来源"))
            data["start"]["value"] = "发"
            result = trace(data)
            self.assertNotIn("秘密", json.dumps(result, ensure_ascii=False))
            self.assertEqual(len(result["时间线"]), 1)
            self.assertIn("上游未核实", result["覆盖提示"])

    def test_header_does_not_leak_detail(self):
        header = dict(id=["东", "入库", "001"], keys={"卷号": "秘密"}, facts={"货主": "秘密"})
        result = trace(request(source(header, access="header")))
        self.assertNotIn("秘密", json.dumps(result, ensure_ascii=False))
        self.assertEqual(len(result["时间线"]), 1)
        self.assertIn("仅单头", result["覆盖提示"])

    def test_renamed_page_revocation_blocks_title_only_cache(self):
        cache = source(dict(self.inbound, status="秘密状态"))
        bridge = dict(source(), pageId="P")
        for access in ("denied", "summary", "header"):
            fresh = dict(source(access=access), name="新流水", pageId="P")
            for sources in ((cache, bridge, fresh), (fresh, bridge, cache)):
                result = trace(request(*sources))
                self.assertEqual(result["时间线"], [])
                self.assertNotIn("秘密", json.dumps(result, ensure_ascii=False))

    def test_same_coil_different_owners_requires_evidence(self):
        inbound = dict(self.inbound, facts={"货主": "甲"})
        dispatch = event("发货", "002", 2)
        dispatch["keys"]["货主"] = "乙"
        dispatch["links"] = [dict(by="来源行", type="入库", bill="001", match=["卷号"])]
        page = dict(source(inbound, dispatch), permittedFacts=["货主"])
        data = request(page)
        self.assertFalse(trace(data)["关联"])
        data["start"] = dict(field="卷号", value="001")
        self.assertEqual(trace(data)["结果"], "起点待选")
        data["start"]["owner"] = "甲"
        result = trace(data)
        self.assertEqual([r["标识"][2] for r in result["时间线"]], ["001"])
        self.assertIn("货主不同，请核对过户或来源行", result["覆盖提示"])
        # A confirmed transfer row can legitimately change the owner.
        page["rows"] = [inbound, dict(self.transfer, facts={"货主": "乙"})]
        self.assertEqual(len(trace(data)["时间线"]), 2)
        page["permittedFacts"] = []
        self.assertEqual(trace(data)["结果"], "未核实")
        self.assertFalse(trace(data)["时间线"])

    def test_scope_boundaries(self):
        for key in source()["scope"]:
            page = source(self.inbound)
            page["scope"][key] = "外部"
            with self.assertRaises(ValueError):
                trace(request(page))
        remote = event("调入", "002", 2, (self.inbound, "调拨行"), warehouse="西")
        data = request(source(self.inbound), source(remote, warehouse="西"))
        with self.assertRaises(ValueError):
            trace(dict(data, otherWarehouses="东西"))
        with self.assertRaises(ValueError):
            trace(dict(data, otherWarehouses=["西"], sources=data["sources"][1:]))
        data["otherWarehouses"] = ["西"]
        self.assertEqual(len(trace(data)["时间线"]), 2)
        remote["parents"][0]["by"] = "库存行"
        self.assertEqual(len(trace(data)["时间线"]), 1)

    def test_cycle_and_conflict(self):
        self.inbound["parents"].append({"by": "上级行", "id": self.lock["id"]})
        self.assertIn("存在环路，勿推断因果", trace(self.data)["覆盖提示"])
        self.data["sources"][0]["rows"].append(dict(self.lock, status="已撤销"))
        with self.assertRaises(ValueError):
            trace(self.data)

    def test_no_weak_join_or_false_negative(self):
        root = event("发货", "001", 1, key="车牌号", value="X")
        other = event("发货", "002", 1, (root, "同车"), key="车牌号", value="X")
        data = request(source(root, other))
        self.assertEqual(len(trace(data)["时间线"]), 1)
        data["start"] = {"field": "车牌号", "value": "X"}
        self.assertEqual(trace(data)["结果"], "未核实")
        data["sources"][0]["permittedFacts"] = ["车牌号"]
        self.assertEqual(trace(data)["结果"], "起点待选")
        data["sources"][0]["complete"] = False
        data["start"]["value"] = "Y"
        self.assertEqual(trace(data)["结果"], "未核实")

    def test_material_join_is_automatic_only_for_a_unique_main_path(self):
        load = event("发货", "F001", 2, (self.inbound, "原始入库行"))
        out = event("实提", "O001", 3)
        out["links"] = [dict(by="发货行", type="发货", bill="F001", match=["卷号"])]
        data = request(source(out, load, self.inbound))
        data["start"] = dict(field="卷号", value="001")
        r = trace(data)
        self.assertEqual([e["标识"][2] for e in r["时间线"]], ["001", "F001", "O001"])
        self.assertEqual(len(r["关联"]), 2)
        for change in [dict(bill="f001"), dict(type="发货通知"), dict(match=["车牌号"]),
                       dict(match=["重量"]), dict(warehouse="西")]:
            altered = dict(out, links=[dict(out["links"][0], **change)])
            self.assertEqual(trace(dict(data, sources=[source(altered, load)]))["结果"], "起点待选")
        data["sources"][0]["rows"].append(event("独立", "ABC", 4))
        self.assertEqual(trace(data)["结果"], "起点待选")

    def test_partial_or_multiple_upstream_rows_not_merged(self):
        load = event("发货", "F001", 2, key="库存码单号")
        out = event("实提", "001", 3, key="库存码单号")
        out["links"] = [dict(by="发货行", type="发货", bill="F001", match=["库存码单号"])]
        up, down = dict(source(load), name="发货"), dict(source(out), name="实提")
        self.assertEqual(len(trace(request(up, down))["关联"]), 1)
        for a, b in [(dict(up, complete=False), down), (up, dict(down, code="PARTIAL")),
                     (source(load, dict(load, id=["东", "发货", "F001", "02"])), down)]:
            r = trace(request(a, b))
            self.assertEqual(r["关联"], [])
            self.assertTrue(r["覆盖提示"])

    def test_field_permissions_alias_and_failure(self):
        obj = dict(self.inbound, facts={"金额":"45 元","经办人":"员工甲","重量":"12 吨"})
        page = dict(source(obj), pageId="P")
        row = trace(request(page))["时间线"][0]
        self.assertEqual(row["重量"], "12 吨")
        self.assertNotIn("金额", row)
        self.assertNotIn("经办人", row)
        page["permittedFacts"] = ["金额"]
        self.assertEqual(trace(request(page))["时间线"][0]["金额"], "45 元")
        for flags in [dict(name="新名称", access="denied"), dict(success=False), dict(queryable=False),
                      dict(allowed=False), dict(authorized=False), dict(canViewDetail=False), dict(denied=True)]:
            self.assertFalse(trace(request(page, dict(page, **flags)))["时间线"])
        with self.assertRaises(ValueError):
            trace(request(dict(page, org="其他机构")))
        with self.assertRaises(ValueError):
            trace(dict(request(page), access="denied"))

    def test_task_and_row_denials_and_provenance(self):
        item = dict(self.inbound, facts={"金额": "31 元", "经办人": "隐私甲"})
        page = dict(source(item), permittedFacts=["金额", "经办人"], pageId="P", tool="wms.queryReportByPage")
        for flags in [dict(access="denied"), dict(account="错人"), dict(org="错误机构"),
                      dict(queryable=False), dict(status="denied"), dict(status="error"),
                      dict(code=403), dict(tool="notwms.queryReportByPage")]:
            for payload in (dict(request(page), **flags), request(dict(page, rows=[dict(item, **flags)]))):
                with self.subTest(flags=flags), self.assertRaises(ValueError) as exc:
                    trace(payload)
                self.assertNotIn("隐私", str(exc.exception))
        for wrong in ["proxy.wms.queryReportByPage", "WMS.queryReportByPage", "wms.", "wms.x.y"]:
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                trace(request(dict(page, tool=wrong)))
        with self.assertRaises(ValueError):
            trace(request(dict(page, rows=[dict(item, pageId="其他")])))

    def test_facts_require_source_and_intersection(self):
        item = dict(self.inbound, facts={"金额": "31 元", "经办人": "隐私甲", "重量": "3 吨"})
        page = dict(source(item), permittedFacts=["金额", "经办人"])
        data = dict(request(page), permittedFacts=["金额"])
        self.assertEqual(trace(data)["时间线"][0]["金额"], "31 元")
        for grants in ([], ["经办人"]):
            item["permittedFacts"] = grants
            visible = trace(data)["时间线"][0]
            self.assertEqual(visible["重量"], "3 吨")
            self.assertNotIn("经办人", visible)
            self.assertNotIn("金额", visible)
        del page["permittedFacts"]
        self.assertNotIn("经办人", trace(request(page))["时间线"][0])
        page["permittedFacts"] = {"经办人": False}
        with self.assertRaises(ValueError):
            trace(request(page))

    def test_same_page_downgrade_supersedes_older_name(self):
        page = dict(source(dict(self.inbound, facts={"金额":"31 元"})), pageId="P", permittedFacts=["金额"])
        restricted = dict(source(), pageId="P", name="改名后", permittedFacts=[])
        for sources in [(page, restricted), (restricted, page)]:
            self.assertNotIn("金额", trace(request(*sources))["时间线"][0])

    def test_private_keys_cannot_confirm_membership(self):
        for field in ("客户", "货主", "车牌号"):
            item = event("入库", "秘密单", 1, key=field, value="X")
            page = dict(source(item), permittedFacts=[])
            data = dict(request(page), start={"field": field, "value": "X"})
            match = trace(data)
            self.assertEqual(match["结果"], "未核实")
            self.assertNotIn("秘密单", str(match))
            self.assertEqual(match, trace(dict(data, start={"field": field, "value": "other"})))
            page["permittedFacts"] = [field]
            self.assertEqual(len(trace(data)["时间线"]), 1)
            self.assertEqual(trace(dict(data, permittedFacts=[])), match)
            item["permittedFacts"] = []
            self.assertEqual(trace(data), match)

    def test_stale_sources_and_scope_do_not_leak(self):
        page = source(dict(self.inbound, facts={"货主": "秘密"}))
        for flags in [dict(access="denied"), dict(access="summary"), dict(status="error"),
                      dict(code="E_PERMISSION_DENIED")]:
            blocked = dict(page, **flags)
            for sources in [[page, blocked], [blocked, page], [blocked]]:
                r = trace(request(*sources))
                self.assertNotIn("秘密", json.dumps(r, ensure_ascii=False))
                self.assertEqual(r["结果"], "未核实")
        for field in ["project", "org", "account", "warehouse"]:
            row = dict(self.inbound, scope=dict(page["scope"], **{field: "其他"}))
            with self.assertRaises(ValueError):
                trace(request(source(row)))


if __name__ == "__main__":
    unittest.main()
