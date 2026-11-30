"""交付前验收：环境、测试、导入、导出各跑一遍，最后给一行结论。

用法：python tools/acceptance.py
会用一个临时数据目录，不碰你正在用的库。
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = ROOT / "data" / "_accept"
PY = sys.executable


def step(name, fn):
    try:
        ok, msg = fn()
    except Exception as e:  # noqa: BLE001
        ok, msg = False, f"{type(e).__name__}: {e}"
    print(("  OK  " if ok else " FAIL ") + f"{name}：{msg}")
    return ok


def env_step():
    from foxy import config, db

    qwen = config.qwen_cfg()
    if not qwen.get("key"):
        return False, "没找到密钥（ocr_keys.json）"
    n = len(db.books())
    return True, f"数据目录 {config.DATA_DIR}，已有 {n} 本"


def tests_step():
    r = subprocess.run([PY, str(ROOT / "tools" / "run_all.py")], cwd=str(ROOT),
                       capture_output=True, text=True, timeout=900)
    tail = (r.stdout or "").strip().splitlines()[-1:] or ["(无输出)"]
    return r.returncode == 0, tail[0]


def import_step():
    os.environ["FOXY_DATA"] = str(TMP)
    shutil.rmtree(TMP, ignore_errors=True)
    import importlib

    for m in [m for m in list(sys.modules) if m.startswith("foxy")]:
        del sys.modules[m]
    db = importlib.import_module("foxy.db")
    pipeline = importlib.import_module("foxy.pipeline")
    b = db.add_book("验收本")
    src = Path(r"D:\小说\日记\18\18001n.png")
    if not src.exists():
        return False, "找不到测试照片 D:\\小说\\日记\\18\\18001n.png"
    pid = pipeline.import_one(b, str(src), 1)
    p = db.load_page(pid)
    if not p or not p["chars"]:
        return False, "导入后没有字"
    return True, f"{len(p['chars'])} 字 / {len(p['lines'])} 行"


def export_step():
    from foxy import db
    from foxy.export import write_markdown, write_docx

    b = db.books()[0]
    md = TMP / "out.md"
    docx = TMP / "out.docx"
    write_markdown(b, str(md), merge=True)
    write_docx(b, str(docx), merge=True)
    if not md.exists() or not docx.exists():
        return False, "文件没生成"
    return True, f"md {md.stat().st_size} B / docx {docx.stat().st_size} B"


def main():
    print("Foxy-OCR 验收")
    results = [
        step("环境与密钥", env_step),
        step("单元/回归测试", tests_step),
        step("导入一页", import_step),
        step("导出 Markdown 与 Word", export_step),
    ]
    shutil.rmtree(TMP, ignore_errors=True)
    print(f"\n{sum(results)}/{len(results)} 通过" + ("，可以交付" if all(results) else "，有失败项"))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
