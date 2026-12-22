"""Reading spreadsheets: CSV / tab-separated text, and Excel .xlsx without any extra library."""
from __future__ import annotations

import csv
import os
import posixpath
import re
import zipfile
from xml.etree import ElementTree as ET

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
       "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
       "p": "http://schemas.openxmlformats.org/package/2006/relationships"}


def _col_index(ref: str) -> int:
    n = 0
    for ch in ref:
        if ch.isalpha():
            n = n * 26 + (ord(ch.upper()) - 64)
        else:
            break
    return n - 1


def _clean_number(text: str) -> str:
    if re.fullmatch(r"-?\d+\.0", text):
        return text[:-2]
    if re.fullmatch(r"-?\d+\.\d{10,}", text):          # 0.30000000000000004 -> 0.3, keeping 15 significant digits
        short = repr(float(f"{float(text):.15g}"))
        return short if re.fullmatch(r"-?\d+\.\d+", short) else text
    return text


def xlsx_sheets(path: str) -> list[str]:
    with zipfile.ZipFile(path) as z:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        return [s.get("name") for s in wb.findall("m:sheets/m:sheet", _NS)]


def read_xlsx(path: str, sheet: str | None = None) -> list[list[str]]:
    """All rows of one sheet (the first by default) as lists of strings."""
    with zipfile.ZipFile(path) as z:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        targets = {r.get("Id"): r.get("Target") for r in rels.findall("p:Relationship", _NS)}
        sheets = [(s.get("name"), targets.get(s.get("{%s}id" % _NS["r"]))) for s in wb.findall("m:sheets/m:sheet", _NS)]
        if not sheets:
            return []
        target = sheets[0][1]
        if sheet is not None:
            for nm, tg in sheets:
                if nm == sheet or nm.lower() == sheet.lower():
                    target = tg
                    break
            else:
                raise KeyError(f"No sheet named {sheet!r} (sheets: {', '.join(n for n, _ in sheets)})")
        target = target.lstrip("/")
        if not target.startswith("xl/"):
            target = "xl/" + target
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", _NS):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % _NS["m"])))
        rows: list[list[str]] = []
        for row in ET.fromstring(z.read(target)).iter("{%s}row" % _NS["m"]):
            r_index = int(row.get("r", len(rows) + 1)) - 1
            while len(rows) < r_index:
                rows.append([])
            cells: list[str] = []
            for c in row.findall("m:c", _NS):
                ci = _col_index(c.get("r", "")) if c.get("r") else len(cells)
                t = c.get("t", "n")
                v = c.find("m:v", _NS)
                if t == "s" and v is not None and v.text is not None:
                    text = shared[int(v.text)] if int(v.text) < len(shared) else ""
                elif t == "inlineStr":
                    text = "".join(x.text or "" for x in c.iter("{%s}t" % _NS["m"]))
                elif t == "e":
                    text = ""                   # #N/A, #DIV/0! and the like hold no value
                elif t == "b" and v is not None:
                    text = "TRUE" if v.text == "1" else "FALSE"
                elif v is not None and v.text is not None:
                    text = _clean_number(v.text) if t == "n" else v.text
                else:
                    text = ""
                while len(cells) < ci:
                    cells.append("")
                cells.append(text)
            rows.append(cells)
        while rows and not any(x.strip() for x in rows[-1]):
            rows.pop()
        width = max((len(r) for r in rows), default=0)
        return [r + [""] * (width - len(r)) for r in rows]


def _sheet_part(z, sheet: str) -> str:
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = _part_rels(z, "xl/workbook.xml")
    for s in wb.findall("m:sheets/m:sheet", _NS):
        if s.get("name") == sheet:
            return rels.get(s.get("{%s}id" % _NS["r"]), "")
    return ""


def _part_rels(z, part: str) -> dict[str, str]:
    """{relation id: the part or address it points to} of one part of a workbook."""
    folder, name = posixpath.split(part)
    try:
        root = ET.fromstring(z.read(f"{folder}/_rels/{name}.rels"))
    except KeyError:
        return {}
    out = {}
    for r in root.findall("p:Relationship", _NS):
        t = r.get("Target") or ""
        if r.get("TargetMode") != "External":
            t = t.lstrip("/") if t.startswith("/") else posixpath.normpath(posixpath.join(folder, t))
        out[r.get("Id")] = t
    return out


def xlsx_links(path: str, sheet: str) -> dict[tuple[int, int], str]:
    """The links on the cells of a sheet: {(row, column): address}, both counted from 0."""
    out = {}
    with zipfile.ZipFile(path) as z:
        part = _sheet_part(z, sheet)
        if part:
            rels = _part_rels(z, part)
            for h in ET.fromstring(z.read(part)).iter("{%s}hyperlink" % _NS["m"]):
                ref, to = (h.get("ref") or "").split(":")[0], rels.get(h.get("{%s}id" % _NS["r"]))
                m = re.fullmatch(r"([A-Z]+)(\d+)", ref)
                if m and to:
                    out[(int(m.group(2)) - 1, _col_index(ref))] = to
    return out


def xlsx_pictures(path: str, sheet: str) -> dict[int, list[str]]:
    """The pictures that lie on a sheet: {row, counted from 0: [name of the picture inside the workbook]}."""
    xdr = "{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}"
    blip = "{http://schemas.openxmlformats.org/drawingml/2006/main}blip"
    out: dict[int, list[str]] = {}
    with zipfile.ZipFile(path) as z:
        part = _sheet_part(z, sheet)
        names = set(z.namelist())
        for drawing in [t for t in _part_rels(z, part).values() if "/drawings/" in t and t.endswith(".xml") and t in names]:
            rels = _part_rels(z, drawing)
            for anchor in ET.fromstring(z.read(drawing)):
                r = anchor.find(f"{xdr}from/{xdr}row")
                if r is None:
                    continue
                for b in anchor.iter(blip):
                    to = rels.get(b.get("{%s}embed" % _NS["r"]))
                    if to in names and to not in out.setdefault(int(r.text), []):
                        out[int(r.text)].append(to)
    return out


def xlsx_member(path: str, name: str) -> bytes:
    """One file from inside a workbook."""
    with zipfile.ZipFile(path) as z:
        return z.read(name)


def xlsx_first_row(path: str, sheet: str) -> list[str]:
    """The first row of a sheet that says something, without reading the rest of a large sheet."""
    ns = "{%s}" % _NS["m"]
    with zipfile.ZipFile(path) as z:
        part = _sheet_part(z, sheet)
        if not part:
            return []
        shared = None
        with z.open(part) as f:
            for _ev, el in ET.iterparse(f):
                if el.tag != ns + "row":
                    continue
                out = []
                for c in el.findall(ns + "c"):
                    v = c.find(ns + "v")
                    if c.get("t") == "s" and v is not None and v.text:
                        if shared is None:
                            shared = ["".join(t.text or "" for t in si.iter(ns + "t"))
                                      for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(ns + "si")]
                        out.append(shared[int(v.text)] if int(v.text) < len(shared) else "")
                    elif c.get("t") == "inlineStr":
                        out.append("".join(t.text or "" for t in c.iter(ns + "t")))
                    else:
                        out.append(v.text or "" if v is not None else "")
                if any(x.strip() for x in out):
                    return out
                el.clear()
    return []


def read_delimited(path: str) -> list[list[str]]:
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        sample = f.read(8192)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel_tab if "\t" in sample and "," not in sample else csv.excel
        return [r for r in csv.reader(f, dialect)]


def read_rows(path: str, sheet: str | None = None) -> list[list[str]]:
    if os.path.splitext(path)[1].lower() in (".xlsx", ".xlsm"):
        return read_xlsx(path, sheet)
    return read_delimited(path)


def read_table(path: str, sheet: str | None = None):
    """-> (header, rows). The first non-empty row is the header."""
    rows = read_rows(path, sheet)
    while rows and not any(x.strip() for x in rows[0]):
        rows.pop(0)
    if not rows:
        return [], []
    header = [h.strip() for h in rows[0]]
    body = [r for r in rows[1:] if any(x.strip() for x in r)]
    return header, body


# ------------------------------------------------------------------ writing Excel .xlsx without any extra library

_BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_SHEET_BAD = re.compile(r"[\[\]:*?/\\]")
# cell styles written to every workbook: index -> meaning
STYLE_PLAIN, STYLE_HEAD, STYLE_WRAP, STYLE_TITLE, STYLE_MUTED, STYLE_KEY = 0, 1, 2, 3, 4, 5

_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="4">
<font><sz val="11"/><name val="Calibri"/><family val="2"/></font>
<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/><family val="2"/></font>
<font><b/><sz val="15"/><color rgb="FF1F4FB0"/><name val="Calibri"/><family val="2"/></font>
<font><i/><sz val="10"/><color rgb="FF5A6472"/><name val="Calibri"/><family val="2"/></font>
</fonts>
<fills count="4">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF2B66D9"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFE7EEFC"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="2">
<border><left/><right/><top/><bottom/><diagonal/></border>
<border><left/><right/><top/><bottom style="thin"><color rgb="FF1F4FB0"/></bottom><diagonal/></border>
</borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="6">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="3" borderId="0" xfId="0" applyFill="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _col_letters(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _esc(text: str) -> str:
    return (_BAD_XML.sub("", text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def sheet_name(name: str, taken=()) -> str:
    """A name Excel accepts for a sheet: at most 31 characters, none of []:*?/\\ and not used yet."""
    base = _SHEET_BAD.sub(" ", name).strip().strip("'")[:31] or "Sheet"
    out, k = base, 2
    low = {t.lower() for t in taken}
    while out.lower() in low:
        tail = f" ({k})"
        out = base[:31 - len(tail)] + tail
        k += 1
    return out


def write_xlsx(path: str, sheets: list[dict]):
    """Write a workbook. Each sheet is a dict:

    name    sheet name
    rows    list of rows; a cell is text, a number, None, or (value, style) with one of the STYLE_ numbers
    header  True (default): the first row is a header: styled, frozen, with filter buttons
    widths  column widths in characters (optional)
    wrap    indexes of columns whose text wraps (optional)
    lists   {column index: [choices]} offered as a drop-down from row 2 down (other text is still allowed)"""
    names: list[str] = []
    for sh in sheets:
        names.append(sheet_name(str(sh.get("name") or "Sheet"), names))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        ct = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
              '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
              '<Default Extension="xml" ContentType="application/xml"/>',
              '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
              '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>']
        for i in range(len(sheets)):
            ct.append(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
                      'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
        ct.append("</Types>")
        z.writestr("[Content_Types].xml", "".join(ct))
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                   'Target="xl/workbook.xml"/></Relationships>')
        wb = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
              '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
              'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>']
        rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
        for i, nm in enumerate(names):
            wb.append(f'<sheet name="{_esc(nm).replace(chr(34), "&quot;")}" sheetId="{i + 1}" r:id="rId{i + 1}"/>')
            rels.append(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                        f'Target="worksheets/sheet{i + 1}.xml"/>')
        wb.append("</sheets></workbook>")
        rels.append(f'<Relationship Id="rId{len(names) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
                    'Target="styles.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", "".join(wb))
        z.writestr("xl/_rels/workbook.xml.rels", "".join(rels))
        z.writestr("xl/styles.xml", _STYLES)
        for i, sh in enumerate(sheets):
            rows = sh.get("rows") or []
            header = sh.get("header", True) and bool(rows)
            wrap = set(sh.get("wrap") or ())
            ncols = max((len(r) for r in rows), default=0)
            x = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
                 '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">']
            if header:
                x.append('<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                         '</sheetView></sheetViews>')
            widths = list(sh.get("widths") or [])
            if widths:
                x.append("<cols>")
                for c, w in enumerate(widths):
                    if w:
                        x.append(f'<col min="{c + 1}" max="{c + 1}" width="{float(w):.2f}" customWidth="1"/>')
                x.append("</cols>")
            x.append("<sheetData>")
            for r, cells in enumerate(rows):
                if not any(c is not None and c != "" for c in cells):
                    continue
                x.append(f'<row r="{r + 1}"' + (' ht="30" customHeight="1"' if header and r == 0 else "") + ">")
                for c, cell in enumerate(cells):
                    style = None
                    if isinstance(cell, tuple):
                        cell, style = cell
                    if cell is None or cell == "":
                        continue
                    if style is None:
                        style = STYLE_HEAD if header and r == 0 else (STYLE_WRAP if c in wrap else STYLE_PLAIN)
                    ref = f"{_col_letters(c)}{r + 1}"
                    if isinstance(cell, bool):
                        cell = "yes" if cell else "no"
                    if isinstance(cell, (int, float)) and cell == cell and abs(cell) != float("inf"):
                        x.append(f'<c r="{ref}" s="{style}"><v>{cell!r}</v></c>')
                    else:
                        x.append(f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{_esc(str(cell))}</t></is></c>')
                x.append("</row>")
            x.append("</sheetData>")
            if header and ncols:
                x.append(f'<autoFilter ref="A1:{_col_letters(ncols - 1)}{max(1, len(rows))}"/>')
            lists = {c: v for c, v in (sh.get("lists") or {}).items() if v}
            if lists:
                x.append(f'<dataValidations count="{len(lists)}">')
                for c, choices in lists.items():
                    text = ",".join(str(v).replace('"', "'").replace(",", " ") for v in choices)[:250]
                    col = _col_letters(c)
                    x.append(f'<dataValidation type="list" allowBlank="1" showInputMessage="0" showErrorMessage="0" '
                             f'sqref="{col}2:{col}5000"><formula1>"{_esc(text)}"</formula1></dataValidation>')
                x.append("</dataValidations>")
            x.append("</worksheet>")
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml", "".join(x))
