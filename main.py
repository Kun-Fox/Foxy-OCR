"""Foxy-OCR 入口。"""
import os
import sys
from pathlib import Path


def use_installed_data() -> None:
    """源码启动时显式复用已安装版的数据。必须在导入配置模块之前执行。"""
    install = Path(__file__).resolve().parent / "dist" / "FoxyOCR"
    data = install / "data"
    if not (data / "foxy.db").is_file():
        from PySide6.QtWidgets import QApplication, QMessageBox
        app = QApplication.instance() or QApplication(sys.argv)
        QMessageBox.critical(None, "无法打开日记库", f"未找到 {data / 'foxy.db'}，已取消启动，未创建空库。")
        sys.exit(1)
    os.environ["FOXY_DATA"] = str(data)
    os.environ["FOXY_KEYS"] = str(install / "ocr_keys.json")
    os.chdir(install)


if __name__ == "__main__" and not getattr(sys, "frozen", False) and "--installed-data" in sys.argv:
    sys.argv.remove("--installed-data")
    use_installed_data()


from foxy.ui.main_window import MainWindow
from PySide6.QtGui import QIcon
from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox
from foxy.config import DATA_DIR


def asset(name: str) -> Path:
    """打包成 exe 后资源在 _MEIPASS 里，源码运行时在仓库根目录。"""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "assets" / name


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Foxy-OCR")
    from foxy.ui.workspace import apply_theme
    apply_theme()
    lock = QLockFile(str(DATA_DIR / ".foxy.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        QMessageBox.warning(None, "无法独占数据目录", f"请关闭使用该目录的其他窗口，并检查写权限。\n{DATA_DIR}")
        return 1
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
