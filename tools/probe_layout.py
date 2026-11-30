"""版面切分自测：对 18001 跑 OCR + 切行，并输出可视化调试图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402

from foxy import layout, ocr  # noqa: E402

p = sys.argv[1] if len(sys.argv) > 1 else r"D:\小说\日记\18\18001n.png"
out = Path(__file__).resolve().parent.parent / "data" / "probe_18001.jpg"
lines = ocr.transcribe(p)
print(f"OCR 行数: {len(lines)}")
page = layout.prepare(p, str(out), lines)
print(f"版面: {page['width']}x{page['height']} detected={page['detected']} 行带={len(page['lines'])}")
img = cv2.imread(str(out))
for i, ln in enumerate(page["lines"]):
    cv2.rectangle(img, (ln["x0"], ln["y0"]), (ln["x1"], ln["y1"]), (0, 160, 0), 2)
    for c in ln["chars"]:
        cv2.rectangle(img, (c["x0"], ln["y0"]), (c["x1"], ln["y1"]), (0, 0, 220), 1)
    print(f"  L{i} y={ln['y0']}-{ln['y1']} n={len(ln['chars'])} {ln['text'][:28]}")
cv2.imwrite(str(out).replace(".jpg", "_boxes.jpg"), img)
print("调试图:", str(out).replace(".jpg", "_boxes.jpg"))
