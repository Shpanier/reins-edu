"""The text of the lecturer's files for the lab wizard (backend/wizard.py):
Word (.docx), PowerPoint (.pptx) and PDF.

A .docx or .pptx file is a zip of XML parts, so it is read with the standard
library alone (zipfile + xml.etree), in reading order: a Word file's
paragraphs and tables as they appear in the document, a presentation's slides
in the order they are shown, each with a "Slide N" marker, its text (tables
included) and its speaker notes. A PDF goes to the model as it is (backend/
wizard.py); its text is read here too, with pdfplumber when it is installed
(the agents' library brings it), as a fallback for a PDF too large to send.
"""
import io
import posixpath
import re
import zipfile
from typing import Any, Optional
from xml.etree import ElementTree as ET

MAX_FILES = 5
MAX_BYTES = 20_000_000
KINDS = {".docx": "docx", ".pptx": "pptx", ".pdf": "pdf"}
LABELS = {"docx": "Word", "pptx": "PowerPoint", "pdf": "PDF"}

# An XML part larger than this is not text a lecturer wrote (a zip bomb, or an
# embedded data dump): it is skipped.
_PART_MAX = 40_000_000
# A PDF's text: at most this many pages are read.
_PDF_PAGES = 400

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"


class DocumentError(ValueError):
    """A file that can't be read (not the kind its name says, damaged)."""


def kind_of(filename: str, data: bytes = b"") -> Optional[str]:
    """'docx', 'pptx' or 'pdf' by the file's name, checked against its first
    bytes when they are given; None for anything else."""
    ext = posixpath.splitext((filename or "").lower())[1]
    kind = KINDS.get(ext)
    if kind is None or not data:
        return kind
    if kind == "pdf":
        return kind if data[:1024].lstrip().startswith(b"%PDF-") else None
    return kind if data[:4] == b"PK\x03\x04" else None


def extract(filename: str, data: bytes) -> dict[str, Any]:
    """{kind, text, pages}: the file's text in reading order. `pages` is the
    number of pages (PDF) or slides (PowerPoint), when known. Raises
    DocumentError for a file that can't be read. (The wizard reads a PDF's
    text only when the PDF can't go to the model as it is: pdf_text.)"""
    kind = kind_of(filename, data)
    if kind is None:
        raise DocumentError(f"{filename}: not a Word, PowerPoint or PDF file")
    if kind == "docx":
        return {"kind": kind, "text": docx_text(data), "pages": None}
    if kind == "pptx":
        text, slides = _pptx(data)
        return {"kind": kind, "text": text, "pages": slides}
    text, pages = pdf_text(data)
    return {"kind": kind, "text": text, "pages": pages}


# --- reading the zip safely ------------------------------------------------------------

def _open(data: bytes) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise DocumentError("the file is damaged (not a valid Office file)")


def _xml(z: zipfile.ZipFile, name: str) -> Optional[ET.Element]:
    """One XML part, or None when it is missing or too large. A part with a
    DTD is refused: Office files never have one, and entities are the way to
    make a small file expand without end."""
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > _PART_MAX:
        return None
    raw = z.read(info)
    if re.search(rb"<!(?:DOCTYPE|ENTITY)", raw[:4096], re.I) or b"<!ENTITY" in raw:
        raise DocumentError("the file holds XML this reader doesn't accept")
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        raise DocumentError(f"the file is damaged ({name} isn't valid XML)")


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, dict[str, str]]:
    """The relationships of a part: {id: {target (a path in the zip), type}}."""
    folder, name = posixpath.split(part)
    root = _xml(z, posixpath.join(folder, "_rels", name + ".rels"))
    out = {}
    for rel in (root if root is not None else []):
        if rel.tag != f"{_PR}Relationship" or rel.get("TargetMode") == "External":
            continue
        target = rel.get("Target", "")
        path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
        out[rel.get("Id", "")] = {"target": path, "type": rel.get("Type", "")}
    return out


def _children(el: ET.Element):
    """An element's children, with markup-compatibility wrappers opened (the
    first choice only, so a text box isn't read twice)."""
    for child in el:
        if child.tag == f"{_MC}AlternateContent":
            choice = child.find(f"{_MC}Choice")
            if choice is None:
                choice = child.find(f"{_MC}Fallback")
            if choice is not None:
                yield from _children(choice)
        else:
            yield child


# --- Word ----------------------------------------------------------------------------

_HEADING = re.compile(r"^(?:heading|כותרת)\s*(\d)$", re.I)


def docx_text(data: bytes) -> str:
    with _open(data) as z:
        root = _xml(z, "word/document.xml")
        if root is None:
            raise DocumentError("no document text in this Word file")
        body = root.find(f"{_W}body")
        lines: list[str] = []
        if body is not None:
            _docx_block(body, lines)
    return _tidy("\n".join(lines))


def _docx_block(el: ET.Element, lines: list[str]) -> None:
    for child in _children(el):
        if child.tag == f"{_W}p":
            text = _docx_paragraph(child)
            if text.strip():
                lines.append(_docx_prefix(child) + text)
            elif lines and lines[-1]:
                lines.append("")
        elif child.tag == f"{_W}tbl":
            lines.extend(_docx_table(child))
            lines.append("")
        elif child.tag == f"{_W}sdt":  # a content control: its content
            content = child.find(f"{_W}sdtContent")
            if content is not None:
                _docx_block(content, lines)
        elif child.tag in (f"{_W}customXml", f"{_W}ins"):
            _docx_block(child, lines)


def _docx_paragraph(p: ET.Element) -> str:
    out: list[str] = []

    def walk(el: ET.Element) -> None:
        for child in _children(el):
            tag = child.tag
            if tag == f"{_W}t":
                out.append(child.text or "")
            elif tag == f"{_W}tab":
                out.append("\t")
            elif tag in (f"{_W}br", f"{_W}cr"):
                out.append("\n")
            elif tag == f"{_W}noBreakHyphen":
                out.append("-")
            elif tag in (f"{_W}del", f"{_W}pPr", f"{_W}rPr", f"{_W}instrText"):
                continue  # deleted text (tracked changes), formatting, field codes
            elif tag == f"{_W}p":
                text = _docx_paragraph(child)  # a paragraph in a text box
                if text.strip():
                    out.append("\n" + text)
            else:
                walk(child)

    walk(p)
    return "".join(out).rstrip()


def _docx_prefix(p: ET.Element) -> str:
    ppr = p.find(f"{_W}pPr")
    if ppr is None:
        return ""
    style = ppr.find(f"{_W}pStyle")
    sid = (style.get(f"{_W}val") or "") if style is not None else ""
    if sid.lower() in ("title", "subtitle"):
        return "# "
    m = _HEADING.match(sid)
    if m:
        return "#" * min(6, int(m.group(1)) + 1) + " "
    num = ppr.find(f"{_W}numPr")
    if num is not None:
        lvl = num.find(f"{_W}ilvl")
        depth = int(lvl.get(f"{_W}val", "0")) if lvl is not None and (lvl.get(f"{_W}val") or "0").isdigit() else 0
        return "  " * depth + "- "
    return ""


def _docx_table(tbl: ET.Element) -> list[str]:
    rows = []
    for tr in tbl.iter(f"{_W}tr"):
        if tr.find(f"{_W}tc") is None:
            continue
        cells = []
        for tc in tr.findall(f"{_W}tc"):
            parts: list[str] = []
            _docx_block(tc, parts)
            cells.append(" / ".join(x.strip() for x in parts if x.strip()).replace("|", "\\|").replace("\n", " "))
        rows.append("| " + " | ".join(cells) + " |")
    return rows


# --- PowerPoint ------------------------------------------------------------------------

_SKIP_PLACEHOLDERS = {"sldNum", "dt", "ftr", "hdr", "sldImg"}


def pptx_text(data: bytes) -> str:
    return _pptx(data)[0]


def _pptx(data: bytes) -> tuple[str, int]:
    with _open(data) as z:
        pres = _xml(z, "ppt/presentation.xml")
        if pres is None:
            raise DocumentError("no slides in this PowerPoint file")
        rels = _rels(z, "ppt/presentation.xml")
        order = []
        lst = pres.find(f"{_P}sldIdLst")
        for sld in (lst if lst is not None else []):
            rel = rels.get(sld.get(f"{_R}id", ""))
            if rel:
                order.append(rel["target"])
        out: list[str] = []
        for n, part in enumerate(order, 1):
            slide = _xml(z, part)
            if slide is None:
                continue
            hidden = slide.get("show") == "0"
            out.append(f"## Slide {n}" + (" (hidden)" if hidden else ""))
            body = _pptx_shapes(slide)
            if body:
                out.extend(body)
            notes_part = next((r["target"] for r in _rels(z, part).values()
                               if r["type"].endswith("/notesSlide")), None)
            notes = _xml(z, notes_part) if notes_part else None
            if notes is not None:
                said = _pptx_shapes(notes, only_body=True)
                if said:
                    out.append("Speaker notes:")
                    out.extend(said)
            out.append("")
    return _tidy("\n".join(out)), len(order)


def _pptx_shapes(root: ET.Element, only_body: bool = False) -> list[str]:
    tree = root.find(f"{_P}cSld/{_P}spTree")
    lines: list[str] = []
    if tree is not None:
        _pptx_tree(tree, lines, only_body)
    return lines


def _pptx_tree(tree: ET.Element, lines: list[str], only_body: bool) -> None:
    for shape in _children(tree):
        if shape.tag == f"{_P}grpSp":
            _pptx_tree(shape, lines, only_body)
        elif shape.tag == f"{_P}sp":
            ph = shape.find(f"{_P}nvSpPr/{_P}nvPr/{_P}ph")
            ptype = ph.get("type", "body") if ph is not None else None
            if ptype in _SKIP_PLACEHOLDERS or (only_body and ptype != "body"):
                continue
            body = shape.find(f"{_P}txBody")
            if body is None:
                continue
            title = ptype in ("title", "ctrTitle")
            for para in body.findall(f"{_A}p"):
                text = _pptx_paragraph(para)
                if not text.strip():
                    continue
                if title:
                    lines.append("### " + text.replace("\n", " "))
                else:
                    ppr = para.find(f"{_A}pPr")
                    lvl = ppr.get("lvl", "0") if ppr is not None else "0"
                    lines.append("  " * (int(lvl) if lvl.isdigit() else 0) + text)
        elif shape.tag == f"{_P}graphicFrame":
            for tbl in shape.iter(f"{_A}tbl"):
                for tr in tbl.findall(f"{_A}tr"):
                    cells = []
                    for tc in tr.findall(f"{_A}tc"):
                        texts = [_pptx_paragraph(p) for p in tc.iter(f"{_A}p")]
                        cells.append(" / ".join(t.strip() for t in texts if t.strip()).replace("|", "\\|")
                                     .replace("\n", " "))
                    lines.append("| " + " | ".join(cells) + " |")


def _pptx_paragraph(p: ET.Element) -> str:
    out = []
    for child in p:
        if child.tag in (f"{_A}r", f"{_A}fld"):
            t = child.find(f"{_A}t")
            out.append((t.text or "") if t is not None else "")
        elif child.tag == f"{_A}br":
            out.append("\n")
    return "".join(out).rstrip()


# --- PDF ----------------------------------------------------------------------------

def pdf_pages(data: bytes) -> Optional[int]:
    """How many pages a PDF has (quick: no text is read), or None when it
    can't be told."""
    try:
        import pdfplumber
    except ImportError:
        found = len(re.findall(rb"/Type\s*/Page(?![s\w])", data))
        return found or None
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return len(pdf.pages)
    except Exception:
        return None


def pdf_text(data: bytes) -> tuple[Optional[str], Optional[int]]:
    """(text with a "Page N" marker per page, number of pages), or (None,
    None) when no PDF library is installed or the file can't be read."""
    try:
        import pdfplumber  # installed with the agents' library (crewai)
    except ImportError:
        return None, None
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = len(pdf.pages)
            out = []
            for n, page in enumerate(pdf.pages[:_PDF_PAGES], 1):
                text = (page.extract_text() or "").strip()
                if text:
                    out.append(f"## Page {n}\n{text}\n")
            return _tidy("\n".join(out)), pages
    except Exception:  # a damaged or encrypted PDF: the model may still read it
        return None, None


def _tidy(text: str) -> str:
    """No runs of blank lines, no trailing spaces."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    out: list[str] = []
    for line in lines:
        if not line and (not out or not out[-1]):
            continue
        out.append(line)
    return "\n".join(out).strip()
