"""Del 的两种焦点：文本框里删字、图上删字+框。"""
import os
import shutil
from pathlib import Path
import sys
import tempfile

tmp = tempfile.mkdtemp(prefix="foxy_delfocus_")
os.environ["FOXY_DATA"] = tmp
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, ".")

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db, pipeline  # noqa: E402
from offline_fixture import use_offline_ocr
use_offline_ocr()

db.set_setting("welcomed", "1")
from foxy.ui.main_window import MainWindow  # noqa: E402


def boxes(chars):
    return sum(1 for c in chars if (c["x1"] - c["x0"]) > 1)


app = QApplication([])
b = db.add_book("测试")
pid = pipeline.import_one(b, str(Path(__file__).resolve().parent / "fixtures" / "page1.png"), 1)
w = MainWindow()
w.show()
w.load_page(pid)
app.processEvents()

n0 = len(w.chars)
b0 = boxes(w.chars)

# 1) 焦点在文本框：Del 交给文本框（QAction 是 WidgetWithChildrenShortcut，不该触发删框）
w.text.setFocus()
app.processEvents()
w.del_key()
app.processEvents()
print("文本焦点：框数", b0, "->", boxes(w.chars), "字数", n0, "->", len(w.chars))
ok1 = boxes(w.chars) == b0 and len(w.chars) == n0

# 2) 焦点在图上：Del 删掉这个字（框和文字一起）
w.image.setFocus()
app.processEvents()
w.refresh_view(0, 3)
app.processEvents()
gone = w.chars[3]["t"]
w.del_key()
app.processEvents()
n1, b1 = len(w.chars), boxes(w.chars)
t1 = "".join(c["t"] for c in w.chars)
print("图片焦点：框数", b0, "->", b1, "字数", n0, "->", n1, "删掉", repr(gone))
print("文字少了一个:", len(t1) == len("".join(c["t"] for c in w.chars)), "| 没有 nobox:",
      not any(c.get("st") == "nobox" for c in w.chars))
ok2 = b1 == b0 - 1 and n1 == n0 - 1 and len(t1) == len("".join(c["t"] for c in w.chars))

print("ALL PASS" if ok1 and ok2 else "FAIL")
w.close()
shutil.rmtree(tmp, ignore_errors=True)
