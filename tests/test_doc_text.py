"""Reading the lecturer's files for the lab wizard (backend/doc_text.py): Word
and PowerPoint with the standard library, in reading order, with tables and
speaker notes. The files are built here, in code."""
import io
import zipfile

import pytest

from backend import doc_text

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
MC = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
SLIDE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
NOTES_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"


def _zip(parts: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types/>')
        for name, text in parts.items():
            z.writestr(name, text)
    return buf.getvalue()


def _p(text: str, style: str = "", numbered: bool = False) -> str:
    ppr = ""
    if style:
        ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>'
    elif numbered:
        ppr = '<w:pPr><w:numPr><w:ilvl w:val="1"/><w:numId w:val="3"/></w:numPr></w:pPr>'
    return f"<w:p>{ppr}<w:r><w:t>{text}</w:t></w:r></w:p>"


def make_docx() -> bytes:
    body = "".join([
        _p("Lab 3: loops", style="Title"),
        _p("Part A", style="Heading1"),
        # A run split in two, a tab and a line break inside one paragraph.
        '<w:p><w:r><w:t xml:space="preserve">Print the </w:t></w:r><w:r><w:t>squares</w:t><w:tab/>'
        "<w:t>of 1 to 5</w:t><w:br/><w:t>one per line.</w:t></w:r></w:p>",
        _p("Use a for loop", numbered=True),
        # A deleted word (tracked changes) is not text.
        '<w:p><w:r><w:t xml:space="preserve">Run it </w:t></w:r><w:del><w:r><w:delText>twice</w:delText></w:r></w:del>'
        "<w:r><w:t>once.</w:t></w:r></w:p>",
        # A text box: Word writes it twice (the drawing and an old-style copy); read it once.
        f'<w:p><w:r><mc:AlternateContent {MC}><mc:Choice Requires="wps"><w:drawing><w:txbxContent>'
        "<w:p><w:r><w:t>Box note</w:t></w:r></w:p></w:txbxContent></w:drawing></mc:Choice>"
        "<mc:Fallback><w:pict><w:txbxContent><w:p><w:r><w:t>Box note</w:t></w:r></w:p></w:txbxContent>"
        "</w:pict></mc:Fallback></mc:AlternateContent></w:r></w:p>",
        "<w:tbl><w:tr><w:tc>" + _p("Input") + "</w:tc><w:tc>" + _p("Output") + "</w:tc></w:tr>"
        "<w:tr><w:tc>" + _p("3") + "</w:tc><w:tc>" + _p("9") + "</w:tc></w:tr></w:tbl>",
        f'<w:sdt><w:sdtContent>{_p("Inside a content control")}</w:sdtContent></w:sdt>',
        _p("The end"),
    ])
    doc = f'<?xml version="1.0" encoding="UTF-8"?><w:document {W}><w:body>{body}<w:sectPr/></w:body></w:document>'
    return _zip({"word/document.xml": doc})


def _sp(text: str, ph: str = "", lvl: int = 0) -> str:
    placeholder = f'<p:ph type="{ph}"/>' if ph else ""
    nv = f'<p:nvSpPr><p:cNvPr id="1" name="x"/><p:cNvSpPr/><p:nvPr>{placeholder}</p:nvPr></p:nvSpPr>'
    ppr = f'<a:pPr lvl="{lvl}"/>' if lvl else ""
    paras = "".join(f"<a:p>{ppr}<a:r><a:t>{line}</a:t></a:r></a:p>" for line in text.split("|"))
    return f"<p:sp>{nv}<p:txBody><a:bodyPr/>{paras}</p:txBody></p:sp>"


def _slide(shapes: str, hidden: bool = False) -> str:
    show = ' show="0"' if hidden else ""
    return (f'<?xml version="1.0"?><p:sld {P} {A} {R}{show}><p:cSld><p:spTree>{shapes}'
            "</p:spTree></p:cSld></p:sld>")


def make_pptx() -> bytes:
    table = ("<p:graphicFrame><a:graphic><a:graphicData><a:tbl>"
             "<a:tr><a:tc><a:txBody><a:p><a:r><a:t>cmd</a:t></a:r></a:p></a:txBody></a:tc>"
             "<a:tc><a:txBody><a:p><a:r><a:t>what it does</a:t></a:r></a:p></a:txBody></a:tc></a:tr>"
             "<a:tr><a:tc><a:txBody><a:p><a:r><a:t>git log</a:t></a:r></a:p></a:txBody></a:tc>"
             "<a:tc><a:txBody><a:p><a:r><a:t>the history</a:t></a:r></a:p></a:txBody></a:tc></a:tr>"
             "</a:tbl></a:graphicData></a:graphic></p:graphicFrame>")
    # The file named slide2.xml is shown first: the order comes from presentation.xml.
    first = _slide(_sp("Git basics", ph="title") + _sp("Commit often|Small commits", lvl=0)
                   + _sp("7", ph="sldNum") + table)
    second = _slide(_sp("Branches", ph="ctrTitle") + f"<p:grpSp>{_sp('Inside a group', lvl=1)}</p:grpSp>")
    notes = (f'<?xml version="1.0"?><p:notes {P} {A}><p:cSld><p:spTree>'
             + _sp("", ph="sldImg") + _sp("Ask who used git before", ph="body") + _sp("7", ph="sldNum")
             + "</p:spTree></p:cSld></p:notes>")
    pres = (f'<?xml version="1.0"?><p:presentation {P} {R}><p:sldIdLst>'
            '<p:sldId id="256" r:id="rId9"/><p:sldId id="257" r:id="rId2"/><p:sldId id="258" r:id="rId4"/>'
            "</p:sldIdLst></p:presentation>")
    pres_rels = (f'<?xml version="1.0"?><Relationships xmlns="{RELS}">'
                 f'<Relationship Id="rId2" Type="{SLIDE_REL}" Target="slides/slide1.xml"/>'
                 f'<Relationship Id="rId9" Type="{SLIDE_REL}" Target="slides/slide2.xml"/>'
                 f'<Relationship Id="rId4" Type="{SLIDE_REL}" Target="/ppt/slides/slide3.xml"/>'
                 "</Relationships>")
    slide2_rels = (f'<?xml version="1.0"?><Relationships xmlns="{RELS}">'
                   f'<Relationship Id="rId1" Type="{NOTES_REL}" Target="../notesSlides/notesSlide1.xml"/>'
                   "</Relationships>")
    return _zip({
        "ppt/presentation.xml": pres,
        "ppt/_rels/presentation.xml.rels": pres_rels,
        "ppt/slides/slide2.xml": first,
        "ppt/slides/_rels/slide2.xml.rels": slide2_rels,
        "ppt/notesSlides/notesSlide1.xml": notes,
        "ppt/slides/slide1.xml": second,
        "ppt/slides/slide3.xml": _slide(_sp("Backup slide"), hidden=True),
    })


def make_pdf(text: str = "Hello PDF lab") -> bytes:
    """A one-page PDF with a line of text (the cross-reference table computed)."""
    stream = f"BT /F1 24 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def test_word_in_reading_order_with_headings_lists_and_tables():
    text = doc_text.extract("lab.docx", make_docx())["text"]
    lines = text.splitlines()
    assert lines[0] == "# Lab 3: loops" and lines[1] == "## Part A"
    assert "Print the squares\tof 1 to 5\none per line." in text
    assert "  - Use a for loop" in lines
    assert "Run it once." in text and "twice" not in text
    assert text.count("Box note") == 1
    assert "| Input | Output |" in lines and "| 3 | 9 |" in lines
    assert "Inside a content control" in text
    order = [text.index(s) for s in ("Part A", "Print the", "Use a for loop", "| Input", "Inside a content", "The end")]
    assert order == sorted(order)


def test_powerpoint_slides_in_show_order_with_tables_and_notes():
    got = doc_text.extract("talk.pptx", make_pptx())
    text = got["text"]
    assert got["pages"] == 3
    one, two, three = (text.index(f"## Slide {n}") for n in (1, 2, 3))
    assert one < text.index("### Git basics") < text.index("Commit often") < two
    assert text.index("| git log | the history |") < two
    assert two < text.index("### Branches") < text.index("  Inside a group") < three
    assert "## Slide 3 (hidden)" in text and "Backup slide" in text
    # Speaker notes belong to their slide; the slide number placeholders are left out.
    assert one < text.index("Speaker notes:") < text.index("Ask who used git before") < two
    assert "\n7\n" not in text and not text.endswith("7")


def test_kind_is_checked_against_the_bytes():
    assert doc_text.kind_of("a.docx") == "docx" and doc_text.kind_of("B.PPTX") == "pptx"
    assert doc_text.kind_of("notes.txt") is None and doc_text.kind_of("old.doc") is None
    assert doc_text.kind_of("fake.pdf", b"PK\x03\x04...") is None
    assert doc_text.kind_of("fake.docx", b"%PDF-1.4") is None
    assert doc_text.kind_of("real.pdf", make_pdf()) == "pdf"
    with pytest.raises(doc_text.DocumentError):
        doc_text.extract("notes.txt", b"hello")
    with pytest.raises(doc_text.DocumentError):
        doc_text.extract("broken.docx", b"PK\x03\x04 not really a zip")


def test_a_file_with_a_dtd_is_refused():
    bomb = ('<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]>'
            f"<w:document {W}><w:body><w:p><w:r><w:t>&lol2;</w:t></w:r></w:p></w:body></w:document>")
    with pytest.raises(doc_text.DocumentError):
        doc_text.extract("bomb.docx", _zip({"word/document.xml": bomb}))


def test_pdf_text_fallback():
    pytest.importorskip("pdfplumber")
    text, pages = doc_text.pdf_text(make_pdf("Squares of one to five"))
    assert pages == 1 and "## Page 1" in text and "Squares of one to five" in text
    assert doc_text.pdf_text(b"%PDF-1.4 broken") == (None, None)
    assert doc_text.pdf_pages(make_pdf()) == 1 and doc_text.pdf_pages(b"%PDF-1.4 broken") is None
