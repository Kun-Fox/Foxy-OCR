import difflib
import json
import sqlite3

LIVE = r"D:\Documents\deepseek-harness\default-workspace\Foxy-OCR\dist\FoxyOCR\data\foxy.db"
BASE = r"D:\小说\日记\_foxy_backup\foxy-20261130-232105-start.db"


def chars(path, page=1):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    row = c.execute("select chars_json from pages where page_no=?", (page,)).fetchone()
    return json.loads(row[0])


b = chars(BASE)
n = chars(LIVE)
tb = "".join(x["t"] for x in b)
tn = "".join(x["t"] for x in n)
print("备份", len(b), "字；现在", len(n), "字")
sm = difflib.SequenceMatcher(None, tb, tn, autojunk=False)
for op, i1, i2, j1, j2 in sm.get_opcodes():
    if op != "equal":
        print(op, "备份[%d:%d]=%r" % (i1, i2, tb[i1:i2]), "现在[%d:%d]=%r" % (j1, j2, tn[j1:j2]))
print("备份前 12:", tb[:12])
print("现在前 12:", tn[:12])
