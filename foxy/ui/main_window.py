"""主窗口：左边书目/页，中间左图右文，右边字库。"""
from __future__ import annotations

import bisect
import difflib
import json
import time
import re

import cv2

import numpy as np
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, Signal, QThread, QSize
from PySide6.QtGui import QCursor, QAction, QColor, QFont, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QHBoxLayout,
    QPushButton, QFileDialog, QInputDialog, QMessageBox, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QDockWidget, QProgressDialog, QToolBar, QToolButton, QComboBox, QMenu, QApplication,
    QDialog, QPlainTextEdit, QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView, QSizePolicy,
)

from .. import box_layout, db, issues, layout, ocr, pipeline, review, similar
from ..textbuild import build_text, edit_units
from ..config import CROP_DIR, THUMB_DIR
from . import workspace
from .image_view import ImageView
from .text_pane import TextPane


class ImportWorker(QThread):
    progress = Signal(str)
    done = Signal(int, list)   # (成功页数, [(文件名, 错误)])
    failed = Signal(str)

    def __init__(self, book_id: str, paths: list[str], parent=None, workers: int = 2):
        super().__init__(parent)
        self.book_id = book_id
        self.paths = paths
        self.workers = max(1, min(4, workers))
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        from concurrent.futures import ThreadPoolExecutor

        ok = 0
        errors: list[tuple[str, str]] = []
        lock = __import__("threading").Lock()

        def one(pid: str, p: str):
            nonlocal ok
            try:
                pipeline.process_page(pid, p, self.progress.emit)
                with lock:
                    ok += 1
            except Exception as e:  # noqa: BLE001
                with lock:
                    errors.append((Path(p).name, str(e)))
                self.progress.emit(f"{Path(p).name}: 失败，跳过（{e}）")

        try:
            with ThreadPoolExecutor(max_workers=self.workers) as pool:
                # 一批一批地送：200 页一次性全丢进去的话，「取消」就形同虚设，
                # 而且会在点取消前就把整本的页行全建出来。
                batch = max(1, self.workers * 2)
                for i in range(0, len(self.paths), batch):
                    if self._stop:
                        break
                    chunk = self.paths[i:i + batch]
                    futs = []
                    for p in chunk:
                        if self._stop:
                            break
                        # 页号必须在这里、在插入行之前定下来，否则并发导入会撞号
                        no = db.next_page_no(self.book_id)
                        pid = db.add_page(self.book_id, no, str(Path(p)), src=str(Path(p).resolve()))
                        futs.append(pool.submit(one, pid, p))
                    for f in futs:
                        f.result()
            self.done.emit(ok, errors)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        from ..config import VERSION
        self.setWindowTitle(f"Foxy-OCR {VERSION} — 日记校对")
        self.setAcceptDrops(True)
        # 高分屏上 1280 逻辑像素会超出屏幕，按可用区域收一下
        from PySide6.QtWidgets import QApplication
        avail = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1280, int(avail.width() * 0.96)), min(820, int(avail.height() * 0.94)))
        self._icons: dict = {}
        self.page_stats = QLabel("")
        self.page_stats.setStyleSheet("color:#9fb3c8; padding-right:10px;")
        self.statusBar().addPermanentWidget(self.page_stats)
        self.chars: list[dict] = []
        self.orphans: list[dict] = []   # 删掉字以后留下的空框（只画，不参与文字）
        self.lines: list[dict] = []
        self.cur_page: dict | None = None
        self._training_confirmed = False
        self.cur_positions: list[int] = []
        self.dirty = False
        # 框字绑定：开=删框也删字、加框补占位；关=框只是图片标注，不动文本
        self.box_bound = db.get_setting("box_char_bound", "1") == "1"
        self.edit_mode = False
        self.history: list[tuple[str, int]] = []
        self._undo = []
        self._redo = []
        # 每次启动先留一份库：手工调框很贵，出事了还能退回去
        try:
            db.backup_db("start")
        except Exception:  # noqa: BLE001
            pass
        self.only_pending = db.get_setting("only_pending", "0") == "1"
        self._build_ui()
        geo = db.get_setting("geometry", "")
        if geo:
            try:
                self.restoreGeometry(bytes.fromhex(geo))
            except Exception:  # noqa: BLE001
                pass
        if self.width() > avail.width() or self.height() > avail.height():
            self.resize(min(self.width(), int(avail.width() * 0.96)),
                        min(self.height(), int(avail.height() * 0.94)))
        self._stats_timer = QTimer(self)
        self._stats_timer.timeout.connect(self._update_page_stats)
        self._stats_timer.start(400)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.autosave)
        self.timer.start(5000)
        QTimer.singleShot(0, self._maybe_welcome)
        QTimer.singleShot(0, self._keys_hint)
        # 待办统计要扫整本的 chars_json，用防抖避免每次改字都全量算
        self._pend_timer = QTimer(self)
        self._pend_timer.setSingleShot(True)
        self._pend_timer.timeout.connect(self.refresh_pending)
        self.reload_tree()
        self._restore_last_page()
        if self.cur_page:
            self.sync_tree(self.cur_page["id"])
        QTimer.singleShot(0, self.check_missing_cache)

    def open_data_dir(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        from ..config import DATA_DIR

        DATA_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA_DIR)))

    def backup_data(self) -> None:
        """把整个数据目录打成一个 zip，换机器或重装前先存一份。"""
        from datetime import datetime
        from pathlib import Path

        from ..backup import InsideDataDir, make_zip
        from ..config import DATA_DIR

        if not DATA_DIR.exists():
            QMessageBox.information(self, "没有数据", "数据目录还不存在，没什么可备份的。")
            return
        default = f"FoxyOCR-备份-{datetime.now():%Y%m%d-%H%M}.zip"
        path, _ = QFileDialog.getSaveFileName(self, "备份到", str(DATA_DIR.parent / default), "Zip (*.zip)")
        if not path:
            return
        target = Path(path).resolve()
        dlg = QProgressDialog("正在备份…", "取消", 0, 100, self)
        dlg.setWindowModality(Qt.WindowModal)
        try:
            n = make_zip(
                DATA_DIR, target,
                progress=lambda i, total: (dlg.setValue(int(i * 100 / max(1, total))), dlg.wasCanceled())[1],
            )
        except InsideDataDir:
            dlg.close()
            QMessageBox.warning(self, "备份位置无效", "请选择数据目录以外的位置保存备份。")
            return
        except Exception as e:  # noqa: BLE001
            dlg.close()
            target.unlink(missing_ok=True)
            if "已取消" not in str(e):
                QMessageBox.warning(self, "备份失败", str(e))
            return
        dlg.close()
        self.status.setText(f"已备份 {n} 个文件到 {target}（{target.stat().st_size / 1048576:.0f} MB）")

    def _restore_last_page(self) -> None:
        """开程序就回到上次看的页，省得每次从头翻。"""
        pid = db.get_setting("last_page", "")
        if pid and db.load_page(pid):
            try:
                self.load_page(pid)
            except Exception:  # noqa: BLE001
                pass

    def check_missing_cache(self) -> int:
        """启动时看一眼渲染图是否齐全——被谁清过就提示，并给一键修复入口。"""
        books = db.books()
        if not books:
            return 0
        missing = pipeline.missing_cache(books[0]["id"])
        if missing:
            self.status.setText(f"有 {len(missing)} 页的渲染图丢了：页面 → 批量与修复 → 修复缺失的页面图")
        return len(missing)

    def repair_cache(self) -> None:
        books = db.books()
        if not books:
            return
        missing = pipeline.missing_cache(books[0]["id"])
        if not missing:
            QMessageBox.information(self, "检查完成", "本册页面图像完整。")
            return
        ok = 0
        for p in missing:
            if pipeline.rebuild_cache(p["id"]):
                ok += 1
        QMessageBox.information(self, "修复完成",
                                f"{ok}/{len(missing)} 页已从原始照片重新渲染。\n"
                                "字框和文字没有动。")
        self.reload_tree()
        if self.cur_page:
            self.load_page(self.cur_page["id"])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, "finish"):
            return
        width = event.size().width()
        for button in self.label_tools:
            button.setToolButtonStyle(Qt.ToolButtonIconOnly if width < 920 else Qt.ToolButtonTextBesideIcon)
        self.finish.setToolButtonStyle(Qt.ToolButtonIconOnly if width < 735 else Qt.ToolButtonTextBesideIcon)

    def closeEvent(self, ev):
        if getattr(self, "_training", None) is not None:
            QMessageBox.information(self, "字框训练中", "请等训练结束，或通过「字框 → 训练 YOLO」停止训练后退出。")
            ev.ignore()
            return
        try:
            if self.dirty:
                self.save_now()
            if self.cur_page:
                db.set_setting("last_page", self.cur_page["id"])
            db.set_setting("geometry", bytes(self.saveGeometry()).hex())
        except Exception as exc:
            ev.ignore()
            QMessageBox.critical(self, "保存失败，已取消关闭", str(exc))
            return
        super().closeEvent(ev)

    # ---------------- 拖放导入 ----------------

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        paths = []
        for u in ev.mimeData().urls():
            p = u.toLocalFile()
            if not p:
                continue
            if Path(p).is_dir():
                paths.extend(str(x) for x in sorted(Path(p).iterdir())
                             if x.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp", ".webp"})
            else:
                paths.append(p)
        book_id = self.current_book_id()
        books = db.books()
        if not book_id and books:
            book_id = books[0]["id"]
        if book_id and paths:
            self._run_import(book_id, paths)
        elif paths:
            self.status.setText("先「新建日记本」，再把照片拖进来")

    # ---------------- UI ----------------
    def _build_ui(self) -> None:
        tb = QToolBar("校对工具")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.addToolBar(tb)
        act_book = QAction("新建日记本", self)
        act_book.triggered.connect(self.new_book)
        act_import = QAction("导入照片…", self)
        act_import.triggered.connect(self.import_images)
        act_folder = QAction("导入文件夹…", self)
        act_folder.triggered.connect(self.import_folder)
        act_redo = QAction("重新识别本页文字…", self)
        act_redo.setToolTip("替换本页文字，保留现有字框")
        act_redo.triggered.connect(self.redo_text_only)
        self.act_detect = QAction("YOLO 检测", self)
        self.act_detect.setToolTip("使用本地模型重新检测本页字框，保留正文")
        self.act_detect.triggered.connect(self.request_detection)
        act_repair = QAction("修复缺失的页面图…", self)
        act_repair.setToolTip("缓存图被清掉时，从原始照片重新渲染（字框和文字都不动）")
        act_repair.triggered.connect(self.repair_cache)
        act_charmodel = QAction("独立校框窗口…", self)
        act_charmodel.setShortcut("Ctrl+Shift+B")
        act_charmodel.setToolTip("打开本页草稿或用本地模型检测字框，校框不改变正文")
        act_charmodel.triggered.connect(self.pick_char_model)
        self.act_store_page = QAction("整页入库（全部字）", self)
        self.act_store_page.setToolTip("把这一页所有改好的字切图存进字库（同字只存一次）")
        self.act_store_page.triggered.connect(lambda: self._store_page_chars(all_chars=True))
        self.act_store_all = QAction("入库时同页同字存多张", self)
        self.act_store_all.setCheckable(True)
        self.act_store_all.setToolTip("打开后：同一页里重复出现的字，每出现一次存一张；关着只存第一张")
        self.act_store_all.setChecked(db.get_setting("store_all_chars", "0") == "1")
        self.act_store_all.toggled.connect(
            lambda on: db.set_setting("store_all_chars", "1" if on else "0"))
        act_confirm = QAction("完成本页校对", self)
        self.act_confirm = act_confirm
        act_confirm.setShortcuts([QKeySequence("Ctrl+Enter"), QKeySequence("Ctrl+Return")])
        act_confirm.triggered.connect(self.confirm_page)
        self.act_lock_text = QAction("锁定文字", self)
        self.act_lock_text.setCheckable(True)
        self.act_lock_text.setShortcut("Ctrl+Alt+T")
        self.act_lock_text.triggered.connect(lambda on: self.set_page_lock("text", on))
        self.act_lock_boxes = QAction("锁定字框", self)
        self.act_lock_boxes.setCheckable(True)
        self.act_lock_boxes.setShortcut("Ctrl+Alt+B")
        self.act_lock_boxes.triggered.connect(lambda on: self.set_page_lock("boxes", on))
        act_save = QAction("保存", self)
        act_save.setShortcut(QKeySequence.Save)
        act_save.triggered.connect(self.save_now)

        act_unknown = QAction("△ 待识别", self)
        act_unknown.setShortcut("Ctrl+U")
        act_unknown.triggered.connect(lambda: self.mark_status("unknown"))
        act_del = QAction("删除选中框", self)
        self.act_del = act_del
        act_del.setToolTip("删除选中框。框字联动开启时同时删除文字。")
        act_del.setShortcut("Del")
        act_del.setAutoRepeat(False)
        # 只在图片区生效：焦点在右边文本框时，Del 应该老实删字，不能偷偷删框
        act_del.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        act_del.triggered.connect(self.del_key)
        act_markdel = QAction("标记删除", self)
        act_markdel.setShortcut("Shift+Del")
        act_markdel.triggered.connect(lambda: self.mark_status("deleted"))
        act_keep = QAction("错字保留", self)
        act_keep.setShortcut("Ctrl+K")
        act_keep.triggered.connect(lambda: self.mark_status("wrong_kept"))
        self.act_autolib = QAction("改字自动存入字库", self)
        self.act_autolib.setCheckable(True)
        self.act_autolib.setChecked(db.get_setting("auto_lib", "0") == "1")
        self.act_autolib.toggled.connect(
            lambda on: db.set_setting("auto_lib", "1" if on else "0")
        )
        act_sim = QAction("查找相似字形", self)
        act_sim.setShortcut("Ctrl+Shift+L")
        act_sim.triggered.connect(self.search_similar)
        act_boxes = QAction("显示字框", self)
        self.act_boxes = act_boxes
        act_boxes.setCheckable(True)
        act_boxes.setChecked(False)
        act_boxes.setShortcut("Ctrl+B")
        act_boxes.toggled.connect(self.toggle_boxes)
        act_note = QAction("页面备注", self)
        act_note.triggered.connect(self.edit_note)
        act_lock = QAction("钉住选中框", self)
        act_lock.setShortcut("Return")
        act_lock.triggered.connect(self.toggle_lock)
        act_prev = QAction("上一页", self)
        act_prev.setShortcut("Alt+Left")
        act_prev.triggered.connect(lambda: self.step_page(-1))
        act_next = QAction("下一页", self)
        act_next.setShortcut("Alt+Right")
        act_next.triggered.connect(lambda: self.step_page(1))
        act_goto = QAction("转到页面…", self)
        act_goto.setShortcut("Ctrl+G")
        act_goto.triggered.connect(self.goto_page)
        act_back = QAction("返回", self)
        act_back.setShortcut("Alt+Up")
        act_back.triggered.connect(self.go_back)
        act_diff = QAction("对照修改", self)
        act_diff.setShortcut("Ctrl+D")
        act_diff.triggered.connect(self.show_diff)
        act_undo = QAction("撤销", self)
        act_undo.setShortcut(QKeySequence.Undo)
        act_undo.triggered.connect(self.undo)
        act_again = QAction("重做", self)
        act_again.setShortcut(QKeySequence.Redo)
        act_again.triggered.connect(self.redo)
        act_area = QAction("框选图表", self)
        self.act_area = act_area
        act_area.setCheckable(True)
        act_area.toggled.connect(self.toggle_area_mode)
        act_addbox = QAction("画字框", self)
        self.act_draw = act_addbox
        act_addbox.setCheckable(True)
        act_addbox.setToolTip("拖动绘制字框，按 Esc 退出")
        act_addbox.setShortcut("Ctrl+Shift+N")
        act_addbox.toggled.connect(self.toggle_add_mode)
        act_export = QAction("导出 Markdown", self)
        act_export.triggered.connect(self.export_markdown)
        act_docx = QAction("导出 Word", self)
        act_docx.triggered.connect(self.export_docx)
        act_find = QAction("全局检索", self)
        act_find.setShortcut("Ctrl+F")
        act_find.triggered.connect(self.global_search)
        act_help = QAction("帮助", self)
        act_help.setShortcut("F1")
        act_help.triggered.connect(self.show_help)

        # ---------- 动作定义（集中在这里，菜单和工具栏都只引用） ----------
        act_auto_next = QAction("完成后转到下一待校对页", self)
        act_auto_next.setCheckable(True)
        act_auto_next.setChecked(db.get_setting("auto_next", "1") == "1")
        act_auto_next.toggled.connect(lambda on: db.set_setting("auto_next", "1" if on else "0"))

        act_az = QAction("用 Azure 行框校正版面", self)
        act_az.setCheckable(True)
        act_az.setChecked(db.get_setting("azure_boxes", "1") == "1")
        act_az.setToolTip("重跑 OCR 时额外取一次行框，字框才会贴住行；没配 Azure 密钥时无效")
        act_az.toggled.connect(lambda on: db.set_setting("azure_boxes", "1" if on else "0"))

        act_next_issue = QAction("下一个待处理字", self)
        act_next_issue.setShortcut("F3")
        act_next_issue.triggered.connect(lambda: self.next_issue(1))
        act_prev_issue = QAction("上一个待处理字", self)
        act_prev_issue.setShortcut("Shift+F3")
        act_prev_issue.triggered.connect(lambda: self.next_issue(-1))

        act_redo_book = QAction("重新识别整本文字…", self)
        act_redo_book.triggered.connect(self.redo_book)
        act_clear_orphans = QAction("清理未关联的旧框…", self)
        act_clear_orphans.triggered.connect(self.clear_orphans)

        act_libwin = QAction("字库", self)
        act_libwin.setShortcut("Ctrl+Shift+K")
        act_libwin.triggered.connect(self.show_library_window)

        self.act_lib_confirm = QAction("完成校对时整页存入字库", self)
        self.act_lib_confirm.setCheckable(True)
        self.act_lib_confirm.setChecked(db.get_setting("lib_on_confirm", "0") == "1")
        self.act_lib_confirm.toggled.connect(
            lambda on: db.set_setting("lib_on_confirm", "1" if on else "0")
        )
        act_lib_confirm_action = QAction("存入字库…", self)
        act_lib_confirm_action.setShortcut("Ctrl+L")
        self.act_lib_confirm_action = act_lib_confirm_action
        act_lib_confirm_action.triggered.connect(self._lib_confirm_current)

        act_fill = QAction("字库补全本页", self)
        act_fill.triggered.connect(self.auto_fill_from_lib)
        act_fill_book = QAction("整本补全待确认字…", self)
        act_fill_book.triggered.connect(self.match_unknown_book)
        act_sim_img = QAction("以图搜字…", self)
        act_sim_img.setShortcut(QKeySequence("Ctrl+Shift+I"))
        act_sim_img.triggered.connect(self.search_by_image)

        self.act_merge = QAction("导出时合并成段落", self, checkable=True)
        self.act_merge.setChecked(db.get_setting("export_merge", "1") == "1")
        self.act_merge.toggled.connect(lambda on: db.set_setting("export_merge", "1" if on else "0"))

        self.act_multi = QAction("多选", self)
        self.act_multi.setCheckable(True)
        self.act_multi.setShortcut("Ctrl+E")
        self.act_multi.toggled.connect(self.toggle_multi_mode)
        self.act_split = QAction("拆分选中字框…", self)
        self.act_split.setShortcut("Ctrl+Shift+S")
        self.act_split.triggered.connect(self.split_multi)

        act_issues = QAction("问题清单…", self)
        act_issues.triggered.connect(self.show_issues)
        act_stats = QAction("进度总览…", self)
        act_stats.triggered.connect(self.show_stats)

        def rot(d):
            def go():
                a = self.image.rotate_by(d)
                self.status.setText(f"视图旋转 {a:+.1f}°（还没保存到图上）")
            return go

        act_rot_l = QAction("逆时针转 0.5°", self)
        act_rot_l.setShortcut("Ctrl+[")
        act_rot_l.triggered.connect(rot(-0.5))
        act_rot_r = QAction("顺时针转 0.5°", self)
        act_rot_r.setShortcut("Ctrl+]")
        act_rot_r.triggered.connect(rot(0.5))
        act_level = QAction("应用旋转并校正页面…", self)
        act_level.setShortcut("Ctrl+Shift+R")
        act_level.triggered.connect(self.level_page)
        act_fit = QAction("重置缩放与旋转", self)
        act_fit.setShortcut("Ctrl+0")
        act_fit.triggered.connect(lambda: (self.image.fit_width(), self.status.setText("视图已复位")))

        act_about = QAction("关于", self)
        act_about.triggered.connect(self.show_about)
        act_quit = QAction("退出", self)
        act_quit.triggered.connect(self.close)

        act_open_data = QAction("打开数据目录", self)
        act_open_data.triggered.connect(self.open_data_dir)
        act_backup = QAction("备份数据（zip）…", self)
        act_backup.triggered.connect(self.backup_data)

        act_replace_book = QAction("整本替换图片…", self)
        act_replace_book.setToolTip("按页序把新照片换进去，文字和框保持不动（可选重跑 OCR）")
        act_replace_book.triggered.connect(self.replace_book_images)
        act_replace_page = QAction("替换本页图片…", self)
        act_replace_page.triggered.connect(self.replace_image)
        act_star = QAction("切换重点标记", self)
        act_star.triggered.connect(self.toggle_star_page)
        act_special = QAction("标记本页为特殊", self)
        act_special.triggered.connect(self.mark_special)
        act_strip = QAction("移除页眉…", self)
        act_strip.triggered.connect(self.strip_header)
        self.act_strip = act_strip
        act_del_page = QAction("删除本页…", self)
        act_del_page.triggered.connect(self._delete_current_page)

        self.act_pair = QAction("按位置重新编号", self)
        self.act_pair.triggered.connect(self.pair_in_order)
        self.act_train = QAction("训练 YOLO…", self)
        self.act_train.triggered.connect(self.train_boxes)
        self.act_exit_tool = QAction("退出当前工具", self)
        self.act_exit_tool.setShortcut("Esc")
        self.act_exit_tool.triggered.connect(lambda: self.exit_tool())
        self.addAction(self.act_exit_tool)

        # ---------- 菜单 ----------
        mb = self.menuBar()

        m_file = mb.addMenu("文件(&F)")
        m_file.addAction(act_book)
        m_import = m_file.addMenu("导入")
        m_import.addAction(act_import)
        m_import.addAction(act_folder)
        m_file.addAction(act_save)
        m_export = m_file.addMenu("导出")
        m_export.addAction(act_export)
        m_export.addAction(act_docx)
        m_export.addAction(self.act_merge)
        m_file.addSeparator()
        m_file.addAction(act_open_data)
        m_file.addAction(act_backup)
        m_file.addSeparator()
        m_file.addAction(act_quit)

        m_edit = mb.addMenu("编辑(&E)")
        m_edit.addAction(act_undo)
        m_edit.addAction(act_again)
        m_edit.addSeparator()
        m_edit.addActions([act_unknown, act_markdel, act_keep])
        m_edit.addSeparator()
        m_edit.addActions([act_area, act_find])

        m_boxes = mb.addMenu("字框(&B)")
        m_boxes.addActions([self.act_detect, act_addbox, self.act_multi, self.act_split, act_del])
        m_boxes.addSeparator()
        m_boxes.addActions([self.act_pair, act_boxes, act_lock])
        act_bind = QAction("框字联动", self, checkable=True)
        act_bind.setToolTip("开启后，删除字框会同时删除对应文字")
        act_bind.setChecked(self.box_bound)
        act_bind.toggled.connect(self.set_box_bound)
        self.act_bind = act_bind
        m_boxes.addAction(act_bind)
        m_boxes.addSeparator()
        m_boxes.addAction("选择 YOLO 模型…", self.choose_box_model)
        m_boxes.addAction(self.act_train)
        legacy = m_boxes.addMenu("兼容工具")
        legacy.addAction(act_charmodel)
        legacy.addAction("按行重排字框…", self.redo_boxes_only)
        legacy.addAction("整页 OCR 与版面重建…", self.redo_ocr)
        legacy.addActions([act_az, act_clear_orphans])

        m_page = mb.addMenu("页面(&P)")
        m_page.addAction(act_confirm)
        m_page.addAction(self.act_lock_text)
        m_page.addAction(self.act_lock_boxes)
        m_page.addAction(act_auto_next)
        m_page.addSeparator()
        act_dates = QAction("按页序补全缺失日期…", self)
        act_dates.triggered.connect(self.fill_dates)
        m_page.addAction(act_dates)
        m_page.addAction(act_redo)
        maintenance = m_page.addMenu("批量与修复")
        maintenance.addActions([act_redo_book, act_repair, act_replace_book, act_strip])
        m_page.addAction(act_note)
        m_page.addAction(act_star)
        m_page.addAction(act_special)
        m_page.addAction(act_replace_page)
        m_page.addAction(act_del_page)
        m_page.addSeparator()
        m_page.addAction(act_prev_issue)
        m_page.addAction(act_next_issue)
        m_page.addSeparator()
        m_nudge = m_boxes.addMenu("整体微调 1 像素")
        for label, dx, dy, key in (
            ("上移", 0, -1, "Ctrl+Alt+Up"),
            ("下移", 0, 1, "Ctrl+Alt+Down"),
            ("左移", -1, 0, "Ctrl+Alt+Left"),
            ("右移", 1, 0, "Ctrl+Alt+Right"),
        ):
            a = QAction(label, self)
            a.setShortcut(QKeySequence(key))
            a.triggered.connect(lambda _=False, dx=dx, dy=dy: self.nudge_boxes(dx, dy))
            m_nudge.addAction(a)

        m_lib = mb.addMenu("字库(&L)")
        m_lib.addAction(act_libwin)
        m_lib.addAction(self.act_store_page)
        prefs = m_lib.addMenu("收录设置")
        prefs.addAction(self.act_store_all)
        self.act_store_clear = QAction("移除本页字库样本…", self)
        self.act_store_clear.setToolTip("只删字库里属于这一页的截图，正文和页面不受影响")
        self.act_store_clear.triggered.connect(self.clear_page_library)
        m_lib.addAction(self.act_store_clear)
        self.act_cap_stroke = QAction("入库上限：按笔画递增", self, checkable=True)
        self.act_cap_stroke.setToolTip("5 画以内留 3 张，之后每多 2 画多留 1 张，不设硬顶")
        self.act_cap_open = QAction("入库上限：不设上限", self, checkable=True)
        self.act_cap_open.setToolTip("同页同一个字，所有不同写法都存；只按字形去重")
        self.act_cap_open.setChecked(db.get_setting("lib_cap_mode", "open") == "open")
        self.act_cap_open.triggered.connect(lambda _=False: self.set_cap_mode("open"))
        prefs.addAction(self.act_cap_open)
        self.act_cap_stroke.setChecked(db.get_setting("lib_cap_mode", "open") == "stroke")
        self.act_cap_stroke.triggered.connect(lambda _=False: self.set_cap_mode("stroke"))
        prefs.addAction(self.act_cap_stroke)
        self.act_cap_flat = QAction("入库上限：固定 3 张", self, checkable=True)
        self.act_cap_flat.setToolTip("不管笔画多少，同页同一个字最多留 3 种写法")
        self.act_cap_flat.setChecked(db.get_setting("lib_cap_mode", "open") == "flat")
        self.act_cap_flat.triggered.connect(lambda _=False: self.set_cap_mode("flat"))
        prefs.addAction(self.act_cap_flat)
        m_lib.addSeparator()
        m_lib.addAction(act_lib_confirm_action)
        prefs.addAction(self.act_autolib)
        prefs.addAction(self.act_lib_confirm)
        m_lib.addSeparator()
        m_lib.addAction(act_fill)
        m_lib.addAction(act_fill_book)
        m_lib.addAction(act_sim)
        m_lib.addAction(act_sim_img)

        m_view = mb.addMenu("视图(&V)")
        self.act_only_pending = QAction("仅显示待校对页面", self, checkable=True)
        self.act_only_pending.setChecked(self.only_pending)
        self.act_only_pending.toggled.connect(self.toggle_only_pending)
        m_view.addAction(self.act_only_pending)
        m_view.addAction(act_prev)
        m_view.addAction(act_next)
        m_view.addAction(act_goto)
        m_view.addAction(act_back)
        m_view.addAction(act_diff)
        m_view.addSeparator()
        m_view.addAction(act_issues)
        m_view.addAction(act_stats)
        m_view.addSeparator()
        m_rot = m_view.addMenu("旋转 / 缩放")
        m_rot.addAction(act_rot_l)
        m_rot.addAction(act_rot_r)
        m_rot.addAction(act_level)
        m_rot.addAction(act_fit)

        m_help = mb.addMenu("帮助(&H)")
        m_help.addAction(act_help)
        m_help.addAction(act_about)

        self.workbar = tb
        self.tree = QTreeWidget()
        self.tree.setObjectName("pages")
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumWidth(186)
        self.tree.setIconSize(QSize(24, 32))
        self.tree.setIndentation(10)
        self.tree.setUniformRowHeights(False)
        self.tree.setColumnWidth(0, 175)
        self.tree.header().setStretchLastSection(True)
        self.tree.currentItemChanged.connect(self.on_tree_select)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.on_tree_menu)

        self.image = ImageView()
        self.image.setObjectName("canvas")

        self.edit_mode = self.image.edit_mode = True
        # Del 只挂在图片区：焦点在右边文本框时，Del 应该交给文本框正常删字
        self.image.setFocusPolicy(Qt.StrongFocus)
        self.image.addAction(self.act_del)
        self.act_del.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.text = TextPane()
        self.text.setObjectName("transcript")
        self.image.charClicked.connect(self.on_image_char)
        self.text.cursorMoved.connect(self.on_text_cursor)
        self.text.textEdited.connect(self.on_text_edited)
        self.text.returnPressed.connect(self.toggle_lock)
        self.image.extraClicked.connect(self.extra_menu, Qt.QueuedConnection)
        self.image.boxChanged.connect(self.on_box_changed)
        self.image.contextRequested.connect(self.on_image_context)
        self.image.areaSelected.connect(self.on_area)
        self.image.boxCreated.connect(self.on_box_created)
        self.image.hovered.connect(self.on_image_hover)
        self.image.boxesMoved.connect(self.on_boxes_moved)

        def pane(widget, name, lock):
            panel = QWidget()
            col = QVBoxLayout(panel)
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(1)
            header = QWidget()
            header.setObjectName("paneTitle")
            row = QHBoxLayout(header)
            row.setContentsMargins(8, 4, 8, 4)
            row.setSpacing(4)
            title = QLabel(name)
            title.setObjectName("title")
            row.addWidget(title)
            if widget is self.image:
                self.box_source = QLabel()
                self.box_source.setObjectName("muted")
                row.addWidget(self.box_source)
                row.addStretch()
                row.addWidget(workspace.tool(self.act_bind, label=True))
            else:
                self.page_label = QLabel()
                self.page_label.setObjectName("muted")
                row.addWidget(self.page_label)
                row.addStretch()
                row.addWidget(workspace.tool(act_unknown, label=True))
            row.addWidget(workspace.tool(lock, "lock"))
            col.addWidget(header)
            col.addWidget(widget, 1)
            return panel

        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(4)
        split.addWidget(pane(self.image, "原稿", self.act_lock_boxes))
        split.addWidget(pane(self.text, "正文", self.act_lock_text))
        split.setChildrenCollapsible(False)
        split.setSizes([560, 440])
        center = QWidget()
        lay = QVBoxLayout(center)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        self.mode_bar = QLabel()
        self.mode_bar.hide()
        self.mode_bar.setStyleSheet("background:#203d59;color:#cae7ff;padding:5px 12px;")
        lay.addWidget(self.mode_bar)
        lay.addWidget(split, 1)
        strip = QWidget()
        strip.setObjectName("strip")
        controls = QHBoxLayout(strip)
        controls.setContentsMargins(10, 6, 10, 6)
        controls.setSpacing(7)
        self.pair_btn = QPushButton("按位置重新编号")
        self.pair_btn.setToolTip("按当前坐标逐行配字，保留文字和框的位置")
        self.pair_btn.clicked.connect(self.act_pair.trigger)
        controls.addWidget(self.pair_btn)
        self.confirm_boxes = QPushButton("确认字框")
        self.confirm_boxes.setToolTip("锁定本页字框并加入训练集，独立于正文校对进度")
        self.confirm_boxes.clicked.connect(self.confirm_main_boxes)
        controls.addWidget(self.confirm_boxes)
        self.lock_label = QLabel()
        self.lock_label.setObjectName("muted")
        controls.addWidget(self.lock_label)
        controls.addStretch()
        self.train_btn = QPushButton("训练 YOLO…")
        self.train_btn.clicked.connect(self.act_train.trigger)
        controls.addWidget(self.train_btn)
        lay.addWidget(strip)

        left = QWidget()
        left.setObjectName("sidebar")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(8, 4, 8, 4)
        ll.setSpacing(6)
        tree_top = QHBoxLayout()
        title = QLabel("页面目录")
        title.setObjectName("title")
        tree_top.addWidget(title, 1)
        tree_top.addWidget(workspace.tool(self.act_only_pending, "filter"))
        ll.addLayout(tree_top)
        self.tree_filter = QLineEdit()
        self.tree_filter.setPlaceholderText("搜索页码、日期或备注")
        self.tree_filter.setClearButtonEnabled(True)
        self.tree_filter.returnPressed.connect(self.reload_tree)
        self.tree_filter.textChanged.connect(self._on_filter_changed)
        ll.addWidget(self.tree_filter)
        ll.addWidget(self.tree)

        main = QSplitter(Qt.Horizontal)
        main.addWidget(left)
        main.addWidget(center)
        main.setHandleWidth(3)
        main.setSizes([215, 1020])
        main.setCollapsible(1, False)
        main.setStretchFactor(1, 1)
        self.setCentralWidget(main)

        dock = QDockWidget("字形预览", self)
        self.lib_dock = dock
        dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        lib = QWidget()
        lv = QVBoxLayout(lib)
        # 当前字的大图预览：校对时不用放大整页，抬头就能比对
        self.preview = QLabel("选择字框以预览")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(150)
        self.preview.setStyleSheet("background:#202124;border:1px solid #393c41;color:#adb3bb;")
        lv.addWidget(self.preview)
        row = QHBoxLayout()
        self.lib_search = QLineEdit()
        self.lib_search.setPlaceholderText("输入一个字，回车检索…")
        self.lib_search.returnPressed.connect(self.search_lib)
        row.addWidget(self.lib_search)
        btn = QPushButton("检索")
        btn.clicked.connect(self.search_lib)
        row.addWidget(btn)
        row2 = QHBoxLayout()
        btn_fill = QPushButton("字库补全本页")
        btn_fill.setToolTip("用字库里最相似的笔迹自动填“待确认”字，填完仍可人工复核")
        btn_fill.clicked.connect(self.auto_fill_from_lib)
        row2.addWidget(btn_fill)
        lv.addLayout(row2)
        lv.addLayout(row)
        self.lib_list = QListWidget()
        self.lib_list.setViewMode(QListWidget.IconMode)
        self.lib_list.setIconSize(QSize(64, 64))
        self.lib_list.setResizeMode(QListWidget.Adjust)
        self.lib_list.setSpacing(4)
        self.lib_list.itemDoubleClicked.connect(self.on_lib_click)
        lv.addWidget(self.lib_list)
        dock.setWidget(lib)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        dock.hide()

        # 右侧一个「检查器」：待办 / 图表放同一个面板的两个标签页，省地方
        dock_right = QDockWidget("检查器", self)
        tabs = QTabWidget()
        tabs.setDocumentMode(True)

        todo = QWidget()
        tv = QVBoxLayout(todo)
        tv.setContentsMargins(6, 6, 6, 6)
        self.todo_list = QListWidget()
        self.todo_list.itemDoubleClicked.connect(self.on_todo_click)
        tv.addWidget(self.todo_list)
        btn_refresh = QPushButton("刷新")
        btn_refresh.clicked.connect(self.refresh_pending)
        tv.addWidget(btn_refresh)
        tabs.addTab(todo, "待办")

        figs = QWidget()
        fv = QVBoxLayout(figs)
        fv.setContentsMargins(6, 6, 6, 6)
        self.fig_list = QListWidget()
        self.fig_list.setViewMode(QListWidget.IconMode)
        self.fig_list.setIconSize(QSize(110, 110))
        self.fig_list.setResizeMode(QListWidget.Adjust)
        self.fig_list.itemDoubleClicked.connect(self.on_fig_click)
        fv.addWidget(self.fig_list)
        tabs.addTab(figs, "图表")
        dock_right.setWidget(tabs)
        self.addDockWidget(Qt.RightDockWidgetArea, dock_right)
        self.right_dock = dock_right

        dock_right.hide()
        m_view.addSeparator()
        m_view.addAction(dock.toggleViewAction())
        m_view.addAction(dock_right.toggleViewAction())
        workspace.toolbar(tb, self, [
            (act_prev, "prev", False), "page", (act_next, "next", False), None,
            (act_save, "save", False), (act_undo, "undo", False), (act_again, "redo", False), None,
            (act_boxes, "eye", False), (act_addbox, "draw", True),
            (self.act_multi, "multi", True), (self.act_detect, "detect", True),
            "space", (act_libwin, "book", True), (dock_right.toggleViewAction(), "panel", False),
            None, (act_confirm, "done", True),
        ])
        self.status = QLabel("就绪")
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.statusBar().addWidget(self.status, 1)
        self._update_page_label()

    def _update_lock_label(self, book_id: str | None = None) -> None:
        bid = book_id or self.current_book_id()
        if not bid:
            self.lock_label.setText("")
            return
        pages = db.pages_of(bid)
        done = sum(1 for p in pages if self._is_confirmed(p["id"]))
        self.lock_label.setText(f"训练集  {done} / {len(pages)} 页")

    # ---------------- tree ----------------
    def _page_icon(self, pid: str, status: str):
        """页节点的小缩略图，顺手把状态画成左边一条色带。

        关键是落盘缓存：整本上千页时，每次 reload_tree 都去解一遍 4MB 的页图会卡死，
        这里按「页图 mtime + 状态」存一张小 png，只有页图变了才重画。
        """
        key = (pid, status)
        if key in self._icons:
            return self._icons[key]
        path = pipeline.page_image_path(pid)
        try:
            mt = int(path.stat().st_mtime)
        except OSError:
            mt = 0
        cache = THUMB_DIR / f"{pid}-{mt}-{status}.png"
        if cache.exists() and mt:
            pm = QPixmap(str(cache))
            if not pm.isNull():
                self._icons[key] = pm
                return pm
        pm = QPixmap(str(path))
        if pm.isNull():
            self._icons[key] = None
            return None
        pm = pm.scaled(40, 52, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        canvas = QPixmap(pm.width() + 4, pm.height())
        canvas.fill(QColor(30, 33, 40))
        painter = QPainter(canvas)
        painter.drawPixmap(4, 0, pm)
        color = {"done": QColor(0, 190, 80), "special": QColor(240, 170, 30)}.get(
            status, QColor(90, 96, 110))
        painter.fillRect(0, 0, 3, canvas.height(), color)
        painter.end()
        try:
            THUMB_DIR.mkdir(parents=True, exist_ok=True)
            canvas.save(str(cache), "PNG")
        except Exception:  # noqa: BLE001
            pass
        self._icons[key] = canvas
        return canvas

    def _on_filter_changed(self, _text: str) -> None:
        if not hasattr(self, "_filter_timer"):
            self._filter_timer = QTimer(self)
            self._filter_timer.setSingleShot(True)
            self._filter_timer.timeout.connect(self.reload_tree)
        self._filter_timer.start(280)

    def _filter_hit(self, p, display_date=None) -> bool:
        if self.only_pending and p["status"] == "done":
            return False
        q = (self.tree_filter.text() or "").strip()
        if not q:
            return True
        norm = lambda t: t.replace("-", "").replace(".", "").replace("/", "")  # noqa: E731
        qq = norm(q).lower()
        date = norm(display_date or p["date"] or "")
        hay = [str(p["page_no"]), date, (p["note"] or "").lower(), date[-4:]]
        return any(qq in h.lower() for h in hay)

    def toggle_only_pending(self, on: bool) -> None:
        self.only_pending = bool(on)
        db.set_setting("only_pending", "1" if self.only_pending else "0")
        self.reload_tree()
        self.status.setText("仅显示待校对页面" if self.only_pending else "显示全部页面")

    def reload_tree(self) -> None:
        self._update_lock_label()
        self.tree.blockSignals(True)
        self.tree.clear()
        years: dict[str, QTreeWidgetItem] = {}
        terms: dict[tuple[str, str], QTreeWidgetItem] = {}
        months: dict[tuple[str, str, str], QTreeWidgetItem] = {}
        days: dict[tuple[str, str, str, str], QTreeWidgetItem] = {}

        def node(parent, label, data):
            it = QTreeWidgetItem([label])
            it.setData(0, Qt.UserRole, data)
            if parent is None:
                self.tree.addTopLevelItem(it)
            else:
                parent.addChild(it)
            return it

        for b in db.books():
            # 在过滤前按本内页码归组，续页跟随前一日期，不写回元数据。
            pages = db.pages_of(b["id"])
            base_year = str(b["year"] or next((p["date"][:4] for p in pages if p["date"]), ""))
            term = b["term"] or "未分学期"
            dated = []
            d = ""
            for p in pages:
                d = (p["date"] or "").strip() or d
                if self._filter_hit(p, d):
                    dated.append((d, p))
            for d, p in sorted(dated, key=lambda pair: (pair[0] or "9999", pair[1]["page_no"])):
                ykey = str((d[:4] if len(d) >= 4 else "") or base_year or "年份未知")
                yi = years.get(ykey)
                if yi is None:
                    yi = node(None, f"{ykey} 年", ("group", ykey))
                    years[ykey] = yi
                tkey = (ykey, term)
                ti = terms.get(tkey)
                if ti is None:
                    ti = node(yi, term, ("term", term))
                    terms[tkey] = ti
                if len(d) >= 10:
                    mk, dk = d[:7], d
                    mi = months.get((ykey, term, mk))
                    if mi is None:
                        mi = node(ti, f"{int(mk[5:7])} 月", ("month", mk))
                        months[(ykey, term, mk)] = mi
                    di = days.get((ykey, term, dk))
                    if di is None:
                        di = node(mi, dk[5:].replace("-", "."), ("day", dk))
                        days[(ykey, term, dk)] = di
                    parent = di
                else:
                    key = (ykey, term, "")
                    if key not in months:
                        months[key] = node(ti, "未标日期", ("undated", term))
                    parent = months[key]
                state = {"done": "已完成", "special": "特殊"}.get(p["status"], "")
                tags = [s for s in (state, "重点" if p["star"] else "") if s]
                label = "  ".join([f"第 {p['page_no']} 页", *tags])
                ch = QTreeWidgetItem([label])
                ch.setData(0, Qt.UserRole, ("page", p["id"]))
                if d and not p["date"]:
                    ch.setToolTip(0, f"续页，按上一条日期 {d} 显示。本页未单独标注日期。")
                icon = self._page_icon(p["id"], p["status"])
                if icon is not None:
                    ch.setIcon(0, icon)
                if p["status"] == "done":
                    ch.setForeground(0, QColor(120, 210, 150))
                elif p["status"] == "special":
                    ch.setForeground(0, QColor(240, 180, 90))
                parent.addChild(ch)

        # 日节点标上页数：「01.29 · 3 页」
        for di in days.values():
            n = di.childCount()
            if n > 1:
                di.setText(0, f"{di.text(0)} · {n} 页")

        def prune(it: QTreeWidgetItem) -> int:
            for i in range(it.childCount() - 1, -1, -1):
                c = it.child(i)
                if prune(c) == 0 and (c.data(0, Qt.UserRole) or ("",))[0] in ("term", "month", "day", "undated", "group"):
                    it.takeChild(i)
            return it.childCount()

        for i in range(self.tree.topLevelItemCount() - 1, -1, -1):
            g = self.tree.topLevelItem(i)
            if prune(g) == 0:
                self.tree.takeTopLevelItem(i)
        self.tree.expandAll()
        self.tree.blockSignals(False)
        if self.cur_page:
            self.sync_tree(self.cur_page["id"])

    def on_tree_menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        if not it:
            return
        kind, ident = it.data(0, Qt.UserRole) or (None, None)
        if kind == "book":
            menu = QMenu(self)
            menu.addAction("重命名日记本…", lambda: self.edit_book(ident))
            menu.addSeparator()
            menu.addAction("删除日记本…", lambda: self.delete_book(ident))
            menu.exec(self.tree.viewport().mapToGlobal(pos))
            return
        if kind != "page":
            return
        menu = QMenu(self)
        menu.addAction("编辑日期…", lambda: self.edit_page_date(ident))
        menu.addAction("页面备注…", lambda: (self.jump_to(ident), self.edit_note()))
        menu.addAction("切换重点日期", lambda: self._toggle_star(ident))
        menu.addSeparator()
        menu.addAction("删除这一页…", lambda: self.delete_page(ident))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _toggle_star(self, pid: str) -> None:
        db.toggle_star(pid)
        self.reload_tree()
        if self.cur_page and self.cur_page["id"] == pid:
            self.cur_page = db.load_page(pid)

    def edit_page_date(self, pid: str) -> None:
        page = db.load_page(pid)
        if not page:
            return
        text, ok = QInputDialog.getText(self, "改日期", "写成 2023-01-29 这样（留空就清掉）：",
                                        text=page.get("date") or "")
        if not ok:
            return
        text = text.strip().replace(".", "-").replace("/", "-")
        if text:
            import re as _re
            m = _re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})$", text)
            if not m:
                QMessageBox.warning(self, "日期格式不对", "要写成 2023-01-29 或 2023.1.29。")
                return
            text = f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
        db.save_page(pid, date=text)
        self.reload_tree()
        if self.cur_page and self.cur_page["id"] == pid:
            self.cur_page = db.load_page(pid)

    def edit_book(self, bid: str) -> None:
        row = db.one("SELECT title FROM books WHERE id=?", (bid,))
        if not row:
            return
        text, ok = QInputDialog.getText(self, "改书名", "书名：", text=row["title"])
        if ok and text.strip():
            db.update_book(bid, title=text.strip())
            self.reload_tree()

    def delete_book(self, bid: str) -> None:
        n = len(db.pages_of(bid))
        if QMessageBox.question(self, "删除整本",
                                f"删掉这本日记的 {n} 页文本与框？照片原件不会被删。") != QMessageBox.Yes:
            return
        if self.cur_page and self.cur_page["book_id"] == bid:
            self.cur_page = None
            self._update_page_label()
            self.chars = []
            self.orphans = []
            self.image.clear()
            self.text.set_page_text("")
        db.delete_book(bid)
        self.reload_tree()

    def delete_page(self, pid: str) -> None:
        page = db.load_page(pid)
        if not page:
            return
        if QMessageBox.question(self, "删除页面", f"删掉第 {page['page_no']} 页的文本与框？照片原件不会被删。") != QMessageBox.Yes:
            return
        if self.cur_page and self.cur_page["id"] == pid:
            self.cur_page = None
            self._update_page_label()
            self.chars = []
            self.orphans = []
            self.image.clear()
            self.text.set_page_text("")
        db.delete_page(pid)
        self.reload_tree()

    def on_tree_select(self, cur, prev) -> None:
        if not cur:
            return
        kind, ident = cur.data(0, Qt.UserRole)
        if kind == "page":
            if self.dirty:
                self.save_now()
            self.load_page(ident)

    # ---------------- page ----------------
    def _snapshot(self) -> None:
        """改动前记一份，Ctrl+Z 用。只留最近 40 步。"""
        if not self.cur_page:
            return
        self._undo.append(self._page_state())
        if len(self._undo) > 40:
            self._undo.pop(0)
        self._redo.clear()

    def _page_state(self):
        return self.cur_page["id"], [dict(c) for c in self.chars], [dict(o) for o in self.orphans], self.cur_page["engine"]

    def _restore_edit(self, src, dst, label):
        if not src:
            self.status.setText(f"没有可以{label}的操作")
            return
        pid, chars, orphans, engine = src[-1]
        if not self.cur_page or self.cur_page["id"] != pid:
            if self.dirty:
                self.save_now()
            if not db.page(pid):
                src.pop()
                return
            self.load_page(pid)
        if self._boxes_locked_hint():
            return
        if self.cur_page["text_locked"] and build_text(chars)[0] != build_text(self.chars)[0]:
            self._text_locked_hint()
            return
        db.save_page(pid, chars=chars, orphans=orphans, engine=engine)
        dst.append(self._page_state())
        src.pop()
        self.load_page(pid)
        if engine == "YOLO":
            self._sync_main_boxes()
        self.status.setText(f"已{label}一步")

    def undo(self) -> None:
        self._restore_edit(self._undo, self._redo, "撤销")

    def redo(self) -> None:
        self._restore_edit(self._redo, self._undo, "重做")

    def load_page(self, pid: str) -> None:
        page = db.load_page(pid)
        if page:
            self._update_lock_label(page["book_id"])
        if not page:
            return
        if not self.cur_page or self.cur_page["id"] != pid:
            self.exit_tool()
        self.cur_page = page
        self.sync_tree(pid)
        self.status.setText("就绪")
        self.orphans = list(page.get("orphans") or [])
        self.chars = page["chars"]
        self.lines = page["lines"]
        img = pipeline.page_image_path(pid)
        path = str(img) if img.exists() else page["image_path"]
        if page["engine"] == "YOLO" and not getattr(self, "_box_visibility_chosen", False):
            self.act_boxes.blockSignals(True)
            self.act_boxes.setChecked(True)
            self.act_boxes.blockSignals(False)
            self.image.show_boxes = True
        self.image.set_page(path, self.chars, self.orphans)
        self._box_controls()
        # 窗口还没显示完时视口尺寸不准，等一拍再按宽度铺一次
        QTimer.singleShot(60, self.image.fit_width)
        text, positions, self.line_starts = build_text(self.chars)
        self.cur_positions = positions
        self.text.set_page_text(text)
        self._update_page_stats()
        self.dirty = False
        self._apply_locks(page)
        self._update_page_label()
        self.refresh_pending()
        self.refresh_figures()

    def _apply_locks(self, page: dict) -> None:
        text_on = bool(page.get("text_locked"))
        box_on = bool(page.get("boxes_locked"))
        self.act_lock_text.setChecked(text_on)
        self.act_lock_boxes.setChecked(box_on)
        self.text.setReadOnly(text_on)
        self.image.boxes_locked = box_on or getattr(self, "_training_confirmed", False)
        self.act_pair.setEnabled(not self.image.boxes_locked)
        self.pair_btn.setEnabled(self.act_pair.isEnabled())
        for action in (self.act_draw, self.act_multi, self.act_detect):
            action.setEnabled(not self.image.boxes_locked)
        if self.image.boxes_locked:
            self.exit_tool()
        self.confirm_boxes.setEnabled(not box_on or self._training_confirmed)

    def set_page_lock(self, which: str, on: bool) -> None:
        if not self.cur_page:
            return
        pid = self.cur_page["id"]
        if self.dirty:
            self.save_now()
        db.set_page_lock(pid, which, on)
        self.cur_page["text_locked" if which == "text" else "boxes_locked"] = 1 if on else 0
        self._apply_locks(self.cur_page)
        self._update_lock_label()
        self.status.setText("文本已锁定，改不了" if (which == "text" and on) else
                            "文本已解锁" if which == "text" else
                            "截取框已锁定，拖不动也删不掉" if on else "截取框已解锁")

    def _text_locked_hint(self) -> bool:
        if self.cur_page and self.cur_page.get("text_locked"):
            self.status.setText("正文已锁定。仅编辑字框时，请关闭「框字联动」。")
            return True
        return False

    def _boxes_locked_hint(self) -> bool:
        if self.cur_page and self._training_confirmed:
            self.status.setText("字框已确认，请先点击「取消确认」")
            return True
        if self.cur_page and self.cur_page.get("boxes_locked"):
            self.status.setText("请先在「页面 → 锁定字框」里解锁")
            return True
        return False

    def on_image_char(self, idx: int) -> None:
        if 0 <= idx < len(self.cur_positions):
            self.text.highlight(self.cur_positions[idx], max(1, len(self.chars[idx]["t"])))
            self.image.setFocus(Qt.MouseFocusReason)
            if self.lib_dock.isVisible():
                self.update_preview(idx)

    def next_issue(self, step: int = 1) -> None:
        """在待处理的字之间跳：F3 下一个，Shift+F3 上一个。"""
        bad = [i for i, c in enumerate(self.chars)
               if c.get("st", "ok") in ("unknown", "deleted", "wrong_kept", "figure")]
        if not bad:
            self.status.setText("本页没有待处理的字")
            return
        cur = self.current_idx()
        if step > 0:
            nxt = next((i for i in bad if i > cur), bad[0])
        else:
            before = [i for i in bad if i < cur]
            nxt = before[-1] if before else bad[-1]
        self.image.select(nxt)
        self.on_image_char(nxt)

    def on_image_hover(self, idx: int) -> None:
        if 0 <= idx < len(getattr(self, "cur_positions", [])):
            self.text.set_hover(self.cur_positions[idx], max(1, len(self.chars[idx]["t"])))
            if 0 <= idx < len(self.chars):
                c = self.chars[idx]
                st = {"ok": "正常", "fixed": "改过", "unknown": "待确认",
                      "deleted": "已删", "wrong_kept": "错字保留",
                      "figure": "图表区", "nobox": "框已删"}.get(c.get("st", "ok"), c.get("st", ""))
                t = c.get("t") or "（空）"
                self.status.setText(f"第 {idx + 1} 个字：{t} · {st}")
        else:
            self.text.clear_hover()

    def on_text_cursor(self, pos: int) -> None:
        idx = self.char_at_pos(pos)
        if idx >= 0:
            self.image.select(idx)

    def char_at_pos(self, pos: int) -> int:
        if not self.cur_positions:
            return -1
        i = bisect.bisect_right(self.cur_positions, pos) - 1
        if i < 0:
            return 0
        return min(i, len(self.cur_positions) - 1)

    def on_text_edited(self) -> None:
        self.dirty = True
        self.status.setText("未保存")

    def on_box_changed(self, idx: int, x0: int, y0: int, x1: int, y1: int) -> None:
        if self._boxes_locked_hint():
            return
        if 0 <= idx < len(self.chars):
            self._snapshot()
            c = self.chars[idx]
            c.update({"x0": x0, "y0": y0, "x1": x1, "y1": y1})
            if "yolo_score" in c:
                c["yolo_score"] = -1
            self.dirty = True

    # ---------------- text/char sync ----------------
    def apply_text_edit(self) -> None:
        """把右侧改过的文本同步回 chars。

        铁律：只动「改动到的那几个字」，其余字的框一个像素都不许动。
        以前这里有个「对不上就整页重排」的兜底，把用户手调的框全抹了——
        现在没有兜底，宁可少改几个字，也不动框。
        """
        new_text = self.text.toPlainText()
        old_text, _positions, _starts = build_text(self.chars)
        if new_text == old_text:
            return
        if self._text_locked_hint():
            self.text.set_page_text(old_text)
            return
        if any(len(c["t"]) != 1 and not re.fullmatch("[A-Za-z]+", c["t"]) for c in self.chars):
            self.text.set_page_text(old_text)
            self.status.setText("含空框或特殊多字框，请先用右键逐框修改。")
            return
        new_flat, lines = edit_units(self.chars, new_text)
        if self.cur_page.get("boxes_locked") or self._training_confirmed:
            # 逐框替换，允许单词在原框内变长或变短。
            if (len(new_flat) != len(self.chars) or
                    build_text([dict(c, t=t) for c, t in zip(self.chars, new_flat)])[0] != new_text):
                self.text.set_page_text(old_text)
                self.status.setText("框已锁定，增删字或换行前请解锁。")
                return
            self._snapshot()
            self._save_box_sidecar("pre-text-edit")
            for i, (c, t) in enumerate(zip(self.chars, new_flat)):
                if c["t"] != t:
                    db.add_edit(self.cur_page["id"], i, "fix", c["t"], t)
                    c.update(orig=c.get("orig") or c["t"], t=t, st="unknown" if t == "△" else "fixed")
            _, self.cur_positions, self.line_starts = build_text(self.chars)
            self.image.set_chars(self.chars)
            self.dirty = True
            return
        self._snapshot()
        self._save_box_sidecar("pre-text-edit")

        old_chars = [dict(c) for c in self.chars]
        old_spare = list(self.orphans)
        old_flat = [c["t"] for c in old_chars]
        if not old_flat:
            self.chars = self._redistribute_by_lines(new_flat, lines, [])
            self._resync_text()
            self.image.set_chars(self.chars)
            self.dirty = True
            return

        widths = sorted(c["x1"] - c["x0"] for c in old_chars if c["x1"] - c["x0"] > 1)
        median_w = widths[len(widths) // 2] if widths else 60

        out: list[dict] = []

        def fresh_box(after: dict | None, before: dict | None) -> dict:
            w = median_w
            if after is not None:
                x0 = after["x1"]
                y0, y1 = after["y0"], after["y1"]
            elif before is not None:
                x0 = max(0, before["x0"] - w)
                y0, y1 = before["y0"], before["y1"]
            else:
                x0, y0, y1 = 0, 0, 80
            # 标点常只有两像素高，不能把它的高度当作新字的高度。
            if y1 - y0 < 3:
                ref = next((a for a in (before, after) if a and a["y1"]-a["y0"] >= 3), None)
                if ref:
                    y0, y1 = ref["y0"], ref["y1"]
                else:
                    y1 = y0 + w
            width, height = int(self.image._pic_rect.width()), int(self.image._pic_rect.height())
            if width >= 3 and height >= 3:
                w, h = min(w, width), min(y1-y0, height)
                x0 = max(0, min(x0, width-w))
                y0 = max(0, min(y0, height-h))
                y1 = y0+h
            return {"x0": x0, "x1": x0 + w, "y0": y0, "y1": y1}

        sm = difflib.SequenceMatcher(None, old_flat, new_flat, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for k in range(i1, i2):
                    c = old_chars[k]
                    c["line"] = lines[j1 + (k - i1)]
                    out.append(c)
                continue
            if tag == "replace":
                n_old, n_new = i2 - i1, j2 - j1
                for off in range(max(n_old, n_new)):
                    if off < n_old:
                        c = old_chars[i1 + off]           # 沿用原来的框
                        if off < n_new:
                            nt = new_flat[j1 + off]
                            if nt != c["t"]:
                                c["st"] = "fixed"
                                c["orig"] = c.get("orig") or c["t"]
                                db.add_edit(self.cur_page["id"], i1 + off, "fix", c["t"], nt)
                                if self.act_autolib.isChecked():
                                    self._auto_lib(i1 + off, nt)
                            c["t"] = nt
                            c["line"] = lines[j1 + off]
                            out.append(c)
                        else:
                            # 这一段被替换掉、旧字比新字多：多出来的字删掉，框留成孤儿
                            db.add_edit(self.cur_page["id"], i1 + off, "delete", c["t"], "")
                            self.orphans.append({"x0": c["x0"], "y0": c["y0"],
                                                 "x1": c["x1"], "y1": c["y1"]})
                    else:
                        prev = out[-1] if out else None
                        nxt = old_chars[i2] if i2 < len(old_chars) else None
                        box = fresh_box(prev, nxt)
                        nc = dict(box)
                        nc.update({"t": new_flat[j1 + off], "line": lines[j1 + off], "st": "ok"})
                        db.add_edit(self.cur_page["id"], -1, "insert", "", nc["t"])
                        out.append(nc)
                continue
            if tag == "insert":
                for k in range(j1, j2):
                    prev = out[-1] if out else None
                    nxt = old_chars[i1] if i1 < len(old_chars) else None
                    box = fresh_box(prev, nxt)
                    nc = dict(box)
                    nc.update({"t": new_flat[k], "line": lines[k], "st": "ok"})
                    db.add_edit(self.cur_page["id"], -1, "insert", "", nc["t"])
                    out.append(nc)
                continue
            if tag == "delete":
                for k in range(i1, i2):
                    c = old_chars[k]
                    db.add_edit(self.cur_page["id"], k, "delete", c["t"], "")
                    # 删字不删框：框记录的是「纸上写在哪」，文字删了框要留着
                    self.orphans.append({"x0": c["x0"], "y0": c["y0"],
                                         "x1": c["x1"], "y1": c["y1"]})
                continue

        got = "".join(c["t"] for c in out)
        if got != "".join(new_flat):
            # 失败时不允许均分覆盖现有手调框。
            self.orphans = self._undo[-1][2]
            self.text.set_page_text(old_text)
            self.status.setText("无法安全对齐，已撤回本次修改，请分段编辑。")
            return

        for c in out:
            if c["t"] == "△" and c.get("st") not in ("deleted", "figure", "nobox"):
                c["st"] = "unknown"
                c.pop("punct", None)
        if self.cur_page["engine"] == "YOLO":
            # 输入文字不应产生假框；有多余框时按顺序消化，删字也保留检测框。
            for c in out:
                if c["t"] in layout.PUNCT_SET:
                    c["punct"] = True
                elif c.get("st") == "fixed":
                    c.pop("punct", None)
            boxes = box_layout.boxes_of(self.chars, old_spare)
            if boxes:
                out, self.orphans = box_layout.place(out, old_spare, boxes)
                self.image.refresh_extras(self.orphans)
        self.chars = out
        self._update_page_stats()
        text, positions, self.line_starts = build_text(self.chars)
        self.cur_positions = positions
        self.image.set_chars(self.chars)
        self.dirty = True

    def _save_box_sidecar(self, tag: str) -> None:
        """改文本前，把这一页的框另存一份 JSON；撤销失效时还能手动捞回来。"""
        pid = (self.cur_page or {}).get("id")
        if not pid or not self.chars:
            return
        try:
            from ..config import DATA_DIR
            d = DATA_DIR / "boxsnap" / pid
            d.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 10**9:09d}"
            (d / f"{stamp}-{tag}.json").write_text(
                json.dumps(self.chars, ensure_ascii=False), encoding="utf-8")
            olds = sorted(d.glob("*.json"))
            for f in olds[:-60]:
                f.unlink(missing_ok=True)
        except Exception:  # noqa: BLE001
            pass

    # ---------------- saving ----------------
    def _rebuild_from_text(self, plain: str, new_text: str) -> list[dict]:
        """兜底重建：按「字序列」做 diff，能沿用的框尽量沿用，只给新字编等宽框。"""
        old = [c["t"] for c in self.chars]
        new = [ch for ch in new_text if ch != "\n"]
        # 每个新字属于第几行（换行符之前算上一行）
        lines, line = [], 0
        for ch in new_text:
            if ch == "\n":
                line += 1
                continue
            lines.append(line)
        out: list[dict] = []
        self._seed_box = dict(self.chars[0]) if self.chars else None
        sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for k in range(i1, i2):
                    c = dict(self.chars[k])
                    c["line"] = lines[j1 + (k - i1)]
                    out.append(c)
            elif tag == "replace":
                for off in range(max(i2 - i1, j2 - j1)):
                    ok_, nk = i1 + off, j1 + off
                    if ok_ < i2 and nk < j2:
                        c = dict(self.chars[ok_])
                        if c["t"] != new[nk]:
                            c["st"] = "fixed"
                            c["orig"] = c.get("orig") or c["t"]
                            c["t"] = new[nk]
                        c["line"] = lines[nk]
                        out.append(c)
                    elif nk < j2:
                        out.append(self._new_box(out, new[nk], lines[nk]))
            elif tag == "insert":
                for nk in range(j1, j2):
                    out.append(self._new_box(out, new[nk], lines[nk]))
        return out

    def _fallback_box(self) -> dict:
        """没有邻居可参照时，新框别落在页面左上角（(0,0) 会堆成一列小框）。"""
        seed = getattr(self, "_seed_box", None)
        if seed:
            return dict(seed)
        w = self.image.pix_item.pixmap().width() if hasattr(self.image, "pix_item") else 3024
        return {"x0": int(w * 0.15), "y0": int(w * 0.10),
                "x1": int(w * 0.15) + 120, "y1": int(w * 0.10) + 120}

    def _new_box(self, out: list[dict], ch: str, line: int) -> dict:
        if out:
            base = out[-1]
            x0 = base["x1"]
        elif getattr(self, "_seed_box", None):
            base = self._seed_box
            x0 = base["x0"]
        else:
            base = {"x0": 60, "y0": 60, "x1": 140, "y1": 140}
            x0 = base["x0"]
        w = max(6, int(base["x1"] - base["x0"]))
        h = max(6, int(base.get("y1", base["y0"] + 60) - base["y0"]))
        return {"t": ch, "x0": int(x0), "x1": int(x0 + w),
                "y0": int(base["y0"]), "y1": int(base["y0"] + h), "line": line, "st": "ok"}

    def save_now(self) -> None:
        if not self.cur_page:
            return
        # 先把场景里当前的框位置抄回来，再同步文本——否则拖动过但没落库的框会被重绘弹回去
        self.chars = self.image.collect_chars(self.chars)
        self.apply_text_edit()
        db.save_page(self.cur_page["id"], chars=self.chars, orphans=self.orphans, lines=self.lines)
        self.cur_page = db.load_page(self.cur_page["id"])
        self.dirty = False
        self.status.setText("已保存")
        if self.cur_page["engine"] == "YOLO" and not self._training_confirmed:
            try:
                self._sync_main_boxes()
            except Exception as exc:
                self.status.setText(f"正文已保存，校框同步失败：{exc}")

    def autosave(self) -> None:
        if self.dirty and self.cur_page:
            self.save_now()
            if self.status.text() == "已保存":
                self.status.setText("已自动保存")

    @staticmethod
    def _hamming(a: str, b: str) -> int:
        """两个 dHash 十六进制串的汉明距离（长度不同按最大算）。"""
        if not a or not b or len(a) != len(b):
            return 64
        return bin(int(a, 16) ^ int(b, 16)).count("1")

    def _sync_confirm_label(self) -> None:
        """「完成本页校对」是个开关：已完成时显示成「取消已完成」。"""
        done = (self.cur_page or {}).get("status") == "done"
        self.act_confirm.setEnabled(bool(self.cur_page))
        self.act_confirm.setText("取消完成" if done else "完成本页校对")
        self.act_confirm.setToolTip("将当前页恢复为待校对" if done else "标记当前页已完成  Ctrl+Enter")
        self.finish.setProperty("complete", done)
        self.finish.style().unpolish(self.finish)
        self.finish.style().polish(self.finish)

    def confirm_page(self) -> None:
        if not self.cur_page:
            return
        if (self.cur_page.get("status") or "") == "done":
            # 已确认的页可以撤回：发现还有框要改就取消「已完成」
            self.save_now()
            db.save_page(self.cur_page["id"], status="pending")
            self.cur_page = db.load_page(self.cur_page["id"])
            self.reload_tree()
            done, total = self.book_progress()
            self.status.setText(f"本页已恢复为待校对，已完成 {done} / {total} 页")
            self._update_page_label()
            return
        left = sum(1 for c in self.chars if c.get("st") == "unknown")
        if left and self.isVisible() and db.get_setting("confirm_warn", "1") == "1":
            r = QMessageBox.question(
                self, "还有待确认的字",
                f"本页仍有 {left} 个待识别字。完成后将从待校对列表移除。\n仍要确认吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                return
        self.save_now()
        if db.get_setting("lib_on_confirm", "0") == "1":
            self._store_page_chars()
        db.save_page(self.cur_page["id"], status="done")
        self.cur_page = db.load_page(self.cur_page["id"])
        self.reload_tree()
        done, total = self.book_progress()
        self.status.setText(f"本页校对完成，已完成 {done} / {total} 页")
        self._update_page_label()
        if db.get_setting("auto_next", "1") == "1":
            self.goto_next_unconfirmed()

    def _store_page_chars(self, all_chars: bool = False) -> None:
        """把本页的字切图入库。

        字库是为了攒「你写的这个字长什么样」的样本，好让以后遇到看不清的字
        能按图找回自己写过的同一个字。手写同一个字每次都不一样，所以按
        「字形」去重（dHash 差得够远就算另一种写法），不是按字面去重。

        all_chars=True：除标点和已删的框，其余全存（手动「整页入库」用）。
        """
        if not self.cur_page:
            return
        img = str(pipeline.page_image_path(self.cur_page["id"]))
        CROP_DIR.mkdir(parents=True, exist_ok=True)
        # 已经入过库的同一页样本要先算进「已见过」，否则重复点一次入库就翻一倍
        seen: dict[str, list[str]] = {}
        try:
            for r in db.char_rows_of_page(self.cur_page["id"]):
                if r["phash"]:
                    seen.setdefault(r["ch"], []).append(r["phash"])
        except Exception:  # noqa: BLE001
            seen = {}
        keep_flat = int(db.get_setting("lib_keep_per_char", "3") or 3)
        n = 0
        for i, c in enumerate(self.chars):
            ch = (c.get("t") or "").strip()
            if not ch or ch == "△" or c.get("st") == "unknown" or c.get("punct") or c.get("yolo_missing") or c.get("st") in ("deleted", "nobox"):
                continue
            if not all_chars and c.get("st", "ok") != "ok":
                continue
            out = CROP_DIR / f"{self.cur_page['id']}_{i}_{ord(ch[0]):x}.png"
            try:
                made = pipeline.crop_char(img, c, str(out))
                if not made:
                    continue
                ph = pipeline.dhash(made)
                if not ph:
                    continue
                if db.get_setting("store_all_chars", "0") != "1":
                    olds = seen.setdefault(ch, [])
                    near = any(MainWindow._hamming(a, ph) < 8 for a in olds)
                    if near or len(olds) >= self._lib_cap(ch, keep_flat):
                        continue
                    olds.append(ph)
                db.add_char_image(ch, made, self.cur_page["id"], i, source="confirm", phash=ph)
                n += 1
            except Exception:  # noqa: BLE001
                continue
        if n:
            self.status.setText(f"已把本页 {n} 个字入库")

    @staticmethod
    def _lib_cap(ch: str, flat: int = 3) -> int:
        """同页同一个字最多留几种写法。

        默认按笔画递增：5 画及以内留 flat 张；超过 5 画，每多 2 画多留 1 张，
        没有硬顶（笔画越多、写法差异越大，样本越值钱）。可在设置里切回固定值。
        """
        mode = db.get_setting("lib_cap_mode", "open")
        if mode == "open":
            return 10 ** 9
        if mode != "stroke":
            return flat
        from ..strokes import strokes_of
        s = strokes_of(ch)
        if s <= 0 or s <= 5:
            return flat
        return flat + (s - 5) // 2

    def set_cap_mode(self, mode: str) -> None:
        db.set_setting("lib_cap_mode", mode)
        self.act_cap_open.setChecked(mode == "open")
        self.act_cap_stroke.setChecked(mode == "stroke")
        self.act_cap_flat.setChecked(mode == "flat")
        label = {"open": "不设上限", "stroke": "按笔画递增"}.get(mode, "固定 3 张")
        self.status.setText("入库上限：" + label)

    def clear_page_library(self) -> None:
        """把本页入过库的截图全删掉（重入之前先清干净）。"""
        if not self.cur_page:
            return
        rows = db.char_rows_of_page(self.cur_page["id"])
        if not rows:
            self.status.setText("本页没有入库样本")
            return
        if QMessageBox.question(
                self, "清掉本页样本",
                f"本页有 {len(rows)} 张字图入库。删掉它们重入？\n（只删字库截图，正文和页面不动）") != QMessageBox.Yes:
            return
        n = db.clear_page_chars(self.cur_page["id"])
        self.status.setText(f"清掉本页 {n} 张字图")

    def _maybe_welcome(self) -> None:
        # 自动化/离屏跑测试时别弹模态框，否则会卡住整个测试套件
        if QApplication.platformName() == "offscreen":
            return
        if db.get_setting("welcomed", "0") == "1":
            return
        db.set_setting("welcomed", "1")
        QMessageBox.information(self, "开始校对",
            "在「文件」中新建日记本，再导入页面照片。\n\n"
            "点击原稿上的框可定位正文。右键选择「画字框」，按 Esc 退出。\n"
            "按 Ctrl+Enter 完成本页校对，按 F1 查看快捷键。")

    def _keys_hint(self) -> None:
        """启动时提醒：没有密钥的话，导入会全部失败，不如先说清楚。"""
        from .. import config as _cfg

        if not _cfg.qwen_cfg().get("key"):
            self.status.setText("未配置 OCR 密钥，暂时无法识别新照片")

    def book_progress(self) -> tuple[int, int]:
        if not self.cur_page:
            return (0, 0)
        rows = db.pages_of(self.cur_page["book_id"])
        return (sum(1 for r in rows if r["status"] == "done"), len(rows))

    def goto_next_unconfirmed(self) -> None:
        """确认完一页就跳到下一张还没确认的，省得手动找。"""
        if not self.cur_page:
            return
        rows = db.pages_of(self.cur_page["book_id"])
        ids = [r["id"] for r in rows]
        try:
            at = ids.index(self.cur_page["id"])
        except ValueError:
            return
        order = ids[at + 1:] + ids[:at]
        for pid in order:
            page = db.load_page(pid)
            if page and page["status"] != "done":
                self.load_page(pid)
                return
        self.status.setText("本册校对已全部完成")

    def toggle_edit_mode(self, on: bool) -> None:
        self.edit_mode = on
        self.image.edit_mode = on
        self.status.setText("框编辑：拖动选中框的边缘可改大小" if on else "浏览模式")
        self.update_mode_bar()

    # ---------------- 标注 ----------------
    def current_idx(self) -> int:
        if 0 <= self.image.current < len(self.chars):
            return self.image.current
        return self.char_at_pos(self.text.cursor_pos())

    def _update_page_stats(self) -> None:
        """按「字表」而不是按右栏文本算：标点不算字，没框的字也算字（方便对比框）。"""
        boxes = sum(1 for o in self.orphans if o.get("yolo_extra"))
        chars = 0
        letters = []
        for c in self.chars:
            if c.get("punct") or c.get("st") == "figure":
                continue
            t = (c.get("t") or "").strip()
            if not t:
                if c.get("st") == "notxt":
                    boxes += 1
                continue
            # 按实际字表记录统计，按字母拆框后每个字母各计一次
            chars += 1
            # 没有框的字（nobox）也算进「字」，这样框字不齐时能看出来
            if c.get("st") != "nobox" and c.get("x1", 0) - c.get("x0", 0) > 1:
                boxes += 1
            letters.append(t)
        words = len(re.findall(r"[A-Za-z]+(?:['\u2019-][A-Za-z]+)*", "".join(letters)))
        diff = boxes - chars
        tip = ""
        if diff > 0:
            tip = f"  ⚠ 框比字多 {diff}"
        elif diff < 0:
            tip = f"  ⚠ 框比字少 {-diff}"
        if self.cur_page and self.cur_page["engine"] == "YOLO":
            extra = sum(bool(o.get("yolo_extra")) for o in self.orphans)
            missing = sum(bool(c.get("yolo_missing")) for c in self.chars)
            skipped = sum(c.get("st") == "nobox" for c in self.chars)
            tip = "".join(f" · {name} {n}" for name, n in
                          (("多余框", extra), ("缺框", missing), ("手动删框", skipped)) if n)
        self.page_stats.setText((f"字框 {boxes}  ·  文字 {chars}" + (f"  ·  英文词 {words}" if words else "") + tip) if self.cur_page else "")
        self.page_stats.setStyleSheet("color:#e8a33d;" if diff else "color:#9aa4b2;")

    def refresh_view(self, cursor: int | None = None, select: int | None = None) -> None:
        text, positions, _ = build_text(self.chars)
        self.cur_positions = positions
        pos = self.text.cursor_pos() if cursor is None else cursor
        self.image.set_chars(self.chars)
        self.text.set_page_text(text)
        self.text.set_cursor_pos(min(pos, len(text)))
        self._update_page_stats()
        if select is not None and 0 <= select < len(self.chars):
            self.image.select(select)
            self.text.highlight(self.cur_positions[select], max(1, len(self.chars[select]["t"])))
        if select is not None:
            self.update_preview(select)
        self.dirty = True
        self._pend_timer.start(350)

    def update_preview(self, idx: int) -> None:
        """字库面板顶部显示当前字的高清裁图。"""
        if not self.cur_page or not (0 <= idx < len(self.chars)):
            return
        c = self.chars[idx]
        img_path = pipeline.page_image_path(self.cur_page["id"])
        try:
            im = cv2.imdecode(np.fromfile(str(img_path), dtype=np.uint8), cv2.IMREAD_COLOR)
            if im is None:
                return
            x0, y0 = max(0, c["x0"] - 3), max(0, c["y0"] - 3)
            x1, y1 = min(im.shape[1], c["x1"] + 3), min(im.shape[0], c["y1"] + 3)
            if x1 <= x0 or y1 <= y0:
                return
            crop = im[y0:y1, x0:x1]
            # 行带比字高，直接显示会是一长条；按笔迹把白边收掉，和入库的图一致
            if crop.size:
                crop = pipeline._trim_ink(crop)
            h, w = crop.shape[:2]
            scale = min(180 / max(1, w), 180 / max(1, h), 3.0)
            crop = cv2.resize(crop, (max(1, int(w * scale)), max(1, int(h * scale))),
                              interpolation=cv2.INTER_CUBIC)
            ok, buf = cv2.imencode(".png", crop)
            if not ok:
                return
            pm = QPixmap()
            pm.loadFromData(buf.tobytes(), "PNG")
            self.preview.setPixmap(pm)
        except Exception:  # noqa: BLE001
            pass

    def _crop_to_lib(self, idx: int, ch: str, subdir: str = "") -> Path | None:
        if not self.cur_page or not (0 <= idx < len(self.chars)):
            return None
        c = self.chars[idx]
        folder = CROP_DIR / subdir / safe_name(ch)
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / f"{self.cur_page['id']}_{idx}.png"
        img = pipeline.page_image_path(self.cur_page["id"])
        path = pipeline.crop_char(str(img), c, str(out))
        return Path(path) if path else None

    def drop_box_keep_text(self, idx: int | None = None) -> None:
        if self._boxes_locked_hint():
            return
        """Del：把这个框删掉，但右边的字留着——空框/错框很常见，别连累文字。"""
        if idx is None:
            idx = self.current_idx()
        if not (0 <= idx < len(self.chars)):
            return
        c = self.chars[idx]
        if c.get("st") == "nobox":
            return
        self._snapshot()
        c["orig"] = c.get("orig") or c.get("t", "")
        c["before_drop"] = c.get("st", "ok")
        c["st"] = "nobox"
        c["x1"] = c["x0"]
        c["y1"] = c["y0"]
        db.add_edit(self.cur_page["id"], idx, "drop_box", "", "")
        self.refresh_view(select=idx)
        self.status.setText(f"第 {idx + 1} 个框已删掉，字还留在右边（Ctrl+Z 可退）")

    def toggle_en(self, idx: int) -> None:
        if self._text_locked_hint():
            return
        """把某个框标成英文：导出时和左右相邻的英文框拼成一个词，不拆行。"""
        if not (0 <= idx < len(self.chars)):
            return
        c = self.chars[idx]
        c["en"] = not bool(c.get("en"))
        self.image.update_rect(idx, c)
        self.image.rects[idx].setData(3, bool(c["en"]))
        self.image.rects[idx].setPen(self.image._pen_for(c.get("st", "ok"),
                                                         idx == self.image.current,
                                                         en=c["en"]))
        self.dirty = True
        self._resync_text()

    def toggle_lock(self) -> None:
        idx = self.image.toggle_lock()
        if idx < 0:
            self.status.setText("已解除锁定")
        else:
            self.status.setText(f"已钉住第 {idx + 1} 个字（再按 Enter 解除）")

    def mark_status(self, st: str) -> None:
        if self._text_locked_hint():
            return
        idx = self.current_idx()
        if not (0 <= idx < len(self.chars)):
            return
        c0 = self.chars[idx]
        if c0.get("punct") or c0.get("st") == "nobox":
            self.status.setText("标点/已删框不参与标注")
            return
        self._snapshot()
        c = self.chars[idx]
        c["orig"] = c.get("orig") or c["t"]
        if st == "ok" and c.get("orig"):
            c["t"] = c["orig"]
        if st == "unknown":
            c["t"] = "△"
        c["st"] = st
        if st == "unknown":
            db.sync_pending(self.cur_page["id"], self.chars)
        db.add_edit(self.cur_page["id"], idx, f"mark_{st}", c.get("orig", ""), c["t"])
        label = {"unknown": "标为无法确认", "deleted": "标为删除", "wrong_kept": "标为错字保留"}.get(st, st)
        self.refresh_view(select=idx)
        self.status.setText(f"第 {idx + 1} 字已{label}")

    def _auto_lib(self, idx: int, text: str) -> None:
        """改完字后自动把这张高清字图存进字库（同一页同位置同字只存一次）。"""
        if not text or text == "△" or not self.cur_page or self.cur_page["engine"] == "YOLO":
            return
        if not (0 <= idx < len(self.chars)):
            return
        dup = db.one("SELECT id FROM char_lib WHERE page_id=? AND char_idx=? AND ch=?",
                     (self.cur_page["id"], idx, text))
        if dup:
            return
        p = self._crop_to_lib(idx, text)
        if p:
            ph = pipeline.dhash(str(p))
            db.add_char_image(text, str(p), self.cur_page["id"], idx, phash=ph, source="auto")

    def _lib_confirm_current(self) -> None:
        idx = self.current_idx()
        if idx is None:
            self.status.setText("先在左边点一个字")
            return
        self.save_current_char_confirm(idx)

    def _delete_current_page(self) -> None:
        if self.cur_page:
            self.delete_page(self.cur_page["id"])

    def save_current_char(self) -> None:
        idx = self.current_idx()
        if not (0 <= idx < len(self.chars)):
            return
        c = self.chars[idx]
        p = self._crop_to_lib(idx, c["t"])
        if p:
            dup = db.one("SELECT id FROM char_lib WHERE page_id=? AND char_idx=? AND ch=?",
                         (self.cur_page["id"], idx, c["t"]))
            if dup:
                self.status.setText(f"“{c['t']}”已经入过库")
                return
            ph = pipeline.dhash(str(p))
            db.add_char_image(c["t"], str(p), self.cur_page["id"], idx, phash=ph, source="manual")
            self.status.setText(f"“{c['t']}”已入库")

    def auto_fill_from_lib(self) -> None:
        if self._text_locked_hint():
            return
        """用字库里最相似的笔迹补全本页的“待确认”字。"""
        if not self.cur_page:
            return
        self._snapshot()
        lib = [r for r in db.chars_with_phash() if r["phash"]]
        if not lib:
            QMessageBox.information(self, "字库为空", "字库里暂无可用于比对的字形样本。")
            return
        targets = [i for i, c in enumerate(self.chars) if c.get("st") == "unknown"]
        if not targets:
            QMessageBox.information(self, "没有待确认字", "本页没有标记为“待确认”的字。")
            return
        if QMessageBox.question(
            self, "字库补全",
            f"本页 {len(targets)} 个待确认字，将按笔迹相似度从 {len(lib)} 条样本里找最接近的一个填入。\n"
            "补全后会标为“已改字”，请再复核一遍。继续？"
        ) != QMessageBox.Yes:
            return
        img = str(pipeline.page_image_path(self.cur_page["id"]))
        tmp = pipeline.CACHE_DIR / "_tmp_auto.jpg"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        filled = 0
        for i in targets:
            ch = self.chars[i]
            if not ch.get("x1", 0) > ch.get("x0", 0):
                continue
            made = pipeline.crop_char(img, ch, str(tmp))
            if not made:
                continue
            h = pipeline.dhash(made)
            best = None
            for r in lib:
                d = bin(int(h, 16) ^ int(r["phash"], 16)).count("1")
                if best is None or d < best[0]:
                    best = (d, r)
                elif d == best[0] and r["ch"] != best[1]["ch"]:
                    best = (d, r)
            if not best or best[0] > 6:
                continue
            ch["t"] = best[1]["ch"]
            ch["st"] = "fixed"
            ch["orig"] = "△"
            db.add_edit(self.cur_page["id"], i, "auto_fill", "△", ch["t"])
            filled += 1
        tmp.unlink(missing_ok=True)
        if filled:
            self.dirty = True
            db.save_page(self.cur_page["id"], chars=self.chars, orphans=self.orphans, status=self.cur_page["status"])
            self.refresh_view()
            self.refresh_pending()
        self.status.setText(f"字库补全：{filled}/{len(targets)} 个字")

    def match_unknown_book(self) -> None:
        """整本扫一遍“待确认”的字，拿字库认一遍，先列清单再由人决定填哪些。"""
        if not self.cur_page:
            return
        from ..config import CACHE_DIR

        lib = [r for r in db.chars_with_phash() if r["phash"]]
        if not lib:
            QMessageBox.information(self, "字库为空", "先入库一些字，再来做整本比对。")
            return
        if self.dirty:
            self.save_now()
        targets = db.unknown_chars(self.cur_page["book_id"])
        if not targets:
            QMessageBox.information(self, "没有待确认的字", "这本里没有被标成“待确认”的字。")
            return
        prog = QProgressDialog("和字库比对…", "取消", 0, len(targets), self)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        tmp = CACHE_DIR / "_match.png"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        found = []
        for k, t in enumerate(targets):
            if prog.wasCanceled():
                break
            prog.setValue(k)
            QApplication.processEvents()
            if t["ch"].get("yolo_missing") or t["ch"]["x1"] <= t["ch"]["x0"]:
                continue
            made = pipeline.crop_char(str(pipeline.page_image_path(t["page_id"])), t["ch"], str(tmp))
            if not made:
                continue
            h = pipeline.dhash(made)
            if not h:
                continue
            best = None
            for r in lib:
                d = bin(int(h, 16) ^ int(r["phash"], 16)).count("1")
                if best is None or d < best[0]:
                    best = (d, r["ch"])
            if best and best[0] <= 12:
                found.append({"t": t, "dist": best[0], "guess": best[1]})
        prog.setValue(len(targets))
        if not found:
            QMessageBox.information(self, "没认出新的字", "字库里没有足够接近的笔迹，先多入一些字。")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(f"整本补全候选（{len(found)} 个）")
        dlg.resize(560, 520)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("勾选要采用的；距离越小越像，12 已经比较勉强。"))
        table = QTableWidget(len(found), 5, dlg)
        table.setHorizontalHeaderLabels(["采用", "页", "位置", "建议", "距离"])
        table.verticalHeader().setVisible(False)
        table.setColumnWidth(0, 50)
        checks = []
        for i, f in enumerate(found):
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            cb.setCheckState(Qt.Checked if f["dist"] <= 8 else Qt.Unchecked)
            table.setItem(i, 0, cb)
            t = f["t"]
            table.setItem(i, 1, QTableWidgetItem(f"第{t['page_no']}页"))
            table.setItem(i, 2, QTableWidgetItem(f"第{t['idx'] + 1}字"))
            table.setItem(i, 3, QTableWidgetItem(f["guess"]))
            table.setItem(i, 4, QTableWidgetItem(str(f["dist"])))
            checks.append(cb)
        lay.addWidget(table)
        btns = QHBoxLayout()
        ok = QPushButton("采用勾选的")
        ok.clicked.connect(dlg.accept)
        no = QPushButton("算了")
        no.clicked.connect(dlg.reject)
        btns.addStretch(1)
        btns.addWidget(no)
        btns.addWidget(ok)
        lay.addLayout(btns)
        if dlg.exec() != QDialog.Accepted:
            return

        by_page: dict[str, list] = {}
        for f, cb in zip(found, checks):
            if cb.checkState() == Qt.Checked:
                t = f["t"]
                by_page.setdefault(t["page_id"], []).append((t["idx"], f["guess"]))
        n = 0
        for pid, items in by_page.items():
            page = db.load_page(pid)
            if not page or page["text_locked"]:
                continue
            chars = page["chars"]
            for idx, guess in items:
                if 0 <= idx < len(chars):
                    old = chars[idx].get("t", "")
                    chars[idx]["t"] = guess
                    chars[idx]["orig"] = old
                    chars[idx]["st"] = "fixed"
                    db.add_edit(pid, idx, "autofill", old, guess)
                    n += 1
            db.save_page(pid, chars=chars)
        self.reload_tree()
        if self.cur_page:
            self.load_page(self.cur_page["id"])
        self.status.setText(f"整本补全：填了 {n} 个字")

    def search_similar(self) -> None:
        idx = self.current_idx()
        if not (0 <= idx < len(self.chars)):
            return
        c = self.chars[idx]
        from ..config import CACHE_DIR
        tmp = CACHE_DIR / "_sim.png"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        made = pipeline.crop_char(str(pipeline.page_image_path(self.cur_page["id"])), c, str(tmp))
        ph = pipeline.dhash(made) if made else ""
        if not ph:
            return
        rows = db.chars_with_phash(20000)
        self.lib_dock.show()
        scored = similar.rank(ph, rows, near_date=self.cur_page["date"], limit=36)
        self.lib_list.clear()
        for d, dd, r in scored:
            p = Path(r["crop_path"])
            if not p.exists():
                continue
            it = QListWidgetItem(QIcon(str(p)), r["ch"])
            it.setToolTip(f"{r['ch']} · 距离 {d} · 日期差 {dd if dd < 9999 else '未知'} 天")
            it.setData(Qt.UserRole, (r["page_id"], r["char_idx"]))
            self.lib_list.addItem(it)
        self.status.setText(f"与当前字最像的 {len(self.lib_list)} 张（左边最近）")

    def search_by_image(self) -> None:
        """以图搜字：拿一张字图，去字库里找长得像的旧字，并跳回它所在的页。"""
        path, _ = QFileDialog.getOpenFileName(
            self, "选一张字的图片（截图或切图都行）", "", "图片 (*.png *.jpg *.jpeg *.bmp *.webp)")
        if not path:
            return
        ph = pipeline.dhash(path)
        if not ph:
            QMessageBox.warning(self, "读不了图", "这张图打不开或者太小了。")
            return
        rows = [r for r in db.chars_with_phash(20000) if r["phash"]]
        scored = similar.rank(ph, rows, limit=60)
        dlg = QDialog(self)
        dlg.setWindowTitle(f"以图搜字 · {len(scored)} 张最像的")
        dlg.resize(820, 520)
        lay = QVBoxLayout(dlg)
        lst = QListWidget()
        lst.setViewMode(QListWidget.IconMode)
        lst.setIconSize(QSize(72, 72))
        lst.setResizeMode(QListWidget.Adjust)
        lst.setSpacing(6)
        for d, r in scored:
            p = Path(r["crop_path"])
            if not p.exists():
                continue
            it = QListWidgetItem(QIcon(str(p)), r["ch"])
            it.setToolTip(f"{r['ch']} · 距离 {d} · {r['page_date'] or '日期未知'} 第 {r['page_no'] or '?'} 页")
            it.setData(Qt.UserRole, (r["page_id"], r["char_idx"]))
            lst.addItem(it)
        lst.itemDoubleClicked.connect(lambda it: (self.jump_to(*it.data(Qt.UserRole)), dlg.accept()))
        lay.addWidget(QLabel("双击跳到这个字所在的页；数字越小越像。"))
        lay.addWidget(lst)
        dlg.exec()

    def stats_rows(self) -> list[list]:
        """每本一行：[标题, 页数, 已确认, 待确认, 删除, 错字保留, 预计还要]，最后一行是合计。

        「预计还要」按每页 6 分钟估（一页 250 字、错字率三成左右，逐字确认大概就是这个量级），
        只当数量级参考。
        """
        rows = []
        tot = [0, 0, 0, 0, 0]
        for b in db.books():
            pages = db.pages_of(b["id"])
            g = issues.collect_issues(b["id"])
            done = sum(1 for r in pages if r["status"] == "done")
            vals = [len(pages), done,
                    len(g["unknown"]), len(g["deleted"]), len(g["wrong_kept"])]
            for i, v in enumerate(vals):
                tot[i] += v
            left = max(0, len(pages) - done) * 6 / 60
            rows.append([b["title"], *vals, f"{left:.1f} 小时"])
        rows.append(["合计", *tot, f"{max(0, tot[0] - tot[1]) * 6 / 60:.1f} 小时"])
        return rows

    def show_stats(self) -> None:
        """进度总览：每本多少页、确认了多少、还剩多少要处理。"""
        dlg = QDialog(self)
        dlg.setWindowTitle("进度总览")
        dlg.resize(780, 420)
        lay = QVBoxLayout(dlg)
        tbl = QTableWidget(0, 7)
        tbl.setHorizontalHeaderLabels(["本子", "页数", "已确认", "待确认字", "删除字", "错字保留", "预计还要"])
        tbl.horizontalHeader().setStretchLastSection(True)
        tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        for row in self.stats_rows():
            r = tbl.rowCount()
            tbl.insertRow(r)
            for c, v in enumerate(row):
                it = QTableWidgetItem(str(v))
                if row[0] == "合计":
                    it.setForeground(QColor("#c0392b"))
                tbl.setItem(r, c, it)
        tbl.resizeColumnsToContents()
        lay.addWidget(tbl)
        btn = QPushButton("关闭")
        btn.clicked.connect(dlg.accept)
        lay.addWidget(btn, 0, Qt.AlignRight)
        dlg.exec()

    def show_issues(self) -> None:
        """把待确认/已删除/错字保留/已改字单独列出来，双击跳到那个字。"""
        book_id = self.current_book_id()
        if not book_id:
            return
        groups = issues.collect_issues(book_id)
        titles = [("unknown", "待确认"), ("deleted", "已删除"), ("wrong_kept", "错字保留"),
                  ("fixed", "已改字"), ("notes", "页面备注")]
        dlg = QDialog(self)
        dlg.setWindowTitle("问题清单")
        dlg.resize(720, 480)
        lay = QVBoxLayout(dlg)
        tabs = QTabWidget()
        for key, name in titles:
            lst = QListWidget()
            for pid, idx, text in groups[key]:
                it = QListWidgetItem(text)
                it.setData(Qt.UserRole, (pid, idx))
                lst.addItem(it)
            lst.itemDoubleClicked.connect(lambda it: (self.jump_to(*it.data(Qt.UserRole)), dlg.accept()))
            tabs.addTab(lst, f"{name} {len(groups[key])}")
        lay.addWidget(tabs)
        dlg.exec()

    def nudge_boxes(self, dx: int, dy: int) -> None:
        if self._boxes_locked_hint():
            return
        """整页所有框一起挪一点：版面切分整体偏了时，一次就能对齐。"""
        if not self.chars or not self.cur_page:
            return
        self._snapshot()
        for c in self.chars:
            c["x0"] = max(0, c.get("x0", 0) + dx)
            c["x1"] = max(1, c.get("x1", 1) + dx)
            c["y0"] = max(0, c.get("y0", 0) + dy)
            c["y1"] = max(1, c.get("y1", 1) + dy)
        self.dirty = True
        db.save_page(self.cur_page["id"], chars=self.chars, orphans=self.orphans, status=self.cur_page["status"])
        self.refresh_view(self.current_idx(), True)
        self.status.setText(f"整页框已移动（{dx:+d}, {dy:+d}）")

    def level_page(self) -> None:
        if self._boxes_locked_hint():
            return
        """把视图当前角度写回图片，框一起转——之后裁图和导出才是正的。"""
        if not self.cur_page:
            return
        a = self.image.angle()
        if abs(a) < 0.05:
            self.status.setText("视图没转，不用校准")
            return
        self._snapshot()
        try:
            db.backup_db("pre-rotate")
        except Exception:  # noqa: BLE001
            pass
        # Qt 的正角是顺时针，cv2 的正角是逆时针，这里要取反
        pipeline.rotate_page(self.cur_page["id"], -a)
        # 转完重新切一次框：图正了，框也该是水平的
        try:
            pipeline.relayout(self.cur_page["id"])
        except Exception as e:  # noqa: BLE001
            self.status.setText(f"图转正了，但重排字框失败：{e}")
        self.load_page(self.cur_page["id"])
        self.image.reset_rotation()
        self.status.setText(f"已把 {a:+.1f}° 写回图片，字框按新方向重排")

    def edit_char_at(self, idx: int) -> None:
        if self._text_locked_hint():
            return
        """右键框 → 直接打字改这个字，比先去右边改再回来对框快得多。"""
        if not (0 <= idx < len(self.chars)):
            return
        c = self.chars[idx]
        old = c.get("t", "")
        text, ok = QInputDialog.getText(self, "改这个字", f"图里这个字是什么？（当前：{old or '空'}）", text=old)
        if not ok:
            return
        text = text.strip() or "△"
        if len(text) > 1 and not re.fullmatch("[A-Za-z]+", text):
            self.status.setText("请输入单个字或一个英文单词")
            return
        self._snapshot()
        if text != old:
            c["orig"] = c.get("orig") or old
            c["st"] = "fixed"
            db.add_edit(self.cur_page["id"], idx, "fix", old, text)
        c["t"] = text
        if text == "△":
            c["st"] = "unknown"
            c.pop("punct", None)
        self._resync_text()
        self.dirty = True
        db.save_page(self.cur_page["id"], chars=self.chars, orphans=self.orphans, status=self.cur_page["status"])
        self.refresh_view(select=idx)
        self.status.setText(f"第 {idx + 1} 字改成「{text}」")

    def _resync_text(self) -> None:
        """不改字框，只把右栏文字换成字框拼出来的结果。"""
        text, positions, self.line_starts = build_text(self.chars)
        self.cur_positions = positions
        cur = self.text.textCursor().position()
        self.text.blockSignals(True)
        self.text.setPlainText(text)
        self.text.blockSignals(False)
        tc = self.text.textCursor()
        tc.setPosition(min(cur, len(text)))
        self.text.setTextCursor(tc)

    def edit_note(self) -> None:
        if not self.cur_page:
            return
        txt, ok = QInputDialog.getMultiLineText(self, "页面备注", "写点提示（可为空）：", self.cur_page.get("note") or "")
        if ok:
            db.save_page(self.cur_page["id"], note=txt)
            self.cur_page = db.load_page(self.cur_page["id"])
            self._update_page_label()

    # ---------------- 跳转 ----------------
    def jump_to(self, pid: str, idx: int = -1, push: bool = True) -> None:
        if self.cur_page and self.cur_page["id"] != pid:
            if self.dirty:
                self.save_now()
            if push:
                self.history.append((self.cur_page["id"], max(0, self.current_idx())))
        if self.cur_page and self.cur_page["id"] == pid:
            if 0 <= idx < len(self.chars):
                self.image.select(idx)
                self.on_image_char(idx)
            return
        self.load_page(pid)
        self.sync_tree(pid)
        if 0 <= idx < len(self.chars):
            self.image.select(idx)
            self.text.highlight(self.cur_positions[idx], max(1, len(self.chars[idx]["t"])))

    def sync_tree(self, pid: str) -> None:
        self.tree.blockSignals(True)
        found = self._find_item(self.tree.invisibleRootItem(), ("page", pid))
        if found:
            self.tree.setCurrentItem(found)
            self.tree.scrollToItem(found)
        self.tree.blockSignals(False)

    def _find_item(self, parent: QTreeWidgetItem, role) -> QTreeWidgetItem | None:
        """在树里递归找 data(0)==role 的节点（书目分组后层级不再是两层）。"""
        for i in range(parent.childCount()):
            ch = parent.child(i)
            if ch.data(0, Qt.UserRole) == role:
                return ch
            got = self._find_item(ch, role)
            if got:
                return got
        return None

    def on_lib_click(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.UserRole)
        if not data:
            return
        pid, idx = data
        self.jump_to(pid, int(idx))

    def fill_dates(self) -> None:
        """把空着的日期补成上一页的日期——只填空的，不动已有的。"""
        bid = self.current_book_id() or (self.cur_page or {}).get("book_id")
        if not bid:
            self.status.setText("先选一本书")
            return
        miss = sum(1 for p in db.pages_of(bid) if not (p["date"] or "").strip())
        if miss == 0:
            self.status.setText("没有空日期")
            return
        if self.isVisible():
            ok = QMessageBox.question(
                self, "补全日期",
                f"有 {miss} 页没有日期。把空着的补成上一页的日期？\n"
                "（只填空白，已有日期一个字不动；之后可以逐页改）")
            if ok != QMessageBox.StandardButton.Yes:
                return
        n = db.fill_missing_dates(bid)
        self.reload_tree()
        self.status.setText(f"补了 {n} 页日期（沿用上一页）")

    def goto_page(self) -> None:
        """按页号跳转：整本上千页时比一页页翻快。"""
        bid = self.current_book_id() or (self.cur_page or {}).get("book_id")
        if not bid:
            return
        pages = db.pages_of(bid)
        if not pages:
            return
        nums = [int(p["page_no"]) for p in pages]
        n, ok = QInputDialog.getInt(self, "跳到页", f"页号（{min(nums)}–{max(nums)}）",
                                    min(nums), min(nums), max(nums))
        if not ok:
            return
        for p in pages:
            if int(p["page_no"]) == n:
                self.load_page(p["id"])
                self.sync_tree(p["id"])
                return
        self.status.setText(f"没有第 {n} 页")

    def step_page(self, delta: int) -> None:
        if not self.cur_page:
            return
        pages = db.pages_of(self.cur_page["book_id"])
        ids = [p["id"] for p in pages]
        try:
            i = ids.index(self.cur_page["id"])
        except ValueError:
            i = 0
        j = i + delta
        if 0 <= j < len(ids):
            self.jump_to(ids[j])

    def go_back(self) -> None:
        if not self.history:
            return
        pid, idx = self.history.pop()
        self.jump_to(pid, idx, push=False)

    def exit_tool(self, keep=None):
        for action in (self.act_draw, self.act_multi, self.act_area):
            if action is not keep and action.isChecked():
                action.setChecked(False)

    def update_mode_bar(self):
        hint = ""
        if self.image.multi_mode:
            hint = "多选    拖动框选，Shift 单击移出选区，Del 删除，Esc 退出"
        elif self.image.add_mode:
            hint = "画字框    拖动绘制，Esc 退出"
        elif self.image.area_mode:
            hint = "框选图表    拖动截取图表，Esc 退出"
        self.mode_bar.setText(hint)
        self.mode_bar.setVisible(bool(hint))

    def toggle_boxes(self, on: bool) -> None:
        self._box_visibility_chosen = True
        self.image.toggle_boxes(on)
        self.update_mode_bar()

    def _redistribute_by_lines(self, flat: str | list[str], lines: list[int],
                               old_chars: list[dict]) -> list[dict]:
        """整段粘贴时用：每个字留在它所属的那一行里，横向按行宽均分。"""
        rows = self.lines or []
        # 行 -> 该行的左右边界与上下边界（没有行框就用整页）
        bounds = []
        for i in range(max(lines) + 1 if lines else 1):
            if i < len(rows):
                r = rows[i]
                bounds.append((r["x0"], r["y0"], r["x1"], r["y1"]))
            else:
                w = max(1, self.image.pix_item.pixmap().width())
                h = max(1, self.image.pix_item.pixmap().height())
                bounds.append((0, 0, w, h))
        by_line: dict[int, list[int]] = {}
        for k, ln in enumerate(lines):
            by_line.setdefault(ln, []).append(k)
        out: list[dict] = []
        for ln, idxs in sorted(by_line.items()):
            x0, y0, x1, y1 = bounds[ln]
            w = (x1 - x0) / max(1, len(idxs))
            for n, k in enumerate(idxs):
                out.append({"t": flat[k], "line": ln, "x0": int(x0 + n * w),
                            "x1": int(x0 + (n + 1) * w - 1),
                            "y0": int(y0), "y1": int(y1), "st": "ok"})
        return out

    def on_boxes_moved(self) -> None:
        if self._boxes_locked_hint():
            return
        """多选整组拖动结束后落库——不然重绘一次又弹回去。"""
        self._snapshot()
        self.chars = self.image.collect_chars(self.chars)
        self.dirty = True
        self._update_lock_label(self.current_book_id()) if self.current_book_id() else None
        self.status.setText("已移动选中的框（Ctrl+Z 可撤销）")

    def align_multi(self) -> None:
        if self._boxes_locked_hint():
            return
        """把选中的框排到同一条水平线上（取它们中心 y 的中位数）。"""
        sel = sorted(self.image.multi)
        if len(sel) < 2:
            return
        self._snapshot()
        self._save_box_sidecar("pre-align")
        cys = sorted((self.chars[i]["y0"] + self.chars[i]["y1"]) / 2 for i in sel)
        cy = cys[len(cys) // 2]
        for i in sel:
            c = self.chars[i]
            h = c["y1"] - c["y0"]
            c["y0"], c["y1"] = int(cy - h / 2), int(cy + h / 2)
        self.image.set_chars(self.chars)
        self.image.multi = set(sel)
        self.image.refresh_pens()
        self.dirty = True
        self.save_now()
        self.status.setText(f"已把 {len(sel)} 个框排到 y≈{int(cy)}")

    def char_menu(self, idx: int) -> QMenu:
        """右键框的菜单：改字 / 改框 / 标注 / 字库 四组。"""
        m = QMenu(self)
        m.addAction(self.act_draw)
        m.addAction(self.act_multi)
        m.addAction(self.act_pair)
        m.addSeparator()
        sel = sorted(self.image.multi)
        if len(sel) > 1:
            m.addAction(f"把选中的 {len(sel)} 个框排齐（同一水平线）", self.align_multi)
            m.addAction(f"删除选中的 {len(sel)} 个框（保留文字）", lambda: self.drop_multi(keep_text=True))
            m.addSeparator()
        if 0 <= idx < len(self.chars):
            # 改字会改文本，改框只动位置——分成两个子菜单，避免点错
            text_menu = m.addMenu("改字")
            text_menu.addAction("修改文字…", lambda: self.edit_char_at(idx))
            text_menu.addAction("与后一个字交换", lambda: self.swap_chars(idx, idx + 1))
            text_menu.addAction("与前一个字交换", lambda: self.swap_chars(idx, idx - 1))
            en = bool(self.chars[idx].get("en"))
            text_menu.addAction(("取消跨行连写" if en else "标为跨行连写"),
                                lambda: self.toggle_en(idx))

            box_menu = m.addMenu("改框")
            if box_layout.word_span(self.chars, idx):
                merge = box_menu.addAction("整词一框…", lambda: self.merge_word_box(idx))
                merge.setEnabled(not self.image.boxes_locked)
            split = box_menu.addAction("按字母拆框…", lambda: self.split_letter_box(idx))
            split.setEnabled(not self.image.boxes_locked)
            text_menu.addAction("并入前一个字（删除当前字）", lambda: self.merge_left(idx))
            box_menu.addAction("删除此框（文字保留）", lambda: self.drop_box_keep_text(idx))
            text_menu.addAction("转换为图表区域", lambda: self.mark_as_figure(idx))

            mark_menu = m.addMenu("标注")
            mark_menu.addAction("△ 待识别（Ctrl+U）", lambda: self.mark_status("unknown"))
            mark_menu.addAction("标为删除（Shift+Del）", lambda: self.mark_status("deleted"))
            mark_menu.addAction("错字保留（Ctrl+K）", lambda: self.mark_status("wrong_kept"))
            mark_menu.addAction("恢复正常", lambda: self.mark_status("ok"))

            lib_menu = m.addMenu("字库")
            lib_menu.addAction("存入字库…", lambda: self.save_current_char_confirm(idx))
            lib_menu.addAction("检索此字", lambda: (self.lib_search.setText(self.chars[idx]["t"]), self.search_lib()))
            lib_menu.addAction("查找相似字形", self.search_similar)
            m.addSeparator()
        m.addAction(self.act_boxes)
        m.addAction(self.act_bind)
        return m

    def on_image_context(self, idx: int, gpos) -> None:
        if not self.cur_page:
            return
        menu = self.char_menu(idx)
        menu.exec(gpos)
        menu.deleteLater()

    def clear_orphans(self) -> None:
        if self._boxes_locked_hint():
            return
        """清掉删字后留下的空框（它们只画在图上，不参与文字）。"""
        if not any(not o.get("yolo_extra") for o in self.orphans):
            self.status.setText("本页没有空框")
            return
        n = sum(not o.get("yolo_extra") for o in self.orphans)
        self._snapshot()
        self.orphans = [o for o in self.orphans if o.get("yolo_extra")]
        self.image.set_page(str(pipeline.page_image_path(self.cur_page["id"])), self.chars, self.orphans)
        self.dirty = True
        self.save_now()
        self.status.setText(f"清掉 {n} 个空框")

    def swap_chars(self, i: int, j: int) -> None:
        if self._text_locked_hint():
            return
        """对调两个字：只换文字，框留在原位（框记录的是“写在哪”）。"""
        if not (0 <= i < len(self.chars) and 0 <= j < len(self.chars)):
            return
        self._snapshot()
        a, b = self.chars[i], self.chars[j]
        ta, tb = a.get("t", ""), b.get("t", "")
        a["t"], b["t"] = tb, ta
        for c, before, after in ((a, tb, ta), (b, ta, tb)):
            if before != after:
                c["st"] = "fixed"
                c.setdefault("orig", before)
                db.add_edit(self.cur_page["id"], self.chars.index(c), "swap", before, after)
        self.dirty = True
        self.refresh_view(select=j)
        self.status.setText("已对调两个字（记得保存）")

    def mark_as_figure(self, idx: int) -> None:
        if self._text_locked_hint() or self._boxes_locked_hint():
            return
        """这个框其实是手绘图/表格，不当作文字。"""
        if not (0 <= idx < len(self.chars)):
            return
        c = self.chars[idx]
        c["orig"] = c.get("t", "")
        c["t"] = "▢"
        c["st"] = "figure"
        db.add_edit(self.cur_page["id"], idx, "figure", c["orig"], "")
        self.dirty = True
        self.refresh_view()
        self.status.setText("已改为图表区：不进入文字，可再用“框选图表”单独存档")

    def toggle_star_page(self) -> None:
        if not self.cur_page:
            return
        v = db.toggle_star(self.cur_page["id"])
        self.cur_page = db.load_page(self.cur_page["id"])
        self.reload_tree()
        self.status.setText("已标为重点" if v else "已取消重点")

    def replace_image(self) -> None:
        if self._text_locked_hint() or self._boxes_locked_hint():
            return
        if not self.cur_page:
            return
        path, _ = QFileDialog.getOpenFileName(self, "选择新照片", "", "图片 (*.png *.jpg *.jpeg)")
        if not path:
            return
        if QMessageBox.question(self, "替换图片", "换图后会重新识别本页，覆盖现有文本与框，继续？") != QMessageBox.Yes:
            return
        self.save_now()
        db.backup_db("pre-replace")
        db.save_page(self.cur_page["id"], status="pending")
        db.x("UPDATE pages SET image_path=? WHERE id=?", (path, self.cur_page["id"]))
        try:
            pipeline.redo_ocr(self.cur_page["id"])
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "失败", str(e))
        self.load_page(self.cur_page["id"])
        self.status.setText("图片已替换并重新识别")

    def replace_book_images(self) -> None:
        """整本换图：按页序配同目录下的新照片，逐页重渲染（OCR 可选）。

        这是给「重拍了一遍日记」用的。直接改文件夹里旧文件的后缀没用——
        页面显示的是 data/cache 里渲染过的图，而且库里的 src 记录会对不上。
        """
        bid = self.current_book_id()
        if not bid:
            QMessageBox.information(self, "先选一本书", "在左边点一本日记，再整本换图。")
            return
        folder = QFileDialog.getExistingDirectory(self, "选新照片所在的文件夹")
        if not folder:
            return
        exts = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
        files = [p for p in Path(folder).iterdir()
                 if p.is_file() and p.suffix.lower() in exts]
        pages = sorted(db.pages_of(bid), key=lambda p: int(p["page_no"]))
        if not files or not pages:
            QMessageBox.information(self, "没有可替换的", "文件夹里没图，或者这本还没有页。")
            return

        # 文件名开头的数字是「本号+页号」（18001、18002n 都算第 1 本第 1 页），
        # 按这个数字分组排序，再按顺序配页；同组多张取最近改的那张。
        groups: dict[int, list[Path]] = {}
        for f in files:
            m = re.match(r"(\d+)", f.stem)
            groups.setdefault(int(m.group(1)) if m else 10 ** 9, []).append(f)
        chosen = [max(groups[k], key=lambda p: p.stat().st_mtime) for k in sorted(groups)]
        pairs = list(zip(pages, chosen))
        if not pairs:
            return
        n = len(pairs)
        box = QMessageBox(self)
        box.setWindowTitle("整本替换图片")
        box.setText(f"文件夹里有 {len(files)} 张图，这本有 {len(pages)} 页。\n"
                    f"即将替换 {n} 页，页面图会重新生成。")
        box.setInformativeText("要不要顺便重跑 OCR？\n"
                               "「重跑 OCR」= 文字和框都按新图重来；\n"
                               "「只换图」= 文字保留，只按新图重排版框。")
        b_reocr = box.addButton("重跑 OCR", QMessageBox.YesRole)
        b_img = box.addButton("只换图", QMessageBox.NoRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() not in (b_reocr, b_img):
            return
        if any(p["boxes_locked"] or p["text_locked"] for p, _ in pairs):
            QMessageBox.warning(self, "已锁定", "待替换的页中有已锁定文字或框的页，已取消整本换图。")
            return
        self.save_now()
        db.backup_db("pre-replace-book")
        reocr = box.clickedButton() is b_reocr
        done = 0
        for pg, f in pairs:
            db.x("UPDATE pages SET image_path=? WHERE id=?", (str(f), pg["id"]))
            try:
                if reocr:
                    pipeline.redo_ocr(pg["id"])
                else:
                    layout.render_page(str(f), str(pipeline.page_image_path(pg["id"])))
                    pipeline.relayout(pg["id"])
                done += 1
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, "有一页失败", f"第 {pg['page_no']} 页：{e}")
        self.reload_tree()
        self.load_page(pages[0]["id"])
        self.status.setText(f"已替换 {done} 页图片" + ("（含重跑 OCR）" if reocr else "（文字未动）"))

    def mark_special(self) -> None:
        if not self.cur_page:
            return
        self.save_now()
        db.save_page(self.cur_page["id"], status="special")
        self.cur_page = db.load_page(self.cur_page["id"])
        self.reload_tree()
        self._update_page_label()
        self.status.setText("本页已标为特殊")

    # ---------------- 图表 ----------------
    def toggle_area_mode(self, on: bool) -> None:
        if on:
            self.exit_tool(self.act_area)
        self.image.area_mode = on
        self.image.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)
        self.status.setText("拖动截取图表" if on else "已退出图表截取")
        self.update_mode_bar()

    def on_box_created(self, x0: int, y0: int, x1: int, y1: int) -> None:
        if not self.cur_page or self._boxes_locked_hint():
            return
        if self.dirty:
            self.save_now()
        if self.cur_page["engine"] == "YOLO" and any(c.get("yolo_missing") for c in self.chars):
            boxes = box_layout.boxes_of(self.chars, self.orphans)
            boxes.append([x0, y0, x1, y1, -1])
            try:
                review.validate(boxes, self.image._pic_rect.width(), self.image._pic_rect.height())
            except ValueError as exc:
                self.status.setText(str(exc))
                return
            self._snapshot()
            self.chars, self.orphans = box_layout.place(self.chars, self.orphans, boxes)
            self.image.refresh_extras(self.orphans)
            self.refresh_view()
            self.status.setText("已补框并按顺序配字，正文未改。Ctrl+Z 可撤销。")
            return
        if self.box_bound and self._text_locked_hint():
            return
        self._snapshot()
        if not self.box_bound:
            # 绑定关：框只是图片上的标注，不往正文里塞字
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            idx = len(self.chars)
            for i, c in enumerate(self.chars):
                if c.get("st") == "figure":
                    continue
                if c["y0"] - 20 <= cy <= c["y1"] + 20 and cx < (c["x0"] + c["x1"]) / 2:
                    idx = i
                    break
            # 纯框沿用相邻字符的文本行，不能因在行尾补框多出一个换行。
            line = self.chars[min(idx, len(self.chars)-1)].get("line", 0) if self.chars else 0
            ch = {"t": "", "x0": x0, "y0": y0, "x1": x1, "y1": y1,
                  "line": line, "st": "notxt"}
            self.chars.insert(idx, ch)
            db.add_edit(self.cur_page["id"], idx, "add_box_notxt", "", "")
            self.dirty = True
            self.refresh_view(select=idx)
            self.status.setText("字框已添加，正文未更改")
            return
        text, ok = QInputDialog.getText(self, "补一个字", "输入一个字或英文单词（可留空占位）")
        if not ok:
            return
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        idx = len(self.chars)
        line = len({c.get("line", 0) for c in self.chars})
        for i, c in enumerate(self.chars):
            if c.get("st") == "figure":
                continue
            if c["y0"] - 20 <= cy <= c["y1"] + 20:
                line = c.get("line", 0)
                if cx < (c["x0"] + c["x1"]) / 2:
                    idx = i
                    break
        text = text.strip() or "△"
        if len(text) > 1 and not re.fullmatch("[A-Za-z]+", text):
            self.status.setText("请输入单个字或一个英文单词")
            return
        ch = {"t": text, "x0": x0, "y0": y0, "x1": x1, "y1": y1,
              "line": line, "st": "unknown" if text == "△" else "fixed", "orig": ""}
        self.chars.insert(idx, ch)
        db.add_edit(self.cur_page["id"], idx, "add_box", "", ch["t"])
        self.dirty = True
        self.refresh_view(select=idx)

    def merge_left(self, idx: int) -> None:
        if self._text_locked_hint() or self._boxes_locked_hint():
            return
        """把这一格并进前一个字（OCR 把一个字拆成两格时用）。"""
        if not (0 < idx < len(self.chars)):
            return
        self._snapshot()
        a, b = self.chars[idx - 1], self.chars[idx]
        if a.get("punct") or b.get("punct"):
            self.status.setText("标点没有框，不参与合并")
            return
        before = a.get("t", "") + b.get("t", "")
        # 一个框只能装一个字：合并后文本只留前一个，被吞掉的那个记进 edits，
        # 在「对照修改」里还能看见，需要的话从那里改回来。
        a["orig"] = a.get("orig") or before
        a["st"] = "fixed"
        a["x1"] = max(a["x1"], b["x1"])
        a["y1"] = max(a["y1"], b["y1"])
        self.chars.pop(idx)
        db.add_edit(self.cur_page["id"], idx - 1, "merge", before, a["t"])
        self.dirty = True
        self.refresh_view(select=idx - 1)
        self.status.setText(f"已合并：保留「{a['t']}」，原为「{before}」")

    def drop_char(self, idx: int) -> None:
        if self._text_locked_hint() or self._boxes_locked_hint():
            return
        """Del：把这一格连同右边的字一起删掉，后面的框自然前移。

        以前 Del 只删框留着字，删掉表头两个框后正文还留着「周日」，
        后面每个框都错位——这是他的原话里最烦的一条。
        """
        if not (0 <= idx < len(self.chars)):
            return
        self._snapshot()
        t = self.chars[idx].get("t", "")
        self.chars.pop(idx)
        db.add_edit(self.cur_page["id"], idx, "del_char", t, "")
        self.dirty = True
        self.refresh_view(select=min(idx, len(self.chars) - 1))
        self.status.setText(f"已删掉「{t}」和它的框（Ctrl+Z 可退）")

    def strip_header(self) -> None:
        if self._text_locked_hint() or self._boxes_locked_hint():
            return
        """一键去掉页首表头（Date/Page/星期/日期那行）。"""
        if not self.chars:
            return
        line0 = min(int(c.get("line", 0)) for c in self.chars)
        head = [i for i, c in enumerate(self.chars) if int(c.get("line", 0)) == line0]
        text = "".join(self.chars[i].get("t", "") for i in head)
        if not re.search(r"(?i)date|page|周[一二三四五六日天]|星期", text):
            self.status.setText("第一行不像表头，没有动")
            return
        if QApplication.platformName() != "offscreen" and QMessageBox.question(
            self, "去掉页首表头",
            f"要删掉第一行的 {len(head)} 个字吗？\n\n{text}\n\n日期本身仍记在页面属性里。",
        ) != QMessageBox.Yes:
            return
        self._snapshot()
        for i in reversed(head):
            t = self.chars[i].get("t", "")
            self.chars.pop(i)
            db.add_edit(self.cur_page["id"], i, "strip_header", t, "")
        self.dirty = True
        self.refresh_view(select=0)
        self.status.setText(f"去掉表头 {len(head)} 个字")

    def drop_box(self, idx: int) -> None:
        if self._text_locked_hint() or self._boxes_locked_hint():
            return
        """删掉这一格（印刷横线被误认成字时用），不留占位。"""
        if not (0 <= idx < len(self.chars)):
            return
        self._snapshot()
        t = self.chars[idx].get("t", "")
        self.chars.pop(idx)
        db.add_edit(self.cur_page["id"], idx, "drop_box", t, "")
        self.dirty = True
        self.refresh_view(select=min(idx, len(self.chars) - 1))

    def toggle_add_mode(self, on: bool) -> None:
        if on:
            self.exit_tool(self.act_draw)
            self.act_boxes.setChecked(True)
        self.image.add_mode = on
        self.image.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)
        self.status.setText("拖动绘制字框，按 Esc 退出" if on else "已退出绘制")
        self.update_mode_bar()

    def on_area(self, x0: int, y0: int, x1: int, y1: int) -> None:
        if not self.cur_page:
            return
        from ..config import FIG_DIR
        out = FIG_DIR / f"{self.cur_page['id']}_{db.uid()}.png"
        path = pipeline.crop_region(str(pipeline.page_image_path(self.cur_page["id"])),
                                    (x0, y0, x1, y1), str(out))
        if path:
            db.add_figure(self.cur_page["id"], path, (x0, y0, x1, y1))
            self.refresh_figures()
            self.status.setText("图表已保存")

    def refresh_figures(self) -> None:
        self.fig_list.clear()
        if not self.cur_page:
            return
        shown = 0
        for p in db.pages_of(self.cur_page["book_id"]):
            for f in db.figures_of(p["id"]):
                path = Path(f["path"])
                if not path.exists():
                    continue
                it = QListWidgetItem(QIcon(str(path)), "")
                it.setToolTip(f"第 {p['page_no']} 页的图表")
                it.setData(Qt.UserRole, p["id"])
                self.fig_list.addItem(it)
                shown += 1
        if not shown:
            it = QListWidgetItem("本页还没有截取过图表")
            it.setFlags(Qt.NoItemFlags)
            self.fig_list.addItem(it)

    def on_fig_click(self, item: QListWidgetItem) -> None:
        pid = item.data(Qt.UserRole)
        if pid:
            self.jump_to(pid)

    # ---------------- 导出 ----------------
    def _export_precheck(self, book_id: str) -> bool:
        """导出前数一下待确认的字；有就提醒一次，别把半成品当成品发出去。"""
        left = 0
        for p in db.pages_of(book_id):
            for c in json.loads(p["chars_json"] or "[]"):
                if c.get("st") == "unknown":
                    left += 1
        if left <= 0 or not self.isVisible():
            return True
        r = QMessageBox.question(
            self, "还有没确认的字",
            f"这一本还有 {left} 个字标着「无法确认」，导出的文本里会保留占位符。\n仍要导出吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        return r == QMessageBox.Yes

    def export_markdown(self) -> None:
        if not self.cur_page:
            return
        from .. import export
        book = db.one("SELECT * FROM books WHERE id=?", (self.cur_page["book_id"],))
        if not self._export_precheck(book["id"]):
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出 Markdown", f"{book['title']}.md", "Markdown (*.md)")
        if not path:
            return
        try:
            dlg = QProgressDialog("正在导出…", "取消", 0, 100, self)
            dlg.setWindowModality(Qt.WindowModal)
            dlg.setMinimumDuration(400)

            def tick(done: int, total: int) -> None:
                if total:
                    dlg.setMaximum(total)
                    dlg.setValue(done)
                    QApplication.processEvents()
                if dlg.wasCanceled():
                    raise RuntimeError("已取消")

            try:
                export.write_markdown(book, path, merge=self.act_merge.isChecked(), progress=tick)
            finally:
                dlg.close()
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        self.status.setText(f"已导出 {path}")

    def export_docx(self) -> None:
        if not self.cur_page:
            return
        try:
            import docx  # noqa: F401
        except ImportError:
            QMessageBox.information(self, "缺少依赖", "导出 Word 需要 python-docx：\npip install python-docx")
            return
        from .. import export
        book = db.one("SELECT * FROM books WHERE id=?", (self.cur_page["book_id"],))
        if not self._export_precheck(book["id"]):
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出 Word", f"{book['title']}.docx", "Word (*.docx)")
        if not path:
            return
        try:
            dlg = QProgressDialog("正在导出…", "取消", 0, 100, self)
            dlg.setWindowModality(Qt.WindowModal)
            dlg.setMinimumDuration(400)

            def tick(done: int, total: int) -> None:
                if total:
                    dlg.setMaximum(total)
                    dlg.setValue(done)
                    QApplication.processEvents()
                if dlg.wasCanceled():
                    raise RuntimeError("已取消")

            try:
                export.write_docx(book, path, merge=self.act_merge.isChecked(), progress=tick)
            finally:
                dlg.close()
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        self.status.setText(f"已导出 {path}")

    # ---------------- 待办 / 对照 ----------------
    def refresh_pending(self) -> None:
        self.todo_list.clear()
        if not self.cur_page:
            return
        added = 0
        for p in db.pages_of(self.cur_page["book_id"]):
            chars = json.loads(p["chars_json"] or "[]")
            cnt = {"unknown": 0, "deleted": 0, "wrong_kept": 0, "fixed": 0}
            for c in chars:
                st = c.get("st")
                if st in cnt:
                    cnt[st] += 1
            has_note = bool((p["note"] or "").strip())
            if not sum(cnt.values()) and not has_note:
                continue
            date = (p["date"] or "")[5:] or f"第{p['page_no']}页"
            bits = []
            if cnt["unknown"]:
                bits.append(f"待识别 {cnt['unknown']}")
            if cnt["deleted"]:
                bits.append(f"删除{cnt['deleted']}")
            if cnt["wrong_kept"]:
                bits.append(f"错字{cnt['wrong_kept']}")
            if cnt["fixed"]:
                bits.append(f"已修改 {cnt['fixed']}")
            if has_note:
                bits.append("备注")
            it = QListWidgetItem(f"{date} · " + " ".join(bits))
            it.setData(Qt.UserRole, p["id"])
            self.todo_list.addItem(it)
            added += 1
        if not added:
            it = QListWidgetItem("暂无待处理项")
            it.setFlags(Qt.NoItemFlags)
            self.todo_list.addItem(it)

    def on_todo_click(self, item: QListWidgetItem) -> None:
        pid = item.data(Qt.UserRole)
        if pid:
            self.jump_to(pid)

    def show_diff(self) -> None:
        if not self.cur_page:
            return
        lines = []
        for r in db.edits_of(self.cur_page["id"]):
            k = r["kind"]
            if k == "fix":
                txt = f"第 {r['char_idx'] + 1} 字：{r['before']} → {r['after']}"
            elif k == "insert":
                txt = f"插入：{r['after']}"
            elif k == "delete":
                txt = f"删除：{r['before']}"
            elif k.startswith("mark_"):
                txt = f"标注 {k[5:]}：{r['before']} → {r['after']}"
            else:
                txt = f"{k}：{r['before']} → {r['after']}"
            lines.append(txt)
        dlg = QDialog(self)
        dlg.setWindowTitle(f"第 {self.cur_page['page_no']} 页 · 修改对照")
        dlg.resize(560, 620)
        lay = QVBoxLayout(dlg)
        te = QPlainTextEdit("\n".join(lines) if lines else "（本页还没有修改记录）")
        te.setReadOnly(True)
        te.setFont(QFont("Microsoft YaHei", 11))
        lay.addWidget(te)
        dlg.exec()

    def _update_page_label(self) -> None:
        self._sync_confirm_label()
        if not self.cur_page:
            self.exit_tool()
            self.page_label.clear()
            self.page_number.setText("—")
            self.box_source.clear()
            self.confirm_boxes.setEnabled(False)
            self.pair_btn.setEnabled(False)
            for action in (self.act_pair, self.act_draw, self.act_multi, self.act_detect):
                action.setEnabled(False)
            return
        page = self.cur_page
        state = {"done": "已完成", "special": "特殊页"}.get(page["status"], "待校对")
        self.page_label.setText(state + (" · 有备注" if (page.get("note") or "").strip() else ""))
        self.page_number.setText(f"第 {page['page_no']} 页")

    # ---------------- actions ----------------
    def new_book(self) -> None:
        title, ok = QInputDialog.getText(self, "新建日记本", "标题（如：第18本 高三上）")
        if not ok or not title.strip():
            return
        year, ok2 = QInputDialog.getInt(self, "年份", "年份（可留 0 表示未知）", 0, 0, 2100)
        term, ok3 = QInputDialog.getText(self, "学期", "学期 / 阶段（可留空，如：高三上）")
        db.add_book(title.strip(), seq=db.one("SELECT COUNT(*) c FROM books")["c"] + 1,
                    year=year if (ok2 and year) else None,
                    term=term.strip() if (ok3 and term.strip()) else "")
        self.reload_tree()

    def import_images(self) -> None:
        book_id = self.current_book_id()
        if not book_id:
            QMessageBox.information(self, "提示", "请先在左侧选中一个日记本")
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "选择照片", "", "图片 (*.png *.jpg *.jpeg *.bmp)")
        if paths:
            self._run_import(book_id, paths)

    def import_folder(self) -> None:
        book_id = self.current_book_id()
        if not book_id:
            QMessageBox.information(self, "提示", "请先在左侧选中一个日记本")
            return
        d = QFileDialog.getExistingDirectory(self, "选择照片文件夹")
        if not d:
            return
        exts = {".png", ".jpg", ".jpeg", ".bmp"}
        files = [str(p) for p in sorted(Path(d).iterdir(), key=natural_key)
                 if p.is_file() and p.suffix.lower() in exts]
        if not files:
            QMessageBox.information(self, "没有图片", "这个文件夹里没有找到图片。")
            return
        if QMessageBox.question(self, "导入", f"共 {len(files)} 张，从第 "
                                f"{len(db.pages_of(book_id)) + 1} 页开始导入？") != QMessageBox.Yes:
            return
        self._run_import(book_id, files)

    def current_book_id(self) -> str | None:
        cur = self.tree.currentItem()
        while cur:
            kind, ident = cur.data(0, Qt.UserRole)
            if kind == "page":
                row = db.page(ident)
                return row["book_id"] if row else None
            if kind == "book":
                return ident
            cur = cur.parent()
        return (self.cur_page or {}).get("book_id")

    def _run_import(self, book_id: str, paths: list[str]) -> None:
        todo, skipped = [], 0
        for p in paths:
            if db.src_exists(book_id, str(Path(p).resolve())):
                skipped += 1
            else:
                todo.append(p)
        if not todo:
            QMessageBox.information(self, "都导过了", f"这 {skipped} 张照片都已经在这本书里了，没有新页可导。")
            return
        dlg = QProgressDialog("准备中…", "取消", 0, len(todo), self)
        dlg.setWindowModality(Qt.WindowModal)
        worker = ImportWorker(book_id, todo, self)
        worker.progress.connect(lambda s: dlg.setLabelText(s))
        worker.done.connect(lambda n, errs: (dlg.close(), self._import_done(n, skipped, errs, book_id)))
        worker.failed.connect(lambda e: (dlg.close(), QMessageBox.critical(self, "导入失败", e)))
        dlg.canceled.connect(worker.stop)
        worker.start()
        dlg.exec()

    def _import_done(self, n: int, skipped: int, errs: list, book_id: str = "") -> None:
        # 新导的页大多没写日期。按页序把空白日期补成上一页的，目录才不会散成「未标日期」
        filled = 0
        if book_id and db.get_setting("auto_fill_dates", "1") == "1":
            try:
                filled = db.fill_missing_dates(book_id)
            except Exception:  # noqa: BLE001
                filled = 0
        self.reload_tree()
        msg = f"导入 {n} 页"
        if filled:
            msg += f"（{filled} 页日期按上一页推定）"
        if skipped:
            msg += f"，跳过 {skipped} 张重复"
        if errs:
            msg += f"，失败 {len(errs)} 张"
        self.status.setText(msg)
        if errs:
            detail = "\n".join(f"{name}: {err}" for name, err in errs[:12])
            more = "" if len(errs) <= 12 else f"\n…还有 {len(errs) - 12} 张"
            QMessageBox.warning(self, "有些照片没导进来", f"{detail}{more}\n\n修好之后可以把这几张单独再选一次。")

    def redo_book(self) -> None:
        if not self.cur_page:
            return
        locked = [p for p in db.pages_of(self.cur_page["book_id"]) if p["text_locked"] or p["boxes_locked"]]
        if locked:
            QMessageBox.warning(
                self, "有页锁定了文字或框",
                f"这本书有 {len(locked)} 页锁定了文字或框（第 "
                + "、".join(str(p['page_no']) for p in locked[:8])
                + " 页…）。整本重跑会覆盖它们的文字，先解锁再来。")
            return
        """整本重跑 OCR：换模型或提示词后批量刷新用。"""
        if not self.cur_page:
            return
        pages = db.pages_of(self.cur_page["book_id"])
        if QMessageBox.question(self, "重跑整本", f"会覆盖这 {len(pages)} 页的文本与框，继续？") != QMessageBox.Yes:
            return
        self.save_now()
        db.backup_db("pre-redo-book")
        dlg = QProgressDialog("准备中…", "停止", 0, len(pages), self)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        stopped = {"v": False}
        dlg.canceled.connect(lambda: stopped.__setitem__("v", True))
        for i, p in enumerate(pages):
            if stopped["v"]:
                break
            dlg.setValue(i)
            dlg.setLabelText(f"第 {p['page_no']} 页…（{i + 1}/{len(pages)}）")
            QApplication.processEvents()
            try:
                pipeline.redo_ocr(p["id"])
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, "这一页失败了", f"第 {p['page_no']} 页：{e}")
        dlg.close()
        self.load_page(self.cur_page["id"])
        self.reload_tree()
        self.status.setText("整本重跑结束" if not stopped["v"] else "已停止")

    def redo_text_only(self) -> None:
        """只重新识别文字：现有的字框一根不动。"""
        if not self.cur_page:
            return
        if self.cur_page.get("text_locked"):
            QMessageBox.information(self, "文本已锁定", "先取消「确定文本」再重跑 OCR。")
            return
        if QMessageBox.question(self, "重跑 OCR", "只替换文字，字框保持不动。继续？") != QMessageBox.Yes:
            return
        self.save_now()
        try:
            lines = ocr.transcribe(self.cur_page["image_path"])
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "失败", str(e))
            return
        text = "".join(lines)
        chars = [dict(c) for c in self.chars]
        if text and len(text) == len(chars):
            db.backup_db("pre-redo-text")
            self._save_box_sidecar("pre-redo-text")
            for c, t in zip(chars, text):
                c["t"] = t
                c["st"] = "ok"
                c.pop("orig", None)
            db.save_page(self.cur_page["id"], chars=chars, status="pending")
            self.load_page(self.cur_page["id"])
            self.status.setText(f"文字已重跑（{len(chars)} 字），框没动")
            return
        ans = QMessageBox.question(
            self, "字数对不上",
            f"现有 {len(chars)} 字，新识别 {len(text)} 字。\n"
            "字数不同就没法沿用原框了。要整页重排（文字+框）吗？")
        if ans == QMessageBox.Yes:
            self.redo_ocr()

    @staticmethod
    def _box_path(pid):
        from ..config import DATA_DIR
        return DATA_DIR / "box_review" / f"{pid}.json"

    def _is_confirmed(self, pid):
        try:
            return json.loads(self._box_path(pid).read_text(encoding="utf-8")).get("confirmed") is True
        except (OSError, ValueError):
            return False

    def _box_controls(self):
        checked = self._is_confirmed(self.cur_page["id"])
        self._training_confirmed = checked
        self.confirm_boxes.setText("取消字框确认" if checked else "确认字框")
        label = "YOLO" if self.cur_page["engine"] == "YOLO" else ""
        if checked:
            label = "已确认"
        self.box_source.setText(label)
        self.pair_btn.setVisible(bool(self.chars or self.orphans))
        self.pair_btn.setEnabled(not checked and not self.cur_page["boxes_locked"])
        self.box_source.setToolTip("绿色已配字，橙色待识别，紫色为多余框。点击紫框可直接补字或删除。")

    def merge_word_box(self, idx):
        if not self.cur_page or self._boxes_locked_hint() or not 0 <= idx < len(self.chars):
            return
        if self.dirty:
            selected = self.chars[idx]
            self.save_now()
            if idx >= len(self.chars) or self.chars[idx] != selected:
                self.status.setText("字框已更新，请重新选择")
                return
        span = box_layout.word_span(self.chars, idx)
        if not span:
            return
        group = self.chars[slice(*span)]
        word = "".join(c["t"] for c in group)
        default = len(group) if len(box_layout.boxes_of(group, [])) == len(group) else 1
        count, ok = QInputDialog.getInt(self, "整词一框",
            f"「{word}」在图中实际占几个框？\n已有整词框选 1，逐字母框选 {len(group)}。"
            "\n若少于字母数，合并后会按位置重新配字。", default, 1, len(group))
        if not ok:
            return
        try:
            chars, spare = box_layout.merge_word(self.chars, self.orphans, idx, count)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self._apply_numbering(chars, spare)
        self.status.setText(f"「{word}」已合为一框。Ctrl+Z 可撤销。")

    def split_letter_box(self, idx):
        if not self.cur_page or self._boxes_locked_hint() or not 0 <= idx < len(self.chars):
            return
        if self.dirty:
            selected = self.chars[idx]
            self.save_now()
            if idx >= len(self.chars) or self.chars[idx] != selected:
                self.status.setText("字框已更新，请重新选择要拆分的框")
                return
        c = self.chars[idx]
        word = c["t"]
        if not re.fullmatch(r"[a-zA-Z]{2,}", word):
            nearby = "".join(a["t"] for a in self.chars[max(0,idx-10):idx+11])
            words = re.findall(r"[a-zA-Z]{2,}", nearby)
            word = words[0] if words else ""
        count, ok = QInputDialog.getInt(self, "按字母拆框",
            "字母数量（拆分后按位置重新编号，正文不变）", len(word) or 2, 2, 64)
        if not ok:
            return
        path = pipeline.page_image_path(self.cur_page["id"])
        gray = None
        try:
            if path.is_file():
                gray = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        except (OSError, cv2.error):
            pass  # 没有可用图像时按宽度等分
        try:
            chars, spare = box_layout.split_letters(self.chars, self.orphans, idx, count, gray)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self._apply_numbering(chars, spare)

    def pair_in_order(self):
        if not self.cur_page or self._boxes_locked_hint():
            return
        if self.dirty:
            self.save_now()
        try:
            chars, spare = box_layout.renumber(self.chars, self.orphans)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self._apply_numbering(chars, spare)

    def _apply_numbering(self, chars, spare):
        self._snapshot()
        self.chars, self.orphans = chars, spare
        self.image.locked = None
        self.image.refresh_extras(spare)
        self.refresh_view()
        self.save_now()
        n = len(box_layout.boxes_of(chars, spare))
        extra = sum(bool(o.get("yolo_extra")) for o in spare)
        missing = sum(bool(c.get("yolo_missing")) for c in chars)
        self.status.setText(f"已按位置编号 {n} 个框，配字 {n-extra}，多余 {extra}，缺框 {missing}。Ctrl+Z 可撤销。")

    def extra_menu(self, oi):
        if not self.cur_page or self._boxes_locked_hint():
            return
        class ExtraMenu(QMenu):
            def event(self, event):
                if event.type() == QEvent.ShortcutOverride and event.key() == Qt.Key_Delete:
                    event.accept()
                    return True
                return super().event(event)

            def keyPressEvent(self, event):
                if event.key() == Qt.Key_Delete and not event.modifiers():
                    self.deleted = True
                    self.close()
                else:
                    super().keyPressEvent(event)

        menu = ExtraMenu(self)
        menu.deleted = False
        menu.addAction(self.act_draw)
        menu.addSeparator()
        add = menu.addAction("补一个字…")
        pending = menu.addAction("△ 待识别")
        for act in (add, pending):
            act.setEnabled(not self.cur_page["text_locked"])
        delete = menu.addAction("删除这个多余框\tDel")
        choice = menu.exec(QCursor.pos())
        menu.deleteLater()
        if choice is delete or menu.deleted:
            self.resolve_extra(oi, "")
        elif choice is pending:
            self.resolve_extra(oi, "△")
        elif choice is add:
            t, ok = QInputDialog.getText(self, "补一个字", "输入一个字或英文单词，认不清可填 △")
            if ok and t.strip():
                self.resolve_extra(oi, t.strip())

    def resolve_extra(self, oi, text):
        if text and len(text) > 1 and not re.fullmatch("[A-Za-z]+", text):
            self.status.setText("请输入单个字或一个英文单词")
            return
        if self._boxes_locked_hint() or (text and self._text_locked_hint()):
            return
        if not (0 <= oi < len(self.orphans)):
            return
        original = self.orphans[oi]
        if self.dirty:
            self.save_now()
        if original not in self.orphans:
            self.status.setText("正文已更新，请重新选择多余框")
            return
        oi = self.orphans.index(original)
        if not original.get("yolo_extra"):
            return
        self._snapshot()
        c = self.orphans.pop(oi)
        idx = None
        if text:
            c.pop("yolo_extra")
            idx = len(self.chars)
            line = self.chars[-1].get("line", 0) if idx else 0
            c.update(t=text, line=line, st="unknown" if text == "△" else "fixed")
            self.chars.append(c)
            db.add_edit(self.cur_page["id"], idx, "add_box", "", text)
        self.image.refresh_extras(self.orphans)
        self.refresh_view(select=idx)
        self.save_now()
        self.status.setText("已补字" if text else "已删除多余框，Ctrl+Z 可撤销")

    def _sync_main_boxes(self):
        pid = self.cur_page["id"]
        path = self._box_path(pid)
        image = pipeline.page_image_path(pid)
        boxes = box_layout.boxes_of(self.chars, self.orphans)
        if path.exists():
            old = review.load(path, image)
            if old["confirmed"] or box_layout.same_geometry(old["boxes"], boxes):
                return
        review.save(path, review.draft(image, boxes, "main"))

    def confirm_main_boxes(self):
        if not self.cur_page:
            return
        if self.dirty:
            self.save_now()
        pid = self.cur_page["id"]
        image = pipeline.page_image_path(pid)
        path = self._box_path(pid)
        try:
            if self._training_confirmed:
                record = review.load(path, image)
                record["confirmed"] = False
            else:
                boxes = box_layout.boxes_of(self.chars, self.orphans)
                review.validate(boxes, self.image._pic_rect.width(), self.image._pic_rect.height())
                if QMessageBox.question(self, "确认字框",
                        f"已检查第 {self.cur_page['page_no']} 页的 {len(boxes)} 个框（含紫色未配字框）？\n"
                        "将以主图上的框更新本页训练标注并锁定。不会立即训练。",
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                    return
                record = review.draft(image, boxes, "main")
                record["confirmed"] = True
            review.replace_with_backup(path, record)
            self._box_controls()
            self._apply_locks(self.cur_page)
            self._update_lock_label()
            self.status.setText("已确认。可继续校下一页，或点击「训练 YOLO」。" if record["confirmed"]
                                else "已退出训练集，可以继续修改字框")
        except Exception as exc:
            QMessageBox.warning(self, "无法更新训练标注", str(exc))

    def _use_detection(self, pid, record):
        page = db.load_page(pid)
        if page["boxes_locked"]:
            raise ValueError("本页已锁定字框")
        from PIL import Image
        with Image.open(pipeline.page_image_path(pid)) as im:
            review.validate(record["boxes"], *im.size)
        chars, spare = box_layout.place(page["chars"], page["orphans"], record["boxes"])
        if self.cur_page["id"] == pid:
            self._snapshot()
        db.save_page(pid, chars=chars, orphans=spare, engine="YOLO")
        if self.cur_page["id"] == pid:
            self._box_visibility_chosen = False
            self.load_page(pid)

    def choose_box_model(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择可信的单类字框模型", "", "YOLO (*.pt)")
        if path:
            db.set_setting("char_model", path)
            self.status.setText(f"新草稿将使用 {Path(path).name}，已有草稿不变")
        return path

    def train_boxes(self):
        from .training import train_book
        if self.cur_page:
            train_book(self, self.cur_page["book_id"])
        else:
            self.status.setText("请先点选要训练的日记页")

    def _detect_boxes(self, pid):
        from .. import chardet
        path = self._box_path(pid)
        model = db.get_setting("char_model", "") or str(path.parent / "pilot.pt")
        if not Path(model).is_file():
            model = self.choose_box_model()
        if not model:
            return None
        image = pipeline.page_image_path(pid)
        self.status.setText("正在本地检测字框…")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            boxes = chardet.detect(image, model, conf=.30)
        finally:
            QApplication.restoreOverrideCursor()
        if not boxes:
            raise ValueError("模型未检测到字框，未修改本页")
        from PIL import Image
        with Image.open(image) as im:
            review.validate(boxes, *im.size)
        return review.draft(image, boxes, "YOLO")

    def pick_char_model(self) -> None:
        from .box_review import BoxReview
        if not self.cur_page:
            self.status.setText("请先在左栏点选一页")
            return
        if self.dirty:
            self.save_now()
        pid = self.cur_page["id"]
        path = self._box_path(pid)
        folder = path.parent
        try:
            if not path.exists():
                if self._boxes_locked_hint():
                    return
                record = self._detect_boxes(pid)
                if not record:
                    return
                review.save(path, record)
            elif self.cur_page["engine"] == "YOLO" and not self._training_confirmed:
                self._sync_main_boxes()
            pages = [(p["page_no"], p["id"], pipeline.page_image_path(p["id"]))
                     for p in db.pages_of(self.cur_page["book_id"]) if self._box_path(p["id"]).exists()]
            start = next(i for i, item in enumerate(pages) if item[1] == pid)
            dlg = BoxReview(folder, pages, self, start=start)
            try:
                apply = dlg.exec() == QDialog.Accepted
                changed = set(dlg.changed)
                target = dlg.index
            finally:
                dlg.guard.unlock()
                dlg.deleteLater()
            if apply:
                changed.add(target)
            backed_up = False
            for i in sorted(changed):
                number, key, image = pages[i]
                page = db.load_page(key)
                if page["boxes_locked"]:
                    continue
                record = review.load(self._box_path(key), image)
                current = box_layout.boxes_of(page["chars"], page["orphans"])
                if box_layout.same_geometry(current, record["boxes"]):
                    continue
                if page["engine"] != "YOLO":
                    if not (apply and i == target and record["confirmed"]):
                        continue
                    if QMessageBox.question(self, "应用字框",
                            f"将替换第 {number} 页字框，按阅读顺序尝试配字。文字和分行保留，可能错配，继续吗？",
                            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                        continue
                if not backed_up:
                    db.backup_db("pre-yolo")
                    backed_up = True
                self._use_detection(key, record)
            self._box_controls()
            self._apply_locks(self.cur_page)
            self._update_lock_label()
            self.status.setText("校框已保存，正文未改动")
        except Exception as exc:
            QMessageBox.warning(self, "校框未完成", str(exc))

    def request_detection(self):
        if not self.cur_page or self._boxes_locked_hint():
            return
        if QMessageBox.question(self, "YOLO 字框检测",
                "重新检测将替换本页现有字框，保留正文和分行。检测前将自动备份。继续吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.redo_yolo()

    def redo_yolo(self):
        if not self.cur_page or self._boxes_locked_hint():
            return
        if self.dirty:
            self.save_now()
        pid = self.cur_page["id"]
        path = self._box_path(pid)
        try:
            page = db.load_page(pid)
            record = self._detect_boxes(pid)
            if record is None:
                return
            if db.load_page(pid) != page or self._is_confirmed(pid):
                raise ValueError("页面已变化或已确认，请重新加载")
            db.backup_db("pre-yolo")
            review.replace_with_backup(path, record)
            self._use_detection(pid, record)
            self.status.setText(f"YOLO 检出 {len(record['boxes'])} 框，已按顺序配字，请核对。")
        except Exception as exc:
            QMessageBox.warning(self, "重跑失败", str(exc))

    def redo_boxes_only(self) -> None:
        if not self.cur_page or self._boxes_locked_hint():
            return
        if QMessageBox.question(self, "按行重排字框", "将按文字行重新分配本页字框，覆盖手动调整。继续吗？",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.save_now()
        groups: dict[int, list[str]] = {}
        for c in self.chars:
            groups.setdefault(int(c.get("line", 0)), []).append(c["t"])
        lines = ["".join(v) for _, v in sorted(groups.items())]
        lines = [t for t in lines if t.strip()]
        if not lines:
            return
        try:
            db.backup_db("pre-rebox")
            pipeline.relayout(self.cur_page["id"], lines)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "失败", str(e))
            return
        self.load_page(self.cur_page["id"])
        self.status.setText("字框已按现有文字重排")

    def redo_ocr(self) -> None:
        if self.cur_page and self.cur_page.get("text_locked"):
            self.status.setText("这一页的文字已锁定，重跑 OCR 会覆盖它；先在「页面」里解锁")
            return
        if self._boxes_locked_hint():
            return
        if not self.cur_page:
            return
        box = QMessageBox(self)
        box.setWindowTitle("重跑 OCR")
        box.setText("这次识别会给出一套新的行结构和字框。\n文字要不要一起覆盖？")
        b_chars = box.addButton("文字也覆盖", QMessageBox.AcceptRole)
        b_box = box.addButton("只重建框（Azure 几何）", QMessageBox.ActionRole)
        b_raw = box.addButton("只重建框（按行均分）", QMessageBox.ActionRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.setInformativeText(
            "Azure 几何：框贴着笔迹走，最准，但偶尔会有整行错位。\n"
            "按行均分：老办法，行内等分，稳定但框是长条。\n"
            "两者都只动框，文字一个字不改。")
        box.exec()
        btn = box.clickedButton()
        if btn is None or btn not in (b_chars, b_box, b_raw):
            return
        self.save_now()
        db.backup_db("pre-redo-ocr")
        try:
            pipeline.redo_ocr(self.cur_page["id"],
                              layout_only=(btn is not b_chars),
                              layout_engine=("split" if btn is b_raw else "azure"))
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "失败", str(e))
            return
        self.load_page(self.cur_page["id"])

    # ---------------- library ----------------
    def search_lib(self) -> None:
        ch = self.lib_search.text().strip()
        if not ch:
            return
        self.lib_dock.show()
        rows = db.search_chars(ch, 300)
        self.lib_list.clear()
        for r in rows:
            p = Path(r["crop_path"])
            if not p.exists():
                continue
            it = QListWidgetItem(QIcon(str(p)), ch)
            it.setToolTip(f"{ch} · {Path(r['crop_path']).name}")
            it.setData(Qt.UserRole, (r["page_id"], r["char_idx"]))
            self.lib_list.addItem(it)
        self.status.setText(f"字库中“{ch}”共 {len(rows)} 张")

    def add_current_to_lib(self) -> None:
        idx = self.image.current
        if idx < 0 or not self.cur_page:
            return
        c = self.chars[idx]
        out = CROP_DIR / c["t"] / f"{self.cur_page['id']}_{idx}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        path = pipeline.crop_char(str(pipeline.page_image_path(self.cur_page["id"])), c, str(out))
        if path:
            db.add_char_image(c["t"], path, self.cur_page["id"], idx, source="manual")
            self.status.setText(f"“{c['t']}”已入库")

    # ---------------- 全局检索 / 帮助 ----------------
    def global_search(self) -> None:
        kw, ok = QInputDialog.getText(self, "全局检索", "关键词（文字或日期，例如“成绩”“2023.01”）：")
        kw = (kw or "").strip()
        if not ok or not kw:
            return
        hits: list[tuple[str, str]] = []
        for b in db.books():
            for p in db.pages_of(b["id"]):
                page = db.load_page(p["id"])
                if not page:
                    continue
                t, _, _ = build_text(page["chars"])
                date = p["date"] or ""
                if kw in t or kw in date:
                    i = t.find(kw)
                    snip = t[max(0, i - 12): i + 30].replace("\n", " ") if i >= 0 else t[:40].replace("\n", " ")
                    hits.append((p["id"], f"{date or '第 %d 页' % p['page_no']}   {snip}"))
        if not hits:
            QMessageBox.information(self, "没有结果", f"没有找到“{kw}”。")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"“{kw}” · {len(hits)} 处")
        dlg.resize(760, 460)
        lay = QVBoxLayout(dlg)
        lst = QListWidget()
        for pid, label in hits:
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, pid)
            lst.addItem(it)
        lst.itemDoubleClicked.connect(lambda it: (self.jump_to(it.data(Qt.UserRole)), dlg.accept()))
        lay.addWidget(lst)
        dlg.exec()

    def show_about(self) -> None:
        import sys

        from PySide6 import __version__ as qt_ver

        from .. import config

        qwen = config.qwen_cfg()
        lines = [
            f"Foxy-OCR {config.VERSION} — 日记手写校对工具",
            f"数据目录：{config.DATA_DIR}",
            f"识别模型：{qwen.get('model') or '（没配）'}",
            f"Azure 行框：{'开' if db.get_setting('azure_boxes', '1') == '1' else '关'}",
            f"Python {sys.version.split()[0]} / Qt {qt_ver}",
        ]
        QMessageBox.information(self, "关于", "\n".join(lines))

    def set_box_bound(self, on: bool) -> None:
        self.box_bound = bool(on)
        db.set_setting("box_char_bound", "1" if on else "0")
        self.status.setText("已开启框字联动，删除字框时将同时删除文字" if on
                            else "已关闭框字联动，删除字框时保留文字")

    def del_key(self) -> None:
        if self._boxes_locked_hint():
            return
        if self.text.hasFocus():
            # 焦点在右边文本框时，Del 交给 QTextEdit 删字；这里绝不能顺手把框也删了
            self.status.setText("Del 在文本框里是删字；要删框请先点一下左边的框")
            return
        """Del：编辑截取里删掉所有选中的框，平时只删当前框——都不动右边文字。"""
        if self.box_bound and self._text_locked_hint():
            return
        if self.image.multi_mode and self.image.multi_indices():
            n = self.drop_multi()
            self.status.setText(f"删掉 {n} 个框" + ("（文字一起删了）" if self.box_bound else "，文字没动"))
            return
        if self.box_bound:
            self.drop_char(self.current_idx())
        else:
            self.drop_box_keep_text(self.current_idx())

    def toggle_multi_mode(self, on: bool) -> None:
        """编辑截取：显示所有框，可框选多个一起删/切分。"""
        if on:
            self.exit_tool(self.act_multi)
            self.act_boxes.setChecked(True)
        self.image.set_multi_mode(on)
        self.status.setText("已开启多选" if on else "已退出多选")
        self.update_mode_bar()

    def drop_multi(self, keep_text=False) -> int:
        bound = self.box_bound and not keep_text
        if self._boxes_locked_hint() or (bound and self._text_locked_hint()):
            return 0
        idxs = self.image.multi_indices()
        if not idxs:
            return 0
        self._snapshot()
        for i in reversed(idxs):
            c = self.chars[i]
            if bound:
                self.chars.pop(i)
                db.add_edit(self.cur_page["id"], i, "del_char", c["t"], "")
            else:
                c.update(before_drop=c.get("st", "ok"), st="nobox", x1=c["x0"], y1=c["y0"])
                db.add_edit(self.cur_page["id"], i, "drop_box", "", "")
        self.refresh_view()
        self.image.multi.clear()
        self.image.set_multi_mode(True)
        return len(idxs)

    def split_multi(self) -> None:
        if self._text_locked_hint() or self._boxes_locked_hint():
            return
        idxs = self.image.multi_indices()
        if not idxs:
            QMessageBox.information(self, "切分", "请先使用「多选」选择需要拆分的字框。")
            return
        n, ok = QInputDialog.getInt(self, "切分", "把这个框切成几个？", 2, 2, 12)
        if not ok:
            return
        if any(self.chars[i]["x1"] - self.chars[i]["x0"] < 3 * n for i in idxs):
            self.status.setText("选中框太窄，无法切分。请减少份数或先拉宽选框。")
            return
        self._snapshot()
        for i in reversed(idxs):
            self._split_one(i, n)
        self.image.multi.clear()
        self.image.set_multi_mode(True)
        self.refresh_view()
        self.status.setText(f"已切分 {len(idxs)} 个框，每框 {n} 份；右侧多出来的字是 △，需要你填")

    def _split_one(self, idx: int, n: int) -> None:
        if self._text_locked_hint() or self._boxes_locked_hint():
            return
        c = self.chars[idx]
        x0, x1 = c["x0"], c["x1"]
        if x1 - x0 < 3 * n:
            return
        w = (x1 - x0) // n
        parts = []
        for k in range(n):
            d = dict(c)
            d["x0"] = x0 + k * w
            d["x1"] = (x0 + (k + 1) * w) if k < n - 1 else x1
            if k:
                d["t"] = "△"
                d["st"] = "unknown"
                d.pop("orig", None)
                d.pop("punct", None)
            parts.append(d)
        self.chars[idx:idx + 1] = parts

    def _library_resolved(self, change, undo):
        pid, idx = change["pid"], change["idx"]
        # 旧快照中的同一待识别字也同步更新，避免撤销拖框时把正文改回 △。
        if undo:
            for slot, previous in change.get("history", []):
                slot.clear()
                slot.update(previous)
        else:
            change["history"] = []
            before = change["before"]
            current = db.load_page(pid)["chars"]
            for page_id, chars, _, _ in self._undo + self._redo:
                if page_id != pid or len(chars) != len(current):
                    continue
                slot = chars[idx]
                if (slot["t"], slot.get("st")) == (before["t"], before.get("st")):
                    change["history"].append((slot, dict(slot)))
                    slot.update(t=change["text"], st="fixed", orig=current[idx]["orig"])
        if self.cur_page and self.cur_page["id"] == pid:
            self.cur_page = db.load_page(pid)
            self.chars = self.cur_page["chars"]
            self._resync_text()
            self.image.set_chars(self.chars)
            self._update_page_stats()
            self._update_page_label()
        self.refresh_pending()

    def show_library_window(self) -> None:
        """字库是独立窗口：按拼音排序、能删、双击跳回原页。"""
        from .library import LibraryDialog

        if self.dirty:
            self.save_now()
        dlg = LibraryDialog(self)
        dlg.on_jump = lambda pid, idx: self.jump_to(pid, idx)
        dlg.on_resolved = self._library_resolved
        dlg.exec()

    def save_current_char_confirm(self, idx: int) -> None:
        """入库前问一句：误点一次就会往字库里塞一张废图。"""
        if not (0 <= idx < len(self.chars)):
            return
        ch = self.chars[idx].get("t") or "▢"
        if QMessageBox.question(self, "入库", f"把「{ch}」这张图存进字库？") != QMessageBox.Yes:
            return
        self.image.select(idx)
        self.save_current_char()

    def show_help(self) -> None:
        from .help import HelpDialog
        HelpDialog(self).exec()

# ---------------- helpers ----------------

def natural_key(p: Path):
    """按文件名里的数字排序：18002 排在 18010 前面。"""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.stem)]


def safe_name(ch: str) -> str:
    """把字变成可用的目录名（Windows 不允许 \\ / : * ? " < > |）。"""
    bad = '\\/:*?"<>|'
    t = "".join("_" if c in bad else c for c in ch)
    t = t.strip().strip(".")
    return t or "空"


def run() -> int:
    import sys
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    return app.exec()
