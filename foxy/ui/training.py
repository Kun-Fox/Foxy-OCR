"""从当前书的已确认草稿导出，在本地子进程中训练。"""
import json
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

from .. import chardet, db
from ..config import DATA_DIR, ROOT
from ..yolo_export import export


def train_book(window, book_id):
    proc = getattr(window, "_training", None)
    if proc is not None:
        if QMessageBox.question(window, "正在训练", "停止本次训练？已保存的校框进度不会改变。",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            proc.setProperty("cancelled", True)
            proc.kill()
        return
    folder = DATA_DIR / "box_review"
    try:
        ids = []
        for page in db.pages_of(book_id):
            path = folder / (page["id"] + ".json")
            if path.exists() and json.loads(path.read_text(encoding="utf-8")).get("confirmed") is True:
                ids.append(page["id"])
        if len(ids) < 2:
            QMessageBox.information(window, "训练字框模型",
                f"本书已确认 {len(ids)} 页草稿。至少需要 2 页，分别用于训练和验证。\n"
                "在「校框」中检查完一页后点「确认本页用于训练」。")
            return
        choice = QMessageBox(window)
        choice.setWindowTitle("训练字框模型")
        choice.setText(f"仅导出本书已确认的 {len(ids)} 页草稿。训练和验证按整页分开。")
        choice.setInformativeText("训练会在本机使用 GPU。请选择本地存放目录，导出内容含日记图片。")
        train = choice.addButton("导出并训练", QMessageBox.AcceptRole)
        only = choice.addButton("仅导出", QMessageBox.ActionRole)
        choice.addButton("取消", QMessageBox.RejectRole)
        choice.exec()
        if choice.clickedButton() not in (train, only):
            return
        run = choice.clickedButton() == train
        if run:
            if not chardet.python_path():
                raise RuntimeError("未找到 YOLO 环境，请设置 FOXY_YOLO_PYTHON")
            epochs, ok = QInputDialog.getInt(window, "本地训练", "训练轮数", 80, 1, 500)
            if not ok:
                return
        base = QFileDialog.getExistingDirectory(window, "选择本地输出目录", str(DATA_DIR.parent))
        if not base:
            return
        out = Path(base) / datetime.now().strftime("foxy-yolo-%Y%m%d-%H%M%S")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            meta = export(DATA_DIR, out, reviews=folder, page_ids=ids)
        finally:
            QApplication.restoreOverrideCursor()
        if not run:
            QMessageBox.information(window, "已导出", f"{meta['pages']} 页，共 {meta['boxes']} 框\n{out}")
            return
        start_training(window, out, epochs)
    except Exception as exc:
        QMessageBox.warning(window, "未能导出或启动训练", str(exc))


def start_training(window, out, epochs):
    root = Path(getattr(sys, "_MEIPASS", ROOT))
    weights = root / "weights" / "yolov8n.pt" if getattr(sys, "frozen", False) else root / "yolov8n.pt"
    script = root / "tools" / "train_chars.py"
    if not script.is_file() or not weights.is_file():
        raise RuntimeError("缺少训练脚本或初始权重")
    proc = QProcess(window)
    proc.setWorkingDirectory(str(out))
    env = QProcessEnvironment.systemEnvironment()
    env.insert("PYTHONUTF8", "1")
    env.insert("YOLO_OFFLINE", "true")
    proc.setProcessEnvironment(env)
    log = out / "training.log"
    proc.setProcessChannelMode(QProcess.MergedChannels)
    proc.setStandardOutputFile(str(log))

    def done(code, *_):
        window._training = None
        best = out / "runs" / "char_det" / "weights" / "best.pt"
        proc.deleteLater()
        if proc.property("cancelled"):
            window.status.setText("已停止训练")
        elif code or not best.is_file():
            QMessageBox.warning(window, "训练失败", f"原模型和标注未变。请查看日志\n{log}")
        elif QMessageBox.question(window, "训练完成",
                f"要将新模型用于后续新页吗？已有草稿不变。\n{best}") == QMessageBox.Yes:
            db.set_setting("char_model", str(best))
            window.status.setText("已选用新模型")
        else:
            window.status.setText(f"模型已保存到 {best}")

    proc.finished.connect(done)
    window._training = proc
    proc.start(chardet.python_path(), ["-u", str(script), "--data", str(out / "data.yaml"),
               "--model", str(weights), "--epochs", str(epochs), "--project", str(out / "runs")])
    if not proc.waitForStarted(5000):
        window._training = None
        proc.deleteLater()
        raise RuntimeError(proc.errorString())
    window.status.setText(f"已启动本地训练。再次点击训练菜单可停止。日志位于 {log}")
