"""从 SQLite 文件里捞历史 chars_json：按括号配对切出 JSON 数组，去重后列出来。"""
import hashlib
import json
import os
import sys

path = sys.argv[1] if len(sys.argv) > 1 else r"dist\FoxyOCR\data\foxy.db"
blob = open(path, "rb").read()
out_dir = "_rescue"
os.makedirs(out_dir, exist_ok=True)

start_tag = b'[{"t": "'
pos = 0
versions = {}
while True:
    i = blob.find(start_tag, pos)
    if i < 0:
        break
    pos = i + 1
    depth = 0
    in_str = False
    esc = False
    j = i
    limit = min(len(blob), i + 400000)
    while j < limit:
        ch = blob[j]
        if in_str:
            if esc:
                esc = False
            elif ch == 0x5C:
                esc = True
            elif ch == 0x22:
                in_str = False
        else:
            if ch == 0x22:
                in_str = True
            elif ch == 0x5B:
                depth += 1
            elif ch == 0x5D:
                depth -= 1
                if depth == 0:
                    j += 1
                    break
        j += 1
    chunk = blob[i:j]
    if not chunk.endswith(b"]"):
        continue
    try:
        data = json.loads(chunk.decode("utf-8"))
    except Exception:
        continue
    if not data or "x0" not in data[0]:
        continue
    h = hashlib.sha1(chunk).hexdigest()[:10]
    versions.setdefault(h, (len(data), chunk))
    pos = j

print("versions:", len(versions))
for h, (n, chunk) in sorted(versions.items(), key=lambda kv: -kv[1][0]):
    data = json.loads(chunk)
    hs = sorted({c["y1"] - c["y0"] for c in data})
    txt = "".join(c.get("t", "") for c in data)
    print(f"{h} 字数={n} 高度种类={len(hs)} 最小={hs[0]} 最大={hs[-1]} 首16={txt[:16]!r}")
    open(os.path.join(out_dir, h + ".json"), "wb").write(chunk)
