"""把 tools 下的测试全跑一遍，任何一项失败就以非零退出。"""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TESTS = [
    "test_text_edit_boxes.py", "test_drag.py", "test_pan.py",
    "test_cache.py",
    "test_menu_groups.py",
    "test_del_focus.py",
    "test_similar.py",
    "test_issues.py",
    "test_azfit.py",
    "test_align.py",
    "test_charmodel.py",
    "test_en.py",
    "test_locks.py",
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
    "test_bind.py", "test_azchunk.py", "test_layout_engine.py", "test_confirm_toggle.py", "test_lib_order.py", "test_lib_tree.py", "test_lib_repeat.py", "test_import_dates.py", "test_char_jpeg.py", "test_lib_cap.py",
    "stress_edit.py",
    "func_test.py",
]
# 需要窗口的用例（func_test/test_boxes）在无显示环境里用 offscreen
ENV = {"QT_QPA_PLATFORM": "offscreen"}


def main() -> int:
    failed = []
    for name in TESTS:
        p = HERE / name
        if not p.exists():
            print(f"跳过 {name}（不存在）")
            continue
        env = dict(os.environ)
        env.update(ENV)
        env["PYTHONIOENCODING"] = "utf-8"
        r = subprocess.run([sys.executable, "-X", "utf8", str(p)], cwd=HERE.parent,
                           capture_output=True, text=True, env=env, encoding="utf-8", errors="replace")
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


