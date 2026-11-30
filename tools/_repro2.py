import os
import sys
import traceback

sys.path.insert(0, ".")
os.environ["FOXY_DATA"] = r"D:\Documents\deepseek-harness\default-workspace\Foxy-OCR\data\_repro"

from foxy import db, pipeline  # noqa: E402

book = db.books()[0]
page = db.pages_of(book["id"])[0]
p = db.load_page(page["id"])
groups = {}
for c in p["chars"]:
    groups.setdefault(int(c.get("line", 0)), []).append(c["t"])
lines = ["".join(v) for _, v in sorted(groups.items())]
print("行数", len(lines))
try:
    pipeline.relayout(page["id"], lines)
    print("relayout OK")
except Exception:
    traceback.print_exc()
