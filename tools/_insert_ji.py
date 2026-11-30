"""把第 1 页被删掉的「记」补回去：只插入这一个字，其它字和框一个不动。"""
import json
import os
import sqlite3
import time

DATA = r"D:\Documents\deepseek-harness\default-workspace\Foxy-OCR\dist\FoxyOCR\data"
DB = os.path.join(DATA, "foxy.db")
BASE = r"D:\小说\日记\_foxy_backup\foxy-20261130-232105-start.db"
OUT = r"D:\小说\日记\_foxy_backup"

ts = time.strftime("%Y%m%d-%H%M%S")
snap = os.path.join(OUT, f"foxy-{ts}-before-insert-ji.db")
s = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
t = sqlite3.connect(snap)
s.backup(t)
t.close()
s.close()
print("冷拷贝:", snap, os.path.getsize(snap))

src = sqlite3.connect(f"file:{BASE}?mode=ro", uri=True)
bchars = json.loads(src.execute("select chars_json from pages where page_no=1").fetchone()[0])
ji = next(c for c in bchars if c["t"] == "记")

c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row
row = c.execute("select * from pages where page_no=1").fetchone()
chars = json.loads(row["chars_json"])
text = "".join(x["t"] for x in chars)
assert "一记" not in text[:3], "已经补过了"
before = [(x["t"], x["x0"], x["x1"], x["y0"], x["y1"]) for x in chars]

item = {"t": "记", "x0": ji["x0"], "x1": ji["x1"], "y0": ji["y0"], "y1": ji["y1"],
        "line": ji.get("line", 0), "st": "ok"}
chars.insert(1, item)
c.execute("update pages set chars_json=?, updated_at=? where id=?",
          (json.dumps(chars, ensure_ascii=False), time.time(), row["id"]))
c.commit()
c.execute("pragma wal_checkpoint(truncate)")
c.commit()

# 复核
c2 = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
row2 = c2.execute("select chars_json, lines_json from pages where page_no=1").fetchone()
ch2 = json.loads(row2[0])
after = [(x["t"], x["x0"], x["x1"], x["y0"], x["y1"]) for x in ch2[1:]]
print("字数:", len(ch2), "行:", len(json.loads(row2[1])))
print("前 12 字:", "".join(x["t"] for x in ch2)[:12])
print("其余字/框完全未动:", after == before)
c2.close()
