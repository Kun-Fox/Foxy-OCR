"""导出：把一本日记拼成 Markdown 或 Word。"""
from __future__ import annotations

from pathlib import Path

from . import db


def _pages(book_id: str, progress=None, total: int | None = None):
    n = 0
    for p in db.pages_of(book_id):
        page = db.load_page(p["id"])
        if page:
            n += 1
            if progress is not None:
                progress(n, total or 0)
            yield p, page


def _is_header(text: str) -> bool:
    """页首那种 `Date: 2023.1.29 Page: 周日` 的印刷表头，导出时丢掉。

    OCR 常把 Date/Page 认残（Dae、Pag 之类），这里放宽成前缀匹配。
    """
    t = text.strip()
    low = t.lower()
    return len(t) < 60 and any(k in low for k in ("date", "dae", "page", "pag")) and any(ch.isdigit() for ch in t)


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


def _titles(book_id: str):
    """逐页给出标题：有日期就用日期，没日期就沿用上一天的日期标「续」。"""
    last = ""
    for p in db.pages_of(book_id):
        page = db.load_page(p["id"])
        if not page:
            continue
        if page["date"]:
            last = page["date"]
            title = page["date"]
        else:
            title = f"{last}（续 {p['page_no']}）" if last else f"第 {p['page_no']} 页"
        yield p, page, title


def _fig_md(page_id: str, base: Path) -> str:
    out = []
    for f in db.figures_of(page_id):
        p = Path(f["path"])
        if not p.exists():
            continue
        try:
            rel = p.relative_to(base)
        except ValueError:
            rel = p
        out.append(f"![{f['note'] or '图表'}]({rel.as_posix()})")
    return "\n\n".join(out)


def markdown_text(book: dict, merge: bool = True, base: Path | None = None) -> str:
    parts = [f"# {book['title']}\n"]
    for p, page, title in _titles(book["id"]):
        body = "\n\n".join(_body(page, merge))
        figs = _fig_md(p["id"], base or Path.cwd())
        if figs:
            body = body + "\n\n" + figs
        parts.append(f"## {title}\n\n{body}\n")
    return "\n".join(parts)


def write_markdown(book: dict, path: str | Path, merge: bool = True, progress=None) -> str:
    total = len(db.pages_of(book["id"]))
    base = Path(path).resolve().parent
    out = []
    n = 0
    for p, page, title in _titles(book["id"]):
        n += 1
        if progress is not None:
            progress(n, total)
        body = "\n\n".join(_body(page, merge))
        figs = _fig_md(p["id"], base)
        if figs:
            body = body + "\n\n" + figs
        out.append(f"## {title}\n\n{body}\n")
    Path(path).write_text(f"# {book['title']}\n\n" + "\n".join(out), encoding="utf-8")
    return str(path)


def write_docx(book: dict, path: str | Path, merge: bool = True, progress=None) -> str:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "微软雅黑"
    normal.font.size = doc.styles["Normal"].font.size
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    doc.add_heading(book["title"], 0)
    total = len(db.pages_of(book["id"]))
    n = 0
    for p, page, title in _titles(book["id"]):
        n += 1
        if progress is not None:
            progress(n, total)
        doc.add_heading(title, level=1)
        for line in _body(page, merge):
            par = doc.add_paragraph(line)
            par.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            par.paragraph_format.first_line_indent = Cm(0.85)   # 中文习惯：首行缩进两字
            par.paragraph_format.space_after = Pt(2)
        for f in db.figures_of(p["id"]):
            if Path(f["path"]).exists():
                doc.add_picture(f["path"], width=Cm(11))
    doc.save(str(path))
    return str(path)
