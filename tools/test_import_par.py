"""并发导入：页号不撞、每页都有内容、单页失败不影响其他页。"""
import os
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / "data" / "_test_par"
os.environ["FOXY_DATA"] = str(TMP)
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT))

from foxy import db, layout, ocr, pipeline  # noqa: E402

ocr.transcribe = lambda path: ["一行"]
_LINES = [{"x0": 5, "x1": 100, "y0": 10, "y1": 40, "chars": [
    {"t": "测", "x0": 5, "x1": 50, "y0": 10, "y1": 40},
    {"t": "试", "x0": 50, "x1": 100, "y0": 10, "y1": 40},
]}]


def fake_layout(src, out, lines, progress=None):
    time.sleep(0.15)
    if "bad" in Path(src).name:
        raise RuntimeError("模拟识别失败")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_bytes(b"x")
    return {"image": str(out), "width": 200, "height": 100, "detected": True, "lines": _LINES}


pipeline._page_layout = fake_layout

srcs = []
for i in range(6):
    p = TMP / f"p{i}.png"
    p.write_bytes(b"x")
    srcs.append(str(p))
srcs.append(str(TMP / "bad.png"))
Path(srcs[-1]).write_bytes(b"x")

book = db.add_book("并发", "2023")
errs, ok = [], 0


def one(pid, src):
    global ok
    try:
        pipeline.process_page(pid, src)
        ok += 1
    except Exception:
        errs.append(src)


with ThreadPoolExecutor(max_workers=3) as pool:
    for p in srcs:
        no = db.next_page_no(book)
        pid = db.add_page(book, no, str(Path(p)), src=str(Path(p).resolve()))
        pool.submit(one, pid, p)

pages = db.pages_of(book)
nos = [p["page_no"] for p in pages]
assert len(pages) == 6, len(pages)
assert nos == [1, 2, 3, 4, 5, 6], nos
assert ok == 6 and len(errs) == 1, (ok, errs)
for p in pages:
    assert db.load_page(p["id"])["chars"], p["page_no"]
print("ALL PASS")
