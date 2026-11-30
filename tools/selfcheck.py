"""把《验收清单》里能自动跑的部分跑一遍。

用法：python tools/selfcheck.py
它会把 dist\\FoxyOCR\\data 拷一份到临时目录里折腾，绝不碰你的真库。
"""
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SRC = ROOT / "dist" / "FoxyOCR" / "data"

tmp = Path(tempfile.mkdtemp(prefix="foxy_selfcheck_"))
shutil.copytree(SRC, tmp, dirs_exist_ok=True)
os.environ["FOXY_DATA"] = str(tmp)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QInputDialog  # noqa: E402

from foxy import backup, db, pipeline  # noqa: E402
from foxy import export as exp  # noqa: E402

results = []


def check(name, fn):
    try:
        ok, note = fn()
    except Exception as e:  # noqa: BLE001
        ok, note = False, f"{type(e).__name__}: {e}"
    results.append((ok, name, note))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {note}")


db.set_setting("welcomed", "1")
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])
w = MainWindow()
book = db.books()[0]
pages = db.pages_of(book["id"])
w.load_page(pages[0]["id"])


def c_pages():
    return len(pages) == 10 and all(p["chars"] for p in [db.load_page(x["id"]) for x in pages[:3]]), f"{len(pages)} 页"


def c_goto():
    QInputDialog.getInt = staticmethod(lambda *a, **k: (5, True))
    w.goto_page()
    return (w.cur_page or {}).get("page_no") == 5, f"当前 {w.cur_page and w.cur_page['page_no']}"


def c_filter():
    from PySide6.QtWidgets import QMessageBox
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    w.fill_dates()          # 先把空日期按页序补齐，否则没日期可筛
    w.tree_filter.setText("01.29")
    w.reload_tree()
    g = w.tree.topLevelItem(0)
    n = g.child(0).childCount() if g and g.childCount() else 0
    w.tree_filter.setText("")
    w.reload_tree()
    return n >= 1, f"命中 {n} 页"


def c_lock():
    pid = pages[0]["id"]
    w.load_page(pid)
    w.set_page_lock("text", True)
    locked = db.load_page(pid)["text_locked"] == 1
    w.set_page_lock("text", False)
    return locked, "锁定写库并解除"


def c_orphan():
    pid = pages[0]["id"]
    w.load_page(pid)
    before = len(w.orphans or [])
    txt = "".join(c["t"] for c in w.chars)
    w.text.setPlainText(txt[:-1])      # 从右边删掉最后一个字
    w.apply_text_edit()
    after = len(w.orphans or [])
    return after == before + 1, f"孤儿 {before}→{after}"


def c_relayout():
    pid = pages[2]["id"]
    p0 = db.load_page(pid)
    t0 = "".join(c["t"] for c in p0["chars"])
    pipeline.relayout(pid)
    p1 = db.load_page(pid)
    t1 = "".join(c["t"] for c in p1["chars"])
    return t0 == t1 and len(p1["lines"]) == len(p0["lines"]), f"{len(p0['lines'])} 行文字不变"


def c_cache():
    miss0 = len(pipeline.missing_cache(book["id"]))
    pid = pages[0]["id"]
    img = pipeline.page_image_path(pid)
    bak = img.read_bytes()
    img.unlink()
    miss1 = len(pipeline.missing_cache(book["id"]))
    ok = pipeline.rebuild_cache(pid)
    miss2 = len(pipeline.missing_cache(book["id"]))
    if not img.exists():
        img.write_bytes(bak)
    return miss0 == 0 and miss1 >= 1 and ok and miss2 == 0, f"{miss0}→{miss1}→{miss2}"


def c_export():
    out = tmp / "out"
    out.mkdir(exist_ok=True)
    md = out / "a.md"
    docx = out / "a.docx"
    exp.write_markdown(book, str(md))
    exp.write_docx(book, str(docx))
    return md.stat().st_size > 500 and docx.stat().st_size > 20000, f"md {md.stat().st_size}B / docx {docx.stat().st_size}B"


def c_backup_guard():
    try:
        backup.make_zip(tmp, tmp / "x.zip")
    except backup.InsideDataDir:
        return True, "拒绝写进数据目录"
    return False, "没拦住"


def c_menu():
    from foxy.ui.main_window import MainWindow as MW
    m = MW.char_menu if hasattr(MW, "char_menu") else None
    if m is None:
        return False, "没有 char_menu"
    menu = w.char_menu(0)
    titles = [a.text() for a in menu.actions() if a.menu()]
    return len(titles) >= 4, "、".join(titles)


for name, fn in [
    ("B1 十页都在、字都在", c_pages),
    ("U 跳到页 Ctrl+G", c_goto),
    ("U 左栏筛选", c_filter),
    ("S 锁定文字写库", c_lock),
    ("T 删框留字→孤儿框", c_orphan),
    ("B 重跑框不动文字", c_relayout),
    ("R 缺图检测与重建", c_cache),
    ("P 导出 md/docx", c_export),
    ("S 备份不许写进 data", c_backup_guard),
    ("U 字右键四个分组", c_menu),
]:
    check(name, fn)

bad = [r for r in results if not r[0]]
print(f"\n{len(results) - len(bad)}/{len(results)} 通过")
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if bad else 0)
