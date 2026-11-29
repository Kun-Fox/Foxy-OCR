"""导出链路的离线测试：不联网、不开窗口。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.gettempdir()) / "foxy_export_test"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["FOXY_DATA"] = str(TMP)
sys.path.insert(0, str(ROOT))

from foxy import db, export  # noqa: E402
from foxy.textbuild import build_text, position_to_char  # noqa: E402


def make_page(pid_book, no, date, lines):
    pid = db.add_page(pid_book, no, "dummy.jpg")
    chars, lines_meta = [], []
    li = 0
    for ln_no, txt in enumerate(lines):
        lines_meta.append({"y0": 100 * ln_no, "y1": 100 * ln_no + 80, "x0": 50, "x1": 50 + 40 * len(txt)})
        for i, ch in enumerate(txt):
            chars.append({"t": ch, "x0": 50 + 40 * i, "x1": 50 + 40 * (i + 1),
                          "y0": 100 * ln_no, "y1": 100 * ln_no + 80, "line": ln_no, "st": "ok"})
        li = ln_no
    db.save_page(pid, lines=lines_meta, chars=chars, engine="test", date=date)
    return pid


def main():
    b = db.add_book("测试本", "2023年·高三")
    make_page(b, 1, "2023-01-29", ["第一行字", "第二行字"])
    make_page(b, 2, "2023-01-30", ["只有一行"])

    md = export.write_markdown(db.one("SELECT * FROM books WHERE id=?", (b,)), TMP / "out.md")
    text = Path(md).read_text(encoding="utf-8")
    assert "## 2023-01-29" in text, text
    assert "第一行字" in text and "只有一行" in text, text
    print("OK markdown", len(text))

    docx_path = export.write_docx(db.one("SELECT * FROM books WHERE id=?", (b,)), TMP / "out.docx")
    from docx import Document
    d = Document(docx_path)
    body = "\n".join(p.text for p in d.paragraphs)
    assert "第一行字" in body and "只有一行" in body, body
    assert any(p.style.name.startswith("Heading") for p in d.paragraphs)
    print("OK docx", len(d.paragraphs), "段")

    t, pos, starts = build_text([
        {"t": "ab", "line": 0}, {"t": "c", "line": 0}, {"t": "d", "line": 1},
    ])
    assert t == "abc\nd", t
    assert pos[:3] == [0, 2, 4], pos
    assert position_to_char(pos, 2) == 1
    assert position_to_char(pos, 1) is None
    print("OK build_text")

    print("ALL PASS")


if __name__ == "__main__":
    main()
