import datetime as dt
import io
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "experts/guthon-warehouse-assistant/skills/wms-table-query/scripts"))
import table_reader as reader


def xlsx(setup=None):
    book = Workbook()
    sheet = book.active
    sheet.title = "到货"
    sheet.append([" 单号 ", "日期", "件数", "重量(吨)"])
    sheet.append([12, dt.date(2026, 2, 27), 3, 1.004])
    sheet["A2"].number_format = "00000"
    sheet.append(["00013", dt.datetime(2026, 3, 1, 12, 30), 0, None])
    if setup:
        setup(book, sheet)
    stream = io.BytesIO()
    book.save(stream)
    book.close()
    return stream.getvalue()


class ReaderTests(unittest.TestCase):
    def read(self, data, fmt=".csv", **kwargs):
        return reader.read_bytes_table(data, fmt, **kwargs)

    def test_utf8_bom_and_blank_rows(self):
        data = '\ufeff说明\r\n\r\n 单号 ,客户,备注\r\n0003,"甲,乙","A\nB"\r\n\r\n,,\n0004,丁,\n'.encode()
        self.assertEqual(self.read(data, header_row=3),
                         (["单号", "客户", "备注"], [["0003", "甲,乙", "A\nB"], ["0004", "丁", ""]]))
        with self.assertRaises(ValueError):
            self.read(data, header_row=2)

    def test_gb18030_and_tsv(self):
        data = "单号\t仓库\t件数\n0002\t西库\t0".encode("gb18030")
        for enc in (None, "GB18030", "gbk"):
            self.assertEqual(self.read(data, ".TSV", encoding=enc)[1], [["0002", "西库", "0"]])

    def test_malformed_csv(self):
        for text in ("", "A,A\na,b", "Ｇ,g\n1,2", "A,,C\na,,c", "A,B\n1", "A,B\na,b,c",
                     "A\n", "A\n\n", 'A\n"unclosed', "A\n=SUM(A1)", "A\n\0", "A\n" + "x" * 32768):
            with self.subTest(case=text[:10]), self.assertRaises(ValueError):
                self.read(text.encode())

    def test_header_and_options(self):
        data = b"code\n009"
        for kwargs in ({"sheet": "irrelevant"}, {"header_row": True}, {"header_row": 0},
                       {"encoding": "utf-7"}, {"encoding": "rot13"}, {"header_row": 3}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.read(data, **kwargs)
        for ext in (".xlsm", ".xls", ".pdf", ".xlsx"):
            with self.subTest(ext=ext), self.assertRaises(ValueError):
                self.read(data, ext)

    def test_safe_local_read(self):
        with TemporaryDirectory(dir=HERE) as temp:
            path = Path(temp) / "allow.csv"
            data = b"code\n009"
            path.write_bytes(data)
            self.assertEqual(reader.read_local_bytes(path), data)
            self.assertEqual(reader.read_table(path), (["code"], [["009"]]))
            for bad in (path.name, path.parent / ".." / path.parent.name / path.name,
                        path.parent / "private-name.csv", path.parent / "private-name.xlsm",
                        "//not-a-server/share/private-name.csv", str(path) + ":private-name.csv"):
                with self.subTest(case=str(bad)), self.assertRaises(ValueError) as exc:
                    reader.read_local_bytes(bad)
                self.assertNotIn("private-name", str(exc.exception))

    def test_limit_is_hard_not_truncation(self):
        for limit, n in (("MAX_BYTES", 8), ("MAX_CELLS", 3), ("MAX_COLS", 1), ("MAX_ROWS", 1)):
            with self.subTest(limit=limit), patch.object(reader, limit, n), self.assertRaises(ValueError):
                self.read(b"A,B\n01,1\n02,2")
        with patch.object(reader, "MAX_ROWS", 1), self.assertRaises(ValueError):
            self.read(xlsx(), ".xlsx")

    def test_xlsx_date_padding_and_absent_trailing_cell(self):
        values = self.read(xlsx(), ".xlsx")
        self.assertEqual(values, (["单号", "日期", "件数", "重量(吨)"],
                                  [["00012", "2026-02-27", 3, 1.004],
                                   ["00013", "2026-03-01T12:30:00", 0, None]]))

    def test_sheet_selection(self):
        multi = xlsx(lambda w, s: w.create_sheet("另一页").append(["次页"]))
        with self.assertRaises(ValueError):
            self.read(multi, ".xlsx")
        self.assertEqual(self.read(multi, ".xlsx", sheet="到货")[1][0][0], "00012")
        hidden = xlsx(lambda w, s: setattr(w.create_sheet("未授权"), "sheet_state", "veryHidden"))
        self.assertEqual(self.read(hidden, ".xlsx"), self.read(xlsx(), ".xlsx"))
        with self.assertRaises(ValueError) as exc:
            self.read(hidden, ".xlsx", sheet="未授权")
        self.assertNotIn("未授权", str(exc.exception))

    def test_excel_pre_header_title(self):
        def title(w, s):
            s.insert_rows(1, 2)
            s["A1"] = "报表标题"
            s.merge_cells("A1:D1")
        self.assertEqual(self.read(xlsx(title), ".xlsx", header_row=3), self.read(xlsx(), ".xlsx"))

    def test_hidden_or_unsafe_xlsx(self):
        setups = [
            lambda w, s: setattr(s.row_dimensions[2], "hidden", True),
            lambda w, s: setattr(s.column_dimensions["A"], "hidden", True),
            lambda w, s: setattr(s.sheet_format, "zeroHeight", True),
            lambda w, s: s.merge_cells("A2:A3"),
            lambda w, s: setattr(s["A2"], "value", "=SUM(B2)"),
            lambda w, s: setattr(s["A2"], "value", "#REF!"),
            lambda w, s: setattr(s["A2"], "value", 1234567890123456),
            lambda w, s: setattr(s["A2"], "number_format", ";;;"),
            lambda w, s: setattr(s["A2"], "hyperlink", "https://example.invalid/private-name"),
        ]
        for idx, setup in enumerate(setups):
            with self.subTest(idx=idx), self.assertRaises(ValueError) as exc:
                self.read(xlsx(setup), ".xlsx")
            self.assertNotIn("private-name", str(exc.exception))

    def test_bad_packages(self):
        for field, body in (("xl/bomb.xml", b"0" * 200000), ("../bad.xml", b"x"),
                            ("xl/extra.xml", b"<!DOCTYPE a>"), ("xl/vbaProject.bin", b"x")):
            stream = io.BytesIO(xlsx())
            with ZipFile(stream, "a", compression=ZIP_DEFLATED) as writer:
                writer.writestr(field, body)
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.read(stream.getvalue(), ".xlsx")


if __name__ == "__main__":
    unittest.main()
