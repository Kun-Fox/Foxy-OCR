"""备份打包：能拒绝写进数据目录、不把自己卷进去、文件清单正确。"""
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from foxy.backup import InsideDataDir, make_zip  # noqa: E402


def check(name, cond):
    print(("OK " if cond else "FAIL ") + name)
    if not cond:
        raise SystemExit(1)


def main():
    root = Path(tempfile.mkdtemp(prefix="foxy_backup_"))
    data = root / "data"
    (data / "cache").mkdir(parents=True)
    (data / "a.txt").write_text("hello", encoding="utf-8")
    (data / "cache" / "b.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    try:
        make_zip(data, data / "inside.zip")
        check("拒绝写进数据目录", False)
    except InsideDataDir:
        check("拒绝写进数据目录", True)

    out = root / "out.zip"
    n = make_zip(data, out)
    check("文件数", n == 2)
    with zipfile.ZipFile(out) as z:
        names = sorted(z.namelist())
    check("压缩包内路径", names == ["data/a.txt", "data/cache/b.jpg"])
    check("没把 zip 自己收进去", not any(x.endswith(".zip") for x in names))

    # 目标在数据目录的子目录里也要拒绝
    (data / "sub").mkdir(exist_ok=True)
    try:
        make_zip(data, data / "sub" / "x.zip")
        check("子目录也拒绝", False)
    except InsideDataDir:
        check("子目录也拒绝", True)

    shutil.rmtree(root, ignore_errors=True)
    print("ALL PASS")


if __name__ == "__main__":
    main()
