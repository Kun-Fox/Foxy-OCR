import json
import sqlite3

LIVE = r"D:\Documents\deepseek-harness\default-workspace\Foxy-OCR\dist\FoxyOCR\data\foxy.db"
BASE = r"D:\小说\日记\_foxy_backup\foxy-20261130-232105-start.db"


def dump(path, label):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    print("==", label)
    for row in c.execute("select page_no, chars_json, lines_json, updated_at from pages order by page_no"):
        ch = json.loads(row["chars_json"])
        ln = json.loads(row["lines_json"])
        hs = sorted(x["y1"] - x["y0"] for x in ch if not x.get("punct"))
        txt = "".join(x["t"] for x in ch)
        print(f" p{row['page_no']:2d} 字{len(ch):3d} 行{len(ln):2d} 高[{hs[0] if hs else 0},{hs[-1] if hs else 0}] 中位{hs[len(hs)//2] if hs else 0} {txt[:14]}")


dump(BASE, "备份 23:21")
dump(LIVE, "现在")
