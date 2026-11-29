"""在会改动 chars 的方法里插入 self._snapshot()（一次性脚本）。"""
from pathlib import Path

p = Path(__file__).resolve().parents[1] / "foxy" / "ui" / "main_window.py"
src = p.read_text(encoding="utf-8")

pairs = [
    ('        if new_text == old_text:\n            return\n',
     '        if new_text == old_text:\n            return\n        self._snapshot()\n'),
    ('        c = self.chars[idx]\n',
     '        self._snapshot()\n        c = self.chars[idx]\n'),
    ('        a, b = self.chars[i], self.chars[j]\n',
     '        self._snapshot()\n        a, b = self.chars[i], self.chars[j]\n'),
    ('        a, b = self.chars[idx - 1], self.chars[idx]\n',
     '        self._snapshot()\n        a, b = self.chars[idx - 1], self.chars[idx]\n'),
    ('        t = self.chars[idx].get("t", "")\n',
     '        self._snapshot()\n        t = self.chars[idx].get("t", "")\n'),
    ('        text, ok = QInputDialog.getText(self, "补一个字", "这里写的是什么字？（可留空占位）")\n',
     '        self._snapshot()\n        text, ok = QInputDialog.getText(self, "补一个字", "这里写的是什么字？（可留空占位）")\n'),
    ('        lib = [r for r in db.chars_with_phash() if r["phash"]]\n',
     '        self._snapshot()\n        lib = [r for r in db.chars_with_phash() if r["phash"]]\n'),
    ('        for c in self.chars:\n            c["x0"] = max(0, c.get("x0", 0) + dx)\n',
     '        self._snapshot()\n        for c in self.chars:\n            c["x0"] = max(0, c.get("x0", 0) + dx)\n'),
]

for old, new in pairs:
    if old not in src:
        print("MISS:", old.splitlines()[0])
        continue
    if src.count(old) != 1:
        print("AMBIG:", old.splitlines()[0], src.count(old))
        continue
    src = src.replace(old, new)

p.write_text(src, encoding="utf-8")
print("done", src.count("self._snapshot()"))
