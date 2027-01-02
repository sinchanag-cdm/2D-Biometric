"""Word, Excel and PowerPoint files in the pop-up: ui/office_view.py."""
import io
import zipfile

import pytest

from ui.office_view import to_html

W = 'xmlns:w="http://w" xmlns:a="http://a" xmlns:r="http://r"'
PNG = b"\x89PNG fake"


def _zip(parts) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return out.getvalue()


def docx(text="Hello <script>"):
    from html import escape
    return _zip({
        "word/document.xml": f'<w:document {W}><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Report</w:t>'
                             f'</w:r></w:p><w:p><w:r><w:t>{escape(text)}</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>A1</w:t>'
                             f'</w:r></w:p></w:tc><w:tc><w:p/></w:tc></w:tr></w:tbl><w:p><w:r><a:blip r:embed="p1"/></w:r></w:p></w:body></w:document>',
        "word/_rels/document.xml.rels": '<R><L Id="p1" Target="media/x.png"/><L Id="p2" TargetMode="External" Target="http://x"/></R>',
        "word/media/x.png": PNG})


def test_word():
    shown = to_html(".docx", docx())
    assert "<h3>Report</h3>" in shown and "Hello &lt;script&gt;" in shown and "<script>" not in shown
    assert "<td>A1</td>" in shown and 'src="data:image/png;base64,' in shown


def test_excel():
    shown = to_html(".xlsx", _zip({
        "xl/workbook.xml": f'<workbook {W}><sheets><sheet name="Money &amp; more" r:id="s1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<R><L Id="s1" Target="worksheets/sheet1.xml"/></R>',
        "xl/sharedStrings.xml": "<sst><si><t>Name</t></si><si><r><t>Pri</t></r><r><t>ya</t></r></si></sst>",
        "xl/styles.xml": '<s><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></s>',
        "xl/worksheets/sheet1.xml": '<w><sheetData><row><c r="A1" t="s"><v>0</v></c><c r="C1" t="s"><v>1</v></c></row>'
                                    '<row><c r="A2"><v>12.50</v></c><c r="B2" s="1"><v>46389</v></c><c r="C2" t="b"><v>1</v></c></row>'
                                    "</sheetData></w>"}))
    assert "<h3>Money &amp; more</h3>" in shown
    assert "<tr><td>Name</td><td></td><td>Priya</td></tr><tr><td>12.5</td><td>02 Jan 2027</td><td>TRUE</td></tr>" in shown


def test_powerpoint_in_the_order_of_the_slides():
    slide = '<p {0}><a:p><a:r><a:t>{1}</a:t></a:r></a:p></p>'
    shown = to_html(".pptx", _zip({
        "ppt/presentation.xml": f'<p {W}><sldId id="256" r:id="b"/><sldId id="257" r:id="a"/></p>',
        "ppt/_rels/presentation.xml.rels": '<R><L Id="a" Target="slides/slide1.xml"/><L Id="b" Target="slides/slide2.xml"/></R>',
        "ppt/slides/slide1.xml": slide.format(W, "second"), "ppt/slides/slide2.xml": slide.format(W, "first")}))
    assert shown.index("Slide 1") < shown.index("first") < shown.index("Slide 2") < shown.index("second")


def test_something_huge_or_broken_is_refused(monkeypatch):
    from ui import office_view
    monkeypatch.setattr(office_view, "BIGGEST_PART", 50)
    with pytest.raises(ValueError):
        to_html(".docx", docx())
    with pytest.raises(Exception):
        to_html(".xlsx", b"not a zip")
