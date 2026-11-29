"""数据目录打包：单独拎出来是为了能测（拒绝写进数据目录、清单先拍好再压）。"""
from __future__ import annotations

import zipfile
from pathlib import Path


class InsideDataDir(ValueError):
    """备份文件落在数据目录里——会把压缩包自己卷进去，越压越大。"""


def make_zip(data_dir: Path, target: Path, progress=None) -> int:
    """把 data_dir 打成一个 zip，返回写进去的文件数。"""
    data_dir = Path(data_dir).resolve()
    target = Path(target).resolve()
    if data_dir == target or data_dir in target.parents:
        raise InsideDataDir(str(target))
    # 先拍文件清单：压缩过程中新出现的文件（包括正在写的 zip）不会被卷进去
    files = [p for p in data_dir.rglob("*") if p.is_file()]
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for i, p in enumerate(files, 1):
            if progress and progress(i, len(files)):
                raise RuntimeError("已取消")
            z.write(p, p.relative_to(data_dir.parent))
    return len(files)
