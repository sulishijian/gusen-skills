"""Read one explicitly approved local feedback form. No CLI, persistence or network."""
import io
import os
from pathlib import Path
import re
import stat
import unicodedata
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

X = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
SHEET = "xl/worksheets/sheet1.xml"
RELS = "xl/_rels/workbook.xml.rels"
REQUIRED = {"[Content_Types].xml", "_rels/.rels", RELS, "xl/workbook.xml", SHEET}
ALLOWED = REQUIRED | {"xl/sharedStrings.xml", "xl/styles.xml", "xl/theme/theme1.xml",
                      "docProps/core.xml", "docProps/app.xml", "docProps/custom.xml"}
MAX_SIZE = 1 << 20
HEADERS = ("岗位（选填）", "当时怎么问的（脱敏）", "你真正想知道什么", "它怎么答的（简述）", "希望它怎么答或先问什么（选填）")
FIXED = {
    "B2": "谷小仓使用反馈", "B3": "现场反馈", "A7": "x", "A31": "x",
    "B5": "项目允许收集且你愿意分享时再填写。每行记一件事，只交给项目指定联系人，用于本项目改进和复测。",
    "B6": "保留平时的说法和单位。用虚构对象和数字，保留大小关系。请勿填写真实姓名、公司、车牌、电话、单号、卷号、价格或粘贴截图。",
    "B7": "从第 10 行开始填写。没遇到问题，也可以写一次答得特别好的经历。",
    "B31": "虚构示例，仅供参考",
    **{f"{col}{row}": label for row in (9, 33) for col, label in zip("BCDEF", HEADERS)},
    "B34": "开单", "C34": "那票过了没？", "D34": "想知道货权有没有转到对方名下。",
    "E34": "它说单据审过了。", "F34": "先问我说的是审核还是过户，再查对应的业务。",
}


def check(valid):
    if not valid:
        raise ValueError


def package(path):
    # No UNC paths, alternate streams, symlinked ancestors or directory scanning.
    p = Path(path)
    check(not str(path).startswith(("\\\\", "//")) and p.suffix.lower() == ".xlsx")
    check(".." not in p.parts and ":" not in str(p)[len(p.drive):])
    p = p.absolute()
    for part in (*reversed(p.parents), p):
        info = part.lstat()
        check(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400)
    check(stat.S_ISREG(info.st_mode) and info.st_size <= MAX_SIZE)
    with p.open("rb") as f:
        data = f.read(MAX_SIZE + 1)
    check(len(data) <= MAX_SIZE and data.startswith(b"PK\x03\x04"))
    docs = {}
    with ZipFile(io.BytesIO(data)) as z:
        entries = z.infolist()
        check(len(entries) <= len(ALLOWED) and sum(i.file_size for i in entries) <= MAX_SIZE)
        for i in entries:
            check(i.orig_filename == i.filename and i.filename in ALLOWED and i.filename not in docs)
            check(i.compress_type in (ZIP_STORED, ZIP_DEFLATED) and not i.flag_bits & 1)
            check(i.file_size <= min(256 * 1024, 150 * i.compress_size))
            raw = z.read(i).decode("utf-8-sig")
            check("\0" not in raw and "<!" not in raw and "<?" not in raw.removeprefix("<?xml "))
            doc = ET.fromstring(raw)
            check(len(list(doc.iter())) <= 5000)
            for node in doc.iter():
                tag = node.tag.rsplit("}", 1)[-1]
                check(tag not in {"f", "formula", "formula2", "hyperlink", "externalReference",
                                  "oleObject", "mergeCell", "extLst", "autoFilter", "conditionalFormatting"})
                check(node.get("TargetMode", "Internal") == "Internal")
                check(not re.search("macroenabled|vbaproject|externalLink", node.get("ContentType", ""), re.I))
                if tag == "Relationship":
                    dest = node.get("Target", "")
                    prefix = "xl/" if i.filename == RELS and not dest.startswith("/") else ""
                    check(prefix + dest.removeprefix("/") in ALLOWED and not dest.startswith("//"))
                if tag == "definedName":
                    check(node.get("name") == "_xlnm.Print_Titles" and
                          node.text in ("'现场反馈'!$1:$9", "现场反馈!$1:$9"))
                if tag == "formula1":  # Original role dropdown is a literal list, not a formula.
                    check(node.text == '"仓管,理货,开单,审核,财务,主管,管理层,其他,不填写"' and not len(node))
                if tag == "numFmt":
                    check(";;" not in node.get("formatCode", ""))
                for key in ("hidden", "zeroHeight", "collapsed"):
                    check(node.get(key, "0") in ("0", "false"))
                for key in ("width", "ht", "defaultRowHeight", "defaultColWidth"):
                    if key in node.attrib and tag in {"row", "col", "sheetFormatPr"}:
                        check(float(node.get(key)) > 0)
            docs[i.filename] = doc
    check(REQUIRED <= docs.keys())
    book = docs["xl/workbook.xml"]
    check(book.tag == X + "workbook" and docs[SHEET].tag == X + "worksheet")
    sheet, = book.findall(f"{X}sheets/{X}sheet")
    check(sheet.get("name") == "现场反馈" and sheet.get("state", "visible") == "visible")
    link, = [n for n in docs[RELS] if n.get("Type", "").endswith("/worksheet")]
    check(link.get("Id") and link.get("Id") == sheet.get(R+"id") and
          link.get("Target") in ("/"+SHEET, "worksheets/sheet1.xml"))
    return docs


def plain(item):
    text, = item
    check(text.tag == X+"t" and not len(text))
    return text.text or ""


def extract(docs):
    pool = docs.get("xl/sharedStrings.xml", ())
    check(all(n.tag == X+"si" for n in pool))
    shared = [plain(n) for n in pool]
    used, seen, outside, results = set(), set(), {}, []
    sheet = docs[SHEET]
    data, = sheet.findall(X+"sheetData")
    check(sum(1 for _ in sheet.iter(X+"c")) == sum(len(row) for row in data))
    for row in data:
        num = int(row.get("r"))
        check(row.tag == X+"row" and 1 <= num <= 34 and num not in seen)
        seen.add(num)
        fields = {}
        for cell in row:
            addr = cell.get("r", "")
            check(cell.tag == X+"c" and re.fullmatch(f"[A-F]{num}", addr) and addr[0] not in fields)
            typ = cell.get("t", "n")
            check(typ in {"s", "str", "inlineStr", "n"})
            value = ""
            if len(cell):
                node, = cell
                if typ == "inlineStr":
                    check(node.tag == X+"is")
                    value = plain(node)
                else:
                    check(node.tag == X+"v" and not len(node) and typ != "n")
                    value = node.text or ""
                    if typ == "s":
                        check(value.isascii() and value.isdigit() and len(value) <= 4)
                        idx = int(value)
                        used.add(idx)
                        value = shared[idx]
            check(len(value) <= 512 and all(unicodedata.category(x) != "Cf" for x in value))
            value = value.strip()
            check(not value.startswith(("=", "+", "-", "@")))
            fields[addr[0]] = value
            if value and not (10 <= num <= 29 and addr[0] in "BCDEF"):
                outside[addr] = value
        if 10 <= num <= 29 and any(fields.values()):
            texts = tuple(fields.get(k, "") for k in "CDEF")
            check(all(texts[:3]))
            results.append((num, *texts))
    check(outside == FIXED and used == set(range(len(shared))))
    return sorted(results)


def read_form(path):
    """Caller verifies permission and project scope first. Return only row and C:F in memory."""
    try:
        return extract(package(path))
    except Exception:
        # Never include paths, cell text, XML contents or nested exception messages.
        raise ValueError("现场反馈单读取失败，请核实文件、模板和必填项。") from None
