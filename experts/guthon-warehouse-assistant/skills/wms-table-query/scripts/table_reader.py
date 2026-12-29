"""Read a caller-approved snapshot of one local, visible table. No access decisions here."""
import csv
import datetime as dt
import io
import math
import os
from pathlib import Path
import re
import stat
import unicodedata
import warnings
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED


MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS, MAX_COLS, MAX_CELLS = 50000, 256, 1000000
FORMATS = {".csv", ".tsv", ".xlsx"}


class _Invalid(ValueError):
    """Only fixed messages from this module may be returned to an employee."""


def _require(ok, msg="请提供只含可见明细和静态值的表格"):
    if not ok:
        raise _Invalid(msg)


def read_local_bytes(path):
    """The caller must already have selected and authorized this exact attachment."""
    try:
        p = Path(path)
        _require(p.is_absolute() and p.suffix.lower() in FORMATS and ".." not in p.parts)
        _require(not str(p).startswith(("\\\\", "//")) and ":" not in str(p)[len(p.drive):])
        if os.name == "nt":
            from ctypes import windll
            _require(re.fullmatch("[A-Za-z]:", p.drive) and
                     windll.kernel32.GetDriveTypeW(p.anchor) in (2, 3, 6))
        for part in (*reversed(p.parents), p):
            info = part.lstat()
            _require(not stat.S_ISLNK(info.st_mode) and
                     not getattr(info, "st_file_attributes", 0) & 0x400)
        _require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_BYTES)
        with p.open("rb") as file:
            content = file.read(MAX_BYTES + 1)
        _require(len(content) == info.st_size)
        return content
    except Exception:
        raise ValueError("请指定不超过 10 MB 的本机 CSV、TSV 或 XLSX 原文件") from None


def _csv_rows(content, suffix, encoding):
    encodings = {"utf-8": "utf-8-sig", "utf8": "utf-8-sig", "utf-8-sig": "utf-8-sig",
                 "gb18030": "gb18030", "gbk": "gbk"}
    if encoding is None:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("gb18030")
    else:
        _require(isinstance(encoding, str) and encoding.lower() in encodings, "请使用 UTF-8 或 GB18030")
        text = content.decode(encodings[encoding.lower()])
    _require("\x00" not in text)
    return csv.reader(io.StringIO(text, newline=""), delimiter="," if suffix == ".csv" else "\t", strict=True)


def _check_package(book):
    # Reject embedded files, external relationships, DTDs and unbounded expansion before openpyxl.
    entries = book.infolist()
    _require(len(entries) <= 512 and sum(e.file_size for e in entries) <= 64 * 1024 * 1024)
    names = set()
    for item in entries:
        name = item.filename.casefold()
        _require(item.orig_filename == item.filename and name not in names and
                 not name.startswith("/") and not re.search(r"[:\\]|(?:^|/)\.\.(?:/|$)", name))
        names.add(name)
        _require(item.compress_type in (ZIP_STORED, ZIP_DEFLATED) and not item.flag_bits & 1 and
                 item.file_size <= 200 * item.compress_size)
        if item.is_dir():
            continue
        _require(name.endswith((".xml", ".rels")) and
                 not name.startswith(("xl/externallinks/", "xl/connections", "xl/querytables/")))
        raw = book.read(item)
        _require(b"\x00" not in raw and b"<!DOCTYPE" not in raw and b"<!ENTITY" not in raw)
        if name.endswith(".rels"):
            for link in ET.fromstring(raw):
                _require(link.get("TargetMode", "Internal") == "Internal" and
                         not re.search(r"[:\\]|^//", link.get("Target", "")))
        if name == "[content_types].xml":
            _require(not re.search(b"macroenabled|vbaproject|externalLink", raw, re.I))


def _check_visibility(book, sheet_path, header_row):
    # read_only worksheets omit visibility and merged cell metadata.
    from openpyxl.utils import coordinate_to_tuple, range_boundaries
    row = col = 0
    with book.open(sheet_path) as stream:
        for event, node in ET.iterparse(stream, events=("start", "end")):
            if event == "end":
                node.clear()
                continue
            tag = node.tag.rsplit("}", 1)[-1]
            if tag in ("row", "col", "sheetFormatPr"):
                _require(all(node.get(key, "0") in ("0", "false") for key in
                             ("hidden", "zeroHeight", "collapsed")) and
                         all(float(node.get(key, "1")) > 0 for key in
                             ("width", "ht", "defaultRowHeight", "defaultColWidth")),
                         "表内有隐藏或折叠的行列，请提供获准的可见明细表")
            if tag == "row":
                num = int(node.get("r", row + 1))
                _require(row < num <= MAX_ROWS + header_row)
                row, col = num, 0
            elif tag == "c":
                r, c = coordinate_to_tuple(node.get("r")) if node.get("r") else (row, col + 1)
                _require(r == row and col < c <= MAX_COLS)
                col = c
            elif tag == "mergeCell":
                _require(range_boundaries(node.get("ref"))[3] < header_row,
                         "表头或明细含合并单元格，请提供每行独立的明细")
            elif tag in {"f", "hyperlink", "oleObject"}:
                raise _Invalid("含公式、链接或嵌入对象，请提供核实后的静态值表")


def _cell(cell):
    value = cell.value
    _require(cell.data_type not in ("f", "e"), "含公式或错误单元格，请提供核实后的静态值表")
    if value is None:
        return None
    fmt = cell.number_format or ""
    _require(";;" not in fmt)
    if isinstance(value, dt.datetime) and value.time() == dt.time():
        value = value.date()
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    if type(value) in (int, float):
        _require(math.isfinite(value) and abs(value) < 10**15, "请将长编号按原始文本导出，避免精度丢失")
        if value >= 0 and int(value) == value and re.fullmatch("0{2,128}", fmt):
            return str(int(value)).zfill(len(fmt))
    return value


def _xlsx_rows(content, sheet, header_row):
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise _Invalid("当前环境无法读取 XLSX，请提供 UTF-8 CSV 或 TSV") from None
    with ZipFile(io.BytesIO(content)) as book:
        _check_package(book)
        wb = load_workbook(io.BytesIO(content), read_only=True, keep_links=False, data_only=False)
        try:
            visible = [ws for ws in wb.worksheets if ws.sheet_state == "visible" and
                       (sheet is None or sheet == ws.title)]
            _require(len(visible) == 1, "请明确指定一个有权使用的可见工作表")
            ws = visible[0]
            _check_visibility(book, ws._worksheet_path, header_row)
            ws.reset_dimensions()
            for cells in ws.iter_rows(min_row=header_row):
                yield [_cell(c) for c in cells]
        finally:
            wb.close()


def _collect(records, header_row, xlsx):
    headers, rows = [], []
    for number, row in enumerate(records, header_row if xlsx else 1):
        _require(number <= header_row + MAX_ROWS and len(row) <= MAX_COLS, "行列过多，请按业务范围缩小表格")
        if number < header_row:
            continue
        _require(all(not isinstance(v, str) or (len(v) <= 32767 and not v.lstrip().startswith("="))
                     for v in row), "请核对超长文本和公式，提供静态值表")
        if number == header_row:
            _require(row and all(isinstance(v, str) and v.strip() for v in row), "请核对表头行，列名不能为空")
            headers = [v.strip() for v in row]
            keys = {unicodedata.normalize("NFKC", v).casefold() for v in headers}
            _require(len(keys) == len(headers), "列名重复，请先区分同名列")
        elif row:
            if xlsx and len(row) < len(headers):
                row += [None] * (len(headers) - len(row))
            _require(len(row) == len(headers), "明细列数与表头不一致，请核实分隔符和表格范围")
            if any(v is not None and (not isinstance(v, str) or v.strip()) for v in row):
                _require((len(rows) + 1) * len(headers) <= MAX_CELLS, "表格过大，请缩小范围")
                rows.append(row)
    _require(headers and rows, "未读到完整表头和明细，请核实工作表和表头行")
    return headers, rows


def read_bytes_table(content, suffix, sheet=None, header_row=1, encoding=None):
    """Use exactly the same bytes checked by the host. Do not infer rights from the file."""
    try:
        _require(type(content) is bytes and 0 < len(content) <= MAX_BYTES)
        _require(type(header_row) is int and 1 <= header_row <= MAX_ROWS, "请核实表头行号")
        suffix = suffix.lower()
        _require(suffix in FORMATS, "仅支持 CSV、TSV 或 XLSX")
        if suffix != ".xlsx":
            _require(sheet is None, "文本表不支持工作表名称")
            return _collect(_csv_rows(content, suffix, encoding), header_row, False)
        _require(encoding is None and content.startswith(b"PK\x03\x04"))
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            records = _xlsx_rows(content, sheet, header_row)
            try:
                return _collect(records, header_row, True)
            finally:
                records.close()
    except _Invalid:
        raise
    except Exception:
        raise ValueError("表格读取失败，请核实编码、分隔符和工作表格式，或提供静态 CSV") from None


def read_table(path, sheet=None, header_row=1, encoding=None):
    return read_bytes_table(read_local_bytes(path), Path(path).suffix, sheet, header_row, encoding)
