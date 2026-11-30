import sqlite3
import sys

p = sys.argv[1] if len(sys.argv) > 1 else r"dist\FoxyOCR\data\foxy.db"
c = sqlite3.connect(p)
row = c.execute("SELECT chars_json FROM pages WHERE page_no=2").fetchone()[0]
print(type(row), len(row))
print(repr(row[:240]))
blob = open(p, "rb").read()
for pat in (b"x0", b'"x0"', b"chars_json", "\u554a".encode()):
    print(pat, blob.count(pat))
