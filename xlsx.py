"""Minimal .xlsx reader (standard library only): sheet name -> rows of cell values.

Dates come back as `datetime.date`, numbers as int/float, text as str. Enough for simple
lists such as the ITV document; formulas return their cached value."""
import datetime
import io
import re
import zipfile
import xml.etree.ElementTree as ET

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
       "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
_MAX_UNPACKED = 20_000_000  # refuse zip bombs


def _column(ref):
    letters = re.match(r"[A-Z]+", ref).group()
    index = 0
    for letter in letters:
        index = index * 26 + ord(letter) - 64
    return index - 1


def _date_styles(archive):
    if "xl/styles.xml" not in archive.namelist():
        return set()
    styles = ET.fromstring(archive.read("xl/styles.xml"))
    custom = {int(n.get("numFmtId")): n.get("formatCode", "") for n in styles.findall("m:numFmts/m:numFmt", _NS)}
    result = set()
    for index, xf in enumerate(styles.findall("m:cellXfs/m:xf", _NS)):
        format_id = int(xf.get("numFmtId", 0))
        code = re.sub(r'"[^"]*"|\[[^\]]*\]', "", custom.get(format_id, "")).lower()
        if 14 <= format_id <= 22 or 45 <= format_id <= 47 or (code and re.search(r"[dy]", code)):
            result.add(index)
    return result


def read_workbook(data):
    """Return {sheet name: [row values...]} for an .xlsx file given as bytes."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("This is not an Excel .xlsx file.") from None
    if sum(info.file_size for info in archive.infolist()) > _MAX_UNPACKED:
        raise ValueError("The Excel file is too large.")
    try:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            for item in ET.fromstring(archive.read("xl/sharedStrings.xml")).findall("m:si", _NS):
                shared.append("".join(t.text or "" for t in item.iter("{%s}t" % _NS["m"])))
        dates = _date_styles(archive)
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        links = {r.get("Id"): r.get("Target") for r in ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))}
        sheets = {}
        for sheet in workbook.findall("m:sheets/m:sheet", _NS):
            target = links[sheet.get("{%s}id" % _NS["r"])].lstrip("/")
            path = target if target.startswith("xl/") else "xl/" + target
            rows = []
            for row in ET.fromstring(archive.read(path)).findall("m:sheetData/m:row", _NS):
                values = []
                for cell in row.findall("m:c", _NS):
                    index = _column(cell.get("r", "A1")) if cell.get("r") else len(values)
                    values += [None] * (index - len(values))
                    kind, raw = cell.get("t"), cell.find("m:v", _NS)
                    if kind == "inlineStr":
                        value = "".join(t.text or "" for t in cell.iter("{%s}t" % _NS["m"]))
                    elif raw is None:
                        value = None
                    elif kind == "s":
                        value = shared[int(raw.text)]
                    elif kind in ("str", "e"):
                        value = raw.text
                    elif kind == "b":
                        value = raw.text == "1"
                    else:
                        number = float(raw.text)
                        if int(cell.get("s", 0)) in dates:
                            value = datetime.date(1899, 12, 30) + datetime.timedelta(days=int(number))
                        else:
                            value = int(number) if number.is_integer() else number
                    values.append(value)
                rows.append(values)
            sheets[sheet.get("name")] = rows
        return sheets
    except (KeyError, ET.ParseError, ValueError, IndexError) as exc:
        raise ValueError(f"The Excel file could not be read ({exc}).") from None


# ---------------------------------------------------------------- writing (one simple sheet)
_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="1"><numFmt numFmtId="164" formatCode="#,##0.00 &quot;&#8364;&quot;"/></numFmts>
<fonts count="3"><font><sz val="10"/><name val="Arial"/></font><font><b/><sz val="10"/><name val="Arial"/></font><font><b/><sz val="13"/><name val="Arial"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFE8EFE4"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="6"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/><xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/><xf numFmtId="164" fontId="1" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/><xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>
</styleSheet>"""
STYLE = {"bold": 1, "euro": 2, "euro_bold": 3, "head": 4, "title": 5}


def _cell_ref(row, col):
    letters = ""
    col += 1
    while col:
        col, rest = divmod(col - 1, 26)
        letters = chr(65 + rest) + letters
    return f"{letters}{row}"


def _escape(value):
    return (str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def write_workbook(sheet_name, rows, widths=()):
    """An .xlsx file (bytes) with one sheet. `rows`: lists of cells; a cell is a value or (value, style name).
    Numbers stay numbers (so the totals can be added in Excel); text is written inline."""
    xml_rows = []
    for r, row in enumerate(rows, 1):
        cells = []
        for c, cell in enumerate(row):
            value, style = cell if isinstance(cell, tuple) else (cell, "")
            if value is None or value == "":
                if style:
                    cells.append(f'<c r="{_cell_ref(r, c)}" s="{STYLE[style]}"/>')
                continue
            s = f' s="{STYLE[style]}"' if style else ""
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                cells.append(f'<c r="{_cell_ref(r, c)}" t="inlineStr"{s}><is><t xml:space="preserve">{_escape(value)}</t></is></c>')
            else:
                cells.append(f'<c r="{_cell_ref(r, c)}"{s}><v>{value}</v></c>')
        xml_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
    cols = "".join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths, 1))
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             + (f"<cols>{cols}</cols>" if cols else "") + f'<sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
    name = _escape("".join(" " if ch in "[]:*?/\\" else ch for ch in sheet_name)[:31] or "Sheet1")
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="{name}" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": sheet,
        "xl/styles.xml": _STYLES,
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(path, content)
    return buffer.getvalue()
