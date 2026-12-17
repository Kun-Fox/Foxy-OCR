"""随机改字 / 加字 / 删字之后，正文长度、字框数量、位置映射必须一直对得上。"""
import os
import random
import shutil
from pathlib import Path
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["FOXY_DATA"] = os.path.join(HERE, "data", "_sync")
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


def main():
    app = QApplication([])
    book = db.add_book("同步测试")
    pid = pipeline.import_one(book, str(Path(__file__).resolve().parent / "fixtures" / "page1.png"), 1)
    w = MainWindow()
    w.load_page(pid)
    random.seed(7)
    for step in range(12):
        text, positions, _ = build_text(w.chars)
        cur = w.text.toPlainText()
        check(f"第{step}步 初始一致", cur == text and len(positions) == len(w.chars))
        if not text:
            break
        op = random.choice(["replace", "insert", "delete"])
        i = random.randrange(len(text))
        if op == "replace":
            new = text[:i] + random.choice("天地人") + text[i + 1:]
        elif op == "insert":
            new = text[:i] + random.choice("的了和") + text[i:]
        else:
            new = text[:i] + text[i + 1:]
        w.text.setPlainText(new)
        w.dirty = True
        w.apply_text_edit()
        text2, pos2, _ = build_text(w.chars)
        check(f"第{step}步 {op} 文本同步", text2 == new and len(pos2) == len(w.chars))
        check(f"第{step}步 位置递增", all(b > a for a, b in zip(pos2, pos2[1:])))
        time.sleep(0.01)
    w.save_now()
    again = db.load_page(pid)
    check("落库后字数不变", len(again["chars"]) == len(w.chars))
    print("ALL PASS")


if __name__ == "__main__":
    main()
