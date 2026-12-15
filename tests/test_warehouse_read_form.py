"""Fabricated feedback only. No live data, authentication, network or external files."""
import contextlib
import io
from pathlib import Path
import runpy
import tempfile
import unittest
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1] / 'experts' / 'guthon-warehouse-assistant'
SCRIPT = ROOT / "skills/wms-service-feedback/scripts/read_form.py"
module = runpy.run_path(str(SCRIPT))
read_form = module["read_form"]
SHEET = module["SHEET"]
NS = module["X"][1:-1]
REL = module["R"][1:-1]


def cell(ref, value):
    return f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'


def fixture(last=""):
    rows = {}
    for ref, text in module["FIXED"].items():
        rows.setdefault(int(ref[1:]), []).append(cell(ref, text))
    rows[10] = [cell("B10", "仓管"), '<c t="s" r="C10"><v>0</v></c>', cell("D10", "查可供"),
                '<c t="str" r="E10"><v>答了实物</v></c>', '<c r="F10"/>']
    rows[29] = [cell("C29", "过了吗"), cell("D29", "看过户"), cell("E29", "查了审核"), cell("F29", "先问清")]
    content = "".join(f'<row r="{n}">{"".join(row)}</row>' for n, row in sorted(rows.items()))
    return {
        "xl/workbook.xml": f'<workbook xmlns="{NS}" xmlns:r="{REL}"><sheets>'
                           '<sheet name="现场反馈" sheetId="1" r:id="s"/></sheets></workbook>',
        "xl/sharedStrings.xml": f'<sst xmlns="{NS}"><si><t>能提几卷</t></si></sst>',
        SHEET: f'<worksheet xmlns="{NS}"><sheetData>{content}{last}</sheetData></worksheet>',
        "xl/_rels/workbook.xml.rels": f'<Relationships><Relationship Type="{REL}/worksheet"'
                                      ' Target="worksheets/sheet1.xml" Id="s"/></Relationships>',
        "_rels/.rels": '<Relationships><Relationship Target="xl/workbook.xml"/></Relationships>',
        "[Content_Types].xml": '<Types/>',
    }


class FormTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "fake.xlsx"

    def load(self, docs):
        with ZipFile(self.path, "w", ZIP_DEFLATED) as z:
            for name, data in docs.items():
                z.writestr(name, data)
        return read_form(self.path)

    def test_first_last_and_optional_cells(self):
        self.assertEqual(self.load(fixture()), [
            (10, "能提几卷", "查可供", "答了实物", ""),
            (29, "过了吗", "看过户", "查了审核", "先问清"),
        ])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_cell_checks_are_atomic_and_quiet(self):
        for original, replacement in [
            ('<row r="29">', '<row r="29" hidden="true">'),
            ("<sheetData>", '<cols><col min="3" max="4" hidden="1"/></cols><sheetData>'),
            ('<c r="F10"/>', '<c r="F10"><f>secret</f><v>1</v></c>'),
            ("查可供", "   =secret"), ("查可供", "secret"*88), ("查可供", " "),
            ("查可供", "se\u200bcret"), ("<v>0</v>", "<v>-1</v>"),
            ("岗位（选填）", "secret"), ("那票过了没？", "secret"),
            ('r="F29"', 'r="C29"'), ('r="F29"', 'r="G29"'),
            ('r="F29"', 'r="F30"'), ("现场反馈</t>", "secret</t>"),
        ]:
            with self.subTest(change=original):
                docs = fixture()
                self.assertIn(original, docs[SHEET])
                docs[SHEET] = docs[SHEET].replace(original, replacement)
                self.rejected(docs)

    def rejected(self, docs):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            with self.assertRaises(ValueError) as result:
                self.load(docs)
        self.assertEqual(stream.getvalue(), "")
        self.assertNotIn("secret", str(result.exception))
        self.assertNotIn(str(self.path), str(result.exception))

    def test_other_sheets_external_content_and_compression(self):
        for key, value in [
            ("xl/worksheets/sheet2.xml", "<worksheet/>"), ("xl/vbaProject.bin", "secret"),
            ("xl/worksheets/_rels/sheet1.xml.rels", "<Relationships/>"),
            ("_rels/.rels", '<Relationships><Relationship TargetMode="External" Target="secret"/></Relationships>'),
            ("xl/styles.xml", '<!DOCTYPE a [<!ENTITY a "secret">]><a>&a;</a>'),
            ("xl/styles.xml", "<a>" + "a"*200000 + "</a>"), ("../bad.xml", "<a/>"),
            ("[Content_Types].xml", '<Types><Override ContentType="macroEnabled"/></Types>'),
            ("xl/sharedStrings.xml", fixture()["xl/sharedStrings.xml"].replace("</sst>", "<si><t>secret</t></si></sst>")),
        ]:
            with self.subTest(key=key):
                docs = fixture()
                docs[key] = value
                self.rejected(docs)
        for edit in ['state="veryHidden"', 'state="hidden"']:
            docs = fixture()
            docs["xl/workbook.xml"] = docs["xl/workbook.xml"].replace('sheetId="1"', edit)
            self.rejected(docs)
        self.rejected(fixture('<row r="35"><c r="C35"/></row>'))

    def test_invalid_targets(self):
        self.path.write_bytes(b"secret")
        for path in (self.path, self.path.parent, "https://invalid.invalid/secret.xlsx",
                     "//invalid.invalid/secret.xlsx", self.path.with_suffix(".xlsm")):
            with self.assertRaises(ValueError):
                read_form(path)


if __name__ == "__main__":
    unittest.main()
