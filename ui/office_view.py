"""Shows what is in a Word, Excel or PowerPoint file, for the pop-up (ui/viewer.py).

These files are zip files with XML inside, so no extra library and no Office is needed. It shows the
text, tables and pictures, not the exact layout. Everything stays in memory."""
import base64
import html
import io
import posixpath
import zipfile
from datetime import datetime, timedelta
from xml.etree import ElementTree

KINDS = {".docx", ".xlsx", ".pptx"}
BIGGEST_PART = 60 * 1024 * 1024     # unpacked; a small zip can hold something huge
MAX_ROWS, MAX_COLUMNS, MAX_SHEETS = 300, 40, 10
MAX_BLOCKS = 3000                   # paragraphs and table rows
MAX_PICTURES = 25
_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif"}


class _File:
    def __init__(self, data: bytes):
        self.zip = zipfile.ZipFile(io.BytesIO(data))
        self.pictures = 0

    def read(self, name: str) -> bytes:
        if self.zip.getinfo(name).file_size > BIGGEST_PART:
            raise ValueError("too big to show here")
        return self.zip.read(name)

    def xml(self, name: str):
        return ElementTree.fromstring(self.read(name))

    def links(self, name: str) -> dict:
        """id -> name of the part it points to."""
        folder, base = posixpath.split(name)
        try:
            rels = self.xml(f"{folder}/_rels/{base}.rels")
        except KeyError:
            return {}
        return {r.get("Id"): posixpath.normpath(posixpath.join(folder, r.get("Target", ""))).lstrip("/")
                for r in rels if r.get("TargetMode") != "External"}

    def picture(self, name: str) -> str:
        mime = _MIME.get(posixpath.splitext(name)[1].lower())
        if not mime or self.pictures >= MAX_PICTURES or name not in self.zip.namelist():
            return ""
        self.pictures += 1
        return f'<img alt="Picture" src="data:{mime};base64,{base64.b64encode(self.read(name)).decode()}">'


def _tag(node) -> str:
    return node.tag.rsplit("}", 1)[-1] if isinstance(node.tag, str) else ""


def _attr(node, name: str):
    return next((v for k, v in node.attrib.items() if k.rsplit("}", 1)[-1] == name), None)


def _children(node, name: str):
    return [c for c in node if _tag(c) == name]


def _find(node, name: str):
    return next((c for c in node.iter() if _tag(c) == name), None)


def _runs(paragraph, file, links) -> str:
    """The text and pictures of one paragraph, in order."""
    out = []
    for node in paragraph.iter():
        kind = _tag(node)
        if kind == "t":
            out.append(html.escape(node.text or ""))
        elif kind == "tab":
            out.append(" &emsp;")
        elif kind in ("br", "cr"):
            out.append("<br>")
        elif kind == "blip":
            out.append(file.picture(links.get(_attr(node, "embed"), "")))
    return "".join(out)


def _word(file) -> str:
    links, out = file.links("word/document.xml"), []

    def blocks(parent) -> None:
        for node in parent:
            if len(out) >= MAX_BLOCKS:
                return
            kind = _tag(node)
            if kind == "p":
                style = _find(node, "pStyle")
                name = (_attr(style, "val") or "").lower() if style is not None else ""
                text = _runs(node, file, links)
                if name.startswith(("heading", "title")):
                    out.append(f"<h3>{text}</h3>")
                elif _find(node, "numPr") is not None:
                    out.append(f"<p>&bull; {text}</p>")
                else:
                    out.append(f"<p>{text or '&nbsp;'}</p>")
            elif kind == "tbl":
                rows = ["<tr>" + "".join("<td>" + "<br>".join(_runs(p, file, links) for p in cell.iter() if _tag(p) == "p")
                                         + "</td>" for cell in _children(row, "tc")) + "</tr>"
                        for row in _children(node, "tr")[:MAX_ROWS]]
                out.append(f'<table>{"".join(rows)}</table>')
            elif kind in ("sdt", "sdtContent", "smartTag", "ins"):
                blocks(node)
    blocks(_find(file.xml("word/document.xml"), "body"))
    return "".join(out)


def _column(reference: str) -> int:
    number = 0
    for letter in reference:
        if not letter.isalpha():
            break
        number = number * 26 + ord(letter.upper()) - 64
    return number - 1


def _date_styles(file) -> set:
    """Which cell styles are dates. Excel saves a date as the number of days since 1900."""
    try:
        styles = file.xml("xl/styles.xml")
    except KeyError:
        return set()
    own = {n.get("numFmtId"): (n.get("formatCode") or "").lower() for n in styles.iter() if _tag(n) == "numFmt"}
    cells, dates = _find(styles, "cellXfs"), set()
    for i, style in enumerate(cells if cells is not None else []):
        number = style.get("numFmtId") or "0"
        code = own.get(number, "")
        if number in {"14", "15", "16", "17", "22"} or ("yy" in code or "dd" in code):
            dates.add(str(i))
    return dates


def _cell(cell, shared, dates) -> str:
    kind, value = cell.get("t"), next(iter(_children(cell, "v")), None)
    if kind == "inlineStr":
        return "".join(t.text or "" for t in cell.iter() if _tag(t) == "t")
    if value is None or value.text is None:
        return ""
    if kind == "s":
        return shared[int(value.text)]
    if kind == "b":
        return "TRUE" if value.text == "1" else "FALSE"
    if kind in ("str", "e"):
        return value.text
    number = float(value.text)
    if cell.get("s") in dates and 1 <= number < 200_000:
        when = datetime(1899, 12, 30) + timedelta(days=number)
        return f"{when:%d %b %Y}" + (f" {when:%H:%M}" if number % 1 else "")
    return f"{number:.10g}" if abs(number) < 1e15 else value.text


def _excel(file) -> str:
    try:
        shared = ["".join(t.text or "" for t in item.iter() if _tag(t) == "t")
                  for item in _children(file.xml("xl/sharedStrings.xml"), "si")]
    except KeyError:
        shared = []
    dates, links, out = _date_styles(file), file.links("xl/workbook.xml"), []
    sheets = [s for s in file.xml("xl/workbook.xml").iter() if _tag(s) == "sheet"]
    for sheet in sheets[:MAX_SHEETS]:
        part = links.get(_attr(sheet, "id"), "")
        if part not in file.zip.namelist():
            continue
        data, rows = _find(file.xml(part), "sheetData"), []
        for row in (data if data is not None else [])[:MAX_ROWS]:
            cells = {}
            for i, cell in enumerate(_children(row, "c")):
                column = _column(cell.get("r") or "") if cell.get("r") else i
                if column < MAX_COLUMNS:
                    cells[column] = _cell(cell, shared, dates)
            rows.append([cells.get(i, "") for i in range(max(cells, default=-1) + 1)])
        wide = max(map(len, rows), default=0)
        body = "".join("<tr>" + "".join(f"<td>{html.escape(v)}</td>" for v in r + [""] * (wide - len(r))) + "</tr>"
                       for r in rows)
        out.append(f'<h3>{html.escape(sheet.get("name") or "")}</h3>'
                   + (f"<table>{body}</table>" if body else "<p>Empty</p>"))
    return "".join(out)


def _slides(file) -> str:
    links, out = file.links("ppt/presentation.xml"), []
    order = [links.get(_attr(s, "id") if "}" not in "".join(s.attrib) else
                       next(v for k, v in s.attrib.items() if k.endswith("}id")), "")
             for s in file.xml("ppt/presentation.xml").iter() if _tag(s) == "sldId"]
    for number, part in enumerate(order, 1):
        slide, own = file.xml(part), file.links(part)
        lines = [f"<p>{text}</p>" for p in slide.iter() if _tag(p) == "p" and (text := _runs(p, file, own))]
        pictures = [file.picture(own.get(_attr(b, "embed"), "")) for b in slide.iter() if _tag(b) == "blip"]
        out.append(f'<h3>Slide {number}</h3>{"".join(lines)}{"".join(pictures)}')
    return "".join(out)


def to_html(kind: str, data: bytes) -> str:
    """HTML of a file that ends with `kind`. All text from the file is escaped."""
    return {".docx": _word, ".xlsx": _excel, ".pptx": _slides}[kind](_File(data))
