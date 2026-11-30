"""导入去重：同一个源文件在同一本书里只导一次（OCR 用假实现，不联网）。"""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / "data" / "_test_import"
os.environ["FOXY_DATA"] = str(TMP)
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT))

from foxy import db, layout, ocr, pipeline  # noqa: E402

ocr.transcribe = lambda path: ["测试一行", "第二行"]
_fake_lines = [
    {"x0": 10, "x1": 200, "y0": 20, "y1": 60, "chars": [
        {"t": "测", "x0": 10, "x1": 60, "y0": 20, "y1": 60},
        {"t": "试", "x0": 60, "x1": 110, "y0": 20, "y1": 60},
        {"t": "行", "x0": 110, "x1": 160, "y0": 20, "y1": 60},
    ]},
    {"x0": 10, "x1": 200, "y0": 80, "y1": 120, "chars": [
        {"t": "第", "x0": 10, "x1": 60, "y0": 80, "y1": 120},
    ]},
]


def fake_layout(src, out, lines, progress=None):
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_bytes(b"x")
    return {"image": str(out), "width": 300, "height": 400, "detected": True, "lines": _fake_lines}


pipeline._page_layout = fake_layout

book = db.add_book("测试本", "2023")
src = str(ROOT / "data" / "18001n.png")
if not Path(src).exists():
    Path(src).write_bytes(b"x")

pid = pipeline.import_one(book, src, 1)
assert db.load_page(pid)["chars"][0]["t"] == "测"
assert db.src_exists(book, str(Path(src).resolve()))
assert not db.src_exists(book, "D:/nope.png")
assert len(db.pages_of(book)) == 1
print("ALL PASS")
