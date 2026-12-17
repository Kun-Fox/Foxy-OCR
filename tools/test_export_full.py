"""导出回归：拿一份真实库副本，整本导出 Markdown / Word，检查内容与一致性。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = os.environ.get("FOXY_SRC_DATA")
tmp = Path(tempfile.mkdtemp(prefix="foxy_exp_"))
if SRC:
    shutil.copytree(SRC, tmp / "data")
os.environ["FOXY_DATA"] = str(tmp / "data")
sys.path.insert(0, str(ROOT))

from foxy import db  # noqa: E402
from foxy.export import write_docx, write_markdown  # noqa: E402
from foxy.textbuild import build_text  # noqa: E402

ok = True


def check(name, cond, extra=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + (" " + extra if extra else ""))
    ok = ok and bool(cond)


if not SRC:
    bid = db.add_book("合成测试")
    for n in range(1, 11):
        pid = db.add_page(bid, n, "synthetic")
        chars = [dict(t=t, line=j, x0=50+i*40, x1=89+i*40, y0=80*j, y1=80*j+50, st="ok")
                 for j in range(4) for i,t in enumerate("公园里的小树发出了新芽。")]
        db.save_page(pid, chars=chars, date=f"2023-03-{n:02d}")
book = db.books()[0]
pages = db.pages_of(book["id"])
check("十页在", len(pages) == 10, f"实际 {len(pages)}")

md = tmp / "out.md"
docx = tmp / "out.docx"
write_markdown(book, str(md), merge=True)
write_docx(book, str(docx), merge=True)
check("md 生成", md.exists() and md.stat().st_size > 1000, f"{md.stat().st_size if md.exists() else 0} 字节")
check("docx 生成", docx.exists() and docx.stat().st_size > 5000, f"{docx.stat().st_size if docx.exists() else 0} 字节")

text = md.read_text(encoding="utf-8")
missing = 0
for pg in pages:
    page = db.load_page(pg["id"])
    t = build_text(page["chars"])[0]
    for ch in set(t):
        if ch in "，。！？、：；“”‘’（）…—· ":
            continue
        if ch not in text:
            if ch.isascii():
                continue  # 页眉 Date/Page 会被导出过滤掉，属预期
            missing += 1
            print("  缺字:", repr(ch))
check("导出里没有整页丢失", missing == 0, f"缺 {missing} 种字")

check("日期标题存在", "2023" in text)
paras = [ln for ln in text.splitlines() if ln.strip()]
check("段落数合理", 20 <= len(paras) <= 400, f"{len(paras)} 行")

shutil.rmtree(tmp, ignore_errors=True)
print("ALL PASS" if ok else "FAILED")
sys.exit(0 if ok else 1)
