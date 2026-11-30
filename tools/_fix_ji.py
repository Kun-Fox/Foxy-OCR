"""把第 1 页被误删的「记」补回去（用 23:21 备份里那个字的框），其余字一个不动。"""
import json
import sqlite3
import sys

sys.path.insert(0, ".")

from foxy import db  # noqa: E402

BASE = r"D:\小说\日记\_foxy_backup\foxy-20261130-232105-start.db"


def backup_chars(page_no=1):
    c = sqlite3.connect(f"file:{BASE}?mode=ro", uri=True)
    row = c.execute("select chars_json from pages where page_no=?", (page_no,)).fetchone()
    return json.loads(row[0])


for book in db.books():
    for p in db.pages_of(book["id"]):
        if p["page_no"] != 1:
            continue
        page = db.load_page(p["id"])
        chars = [dict(c) for c in page["chars"]]
        text = "".join(c["t"] for c in chars)
        if "一记" in text[:4]:
            print("已经是好的，不用补")
            continue
        src = next(c for c in backup_chars() if c["t"] == "记")
        item = {"t": "记", "x0": src["x0"], "x1": src["x1"], "y0": src["y0"],
                "y1": src["y1"], "line": src.get("line", 0), "st": "ok"}
        chars.insert(1, item)
        db.save_page(p["id"], lines=page["lines"], chars=chars,
                     engine=page.get("engine") or "", date=page.get("date") or "")
        after = db.load_page(p["id"])
        print("补完：", "".join(c["t"] for c in after["chars"])[:14],
              "字数", len(after["chars"]), "行", len(after["lines"]))
