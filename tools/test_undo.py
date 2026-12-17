"""随机做一堆标注操作，再一路撤销、一路重做，状态必须严格回到原样。"""
import json
import os
import random
import shutil
from pathlib import Path
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["FOXY_DATA"] = os.path.join(HERE, "data", "_undo")
shutil.rmtree(os.environ["FOXY_DATA"], ignore_errors=True)

sys.path.insert(0, HERE)
from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db, pipeline  # noqa: E402
from offline_fixture import use_offline_ocr
use_offline_ocr()
from foxy.textbuild import build_text  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402


def check(name, cond):
    print(("OK " if cond else "FAIL ") + name)
    if not cond:
        raise SystemExit(1)


def sig(chars):
    return json.dumps([[c["t"], c["x0"], c["x1"], c["y0"], c["y1"], c.get("st")] for c in chars],
                      ensure_ascii=False)


def main():
    app = QApplication([])
    book = db.add_book("撤销测试")
    pid = pipeline.import_one(book, str(Path(__file__).resolve().parent / "fixtures" / "page1.png"), 1)
    w = MainWindow()
    w.load_page(pid)
    start = sig(w.chars)
    random.seed(3)
    ops = 0
    for _ in range(14):
        n = len(w.chars)
        if n < 40:
            break
        i = random.randrange(6, n - 6)
        act = random.choice(["unknown", "deleted", "wrong_kept", "ok", "swap", "merge", "drop"])
        w.image.select(i)
        w.refresh_view(i, True)
        if act in ("unknown", "deleted", "wrong_kept", "ok"):
            w.mark_status(act)
        elif act == "swap":
            w.swap_chars(i, i + 1)
        elif act == "merge":
            w.merge_left(i)
        else:
            w.drop_box(i)
        ops += 1
    mid = sig(w.chars)
    undone = 0
    while w._undo and undone < 60:
        w.undo()
        undone += 1
    check(f"撤销 {undone} 次回到初始", sig(w.chars) == start)
    redone = 0
    while w._redo and redone < 60:
        w.redo()
        redone += 1
    check(f"重做 {redone} 次回到改后", sig(w.chars) == mid)
    _, pos, _ = build_text(w.chars)
    check("文本与字框一致", len(pos) == len(w.chars))
    bad = [(i, c["t"], c["x0"], c["x1"], c["y0"], c["y1"], c.get("st")) for i, c in enumerate(w.chars)
           if not (c["x0"] < c["x1"] and c["y0"] < c["y1"]) and c.get("st") not in ("nobox", "figure") and not c.get("punct")]
    if bad:
        print("非法框:", bad[:5])
    check("框坐标合法", not bad)
    print("ALL PASS", ops, "次操作")


if __name__ == "__main__":
    main()
