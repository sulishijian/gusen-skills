"""Synthetic regression checks for authorized stock snapshots and handover."""
from copy import deepcopy
from pathlib import Path
from runpy import run_path
import unittest


SKILLS = Path(__file__).resolve().parents[1] / "experts/guthon-warehouse-assistant/skills"
CHECKS = SKILLS / "wms-exception-inspection"
inspect_reports = run_path(str(CHECKS / "scripts/inspect_wms.py"))["inspect_reports"]


class InspectionAgeTests(unittest.TestCase):
    def setUp(self):
        scope = dict(project="P", account="U", org="O", warehouse="W", start="2026-04-01", end="2026-04-01")
        self.row = dict(KEY="A", WAREHOUSE_NAME="W", ORG_NAME="O",
                        PARTSNAME_NUMUNIT="件", PARTSNAME_WEIGHTUNIT="吨",
                        GOODS_NUM=2, GOODS_WEIGHT=1, GOODS_SUPPLYNUM=2, GOODS_SUPPLYWEIGHT=1,
                        GOODS_SLOCKNUM=0, GOODS_SLOCKWEIGHT=0, STORAGE_DAYS="90")
        self.page = dict(pageNo=1, pageSize=1, totalCount=1, rows=[self.row])
        self.source = dict(scope=scope.copy(), pageId="stock-example", access="detail",
                           keys=["KEY"], effective=True, rule="stock", asOf=scope["end"],
                           backlogDays=90, pages=[self.page])
        self.job = dict(scope=scope, sources=[self.source])

    def inspect(self):
        before = deepcopy(self.job)
        answer = inspect_reports(self.job)[0]
        self.assertEqual(before, self.job)
        return answer

    def test_boundaries_and_preference_for_report_days(self):
        self.source.update(fields={"waitSince": "IN_DATE"})
        self.row["IN_DATE"] = "2026-04-01"
        for operator, expected in (("gte", [False, True, True]), ("gt", [False, False, True])):
            self.source.update(ageOp=operator)
            for age, hit in zip((89, 90, 91), expected):
                with self.subTest(age=age, operator=operator):
                    self.row["STORAGE_DAYS"] = str(age)
                    result = self.inspect()
                    self.assertEqual(result["status"], "已查全")
                    self.assertEqual(bool(result["alerts"]), hit)
                    if hit:
                        finding = result["alerts"][0]["findings"][0]
                        self.assertEqual((finding["ageDays"], finding["ageOp"]), (age, operator))

    def test_old_date_only_input_counts_first_day_and_preserves_elapsed_field(self):
        self.row.pop("STORAGE_DAYS")
        self.row["IN_DATE"] = "2026-04-01"
        self.source.update(fields={"waitSince": "IN_DATE"}, backlogDays=1)
        hit = self.inspect()["alerts"][0]["findings"][0]
        self.assertEqual((hit["ageDays"], hit["calendarDays"], hit["ageOp"]), (1, 0, "gte"))
        self.assertEqual(hit["since"], self.row["IN_DATE"])
        self.source.update(ageOp="gt")
        self.assertEqual(self.inspect()["alerts"], [])
        self.row["IN_DATE"] = "2026-04-02"
        self.assertEqual(self.inspect()["status"], "待核")

    def test_age_values_and_invalid_operators_are_not_silently_coerced(self):
        self.source.update(fields={"waitSince": "IN_DATE"})
        self.row["IN_DATE"] = "2020-01-01"
        for value in (True, None, "?", "", "90.1", -1, 0, "NaN", "1e39"):
            with self.subTest(value=value):
                self.row["STORAGE_DAYS"] = value
                result = self.inspect()
                self.assertEqual((result["status"], result["alerts"]), ("待核", []))
        self.row["STORAGE_DAYS"] = 90
        for op in (None, True, ">", "less", "GT"):
            self.source.update(ageOp=op)
            self.assertEqual(self.inspect()["status"], "待核")
        self.source.update(ageOp="gte", fields={"ageDays": "GOODS_NUM"})
        self.assertEqual(self.inspect()["status"], "待核")

    def test_explicit_or_partial_age_column_never_falls_back_to_another_date(self):
        self.row.pop("STORAGE_DAYS")
        self.row["IN_DATE"] = "2020-01-01"
        self.source.update(fields={"waitSince": "IN_DATE", "ageDays": "AGE"})
        self.assertEqual(self.inspect()["status"], "待核")
        self.row.update(AGE=90)
        self.assertTrue(self.inspect()["alerts"])
        for restricted in ("STORAGE_DAYS", "AGE"):
            self.page.update(omittedColumns=[restricted])
            result = self.inspect()
            self.assertEqual((result["status"], result["alerts"]), ("未取齐", []))
        self.page.pop("omittedColumns")
        self.source["fields"].pop("ageDays")
        self.page.update(totalCount=2)
        self.source["pages"].append(dict(self.page, pageNo=2, rows=[dict(self.row, KEY="B", STORAGE_DAYS=91)]))
        result = self.inspect()
        self.assertEqual((result["status"], result["unresolved"]), ("待核", 1))
        self.assertEqual([alert["key"] for alert in result["alerts"]], [["B"]])

    def test_stock_must_be_live_and_scope_authorized(self):
        self.row.update(GOODS_WEIGHT=0, GOODS_NUM=0, GOODS_SUPPLYNUM=0, GOODS_SUPPLYWEIGHT=0)
        self.assertFalse(self.inspect()["alerts"])
        for field in ("GOODS_WEIGHT", "GOODS_NUM"):
            self.row[field] = 1
            self.assertTrue(self.inspect()["alerts"])
            self.row[field] = 0
        self.row["GOODS_NUM"] = 1
        for flag in ({"canViewDetail": False}, {"denied": True}, {"account": "other"}):
            self.page["permissions"] = flag
            self.assertNotIn("alerts", self.inspect())

    def test_dispatch_remainder_remains_a_clue_and_uses_elapsed_days(self):
        self.source.update(rule="dispatch", fields={"waitSince": "OPENED"}, backlogDays=1)
        self.row.update(OPENED="2026-04-01", OCONSIGN_DATE="2026-04-01",
                        OCONSIGN_DETAIL_NNUM=1, OCONSIGN_DETAIL_NWEIGHT=0)
        self.assertEqual(len(self.inspect()["alerts"][0]["findings"]), 1)
        self.row.update(OCONSIGN_DETAIL_NNUM=-1)
        hit = self.inspect()["alerts"][0]["findings"][0]
        self.assertEqual(hit["basis"], "未实提余量")
        self.assertIn("累计净实提", hit["nextCheck"])
        self.source.update(ageOp="gt")
        self.assertEqual(self.inspect()["status"], "待核")


if __name__ == "__main__":
    unittest.main()
