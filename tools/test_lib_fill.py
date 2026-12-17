"""字库单字回填、锁定、撤销、跨页及过期保护。"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["FOXY_DATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image
from PySide6.QtWidgets import QApplication, QDialog
from foxy import db, pipeline
from foxy.ui.library import LibraryDialog, ReadingDialog
from foxy.ui.main_window import MainWindow

app = QApplication([])
db.set_setting("welcomed", "1")
book = db.add_book("练习册")
p, q = [db.add_page(book, i, "x.jpg") for i in (1, 2)]
chars = [dict(t=t, line=0, x0=i*40, x1=i*40+36, y0=5, y1=55,
              st="unknown" if t == "△" else "ok") for i, t in enumerate(["cat", "△", "乙"])]
for pid in (p, q):
    Image.new("RGB", (150, 80), "white").save(pipeline.page_image_path(pid))
    db.save_page(pid, chars=chars, status="done")
db.set_page_lock(q, "text", True)
db.set_page_lock(q, "boxes", True)
w = MainWindow()
w.load_page(q)
w._snapshot()
d = LibraryDialog(w)
d.on_resolved = w._library_resolved
d.tree.setCurrentItem(d.tree.topLevelItem(1))
assert d.list.count() == 2
original = db.load_page(q)


def respond(dialog):
    for invalid in ("△", "  ", "甲乙"):
        dialog.entry.setText(invalid)
        assert not dialog.apply.isEnabled()
    dialog.entry.setText("甲")
    assert not dialog.apply.isEnabled()
    dialog.allow.setChecked(True)
    assert dialog.apply.isEnabled()
    return QDialog.Accepted


ReadingDialog.exec = respond
d.list.setCurrentRow(1)
d.resolve_btn.click()
assert w._undo[-1][1][1]["t"] == "甲"
assert d.list.count() == 1 and d.list.item(0).data(256)[0] == p
assert w.text.toPlainText() == "cat甲乙" and w.text.isReadOnly()
assert not w.dirty and db.load_page(p)["chars"] == chars
page = db.load_page(q)
assert all(page[k] == v for k, v in original.items() if k not in ("chars", "updated_at"))
assert page["chars"] == [chars[0], dict(chars[1], t="甲", orig="△", st="fixed"), chars[2]]
row, = db.search_chars("甲")
assert row["phash"] and Path(row["crop_path"]).is_file()
assert row["page_id"] == q and row["char_idx"] == 1
assert len(db.search_chars("△")) == 1
d.undo_fill.click()
assert w._undo[-1][1][1]["t"] == "△"
assert w.text.toPlainText() == "cat△乙" and d.list.count() == 2
assert not db.search_chars("甲") and not Path(row["crop_path"]).exists()
assert db.load_page(q)["chars"] == chars and len(db.search_chars("△")) == 2

ReadingDialog.exec = lambda self: QDialog.Rejected
d._resolve(d.list.item(0))
assert db.load_page(p)["chars"] == chars
w.load_page(p)
d._resolve(d.list.item(1))  # 取消不动其他页
ReadingDialog.exec = respond
d._resolve(d.list.item(1))
assert w.cur_page["id"] == p and w.text.toPlainText() == "cat△乙"
assert db.load_page(q)["chars"][1]["t"] == "甲"


def rejected(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError("过期或未授权操作未被阻止")


rejected(db.resolve_pending, q, 1, original, "丁")
old = db.load_page(p)
db.save_page(p, note="changed")
rejected(db.resolve_pending, p, 1, old, "丁")
db.save_page(q, note="changed")
rejected(db.undo_pending, d.last_fill)
assert db.load_page(q)["chars"][1]["t"] == "甲"
assert not db.search_chars("丁") and len(db.search_chars("△")) == 1
db.save_page(p, chars=[dict(chars[1], yolo_missing=True)])
change = db.resolve_pending(p, 0, db.load_page(p), "dog")
assert not change["crop"] and not list(db.pending_chars())
assert db.load_page(p)["chars"][0]["t"] == "dog"
print("ALL PASS")
