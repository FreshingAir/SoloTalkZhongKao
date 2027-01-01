# -*- coding: utf-8 -*-
"""主窗口：堆叠各页面，处理页面切换、关闭确认、拖放导入与更新提示。"""

import os

from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PyQt5.QtGui import *

from ..config import APP_VERSION
from ..models import SoloPackage
from ..paths import resolve_resource_file
from ..settings import load_settings, save_settings
from ..updater import UpdateChecker
from .drop_overlay import DropHintOverlay
from .editor import EditorPage
from .history_page import HistoryPage
from .home_page import HomePage
from .more_page import MorePage
from .practice import PracticePage
from .theme import (ACCENT_DEEP, BG_BOT, BG_TOP, BD, ICON_INFO, ICON_OK, ICON_WARN,
                    IS_ANDROID, SETTINGS_FONT_KEY, SUB, TEXT, FluentMessageDialog,
                    bind_font, notify, secondary_button, set_ui_font_choice, svg_pixmap)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"SoloTalk 中考版 {APP_VERSION} — 单机版听说模考编辑器")
        # 电脑版固定 1024×720；手机竖屏最小 320×560（布局会自适应收缩）
        if IS_ANDROID:
            self.setMinimumSize(320, 560)
        else:
            self.setMinimumSize(1024, 700)

        _icon_path = resolve_resource_file("icon.ico")
        if _icon_path:
            self.setWindowIcon(QIcon(_icon_path))

        self.current_package = SoloPackage()
        self.current_session = None
        self.settings = load_settings()

        # 用户上次选的界面字体（缺失时保持默认回退字体）
        _font_choice = self.settings.get(SETTINGS_FONT_KEY)
        if _font_choice:
            set_ui_font_choice(_font_choice)

        self.central = QStackedWidget()
        self.setCentralWidget(self.central)

        self.home_page = HomePage(self)
        self.editor_page = EditorPage(self)
        self.practice_page = PracticePage(self)
        self.history_page = HistoryPage(self)
        self.more_page = MorePage(self)

        self.central.addWidget(self.home_page)
        self.central.addWidget(self.editor_page)
        self.central.addWidget(self.practice_page)
        self.central.addWidget(self.history_page)
        self.central.addWidget(self.more_page)
        self.central.setCurrentWidget(self.home_page)

        # 拖入 .solo / .zip：整窗给「松开即可添加」的动画回应（见 DropHintOverlay）。
        self.setAcceptDrops(True)
        self._drop_overlay = DropHintOverlay(self)
        self._drop_overlay.setGeometry(self.rect())

        if not IS_ANDROID and self.settings.get("auto_check_update", True):
            QTimer.singleShot(1500, self._check_update)
        else:
            print("[UPDATE] 已按用户设置跳过启动自动检查更新")

        if IS_ANDROID:
            # 手机：占满屏幕（Android 上 Qt 窗口随系统全屏，无需再套 1024×720）
            scr = QApplication.primaryScreen()
            g = scr.availableGeometry() if scr is not None else None
            if g is not None and g.width() > 0 and g.height() > 0:
                self.resize(g.width(), g.height())
            else:
                self.resize(360, 760)
            self.showMaximized()
        else:
            self.resize(1024, 720)
            self.show()

    # ---------------- 拖入题目包（.solo / .zip） ----------------
    _DROP_EXTS = (".solo", ".zip")
    _DROP_OK_TITLE = "松开即可添加题目包"
    _DROP_BAD_TITLE = "这里只收题目包"
    _DROP_BAD_SUB = "只支持 .solo / .zip 题目包，其它文件请用「练习 → 选择题目包」打开"

    @classmethod
    def _dropped_packages(cls, mime):
        out = []
        if mime is None or not mime.hasUrls():
            return out
        for u in mime.urls():
            try:
                p = u.toLocalFile()
            except Exception:
                continue
            if p and p.lower().endswith(cls._DROP_EXTS) and os.path.isfile(p):
                out.append(os.path.abspath(p))
        return out

    def _drop_block_reason(self):
        try:
            if (self.central.currentWidget() is self.practice_page
                    and getattr(self.practice_page, "_exam_active", False)):
                return "正在练习 / 模考中，请先结束本次练习，再打开新的题目包。"
        except Exception:
            pass
        return ""

    def _drop_state(self, mime):
        pkgs = self._dropped_packages(mime)
        reason = self._drop_block_reason() if pkgs else ""
        if pkgs and not reason:
            name = os.path.basename(pkgs[0])
            if len(name) > 40:
                name = name[:39] + "…"
            more = f"（另有 {len(pkgs) - 1} 个未处理）" if len(pkgs) > 1 else ""
            sub = f"{name}{more}\n松手后可选择练习、模考、专项训练或编辑"
            return pkgs, True, (True, self._DROP_OK_TITLE, sub)
        if reason:
            return pkgs, False, (False, "先结束当前练习", reason)
        if mime is not None and mime.hasUrls():
            return [], False, (False, self._DROP_BAD_TITLE, self._DROP_BAD_SUB)
        return [], False, None

    def dragEnterEvent(self, event):
        pkgs, ok, hint = self._drop_state(event.mimeData())
        if hint is None:
            event.ignore()
            return
        self._drop_overlay.show_hint(*hint)
        if ok:
            event.acceptProposedAction()
        else:
            event.accept()
            event.setDropAction(Qt.IgnoreAction)

    def dragMoveEvent(self, event):
        pkgs, ok, hint = self._drop_state(event.mimeData())
        if hint is None:
            event.ignore()
            return
        self._drop_overlay.show_hint(*hint)
        if ok:
            event.acceptProposedAction()
        else:
            event.accept()
            event.setDropAction(Qt.IgnoreAction)

    def dragLeaveEvent(self, event):
        self._drop_overlay.hide_hint()
        event.accept()

    def dropEvent(self, event):
        pkgs, ok, hint = self._drop_state(event.mimeData())
        self._drop_overlay.hide_hint()
        if not ok:
            event.ignore()
            if hint is not None:
                FluentMessageDialog.warning(self, hint[1], hint[2].replace("\n", " "))
            return
        event.acceptProposedAction()
        path = pkgs[0]
        print(f"[DROP] 拖入题目包: {path}"
              + (f"（另有 {len(pkgs) - 1} 个未处理）" if len(pkgs) > 1 else ""))
        QTimer.singleShot(110, lambda p=path: self.open_package_from_path(p))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        ov = getattr(self, "_drop_overlay", None)
        if ov is not None:
            ov.setGeometry(self.rect())

    def open_package_from_path(self, path):
        """拖入 / 文件关联（双击 .solo）共用入口：四选一 → 分流。"""
        if not path or not os.path.isfile(path):
            FluentMessageDialog.warning(self, "打开失败", f"找不到题目包文件：\n{path}")
            return
        dlg = PackageOpenDialog(self, path)
        dlg.exec_()
        key = dlg.clicked_key
        if key == "practice":
            self.home_page.load_and_start("practice", path=path)
        elif key == "exam":
            self.home_page.load_and_start("exam", path=path)
        elif key == "special":
            self.home_page.load_and_start("special", path=path)
        elif key == "edit":
            self.go_to(self.editor_page)
            self.editor_page.open_package(path=path)
            # 编辑模式也预热 TTS（保存前就能试听；不阻塞编辑）
            try:
                self.practice_page.pkg = self.current_package
                self.practice_page.prefetch_package_tts(self.current_package)
            except Exception as e:
                print(f"[TTS-PREFETCH] 编辑模式预热失败: {e}")

    def set_ui_font(self, family):
        """切换界面字体（更多 → 个性化调用）：立即生效并记住选择。"""
        try:
            set_ui_font_choice(family)
        except Exception as e:
            print(f"[FONT] 切换失败: {e}")
            return False
        self.settings[SETTINGS_FONT_KEY] = family
        save_settings(self.settings)
        return True

    def go_to(self, page):
        """切换页面；离开练习页时确保停止播放中的音频。"""
        try:
            if page is not self.practice_page and self.central.currentWidget() is self.practice_page:
                self.practice_page._stop_video()
        except Exception:
            pass
        self.central.setCurrentWidget(page)

    def closeEvent(self, event):
        if self.central.currentWidget() == self.practice_page:
            if not self.practice_page.request_exit():
                event.ignore()
                return
        # 释放播放后端（mpv 需显式 stop + 置 None，否则进程退出可能卡住）
        try:
            self.practice_page.release_player()
        except Exception:
            pass
        # 详情页「原文回放」的独立 mpv 实例
        try:
            from .replay import replay_shutdown
            replay_shutdown()
        except Exception:
            pass
        # 退出收尾：停掉 mpv 子进程（主进程本身不加载 libmpv）
        try:
            from ..mpv_process import get_mpv_process
            get_mpv_process().release()
        except Exception:
            pass
        event.accept()

    def _check_update(self, manual=False):
        if getattr(self, "_updater", None) and self._updater.isRunning():
            if manual:
                self._updater_manual = True
            return
        self._updater_manual = bool(manual)
        self._updater = UpdateChecker()
        self._updater.update_available.connect(self.show_update_dialog)
        self._updater.no_update.connect(self._on_update_none)
        self._updater.check_failed.connect(self._on_update_failed)
        self._updater.start()

    def _on_update_none(self):
        """已是最新：仅手动检查时给反馈，启动自动检查保持静默。"""
        if not getattr(self, "_updater_manual", False):
            return
        self._updater_manual = False
        notify(self, "检查更新",
               f"当前已是最新版本 SoloTalk 中考版 {APP_VERSION}。",
               informative="发现新版本时会提示你前往发布页手动下载。",
               icon=ICON_OK)

    def _on_update_failed(self, message):
        """检查失败：仅手动检查时给反馈。"""
        if not getattr(self, "_updater_manual", False):
            return
        self._updater_manual = False
        notify(self, "检查更新失败", message or "无法获取更新信息",
               informative="请检查网络连接后重试。", icon=ICON_WARN)

    def show_update_dialog(self, info):
        self._updater_manual = False
        dlg = QDialog(self)
        dlg.setWindowTitle("发现新版本")
        dlg.setWindowFlags(dlg.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        dlg.setMinimumWidth(460)
        dlg.setObjectName("updateRoot")
        dlg.setStyleSheet(
            f"#updateRoot {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f" stop:0 {BG_TOP}, stop:1 {BG_BOT}); }}")
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        ic = QLabel()
        ic.setFixedSize(36, 36)
        ic.setAlignment(Qt.AlignCenter)
        ic.setPixmap(svg_pixmap(ICON_INFO, ACCENT_DEEP, 28))
        ic.setStyleSheet("background:#E8F6FF; border-radius:18px;")
        head.addWidget(ic, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(6)
        t = QLabel(f"发现新版本 SoloTalk 中考版 {info.get('version', '')}")
        bind_font(t, 16, medium=True)
        t.setStyleSheet(f"color:{TEXT};")
        s = QLabel("新版本已发布，可点「立即更新」自动下载安装，或前往发布页手动下载。")
        bind_font(s, 12)
        s.setStyleSheet(f"color:{SUB};")
        col.addWidget(t)
        col.addWidget(s)
        head.addLayout(col, 1)
        layout.addLayout(head)

        notes = info.get("notes", "")
        if notes:
            tb = QTextEdit(notes)
            tb.setReadOnly(True)
            tb.setMaximumHeight(190)
            bind_font(tb, 13)
            layout.addWidget(tb)

        def _go():
            url = info.get("url", "")
            if url:
                QDesktopServices.openUrl(QUrl(url))
            dlg.accept()

        def _auto_update():
            dlg.accept()
            self._start_update_download(info)

        box = QHBoxLayout()
        box.setSpacing(10)
        box.addStretch(1)
        box.addWidget(secondary_button("稍后提醒", dlg.reject, height=36))
        btn_open = QPushButton("前往下载")
        btn_open.setCursor(Qt.PointingHandCursor)
        btn_open.setFixedHeight(36)
        bind_font(btn_open, 13, medium=True)
        btn_open.setStyleSheet(
            f"QPushButton {{ background:#FFFFFF; border:1px solid {BD}; border-radius:9px;"
            f" padding:0 20px; color:{SUB}; }}"
            f"QPushButton:hover {{ background:#F4F9FD; }}")
        btn_open.clicked.connect(_go)
        box.addWidget(btn_open)
        if info.get("setup_url"):
            btn_update = QPushButton("立即更新")
            btn_update.setCursor(Qt.PointingHandCursor)
            btn_update.setFixedHeight(36)
            bind_font(btn_update, 13, medium=True)
            btn_update.setStyleSheet(
                f"QPushButton {{ background:{ACCENT_DEEP}; border:none; border-radius:9px;"
                f" padding:0 20px; color:#FFFFFF; font-weight:bold; }}"
                f"QPushButton:hover {{ background:#66CCFF; }}")
            btn_update.clicked.connect(_auto_update)
            box.addWidget(btn_update)
        layout.addLayout(box)
        dlg.exec_()

    # ---------------- 一键自动更新 ----------------
    def _start_update_download(self, info):
        """自动更新：多源测速 → 下载（带进度、断点续传）→ 校验 sha256 → 打开安装程序。"""
        from ..updater import UpdateDownloader, update_urls, update_pkg_path, local_pkg_ready

        ready = local_pkg_ready(info)
        if ready:
            if FluentMessageDialog.question(
                    self, "更新包已就绪", f"本地已有 {info.get('version', '')} 安装包，是否直接打开安装？",
                    buttons=(("是", "primary", "yes"), ("否", "secondary", "no")),
                    default="yes") == "yes":
                self._launch_installer(ready)
                return
        setup_url = info.get("setup_url", "")
        if not setup_url:
            FluentMessageDialog.information(self, "无法自动更新", "未提供安装包下载地址，请前往发布页手动下载。")
            return
        path = update_pkg_path(setup_url, info.get("version", ""))
        self._update_progress_dlg = QDialog(self)
        d = self._update_progress_dlg
        d.setWindowTitle("正在下载更新")
        d.setMinimumWidth(460)
        d.setWindowFlags(d.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        d.setObjectName("updRoot")
        d.setStyleSheet(
            f"#updRoot {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f" stop:0 {BG_TOP}, stop:1 {BG_BOT}); }}")
        v = QVBoxLayout(d)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(10)
        t = QLabel(f"正在下载 SoloTalk 中考版 {info.get('version', '')} 更新包…")
        bind_font(t, 14, medium=True)
        v.addWidget(t)
        prog = QProgressBar()
        prog.setRange(0, 100)
        prog.setValue(0)
        v.addWidget(prog)
        lb = QLabel("正在测速选择最快的下载源…")
        bind_font(lb, 12)
        lb.setStyleSheet(f"color:{SUB};")
        v.addWidget(lb)
        row = QHBoxLayout()
        row.addStretch(1)
        btn_cancel = QPushButton("取消")
        btn_cancel.setCursor(Qt.PointingHandCursor)
        btn_cancel.setFixedHeight(34)
        bind_font(btn_cancel, 13)
        btn_cancel.setStyleSheet(
            f"QPushButton {{ background:#FFFFFF; border:1px solid {BD};"
            f" border-radius:8px; padding:0 18px; color:{SUB}; }}"
            f"QPushButton:hover {{ background:#F4F9FD; }}")
        row.addWidget(btn_cancel)
        v.addLayout(row)

        downloader = UpdateDownloader(setup_url, path, info.get("setup_size", 0),
                                      info.get("setup_sha256", ""))
        self._update_downloader = downloader

        def _on_prog(done, total):
            if total and total > 0:
                prog.setValue(int(done / total * 100))
                lb.setText(f"{done / 1024 / 1024:.1f} MB / {total / 1024 / 1024:.1f} MB")
            else:
                lb.setText(f"{done / 1024 / 1024:.1f} MB")

        def _on_done(p):
            d.accept()
            self._launch_installer(p)

        def _on_fail(msg):
            d.reject()
            FluentMessageDialog.critical(self, "更新下载失败", f"下载更新包失败：\n{msg}\n\n可前往发布页手动下载。")

        downloader.updated.connect(_on_prog)
        downloader.downloaded.connect(_on_done)
        downloader.failed.connect(_on_fail)
        btn_cancel.clicked.connect(downloader.cancel)
        downloader.start()
        d.exec_()

    def _launch_installer(self, setup_path):
        """唤起安装程序（程序退出后由它接管安装），随后关闭主窗口。"""
        if not setup_path or not os.path.isfile(setup_path):
            FluentMessageDialog.warning(self, "安装包不存在", "找不到已下载的安装包，请重新更新。")
            return
        if FluentMessageDialog.question(
                self, "安装更新", "更新包已下载完成，点击「立即安装」后将退出本程序并打开安装向导。",
                buttons=(("立即安装", "primary", "yes"), ("稍后", "secondary", "no")),
                default="yes") != "yes":
            return
        try:
            QProcess.startDetached(setup_path, [])
        except Exception as e:
            FluentMessageDialog.warning(self, "无法启动安装程序", str(e))
            return
        self.close()
