"""issues.collect_issues 的离线测试。"""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / "data" / "_test_issues"
os.environ["FOXY_DATA"] = str(TMP)
shutil.rmtree(TMP, ignore_errors=True)
sys.path.insert(0, str(ROOT))

from foxy import db, issues  # noqa: E402

book = db.add_book("测试", "2023")
pid = db.add_page(book, "p1.png", 1)
chars = [
    {"t": "啊", "x0": 0, "x1": 10, "y0": 0, "y1": 10, "line": 0, "st": "ok"},
    {"t": "△", "x0": 10, "x1": 20, "y0": 0, "y1": 10, "line": 0, "st": "unknown"},
    {"t": "", "x0": 20, "x1": 30, "y0": 0, "y1": 10, "line": 0, "st": "deleted"},
    {"t": "错", "x0": 30, "x1": 40, "y0": 0, "y1": 10, "line": 0, "st": "wrong_kept"},
    {"t": "改", "x0": 40, "x1": 50, "y0": 0, "y1": 10, "line": 0, "st": "fixed"},
]
db.save_page(pid, chars=chars, date="2023-01-29")

g = issues.collect_issues(book)
assert len(g["unknown"]) == 1 and g["unknown"][0][1] == 1
assert len(g["deleted"]) == 1 and "空" in g["deleted"][0][2]
assert len(g["wrong_kept"]) == 1 and "错" in g["wrong_kept"][0][2]
assert len(g["fixed"]) == 1 and "改" in g["fixed"][0][2]
assert "2023-01-29" in g["unknown"][0][2]
print("ALL PASS")
