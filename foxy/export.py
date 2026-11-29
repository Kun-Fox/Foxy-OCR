"""导出：把一本日记拼成 Markdown 或 Word。"""
from __future__ import annotations

from pathlib import Path

from . import db


def _pages(book_id: str):
    for p in db.pages_of(book_id):
        page = db.load_page(p["id"])
        if page:
            yield p, page


def markdown_text(book: dict) -> str:
    from .textbuild import build_text

    parts = [f"# {book['title']}\n"]
    for p, page in _pages(book["id"]):
        title = page["date"] or f"第 {p['page_no']} 页"
        text, _, _ = build_text(page["chars"])
        parts.append(f"## {title}\n\n{text}\n")
    return "\n".join(parts)


def write_markdown(book: dict, path: str | Path) -> str:
    Path(path).write_text(markdown_text(book), encoding="utf-8")
    return str(path)


def write_docx(book: dict, path: str | Path) -> str:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm

    from .textbuild import build_text

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "微软雅黑"
    normal.font.size = doc.styles["Normal"].font.size
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    doc.add_heading(book["title"], 0)
    for p, page in _pages(book["id"]):
        doc.add_heading(page["date"] or f"第 {p['page_no']} 页", level=1)
        text, _, _ = build_text(page["chars"])
        for line in text.split("\n"):
            if line.strip():
                par = doc.add_paragraph(line)
                par.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        for f in db.figures_of(p["id"]):
            if Path(f["path"]).exists():
                doc.add_picture(f["path"], width=Cm(11))
    doc.save(str(path))
    return str(path)
