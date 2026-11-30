import json
import sqlite3
import sys

p = sys.argv[1] if len(sys.argv) > 1 else r"dist\FoxyOCR\data\foxy.db"
c = sqlite3.connect(p)
c.row_factory = sqlite3.Row
tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
print("tables:", tables)
for r in c.execute("SELECT id,page_no,status,date,updated_at,length(chars_json) n FROM pages ORDER BY page_no"):
    print(dict(r))
try:
    print("edits:", c.execute("SELECT count(*) FROM edits").fetchone()[0])
    for r in c.execute("SELECT * FROM edits ORDER BY rowid DESC LIMIT 10"):
        print(dict(r))
except Exception as e:
    print("edits err", e)
try:
    print("settings:", [dict(r) for r in c.execute("SELECT * FROM settings LIMIT 20")])
except Exception as e:
    print(e)
