"""导出：把一本日记拼成 Markdown 或 Word。"""
from __future__ import annotations

from pathlib import Path

from . import db


def _pages(book_id: str):
    for p in db.pages_of(book_id):
        page = db.load_page(p["id"])
        if page:
            yield p, page


def _is_header(text: str) -> bool:
    """页首那种 `Date: 2023.1.29 Page: 周日` 的印刷表头，导出时丢掉。"""
    t = text.strip()
    return len(t) < 60 and ("Page" in t or "Date" in t) and any(ch.isdigit() for ch in t)


def _body(page: dict, merge: bool) -> list[str]:
    from .textbuild import build_paragraphs, build_text

    if merge:
        out = [t for t in build_paragraphs(page["chars"]) if t.strip()]
    else:
        text, _, _ = build_text(page["chars"])
        out = [ln for ln in text.split("\n") if ln.strip()]
    if out and _is_header(out[0]):
        out = out[1:]
    return out


def markdown_text(book: dict, merge: bool = True) -> str:
    parts = [f"# {book['title']}\n"]
    for p, page in _pages(book["id"]):
        title = page["date"] or f"第 {p['page_no']} 页"
        body = "\n\n".join(_body(page, merge))
        parts.append(f"## {title}\n\n{body}\n")
    return "\n".join(parts)


def write_markdown(book: dict, path: str | Path, merge: bool = True) -> str:
    Path(path).write_text(markdown_text(book, merge), encoding="utf-8")
    return str(path)


def write_docx(book: dict, path: str | Path, merge: bool = True) -> str:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "微软雅黑"
    normal.font.size = doc.styles["Normal"].font.size
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    doc.add_heading(book["title"], 0)
    for p, page in _pages(book["id"]):
        doc.add_heading(page["date"] or f"第 {p['page_no']} 页", level=1)
        for line in _body(page, merge):
            par = doc.add_paragraph(line)
            par.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        for f in db.figures_of(p["id"]):
            if Path(f["path"]).exists():
                doc.add_picture(f["path"], width=Cm(11))
    doc.save(str(path))
    return str(path)
