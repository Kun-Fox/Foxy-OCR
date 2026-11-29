"""Foxy-OCR 入口。"""
import sys

from foxy.ui.main_window import MainWindow
from PySide6.QtWidgets import QApplication


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Foxy-OCR")
    w = MainWindow()
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
