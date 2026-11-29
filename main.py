"""Foxy-OCR 入口。"""
import sys
from pathlib import Path

from foxy.ui.main_window import MainWindow
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication


def asset(name: str) -> Path:
    """打包成 exe 后资源在 _MEIPASS 里，源码运行时在仓库根目录。"""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "assets" / name


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Foxy-OCR")
    icon = asset("foxy.ico")
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    w = MainWindow()
    if icon.exists():
        w.setWindowIcon(QIcon(str(icon)))
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
