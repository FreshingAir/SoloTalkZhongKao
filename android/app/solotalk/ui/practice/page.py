# -*- coding: utf-8 -*-
"""练习 / 模考页面主体。

本类只负责：页面骨架、状态与定时器、试音阶段、全屏与按键屏蔽、跳过/上一步；
具体考试流程与音频/录音/进度/批改分别由各 Mixin 提供。
"""

import sys
import os
import time

from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PyQt5.QtGui import *

from ...config import DEFAULT_SCHEME, get_scheme
from ...models import PracticeSession
from ...win_key_blocker import WindowsKeyBlocker
from ..theme import (ACCENT, ACCENT_DEEP, ACCENT_SOFT, BG_BOT, BG_TOP, BD, CARD,
                     FluentMessageDialog, ICON_MIC, IS_ANDROID, MUTED, SUB, TEXT,
                     ask, bind_font, secondary_button, svg_pixmap)


def _phone_pad(qss):
    """手机竖屏：按钮左右内边距由 22px 收窄到 12px，让底部四个按钮能并排在 360dp 宽度内。"""
    return qss.replace("padding:0 22px", "padding:0 12px") if IS_ANDROID else qss
from .audio import AudioMixin
from .evaluation_flow import EvaluationMixin
from .part_a import PartAMixin
from .part_b import PartBMixin
from .part_c import PartCMixin
from .progress import ProgressMixin
from .recording import RecordingMixin
from .tts_prefetch import TtsPrefetchMixin


class _CountdownBar(QWidget):
    """ClassIsland 风细倒计时条（自绘）：剩余部分贴左端，随时间右端向左退。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._frac = 1.0
        self.setFixedHeight(6)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._intro = QPropertyAnimation(self, b"frac", self)
        self._intro.setDuration(320)
        self._intro.setEasingCurve(QEasingCurve.OutCubic)

    def _get_frac(self):
        return self._frac

    def _set_frac(self, value):
        self._frac = max(0.0, min(1.0, float(value)))
        self.update()

    frac = pyqtProperty(float, _get_frac, _set_frac)

    def play_intro(self, to_frac=1.0):
        self._intro.stop()
        self._intro.setStartValue(0.0)
        self._intro.setEndValue(max(0.0, min(1.0, float(to_frac))))
        self._intro.start()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = self.rect()
        radius = r.height() / 2.0
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#F7DCDC"))
        p.drawRoundedRect(r, radius, radius)
        w = int(round(r.width() * self._frac))
        if w > 0:
            p.setBrush(QColor("#E5524A"))
            p.drawRoundedRect(QRect(r.left(), r.top(), w, r.height()), radius, radius)
        p.end()


_BTN_DISABLED_QSS = (
    "QPushButton:disabled { background:#E8EEF4; border:none; color:#A6B3BF; }")


class PracticePage(PartAMixin, PartBMixin, PartCMixin,
                   AudioMixin, RecordingMixin, ProgressMixin, EvaluationMixin,
                   TtsPrefetchMixin, QWidget):
    """练习/模考页。mode 为 "practice"（可跳过、可上一步）或 "exam"（全屏、不可跳过）。"""

    signal_update_display = pyqtSignal(str, str)
    signal_tts_ready = pyqtSignal()
    signal_tts_next = pyqtSignal()
    # 生成完成的朗读文件；(路径, 任务代次) —— 代次用于丢弃被“跳过/上一步”取消的旧任务
    signal_tts_file_ready = pyqtSignal(str, int)
    signal_finished = pyqtSignal()
    # mpv 事件跑在它自己的事件线程里，不能在那里碰 Qt：用信号转回主线程
    signal_player_playing = pyqtSignal()
    signal_player_ended = pyqtSignal()

    # 模式中文名 / 篇目顺序与字母映射（专项训练用）
    _MODE_TEXT = {"practice": "练习", "exam": "模考", "special": "专项训练"}
    _MODE_CHIP = {
        "practice": ("练习", "#F2F8FD", "#DCE9F3", "#283593"),
        "exam": ("模考", "#FFF7E8", "#F0E3B8", "#8A6D1F"),
        "special": ("专项训练", "#F6F0FB", "#E6D3F0", "#7B1FA2"),
    }
    _PART_ORDER = ("partA", "partB", "partC")
    _PART_LETTER = {"partA": "A", "partB": "B", "partC": "C"}

    def __init__(self, main_window):
        super().__init__()
        self.main = main_window
        self.pkg = None
        self.session = None
        self.scheme_key = DEFAULT_SCHEME
        # 播放走独立的 mpv 子进程（libmpv 偶发原生崩溃不会拖垮界面）。
        # 主进程不再直接加载 libmpv：libmpv 的加载成功与否由子进程判定，
        # 这里只取进程代理，绝不因主进程里「MPV_AVAILABLE 被重置 / 旧值」而抛异常。
        from ...mpv_process import get_mpv_process
        self.player = get_mpv_process()
        self.player.on_ended = lambda: self.signal_player_ended.emit()
        self.player.on_playing = lambda: self.signal_player_playing.emit()
        self._vid_callback = None
        self.timer = QTimer()
        self.timer.timeout.connect(self._on_tick)
        self._current_phase = None
        self._phase_end_time = 0
        self._rec_total = 0.0
        self._foot_rec_active = False
        self._beep_timer = None
        self._beep_token = 0
        self._beep_pending = False
        self._beep_running = False
        self._beep_end_cb = None
        self._timer_callback = None
        self._teardown_done = False
        self._audio_frames = []
        self._stream = None
        self._is_recording = False
        self._tts_stop_event = None
        self._tts_thread = None
        self._tts_token = 0
        self._tts_done_token = None
        self._tts_next_callback = None
        self._audio_callback = None
        self._navigating = False
        self._exam_active = False
        self.mode = "practice"
        self.selected_parts = {"A", "B", "C"}   # 专项训练选中的篇目；其它模式恒为全选
        self._win_key_blocker = None
        self._fullscreen = False

        self._mindmap_pixmap = None

        self._step_index = 0
        self._b_moments = []
        self._b_step = 0
        self._c_step = 0
        self._secB_idx = 0
        self._secB_stage = "intro"

        self.setup_ui()
        self.signal_update_display.connect(self._update_display)
        self.signal_tts_ready.connect(self._prepare_tts_done)
        self.signal_tts_next.connect(self._on_tts_next)
        self.signal_tts_file_ready.connect(self._on_tts_file_ready)
        self.signal_finished.connect(self._on_exam_finished)
        self.signal_player_playing.connect(self._on_player_playing)
        self.signal_player_ended.connect(self._on_player_ended)
        # 把 video_frame 的句柄交给播放器并预热子进程（都在主线程做）
        try:
            self._bind_video_frame()
            ok = self.player.prewarm()
            if not ok:
                print("[MPV] 播放子进程预热未就绪（首次播放时会自动重试）")
        except Exception as e:
            print(f"[MPV] 预热失败（不影响正常播放）: {e}")

    def setup_ui(self):
        self.setObjectName("practiceRoot")
        self.setStyleSheet(
            f"#practiceRoot {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f" stop:0 {BG_TOP}, stop:1 {BG_BOT}); }}")

        layout = QVBoxLayout(self)
        if IS_ANDROID:
            layout.setContentsMargins(12, 12, 12, 12)
            layout.setSpacing(10)
        else:
            layout.setContentsMargins(26, 20, 26, 18)
            layout.setSpacing(12)

        # ---------- 顶部头卡：模式徽标 + 步骤标题/说明 + 倒计时胶囊 ----------
        head = QFrame()
        head.setObjectName("prHead")
        head.setStyleSheet(
            f"#prHead{{background:{CARD};border:1px solid {BD};border-radius:14px;}}")
        hl = QHBoxLayout(head)
        if IS_ANDROID:
            hl.setContentsMargins(10, 10, 10, 10)
            hl.setSpacing(8)
        else:
            hl.setContentsMargins(18, 13, 18, 13)
            hl.setSpacing(14)
        self.mode_label = QLabel("练习")
        self.mode_label.setAlignment(Qt.AlignCenter)
        self.mode_label.setFixedHeight(28)
        bind_font(self.mode_label, 13, medium=True)
        hl.addWidget(self.mode_label, 0, Qt.AlignTop)
        self.scheme_label = QLabel("30分制")
        bind_font(self.scheme_label, 12)
        self.scheme_label.setStyleSheet(
            "background:#F2F8FD; border:1px solid #DCE9F3; border-radius:9px;"
            " color:#283593; padding:4px 10px;")
        hl.addWidget(self.scheme_label, 0, Qt.AlignTop)
        self.scheme_label.hide()
        tcol = QVBoxLayout()
        tcol.setSpacing(5)
        self.main_label = QLabel("准备开始练习")
        self.main_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.main_label.setWordWrap(True)
        bind_font(self.main_label, 17 if IS_ANDROID else 20, medium=True)
        self.main_label.setStyleSheet(f"color:{TEXT}; background:transparent;")
        self.sub_label = QLabel("")
        self.sub_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.sub_label.setWordWrap(True)
        bind_font(self.sub_label, 13)
        self.sub_label.setStyleSheet(f"color:{SUB}; background:transparent;")
        tcol.addWidget(self.main_label)
        tcol.addWidget(self.sub_label)
        hl.addLayout(tcol, 1)
        self.countdown_label = QLabel("")
        self.countdown_label.setAlignment(Qt.AlignCenter)
        bind_font(self.countdown_label, 13 if IS_ANDROID else 14, medium=True)
        if IS_ANDROID:
            self.countdown_label.setStyleSheet(
                "background:#FFF7E8; border:1px solid #F0E3B8; border-radius:14px;"
                " padding:4px 9px; color:#8A6D1F;")
        else:
            self.countdown_label.setStyleSheet(
                "background:#FFF7E8; border:1px solid #F0E3B8; border-radius:16px;"
                " padding:6px 16px; color:#8A6D1F;")
        self.countdown_label.hide()
        hl.addWidget(self.countdown_label, 0, Qt.AlignTop | Qt.AlignRight)
        layout.addWidget(head)
        self._apply_mode_chip()

        # ---------- 内容卡 ----------
        card = QFrame()
        card.setObjectName("practiceCard")
        card.setStyleSheet(
            f"#practiceCard {{ background:{CARD}; border:1px solid {BD};"
            f" border-radius:14px; }}")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(12, 12, 12, 12)
        cv.setSpacing(0)

        self.text_display = QTextEdit()
        self.text_display.setReadOnly(True)
        self.text_display.setMinimumHeight(160 if IS_ANDROID else 180)
        self.text_display.setPlaceholderText("选择题目包后，点击下方「开始练习」进入试音与正式流程。")
        bind_font(self.text_display, 16 if IS_ANDROID else 18)
        if IS_ANDROID:
            self.text_display.setStyleSheet(
                f"QTextEdit {{ background:#FBFDFF; border:1px solid #E8F1F8;"
                f" border-radius:8px; padding:12px 12px; color:{TEXT}; }}")
        else:
            self.text_display.setStyleSheet(
                f"QTextEdit {{ background:#FBFDFF; border:1px solid #E8F1F8;"
                f" border-radius:8px; padding:18px 22px; color:{TEXT}; }}")

        # 视频区：video_frame 作为 mpv 的嵌入画布（set_hwnd/wid 把视频渲染到这个原生窗口）。
        # 点击已被 mpv 实例参数（input_default_bindings=no / input_vo_keyboard=no）关闭。
        self.video_container = QFrame()
        self.video_container.setStyleSheet("background:#FBFDFF; border-radius:8px;")
        _vgrid = QGridLayout(self.video_container)
        _vgrid.setContentsMargins(0, 0, 0, 0)
        self.video_frame = QFrame()
        self.video_frame.setStyleSheet("background:#FBFDFF;")
        self._video_label = None
        self._video_pix = None
        self._video_img = None
        if IS_ANDROID:
            # Android 无 mpv 原生画布：QVideoSink 逐帧解码 → QLabel 贴在 video_frame 里显示
            self._video_label = QLabel(self.video_frame)
            self._video_label.setAlignment(Qt.AlignCenter)
            self._video_label.setStyleSheet("background:#FBFDFF;")
            try:
                _sink = getattr(self.player, "video_sink", None)
                if _sink is not None:
                    _sink.videoFrameChanged.connect(self._on_video_frame)
            except Exception as _e:
                print(f"[VIDEO] 绑定视频帧信号失败: {_e}")
        else:
            # 让 Qt 一开始就把 video_frame 建成原生窗口：普通 QFrame 的 winId() 是隐式创建的，
            # reparent / 显示隐藏 / 全屏切换都可能把它销毁重建 → 句柄变了 → mpv 要重新绑定 wid。
            self.video_frame.setAttribute(Qt.WA_NativeWindow, True)
            self.video_frame.setAttribute(Qt.WA_DontCreateNativeAncestors, True)
        _vgrid.addWidget(self.video_frame, 0, 0, Qt.AlignCenter)
        self.video_container.installEventFilter(self)

        # 情景介绍配图页：题目包里带图片时展示图片（硬件加速不支持时兜底）
        self.situation_display = QWidget()
        sd = QVBoxLayout(self.situation_display)
        sd.setContentsMargins(24, 10, 24, 10)
        sd.setSpacing(10)
        self.situation_image_view = QLabel()
        self.situation_image_view.setAlignment(Qt.AlignCenter)
        self.situation_image_view.setStyleSheet(
            "background:#FBFDFF; border:1px solid #E8F1F8; border-radius:10px;")
        sd.addWidget(self.situation_image_view, 1)
        self.situation_text_view = QLabel("")
        self.situation_text_view.setWordWrap(True)
        self.situation_text_view.setAlignment(Qt.AlignCenter)
        bind_font(self.situation_text_view, 15)
        self.situation_text_view.setStyleSheet(f"color:{SUB}; background:transparent;")
        sd.addWidget(self.situation_text_view, 0)
        self._situation_img_loaded = None

        self.display_stack = QStackedWidget()
        self.display_stack.addWidget(self.video_container)
        self.display_stack.addWidget(self.text_display)
        self.display_stack.addWidget(self.situation_display)
        self.display_stack.currentChanged.connect(
            lambda _i: QTimer.singleShot(0, self._fit_video_frame))

        self.mindmap_label = QLabel()
        self.mindmap_label.setAlignment(Qt.AlignCenter)
        self.mindmap_label.setMinimumHeight(220)
        self.mindmap_label.setStyleSheet(
            "background:#FBFDFF; border:1px solid #E8F1F8; border-radius:12px;")
        self.mindmap_label.hide()

        cv.addWidget(self.display_stack, 1)
        cv.addWidget(self.mindmap_label, 1)
        layout.addWidget(card, 1)

        # ---------- 底部按钮 ----------
        # 布局：[返回主页] ———stretch——— [开始练习][上一步][跳过]
        foot = QHBoxLayout()
        foot.setSpacing(10)
        secondary = FluentMessageDialog._btn_qss("secondary")
        primary = FluentMessageDialog._btn_qss("primary")

        def _nav(text):
            b = QPushButton(text)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(38)
            b.setMinimumWidth(0 if IS_ANDROID else 104)
            bind_font(b, 13)
            b.setStyleSheet(_phone_pad(secondary))
            return b

        self.back_btn = _nav("返回主页")
        self.back_btn.clicked.connect(self._request_back)
        foot.addWidget(self.back_btn)
        self._foot_stretch = QSpacerItem(0, 0, QSizePolicy.Expanding, QSizePolicy.Minimum)
        foot.addItem(self._foot_stretch)

        self.start_btn = QPushButton("开始练习")
        self.start_btn.setCursor(Qt.PointingHandCursor)
        self.start_btn.setFixedHeight(38)
        self.start_btn.setMinimumWidth(0 if IS_ANDROID else 120)
        bind_font(self.start_btn, 13, medium=True)
        self.start_btn.setStyleSheet(_phone_pad(primary))
        self.start_btn.clicked.connect(self.start_exam)
        foot.addWidget(self.start_btn)

        # 录音倒计时条（录音时插在这里 → [进度条][结束录音]，其余按钮已隐藏）
        self.rec_slot = QWidget()
        self.rec_slot.setMinimumHeight(0)
        self.rec_slot.setMaximumHeight(0)
        rs = QHBoxLayout(self.rec_slot)
        rs.setContentsMargins(0, 0, 0, 0)
        rs.setSpacing(10)
        self.rec_progress = _CountdownBar()
        rs.addWidget(self.rec_progress, 1)
        self.rec_time_label = QLabel("剩余 0 秒")
        bind_font(self.rec_time_label, 13, medium=True)
        self.rec_time_label.setMinimumWidth(64 if IS_ANDROID else 78)
        self.rec_time_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.rec_time_label.setStyleSheet("color:#E5524A; background:transparent;")
        rs.addWidget(self.rec_time_label, 0)
        foot.addWidget(self.rec_slot, 1)
        self.rec_slot.hide()

        self.prev_btn = _nav("上一步")
        self.prev_btn.setStyleSheet(self._step_qss())
        bind_font(self.prev_btn, 13, medium=True)
        self.prev_btn.setEnabled(False)
        self.prev_btn.clicked.connect(self._prev_current)
        foot.addWidget(self.prev_btn)

        self.skip_btn = _nav("跳过")
        self.skip_btn.setStyleSheet(self._skip_qss(False))
        bind_font(self.skip_btn, 13, medium=True)
        self.skip_btn.setEnabled(False)
        self.skip_btn.clicked.connect(self._skip_current)
        foot.addWidget(self.skip_btn)

        self._foot_host = QWidget()
        self._foot_host.setFixedHeight(56)
        self._foot_host.setLayout(foot)
        self._rec_anim = QParallelAnimationGroup(self)
        for _prop in (b"minimumHeight", b"maximumHeight"):
            a = QPropertyAnimation(self.rec_slot, _prop, self)
            a.setDuration(260)
            a.setEasingCurve(QEasingCurve.OutCubic)
            self._rec_anim.addAnimation(a)
        self._rec_anim.finished.connect(self._on_rec_anim_done)
        self._rec_prog_timer = QTimer(self)
        self._rec_prog_timer.setInterval(40)
        self._rec_prog_timer.timeout.connect(self._update_rec_progress)
        layout.addWidget(self._foot_host)
        self._prefetch_init()
        self.setLayout(layout)
        self._update_skip_label()

    def _apply_mode_chip(self):
        name, bg, bd, fg = self._MODE_CHIP.get(
            getattr(self, "mode", "practice"), self._MODE_CHIP["practice"])
        self.mode_label.setText(name)
        self.mode_label.setStyleSheet(
            f"background:{bg}; border:1px solid {bd}; border-radius:14px;"
            f" padding:4px 14px; color:{fg};")

    @staticmethod
    def _step_qss():
        return _phone_pad("QPushButton { background:#EAF4FD; border:1px solid #A8D4F0;"
                " border-radius:10px; padding:0 22px; color:#12628F; }"
                "QPushButton:hover { background:#DDEEFB; border-color:#7BBFE8; }"
                + _BTN_DISABLED_QSS)

    @staticmethod
    def _skip_qss(recording=False):
        if recording:
            return _phone_pad("QPushButton { background:#E5524A; border:none; border-radius:10px;"
                    " padding:0 22px; color:#FFFFFF; font-weight:bold; }"
                    "QPushButton:hover { background:#D2433B; }"
                    + _BTN_DISABLED_QSS)
        return _phone_pad("QPushButton { background:#FFF4DF; border:1px solid #E4BE6A;"
                " border-radius:10px; padding:0 22px; color:#8A5A00; }"
                "QPushButton:hover { background:#FFECCE; border-color:#D9AC4E; }"
                + _BTN_DISABLED_QSS)

    # ---------- 思维导图 ----------
    def _show_mindmap(self):
        mm = (self.pkg.partC_secA.get("mindmap_image")
              if self.pkg and self.pkg.partC_secA else None)
        if not mm or not os.path.isfile(mm):
            self.mindmap_label.hide()
            self.text_display.show()
            self._mindmap_pixmap = None
            return
        pix = QPixmap(mm)
        if pix.isNull():
            self.mindmap_label.hide()
            self.text_display.show()
            self._mindmap_pixmap = None
            return
        self._mindmap_pixmap = pix
        self._rescale_mindmap()
        self.mindmap_label.show()
        self.text_display.show()

    def _hide_mindmap(self):
        self.mindmap_label.hide()

    def _rescale_mindmap(self):
        if not self._mindmap_pixmap:
            return
        w = max(self.mindmap_label.width(), 600)
        h = max(self.mindmap_label.height(), 220)
        self.mindmap_label.setPixmap(
            self._mindmap_pixmap.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._rescale_mindmap()
        self._fit_video_frame()
        self._rescale_situation_image()

    def eventFilter(self, obj, ev):
        if obj is getattr(self, "video_container", None) and ev.type() == QEvent.Type.Resize:
            self._fit_video_frame()
        return super().eventFilter(obj, ev)

    def _rescale_situation_image(self):
        pix = getattr(self, "_situation_img_loaded", None)
        view = getattr(self, "situation_image_view", None)
        if pix is None or view is None or pix.isNull():
            return
        w = max(view.width(), 320)
        h = max(view.height(), 180)
        view.setPixmap(pix.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _fit_video_frame(self):
        """把 mpv 画布锁成 16:9 并居中，消除窗口过宽时左右两条黑边。"""
        vf = getattr(self, "video_frame", None)
        vc = getattr(self, "video_container", None)
        if vf is None or vc is None:
            return
        cw, ch = vc.width(), vc.height()
        if cw < 120 or ch < 120:
            return
        w = min(cw, int(ch * 16 / 9))
        h = min(ch, int(w * 9 / 16))
        if vf.width() != w or vf.height() != h:
            vf.setFixedSize(w, h)
        if getattr(self, "_video_label", None) is not None:
            self._video_label.setGeometry(0, 0, w, h)
            self._render_video_pix()

    def _on_video_frame(self, frame):
        """Android：把 QVideoFrame 转成 QPixmap 贴到 video_frame 上（Part A 视频画面）。"""
        try:
            if frame is None or not frame.isValid():
                return
            img = frame.toImage()
            if img is None or img.isNull():
                return
            self._video_img = img
            self._render_video_pix()
        except Exception as e:
            print(f"[VIDEO] 帧渲染失败: {e}")

    def _render_video_pix(self):
        img = getattr(self, "_video_img", None)
        lb = getattr(self, "_video_label", None)
        vf = getattr(self, "video_frame", None)
        if img is None or lb is None or vf is None:
            return
        w, h = max(2, vf.width()), max(2, vf.height())
        pix = QPixmap.fromImage(img).scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        lb.setPixmap(pix)

    def _bind_video_frame(self):
        """把 video_frame 的句柄交给 mpv 播放器（必须在主线程调用）。"""
        vf = getattr(self, "video_frame", None)
        if vf is not None and getattr(self, "player", None) is not None:
            hwnd = int(vf.winId())
            if hwnd:
                self.player.set_hwnd(hwnd)

    def release_player(self):
        """程序退出时释放播放后端（mpv 不 terminate，只 stop + 断引用）。"""
        try:
            self._cancel_beep_timer()
        except Exception:
            pass
        try:
            if getattr(self, "player", None) is not None:
                self.player.release()
        except Exception:
            pass

    # ---------- 退出 / 收尾 ----------
    def _confirm_abort(self):
        return ask(
            self, "确认退出",
            "中途退出将保存当前进度与已录制音频，下次可从本次位置继续。",
            informative="确定要退出吗？", ok_text="退出", cancel_text="继续练习")

    def request_exit(self):
        if self._exam_active:
            if not self._confirm_abort():
                return False
        self._teardown_exam()
        return True

    def _teardown_exam(self):
        self._teardown_done = True
        self.timer.stop()
        self._set_recording_foot(False)
        self._cancel_tts()
        self._stop_video()
        try:
            if getattr(self, "player", None) is not None:
                self.player.set_volume(100)
        except Exception:
            pass
        self._finalize_current_recording()
        if self._exam_active and self._current_phase:
            self._save_progress()
        self.stop_recording()
        self._reset_page_state()

    def _reset_page_state(self):
        self._exam_active = False
        self._teardown_done = False
        self._navigating = False
        self._current_phase = None
        self._step_index = 0
        self._b_step = 0
        self._c_step = 0
        self._b_moments = []
        self._timer_callback = None
        self._tts_token += 1          # 让在途的朗读任务作废
        self._tts_done_token = None
        self._tts_next_callback = None
        self._audio_callback = None
        self._is_recording = False
        self._audio_frames = []
        self._rec_total = 0.0
        self._cancel_beep_timer()
        self.countdown_label.hide()
        self._set_recording_foot(False)
        self._stop_video()
        self._hide_mindmap()
        self._show_text_stage()
        self.text_display.show()
        if hasattr(self, "situation_text_view"):
            self.situation_text_view.setText("")
        self._situation_img_loaded = None
        self.main_label.setText("准备开始" + self._mode_text())
        self.sub_label.setText("")
        self.sub_label.setStyleSheet(f"color:{SUB}; background:transparent;")
        self.text_display.clear()
        # Part A 的 TTS 未就绪时保持置灰（由 _update_start_button_state 统一判定）
        self._update_start_button_state()
        self._update_nav_buttons()
        self._restore_window()
        self._unblock_windows_key()

    def abort_exam(self):
        self._teardown_exam()

    # ---------- Windows 键 ----------
    def _block_windows_key(self):
        if sys.platform != "win32":
            return
        try:
            if self._win_key_blocker is None:
                self._win_key_blocker = WindowsKeyBlocker()
            self._win_key_blocker.install()
        except Exception as e:
            print("Windows 键屏蔽安装失败：", e)
            self._win_key_blocker = None

    def _unblock_windows_key(self):
        if self._win_key_blocker is not None:
            try:
                self._win_key_blocker.uninstall()
            except Exception:
                pass
            self._win_key_blocker = None

    # ---------- 全屏 ----------
    def _enter_fullscreen(self):
        if sys.platform == "win32":
            self.main.showFullScreen()
        else:
            self.main.showMaximized()
        self._fullscreen = True

    def _restore_window(self):
        if self._fullscreen:
            self.main.showNormal()
            self._fullscreen = False

    # ---------- 按钮状态 ----------
    def _update_skip_label(self):
        if self.mode == "exam":
            return
        if self._is_recording:
            self.skip_btn.setText("结束录音")
            self.skip_btn.setStyleSheet(self._skip_qss(True))
        else:
            self.skip_btn.setText("跳过")
            self.skip_btn.setStyleSheet(self._skip_qss(False))

    def _update_nav_buttons(self):
        active = getattr(self, "_exam_active", False)
        rec = getattr(self, "_is_recording", False)
        # 开考后「开始练习/模考」按钮隐藏；回到未开考状态再显示
        self.start_btn.setVisible(not active)
        # 录音中：返回主页被进度条覆盖，只留「结束录音」按钮
        self.back_btn.setVisible(not rec)
        if self.mode == "exam":
            self.skip_btn.setVisible(False)
            self.prev_btn.setVisible(False)
            return
        self.skip_btn.setVisible(True)
        self.prev_btn.setVisible(not rec)
        # 提示音播放期间「跳过」置灰（正在录提示音、尚未开始录音）
        self.skip_btn.setEnabled(active and not getattr(self, "_beep_pending", False))
        can_prev = active and not rec and self._current_phase in ("partA", "partB", "partC")
        self.prev_btn.setEnabled(can_prev)
        self._update_skip_label()

    def _request_back(self):
        if self.request_exit():
            self.main.go_to(self.main.home_page)

    # ---------- 开始考试 ----------
    def _mode_text(self):
        """当前模式中文名（练习 / 模考 / 专项训练）。"""
        return self._MODE_TEXT.get(self.mode, "练习")

    def set_mode(self, mode, parts=None):
        """设置模式：
        - practice 练习：可跳过 / 上一步，开头试音也能跳过；
        - exam     模考：全屏、不可跳过 / 上一步、试音不能跳过；
        - special  专项训练：可跳过 / 上一步，免试音，只跑 parts 选中的篇目。
        """
        self.mode = mode
        if mode == "special":
            self.selected_parts = set(parts or []) or {"A", "B", "C"}
        else:
            self.selected_parts = {"A", "B", "C"}
        if mode == "exam":
            self.start_btn.setText("开始模考")
        elif mode == "special":
            self.start_btn.setText("开始专项训练")
        else:
            self.start_btn.setText("开始练习")
        self._apply_mode_chip()
        try:
            pkg = self.main.current_package
            self.scheme_label.setText(
                get_scheme(str(pkg.meta.get("scheme", DEFAULT_SCHEME)))["name"])
        except Exception:
            pass
        self._reset_page_state()

    # ---------- 专项训练：篇目选择与流转 ----------
    def _parts_key(self):
        """选中篇目的紧凑键（如 'AB'），用于进度文件名区分不同组合。"""
        return "".join(sorted(self.selected_parts)) or "none"

    def _phase_selected(self, phase):
        """该阶段（partA/partB/partC）是否在本次训练范围内。"""
        if self.mode != "special":
            return True
        return self._PART_LETTER.get(phase, "") in self.selected_parts

    def _start_part_phase(self, phase):
        {"partA": self._run_part_a,
         "partB": self._run_part_b,
         "partC": self._run_part_c}[phase]()

    def _start_first_selected_part(self):
        for phase in self._PART_ORDER:
            if self._phase_selected(phase):
                self._start_part_phase(phase)
                return
        self.signal_finished.emit()

    def _advance_after_part(self, phase):
        """当前篇目做完后，按 A→B→C 跳到下一个被选中的篇目；没有则结束。"""
        seen = False
        for nxt in self._PART_ORDER:
            if nxt == phase:
                seen = True
                continue
            if seen and self._phase_selected(nxt):
                self._start_part_phase(nxt)
                return
        self.signal_finished.emit()

    def start_exam(self):
        # 第一部分（Part A）的朗读音频还没准备好时不放行（按钮应已置灰，这里兜底）
        if not self._prefetch_partA_can_start():
            self._set_prefetch_hint("第一部分（Part A）的朗读音频还在准备中，请稍候…")
            return
        # 检测不到麦克风：弹窗提示并暂停流程，不进入练习
        if not self._ensure_microphone():
            return
        self.pkg = self.main.current_package
        self.scheme_key = str(self.pkg.meta.get("scheme", DEFAULT_SCHEME))
        self.scheme_label.setText(get_scheme(self.scheme_key)["name"])
        self.session = PracticeSession(self.pkg.meta.get("name", "练习"))
        self._exam_active = True
        self._update_start_button_state()
        self._update_nav_buttons()
        if self.mode == "exam":
            self._enter_fullscreen()
            self._block_windows_key()
        if self.mode == "special":
            # 专项训练：免试音，直接进入第一个选中篇目
            self._start_first_selected_part()
        else:
            self._prepare_phase()

    # ---------- 试音阶段 ----------
    def _prepare_phase(self):
        self._current_phase = "mic"
        author = self.pkg.meta.get("author", "")
        author_text = f"题目作者：{author}" if author else "题目作者：未知"
        scheme_name = get_scheme(self.scheme_key)["name"]
        self._prepare_text = (f"{author_text}\n评分分制：{scheme_name}\n\n"
                              f"生活就像海洋，只有意志坚强的人才能到达彼岸。\n"
                              f"This is an apple, I like apples, apples are good for our health.")
        self.signal_update_display.emit("准备阶段", self._prepare_text)
        self._start_tts(
            "生活就像海洋，只有意志坚强的人才能到达彼岸。 This is an apple, I like apples, apples are good for our health.",
            self.signal_tts_ready,
            force_fallback=True,
        )

    def _prepare_tts_done(self):
        self._mic_test()

    def _mic_test(self):
        test_text = self._prepare_text + "\n\n请说话，录音10秒..."
        self.signal_update_display.emit("麦克风测试", test_text)
        if not self._start_recording():
            return
        self._set_timer(10, self._mic_test_playback)

    def _mic_test_playback(self):
        if self._current_phase != "mic":
            return
        self._stop_recording()
        test_path = self._save_recording("mic_test")
        if test_path and os.path.exists(test_path):
            self._play_file(test_path)
            reply = ask(
                self, "麦克风测试", "录音回放中，麦克风是否正常？",
                informative="选择「正常」将开始正式考试；「不正常」会重新试音。",
                ok_text="正常", cancel_text="不正常")
            self._stop_video()
            try:
                os.remove(test_path)
            except Exception:
                pass
            if reply:
                self.signal_update_display.emit("准备开始", "即将开始" + self._mode_text())
                self._set_timer(3, self._start_first_selected_part)
            else:
                self._mic_test()
        else:
            ask(self, "录音失败", "没有录到声音，请检查麦克风设备。",
                ok_text="重新试音", cancel_text="关闭")
            self._mic_test()

    # ---------- 计时器 ----------
    def _remaining_secs(self):
        return max(0, int(self._phase_end_time - time.time() + 0.999))

    def _update_rec_progress(self):
        if not getattr(self, "_foot_rec_active", False):
            return
        left = self._phase_end_time - time.time()
        sec = self._remaining_secs()
        total = getattr(self, "_rec_total", 0.0)
        if total <= 0:
            self.rec_progress.frac = 1.0
            self.rec_time_label.setText(f"剩余 {sec} 秒")
            return
        ratio = max(0.0, min(1.0, left / total))
        self.rec_progress.frac = ratio
        self.rec_time_label.setText(f"剩余 {sec} 秒")

    def _set_recording_foot(self, active):
        if getattr(self, "_foot_rec_active", False) == active:
            return
        self._foot_rec_active = active
        self.back_btn.setVisible(not active)
        self.prev_btn.setVisible(not active and getattr(self, "_exam_active", False))
        self._rec_anim.stop()
        sec = self._remaining_secs()
        self.rec_time_label.setText(f"剩余 {sec} 秒")
        a_min, a_max = self._rec_anim.animationAt(0), self._rec_anim.animationAt(1)
        if active:
            self.rec_slot.show()
            self._foot_stretch.changeSize(0, 0)
            self.skip_btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            self.skip_btn.setFixedWidth(96 if IS_ANDROID else 118)
            self.rec_progress.frac = 0.0
            a_min.setStartValue(0)
            a_min.setEndValue(26)
            a_max.setStartValue(0)
            a_max.setEndValue(26)
            self.rec_progress.play_intro(1.0)
            self._rec_prog_timer.start()
        else:
            self._rec_prog_timer.stop()
            self._foot_stretch.changeSize(0, 0, QSizePolicy.Expanding, QSizePolicy.Minimum)
            self.skip_btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
            self.skip_btn.setMinimumWidth(0 if IS_ANDROID else 104)
            self.skip_btn.setMaximumWidth(16777215)
            self.rec_progress.frac = 0.0
            if self.rec_slot.isVisible():
                # 只有确实展开着才播放收起动画；否则直接归零收起（避免动画期间残留占位）
                # 收起的终态是 26，保证 next/hide 生效（高度=0 会残留占位）
                a_min.setStartValue(self.rec_slot.minimumHeight())
                a_min.setEndValue(26)
                a_max.setStartValue(self.rec_slot.maximumHeight())
                a_max.setEndValue(26)
            else:
                # 从未展开过：不播动画，直接归零并隐藏（不残留占位）
                self.rec_slot.hide()
                return
        self._rec_anim.start()

    def _on_rec_anim_done(self):
        if not self._foot_rec_active:
            self.rec_slot.hide()

    def _clear_timer_ui(self):
        """停止计时并把倒计时胶囊 / 录音进度条收起（跳过、上一步、重开时用）。"""
        self._cancel_beep_timer()
        self.timer.stop()
        self._phase_end_time = 0
        self._rec_total = 0.0
        self.countdown_label.hide()
        self._set_recording_foot(False)

    def _set_timer(self, seconds, callback=None):
        self._phase_end_time = time.time() + seconds
        if getattr(self, "_is_recording", False) and getattr(self, "_rec_total", 0.0) <= 0:
            self._rec_total = max(1.0, float(seconds))
        self._timer_callback = callback
        self.countdown_label.setText(f"剩余时间：{self._remaining_secs()} 秒")
        self.countdown_label.show()
        self._update_rec_progress()
        self.timer.start(100)

    def _on_tick(self):
        if self._teardown_done:
            return
        remaining = self._remaining_secs()
        self.countdown_label.setText(f"剩余时间：{remaining} 秒")
        if time.time() >= self._phase_end_time:
            self.timer.stop()
            self.countdown_label.hide()
            if self._timer_callback:
                cb = self._timer_callback
                self._timer_callback = None
                cb()
            else:
                self._next_step_default()

    def _next_step_default(self):
        """计时结束且未指定回调时，按当前 Part 自动进入下一步。"""
        if self._current_phase == "partA":
            self._next_partA_step()
        elif self._current_phase == "partB":
            self._next_partB_step()
        elif self._current_phase == "partC":
            self._next_partC_step()

    @pyqtSlot(str, str)
    def _update_display(self, main, sub):
        self.main_label.setText(main)
        # 题目内容在下方的文本框中展示；sub_label 平时留空（预加载提示会复用）
        self.sub_label.setText("")
        self.sub_label.setStyleSheet(f"color:{SUB}; background:transparent;")
        self.text_display.setPlainText(sub)

    # ---------- 跳过 / 上一步（练习与专项训练可用） ----------
    def _skip_current(self):
        if self.mode not in ("practice", "special"):
            return
        if self._current_phase not in ("mic", "partA", "partB", "partC"):
            return
        if self._navigating:
            return
        self._navigating = True
        try:
            if self._is_recording:
                # 录音中「跳过」= 结束录音并进入下一步（保留已录内容）
                if self._current_phase == "partB" or (
                        self._current_phase == "partC" and self._c_step == 6):
                    self._finalize_current_recording()
                else:
                    # Part A 由下一步的结束步骤统一保存；Part C SecB 由 _finish_secB_q 保存
                    self._stop_recording()
            self._clear_timer_ui()
            self._timer_callback = None
            self._cancel_tts()
            self._tts_next_callback = None
            try:
                self.signal_tts_next.disconnect()
            except Exception:
                pass
            self._stop_video()
            self._audio_callback = None

            if self._current_phase == "mic":
                self._start_first_selected_part()
                return
            if self._current_phase == "partA":
                self._next_partA_step()
            elif self._current_phase == "partB":
                self._next_partB_step()
            elif self._current_phase == "partC":
                if self._c_step >= 7:
                    self._skip_partC_secB()
                else:
                    self._next_partC_step()
        finally:
            self._navigating = False

    def _prev_current(self):
        if self.mode not in ("practice", "special"):
            return
        if self._current_phase not in ("partA", "partB", "partC"):
            return
        if self._is_recording or self._navigating:
            return
        self._navigating = True
        try:
            self._clear_timer_ui()
            self._timer_callback = None
            self._cancel_tts()
            self._stop_video()
            self._audio_callback = None

            if self._current_phase == "partA":
                if self._step_index > 0:
                    self._step_index -= 1
                    self._exec_partA_step()
            elif self._current_phase == "partB":
                if self._b_step > 0:
                    self._b_step -= 1
                    self._exec_partB_step()
            elif self._current_phase == "partC":
                if self._c_step >= 7:
                    self._prev_partC_secB()
                elif self._c_step > 0:
                    self._c_step -= 1
                    self._exec_partC_step()
        finally:
            self._navigating = False
