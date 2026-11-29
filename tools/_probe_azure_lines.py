"""探一下 Azure Read 给出的行框能不能用来对齐行。"""
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import requests

sys.path.insert(0, ".")
from foxy import config  # noqa: E402

cfg = config.azure_cfg() if hasattr(config, "azure_cfg") else None
keys = json.loads(Path("../ocr_keys.json").read_text(encoding="utf-8"))
az = keys["azure"]
ep = az["endpoint"].rstrip("/")
url = f"{ep}/vision/v3.2/read/analyze?language=zh-Hans"
img = Path(r"D:\小说\日记\18\18002.png").read_bytes()
r = requests.post(url, headers={"Ocp-Apim-Subscription-Key": az["key"],
                                "Content-Type": "application/octet-stream"},
                  data=img, timeout=60)
print("submit", r.status_code)
op = r.headers.get("Operation-Location")
for _ in range(30):
    time.sleep(1)
    g = requests.get(op, headers={"Ocp-Apim-Subscription-Key": az["key"]}, timeout=30).json()
    if g.get("status") == "succeeded":
        break
lines = g["analyzeResult"]["readResults"][0]["lines"]
print("lines", len(lines))
out = cv2.imdecode(np.frombuffer(img, np.uint8), cv2.IMREAD_COLOR)
for ln in lines[:12]:
    bb = ln["boundingBox"]
    xs = bb[0::2]
    ys = bb[1::2]
    print(ln["text"][:16], min(ys), max(ys))
    cv2.rectangle(out, (min(xs), min(ys)), (max(xs), max(ys)), (0, 200, 255), 3)
cv2.imwrite("data/azure_lines.jpg", out)
