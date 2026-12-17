"""把 tools 下的测试全跑一遍，任何一项失败就以非零退出。"""
import os
import subprocess
import shutil
import tempfile
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TESTS = [
    "test_text_edit_boxes.py", "test_drag.py", "test_pan.py",
    "test_cache.py",
    "test_menu_groups.py",
    "test_del_focus.py", "test_renumber.py", "test_workspace.py",
    "test_similar.py",
    "test_issues.py",
    "test_azfit.py",
    "test_align.py",
    "test_charmodel.py", "test_box_review.py", "test_yolo_main.py",
    "test_en.py", "test_letter_boxes.py",
    "test_locks.py", "test_tree_dates.py",
    "test_rotate.py",
    "test_rebox.py",
    "test_export.py",
    "test_export_full.py",
    "test_export_fig.py",
    "test_import_dedup.py",
    "test_import_par.py",
    "test_boxes.py",
    "test_multi.py",
    "test_sync.py",
    "test_undo.py",
    "test_backup.py",
    "test_del_header.py",
    "test_bind.py", "test_azchunk.py", "test_layout_engine.py", "test_confirm_toggle.py", "test_lib_fill.py", "test_lib_order.py", "test_lib_tree.py", "test_lib_repeat.py", "test_import_dates.py", "test_char_jpeg.py", "test_lib_cap.py",
    "stress_edit.py",
    "func_test.py",
]
# 需要窗口的用例（func_test/test_boxes）在无显示环境里用 offscreen
ENV = {"QT_QPA_PLATFORM": "offscreen"}


def main() -> int:
    # 旧用例会删除固定名字的测试目录，不能让它们继承外部 FOXY_DATA 或在仓库内运行。
    with tempfile.TemporaryDirectory(prefix="foxy_suite_", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        shutil.copytree(HERE.parent/"foxy", root/"foxy", ignore=shutil.ignore_patterns("__pycache__"))
        from offline_fixture import make_images
        make_images(root/"tools"/"fixtures")
        for p in HERE.glob("*.py"):
            shutil.copy2(p, root/"tools"/p.name)
        return run(root)


def run(root):
    failed = []
    for name in TESTS:
        p = root / "tools" / name
        if not p.exists():
            failed.append(name)
            print(f"FAIL {name}（不存在）")
            continue
        env = dict(os.environ)
        for key in ("FOXY_DATA", "FOXY_KEYS", "DASHSCOPE_API_KEY", "PYTHONPATH"):
            env.pop(key, None)
        env.update(ENV, TMP=str(root), TEMP=str(root))
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            r = subprocess.run([sys.executable, "-X", "utf8", str(p)], cwd=root, timeout=90,
                               capture_output=True, text=True, env=env, encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            failed.append(name)
            print(f"FAIL  {name}（超时）")
            continue
        ok = r.returncode == 0 and "ALL PASS" in (r.stdout or "")
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
        if not ok:
            failed.append(name)
            tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-6:]
            for line in tail:
                print("    " + line)
    print(f"\n{len(TESTS) - len(failed)}/{len(TESTS)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
