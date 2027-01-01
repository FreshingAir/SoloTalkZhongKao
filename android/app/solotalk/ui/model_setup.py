# -*- coding: utf-8 -*-
"""组件下载/安装对话框（ModelSetupDialog）+ 后台下载线程（ModelSetupWorker）。

三个组件来自不同服务器（vosk=alphacephei / bge=hf-mirror / mpv=SourceForge-GitHub），
各自限速互不干扰，所以并行下更快：每组件一个线程。
"""

import os
import shutil
import threading
import time

from PyQt5.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton,
                             QProgressBar, QStackedWidget, QVBoxLayout, QWidget,
                             QApplication)
from PyQt5.QtCore import Qt, QObject, QThread, QTimer, pyqtSignal, QUrl, QEvent
from PyQt5.QtGui import QIcon, QDesktopServices

from ..config import APP_VERSION  # noqa: F401  (保证包初始化顺序)
from ..models_mgr import (COMPONENT_META, COMPONENT_ORDER, _LAST_SOURCE,
                          component_dir, get_model_root, install_component,
                          refresh_runtime_paths, _human_size)
from ..paths import resolve_resource_file
from .theme import (ACCENT, ACCENT_DEEP, ACCENT_SOFT, BG_BOT, BG_TOP, BD, CARD,
                    ICON_DOWNLOAD, ICON_OK, ICON_PKG, FluentMessageDialog,
                    MUTED, SUB, TEXT, bind_font, svg_pixmap, ui_font)

_COMPONENT_SRC_TOKEN = {"mpv": "libmpv", "vosk": "Vosk", "bge": "BGE"}


class ModelStatusChip(QFrame):
    """右上角常驻的「模型就绪」小条：Vosk / BGE 到底装没装好，一眼看见。

    点击跳转「更多 → 模型检查」（可重下 / 改路径）。
    """

    _LABEL = {"vosk": "Vosk", "bge": "BGE"}
    OK_C, WAIT_C, BAD_C = "#1E8449", ACCENT_DEEP, "#C0392B"

    def __init__(self, host, main_window=None, floating=False):
        super().__init__(host)
        self.host = host
        self.mw = main_window
        self.floating = floating
        self._dl = {}
        self.setObjectName("mstChip")
        self.setStyleSheet(
            f"QFrame#mstChip {{ background:{CARD}; border:1px solid {BD};"
            f" border-radius:12px; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(0)
        self.lb = QLabel()
        self.lb.setTextFormat(Qt.RichText)
        self.lb.setStyleSheet("background:transparent;")
        bind_font(self.lb, 12)
        lay.addWidget(self.lb)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("点击打开「更多 → 模型检查」（可重新下载 / 更改存放路径）")
        self.refresh()
        if self.floating:
            host.installEventFilter(self)
            self._place()
            self.show()
            self.raise_()
        else:
            self.show()

    def _place(self):
        try:
            self.move(self.host.width() - self.width() - 18, 18)
            self.raise_()
        except Exception:
            pass

    def eventFilter(self, obj, e):
        if obj is self.host and e.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self._place()
        return False

    def mousePressEvent(self, e):
        try:
            if self.mw is not None:
                self.mw.central.setCurrentWidget(self.mw.more_page)
                self.mw.more_page.nav.setCurrentRow(1)     # 1 = 模型检查
        except Exception:
            pass
        super().mousePressEvent(e)

    def set_downloading(self, key, frac):
        self._dl[key] = max(0.0, min(1.0, float(frac)))
        self.refresh()

    def refresh(self):
        from .. import models_mgr as _mm
        parts = []
        for key in ("vosk", "bge"):
            try:
                ok = _mm.component_status(key)["ok"]
            except Exception:
                ok = False
            if ok:
                self._dl.pop(key, None)
                color, txt = self.OK_C, "就绪"
            elif key in self._dl:
                color, txt = self.WAIT_C, f"下载中 {int(self._dl[key] * 100)}%"
            else:
                color, txt = self.BAD_C, "未就绪"
            parts.append(f"{self._LABEL[key]} <span style='color:{color}'>{txt}</span>")
        self.lb.setText("模型 " + " · ".join(parts))
        self.adjustSize()
        self._place()


class BackgroundComponentTask(QObject):
    """进软件后后台补下的组件（目前只有 BGE）：静默下载 + 右下角一条小提示。

    不弹模态框：用户已经进到软件里了，做题/编辑都不该被打断；只在右下角给个
    「在下载 + 进度」，下完自己消失。失败也不吵，只提示去「更多 → 模型检查」重试。
    """

    def __init__(self, keys, window, chip=None):
        from ..models_mgr import COMPONENT_META
        super().__init__(window)
        self.keys = list(keys)
        self.win = window
        self.chip = chip
        self.host = window
        try:
            _cw = window.centralWidget() if hasattr(window, "centralWidget") else None
            if _cw is not None:
                self.host = _cw
        except Exception:
            pass
        self.card = QFrame(self.host)
        self.card.setObjectName("bgTaskCard")
        self.card.setStyleSheet(
            f"QFrame#bgTaskCard {{ background:{CARD}; border:1px solid {BD};"
            f" border-radius:10px; }}")
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(6)
        _names = "、".join(COMPONENT_META[k]["name"] for k in self.keys)
        self.lb = QLabel(f"{_names} 下载中…")
        bind_font(self.lb, 12)
        self.lb.setStyleSheet(f"color:{TEXT};")
        self.sub = QLabel("正在测速选源…")
        bind_font(self.sub, 11)
        self.sub.setStyleSheet(f"color:{MUTED};")
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        self.bar.setStyleSheet(
            f"QProgressBar {{ background:#E8EEF4; border:none; border-radius:2px; }}"
            f"QProgressBar::chunk {{ background:{ACCENT_DEEP}; border-radius:2px; }}")
        lay.addWidget(self.lb)
        lay.addWidget(self.sub)
        lay.addWidget(self.bar)
        self.card.setFixedWidth(286)
        self.card.adjustSize()
        window.installEventFilter(self)
        if self.host is not window:
            self.host.installEventFilter(self)
        self.stack = getattr(window, "central", None)
        self.home = getattr(window, "home_page", None)
        self._closed = False
        self._pending_hide = 0
        self._hide_started = False
        try:
            if isinstance(self.stack, QStackedWidget):
                self.stack.currentChanged.connect(self._sync_visibility)
        except Exception:
            pass
        self._place()
        self._sync_visibility()
        self.worker = ModelSetupWorker(self.keys, None)
        self.worker.sig_progress.connect(self._on_progress)
        self.worker.sig_done.connect(self._on_done)
        self.worker.start()
        print(f"[MODEL] 后台补下任务已启动：{self.keys}")

    def _place(self):
        try:
            _h = self.host
            self.card.move(_h.width() - self.card.width() - 18,
                           _h.height() - self.card.height() - 18)
            self.card.raise_()
        except Exception:
            pass

    def eventFilter(self, obj, e):
        if e.type() in (QEvent.Type.Resize, QEvent.Type.Show) and obj in (self.win, self.host):
            self._place()
        return False

    def _on_home(self):
        try:
            if isinstance(self.stack, QStackedWidget) and self.home is not None:
                return self.stack.currentWidget() is self.home
        except Exception:
            pass
        return True

    def _sync_visibility(self):
        if self._closed:
            self.card.hide()
            return
        try:
            vis = bool(self._on_home())
            self.card.setVisible(vis)
            if not vis:
                return
            self.card.raise_()
            self._place()
            if self._pending_hide and not self._hide_started:
                self._hide_started = True
                QTimer.singleShot(self._pending_hide, self._hide)
        except Exception:
            pass

    def _hide(self):
        self._closed = True
        try:
            self.card.hide()
        except Exception:
            pass

    def _on_progress(self, frac, text):
        try:
            self.bar.setValue(int(max(0.0, min(1.0, float(frac))) * 100))
            if text:
                self.sub.setText(text)
            if self.chip is not None:
                for i, k in enumerate(self.keys):
                    self.chip.set_downloading(k, frac)
        except Exception:
            pass

    def _on_done(self, results):
        ok_all = all(v[0] for v in (results or {}).values())
        if ok_all:
            self.lb.setText("组件下载完成")
            self.sub.setText("已安装，可离线使用")
            self.bar.setValue(100)
            self._pending_hide = 4000
            self._sync_visibility()
            if self._on_home():
                QTimer.singleShot(4000, self._hide)
        else:
            self.lb.setText("组件下载未完成")
            self.sub.setText("可到「更多 → 模型检查」重新下载")
            self._pending_hide = 8000
            self._sync_visibility()
            if self._on_home():
                QTimer.singleShot(8000, self._hide)
        if self.chip is not None:
            self.chip._dl.clear()
            self.chip.refresh()


def start_background_download(keys, window, chip=None):
    """启动后台组件补下任务（由 main.py 的 QTimer 调用，持有引用防 GC）。"""
    task = BackgroundComponentTask(keys, window, chip=chip)
    holder = getattr(window, "_bg_component_tasks", None)
    if holder is None:
        holder = []
        window._bg_component_tasks = holder
    holder.append(task)
    return task


class ModelSetupWorker(QThread):
    """后台下载并安装组件：进度/单项结果/总结果都通过信号回 UI 线程。"""

    sig_progress = pyqtSignal(float, str)     # 0~1 总进度, 说明文字
    sig_item = pyqtSignal(str, bool, str)     # key, 是否成功, 说明
    sig_done = pyqtSignal(dict)               # {key: (ok, msg)}

    def __init__(self, keys, parent=None, parallel=True):
        super().__init__(parent)
        self.keys = [k for k in COMPONENT_ORDER if k in keys]
        self.parallel = bool(parallel) and len(self.keys) > 1
        self._cancel = threading.Event()
        self._prog = {}
        self._lock = threading.Lock()
        self._results = {}

    def cancel(self):
        self._cancel.set()

    def _set_prog(self, key, done, total, label):
        with self._lock:
            self._prog[key] = (max(done, 0), total or 0, label or "")

    def _run_one(self, key):
        def _cb(done, total, label=""):
            self._set_prog(key, done, total, label)
        ok, msg = install_component(key, _cb, self._cancel)
        with self._lock:
            self._results[key] = (ok, msg)
        self.sig_item.emit(key, ok, msg)

    def _emit_progress(self):
        with self._lock:
            snap = dict(self._prog)
        n = max(len(self.keys), 1)
        frac, parts = 0.0, []
        for key in self.keys:
            done, total, label = snap.get(key, (0, 0, ""))
            frac += (min(1.0, done / float(total)) if total else 0.0) / n
            short = COMPONENT_META[key]["name"].split()[0]
            parts.append(f"{short} {_human_size(done)}/{_human_size(total)}" if total
                         else f"{short} {label or '准备中…'}")
        head = "并行下载：" if self.parallel else "下载："
        self.sig_progress.emit(min(1.0, max(0.0, frac)), head + " · ".join(parts))

    def run(self):
        if not self.parallel:
            key = self.keys[0]
            self.sig_item.emit(key, False, "准备中…")
            self._prog[key] = (0, 0, "准备中…")

            def _cb(done, total, label=""):
                self._set_prog(key, done, total, label)
                self._emit_progress()
            ok, msg = install_component(key, _cb, self._cancel)
            self._results[key] = (ok, msg)
            self.sig_item.emit(key, ok, msg)
            self.sig_done.emit(dict(self._results))
            return

        threads = []
        for key in self.keys:
            self._prog[key] = (0, 0, "准备中…")
            self.sig_item.emit(key, False, "准备中…")
            t = threading.Thread(target=self._run_one, args=(key,), daemon=True)
            threads.append(t)
            t.start()
        while True:
            self._emit_progress()
            if not any(t.is_alive() for t in threads):
                break
            if self._cancel.is_set() and all(not t.is_alive() for t in threads):
                break
            time.sleep(0.2)
        for t in threads:
            t.join()
        self._emit_progress()
        with self._lock:
            self.sig_done.emit(dict(self._results))


class ModelSetupDialog(QDialog):
    """下载/安装 vosk / bge / mpv 的对话框。

    first_run=True 时作为首次启动向导：自动开始下载，缺必需组件不允许跳过。
    """

    def __init__(self, keys, parent=None, first_run=False):
        super().__init__(parent)
        self.keys = [k for k in COMPONENT_ORDER if k in keys]
        self.first_run = first_run
        self.results = {}
        self.worker = None
        self._rows = {}
        self.setWindowTitle("SoloTalk 组件安装" if first_run else "下载组件")
        self.setModal(True)
        self.setWindowFlags((self.windowFlags() | Qt.WindowMinimizeButtonHint)
                            & ~Qt.WindowContextHelpButtonHint)
        _ico = resolve_resource_file("icon.ico")
        if _ico:
            self.setWindowIcon(QIcon(_ico))
        self.setMinimumWidth(600)
        self.setObjectName("mdRoot")
        self.setStyleSheet(
            f"#mdRoot {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f" stop:0 {BG_TOP}, stop:1 {BG_BOT}); }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 18)
        root.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(12)
        ic = QLabel()
        ic.setFixedSize(34, 34)
        ic.setAlignment(Qt.AlignCenter)
        ic.setPixmap(svg_pixmap(ICON_PKG, ACCENT_DEEP, 26))
        ic.setStyleSheet("background:transparent;")
        head.addWidget(ic, 0, Qt.AlignTop)
        hcol = QVBoxLayout()
        hcol.setSpacing(5)
        t = QLabel("首次使用，需要下载运行组件" if first_run else "下载运行组件")
        bind_font(t, 16, medium=True)
        t.setStyleSheet(f"color:{TEXT};")
        s = QLabel("以下组件不随安装包分发，下载一次即可离线使用；各组件并行下载，"
                   "进度可中断，下次启动会继续（已下载部分自动续传）。")
        bind_font(s, 12)
        s.setStyleSheet(f"color:{MUTED};")
        s.setWordWrap(True)
        hcol.addWidget(t)
        hcol.addWidget(s)
        head.addLayout(hcol, 1)
        self.lb_tip = QLabel("刚开始可能会慢，请耐心等待")
        bind_font(self.lb_tip, 12, medium=True)
        self.lb_tip.setStyleSheet(
            "background:#FFF7E8; border:1px solid #FFDDA6; border-radius:9px;"
            " padding:5px 10px; color:#B26A00;")
        self.lb_tip.setToolTip("首次下载要先测速选源、建连，前一会儿进度可能几乎不动，属正常现象")
        head.addWidget(self.lb_tip, 0, Qt.AlignTop | Qt.AlignRight)
        root.addLayout(head)

        _root = ""
        try:
            _root = get_model_root()
        except Exception:
            pass
        _free = ""
        try:
            _free = f"（剩余空间 {_human_size(shutil.disk_usage(_root or '.').free)}）"
        except Exception:
            pass
        lb_root = QLabel(f"下载到：{_root}  {_free}")
        bind_font(lb_root, 12)
        lb_root.setStyleSheet(f"color:{SUB};")
        lb_root.setWordWrap(True)
        root.addWidget(lb_root)

        self._src_txt = "下载源：待下载开始时自动测速择优"
        self.lb_src = QLabel(self._src_txt)
        bind_font(self.lb_src, 12)
        self.lb_src.setStyleSheet(f"color:{SUB};")
        self.lb_src.setWordWrap(True)
        root.addWidget(self.lb_src)

        for key in self.keys:
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(12, 8, 12, 8)
            rl.setSpacing(10)
            name = QLabel(COMPONENT_META[key]["name"])
            bind_font(name, 14)
            name.setStyleSheet(f"color:{TEXT};")
            size = QLabel(COMPONENT_META[key]["size_hint"])
            bind_font(size, 12)
            size.setStyleSheet(f"color:{MUTED};")
            state = QLabel("待下载")
            bind_font(state, 12)
            state.setStyleSheet(f"color:{SUB};")
            rl.addWidget(name, 1)
            rl.addWidget(size)
            rl.addWidget(state)
            row.setStyleSheet(
                f"background:{CARD}; border:1px solid {BD}; border-radius:10px;")
            self._rows[key] = state
            root.addWidget(row)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.bar.setStyleSheet(
            f"QProgressBar {{ background:#E8EEF4; border:none; border-radius:4px; }}"
            f"QProgressBar::chunk {{ background:{ACCENT_DEEP}; border-radius:4px; }}")
        root.addWidget(self.bar)

        self.lb_status = QLabel("准备就绪")
        bind_font(self.lb_status, 12)
        self.lb_status.setStyleSheet(f"color:{SUB};")
        self.lb_status.setWordWrap(True)
        self.lb_status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.lb_status)

        foot = QHBoxLayout()
        foot.setSpacing(10)
        foot.addStretch(1)
        self.btn_skip = QPushButton("以后再说")
        self.btn_start = QPushButton("开始下载")
        self.btn_cancel = QPushButton("取消下载")
        self.btn_manual = QPushButton("手动下载页")
        self.btn_close = QPushButton("完成")
        for b, kind in ((self.btn_skip, "secondary"), (self.btn_start, "primary"),
                        (self.btn_cancel, "secondary"), (self.btn_manual, "secondary"),
                        (self.btn_close, "primary")):
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(38)
            b.setMinimumWidth(104)
            bind_font(b, 13, medium=(kind == "primary"))
            b.setStyleSheet(FluentMessageDialog._btn_qss(kind))
        self.btn_cancel.setVisible(False)   # 只在下载进行中出现
        self.btn_manual.setVisible(False)   # 只在有失败项时出现
        self.btn_close.setVisible(False)    # 只在下载结束后出现
        self.btn_start.clicked.connect(self._start)
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_manual.clicked.connect(self._open_manual)
        self.btn_close.clicked.connect(self.accept)
        _req_missing = any(COMPONENT_META[k].get("required") for k in self.keys)
        self.btn_skip.setVisible(bool(first_run) and not _req_missing)
        self.btn_skip.clicked.connect(self.reject)
        foot.addWidget(self.btn_skip)
        foot.addWidget(self.btn_start)
        foot.addWidget(self.btn_cancel)
        foot.addWidget(self.btn_manual)
        foot.addWidget(self.btn_close)
        root.addLayout(foot)

        if first_run:
            QTimer.singleShot(300, self._start)

    # ---------- 下载流程 ----------
    def _refresh_source_line(self):
        parts = []
        for k in self.keys:
            hit = None
            for lb, (h, _u) in list(_LAST_SOURCE.items()):
                if lb.split(" ")[0] == _COMPONENT_SRC_TOKEN.get(k, k) and h:
                    hit = h
                    break
            if hit:
                parts.append(f"{COMPONENT_META[k]['name']} → {hit}")
        txt = "下载源：" + "；".join(parts) if parts else "下载源：正在测速择优…"
        if txt != self._src_txt:
            self._src_txt = txt
            self.lb_src.setText(txt)

    def _start(self):
        if self.worker and self.worker.isRunning():
            return
        pending = [k for k in self.keys if not (self.results.get(k) or (False, ""))[0]]
        self._src_txt = ""
        self.lb_src.setText("下载源：正在测速择优…")
        self.worker = ModelSetupWorker(pending or self.keys, self)
        self.worker.sig_progress.connect(self._on_progress)
        self.worker.sig_item.connect(self._on_item)
        self.worker.sig_done.connect(self._on_done)
        # 下载中：开始下载置灰（防重复点击），改为显示「取消下载」；「完成」此时不该出现
        self.btn_start.setEnabled(False)
        self.btn_cancel.setVisible(True)
        self.btn_cancel.setEnabled(True)
        self.btn_manual.setVisible(False)
        self.btn_close.setVisible(False)
        self.btn_skip.setEnabled(False)
        self.worker.start()

    def _on_progress(self, frac, text):
        self.bar.setValue(int(max(0.0, min(1.0, float(frac))) * 100))
        if text:
            self.lb_status.setText(text)
        self._refresh_source_line()

    def _on_item(self, key, ok, msg):
        lb = self._rows.get(key)
        if lb is None:
            return
        self._refresh_source_line()
        lb.setToolTip(msg or "")
        if ok:
            lb.setText("已安装")
            lb.setStyleSheet("color:#27ae60; font-size:12px;")
        elif msg == "准备中…":
            lb.setText("下载中…")
            lb.setStyleSheet(f"color:{ACCENT_DEEP}; font-size:12px;")
        elif msg and "取消" in msg:
            lb.setText("已取消")
            lb.setStyleSheet("color:#c0392b; font-size:12px;")
        else:
            lb.setText("失败")
            lb.setStyleSheet("color:#c0392b; font-size:12px;")

    def _on_done(self, results):
        merged = dict(self.results)
        merged.update(results or {})
        self.results = merged
        self._refresh_source_line()
        self.btn_cancel.setVisible(False)
        self.btn_cancel.setEnabled(False)
        refresh_runtime_paths()
        failed = [k for k, v in self.results.items() if not v[0]]
        if not failed:
            self.btn_manual.setVisible(False)
            self.bar.setValue(100)
            self.lb_status.setText("全部安装完成。")
            self.btn_close.setVisible(True)
            self.btn_close.setEnabled(True)
            self.btn_start.setVisible(False)
            if self.first_run:
                QTimer.singleShot(600, self.accept)
            return
        names = "、".join(COMPONENT_META[k]["name"] for k in failed)
        self._failed = list(failed)
        dirs = []
        for _k in failed:
            try:
                _d = component_dir(_k)
                if _d not in dirs:
                    dirs.append(_d)
            except Exception:
                continue
        tip = ("\n".join(f"· {d}" for d in dirs) if len(dirs) > 1
               else (dirs[0] if dirs else get_model_root()))
        self.lb_status.setText(
            f"以下组件安装失败：{names}。\n"
            f"可点「重试」继续（已下载部分会自动续传），或点「手动下载页」下载后解压，"
            f"把内容放到：\n{tip}")
        self.btn_start.setText("重试")
        self.btn_start.setEnabled(True)
        self.btn_manual.setVisible(True)
        self.btn_close.setVisible(True)
        self.btn_close.setEnabled(True)

    def _open_manual(self):
        keys = getattr(self, "_failed", None) or [k for k, v in (self.results or {}).items()
                                                  if not v[0]]
        for k in keys:
            url = COMPONENT_META.get(k, {}).get("home")
            if url:
                try:
                    QDesktopServices.openUrl(QUrl(url))
                    return
                except Exception as e:
                    print(f"[MODEL] 打开下载页失败：{e}")

    def _cancel(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.btn_cancel.setEnabled(False)
            self.lb_status.setText("正在取消…（已下载的部分会保留，下次自动续传）")

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(4000)
        super().closeEvent(event)
