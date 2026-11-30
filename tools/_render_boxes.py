import json
import sqlite3
import sys

import cv2

db_path = sys.argv[1] if len(sys.argv) > 1 else r"dist\FoxyOCR\data\foxy.db"
page_no = int(sys.argv[2]) if len(sys.argv) > 2 else 2
out = sys.argv[3] if len(sys.argv) > 3 else "data/_p.png"

c = sqlite3.connect(db_path)
pid, chars_json, image_path = c.execute(
    "SELECT id, chars_json, image_path FROM pages WHERE page_no=?", (page_no,)).fetchone()
chars = json.loads(chars_json)
img = cv2.imread(f"dist/FoxyOCR/data/cache/{pid}.jpg")
if img is None:
    img = cv2.imread(f"data/cache/{pid}.jpg")
print("image", img.shape if img is not None else None, "chars", len(chars))
for ch in chars:
    col = (0, 0, 255) if ch.get("st") == "ok" else (0, 200, 120)
    cv2.rectangle(img, (ch["x0"], ch["y0"]), (ch["x1"], ch["y1"]), col, 2)
cv2.imwrite(out, img)
print("saved", out)
