# -*- coding: utf-8 -*-
"""首页右上角「麦克风测试」（Android 版）：独立录 5 秒 → 自动回放 → 可反复手动回放 → 确认退出。

界面与桌面版 mic_test.py 完全相同；录音/回放后端分别换成 QAudioSource（mobile.audio.Recorder）
与 QMediaPlayer（mobile.audio.AudioPlayer）。
"""

import os
import sys
import tempfile
import wave

from PyQt5.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton,
                             QProgressBar, QVBoxLayout)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QIcon

from ..config import SAMPLE_RATE
from ..paths import resolve_resource_file
from .theme import (ACCENT, ACCENT_DEEP, BG_BOT, BG_TOP, BD, CARD, ICON_MIC,
                    MUTED, SUB, TEXT, FluentMessageDialog, bind_font, panel,
                    svg_pixmap)

_ANDROID = sys.platform == "android"


class MicTestDialog(QDialog):
    SECONDS = 5

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("麦克风测试")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        _ico = resolve_resource_file("icon.ico")
        if _ico:
            self.setWindowIcon(QIcon(_ico))
        self.setMinimumWidth(320 if _ANDROID else 580)
        self._rec = None
        self._player = None
        self._wav_path = None
        self._recording = False
        self._left = 0
        self._tick = None
        self._duration_ms = 0

        self.setObjectName("micRoot")
        self.setStyleSheet(
            f"#micRoot {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f" stop:0 {BG_TOP}, stop:1 {BG_BOT}); }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(24 if not _ANDROID else 16, 22 if not _ANDROID else 16,
                             24 if not _ANDROID else 16, 18 if not _ANDROID else 14)
        v.setSpacing(0)

        top = QHBoxLayout()
        top.setSpacing(14)
        ic = QLabel()
        ic.setFixedSize(36, 36)
        ic.setAlignment(Qt.AlignCenter)
        ic.setPixmap(svg_pixmap(ICON_MIC, ACCENT_DEEP, 30))
        ic.setStyleSheet("background:transparent;")
        top.addWidget(ic, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(7)
        t = QLabel("麦克风测试")
        bind_font(t, 16, medium=True)
        t.setStyleSheet(f"color:{TEXT};")
        s1 = QLabel("点击「开始测试」后正常朗读，录音 5 秒并自动回放。")
        bind_font(s1, 13)
        s1.setStyleSheet(f"color:{SUB};")
        s1.setWordWrap(True)
        s2 = QLabel("可反复点「回放录音」重听；听清后点「正常，完成」退出。")
        bind_font(s2, 12)
        s2.setStyleSheet(f"color:{MUTED};")
        s2.setWordWrap(True)
        col.addWidget(t)
        col.addWidget(s1)
        col.addWidget(s2)
        top.addLayout(col, 1)
        v.addLayout(top)
        v.addSpacing(18)

        card, cv = panel(CARD, BD, radius=14, margins=(18, 18, 18, 18), spacing=14)
        self.lb_state = QLabel("准备就绪")
        self.lb_state.setAlignment(Qt.AlignCenter)
        self.lb_state.setWordWrap(True)
        self.lb_state.setStyleSheet(f"background:transparent; border:none; color:{SUB};")
        bind_font(self.lb_state, 14, medium=True)
        cv.addWidget(self.lb_state)
        self.bar = QProgressBar()
        self.bar.setRange(0, self.SECONDS)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setStyleSheet(
            f"QProgressBar {{ background:{BD}; border:none; border-radius:3px; }}"
            f"QProgressBar::chunk {{ background:{ACCENT}; border-radius:3px; }}")
        cv.addWidget(self.bar)
        v.addWidget(card)
        v.addSpacing(20)

        normal = FluentMessageDialog._btn_qss("secondary")
        primary = FluentMessageDialog._btn_qss("primary")
        foot = QHBoxLayout()
        foot.setSpacing(10)
        foot.addStretch(1)
        self.btn_close = QPushButton("关闭")
        self.btn_replay = QPushButton("回放录音")
        self.btn_ok = QPushButton("正常，完成")
        self.btn_start = QPushButton("开始测试")
        for b in (self.btn_close, self.btn_replay, self.btn_ok, self.btn_start):
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(38)
            b.setMinimumWidth(60 if _ANDROID else 104)
            if _ANDROID:
                b.setStyleSheet((primary if b is self.btn_ok else normal)
                                .replace("padding:0 22px", "padding:0 10px"))
            else:
                b.setStyleSheet(primary if b is self.btn_ok else normal)
            bind_font(b, 13, medium=(b is self.btn_ok))
        self.btn_close.clicked.connect(lambda _c=False: self.reject())
        self.btn_replay.clicked.connect(lambda _c=False: self._replay())
        self.btn_ok.clicked.connect(lambda _c=False: self._finish_ok())
        self.btn_start.clicked.connect(lambda _c=False: self._start())
        for b in (self.btn_close, self.btn_replay, self.btn_ok, self.btn_start):
            foot.addWidget(b)
        v.addLayout(foot)
        self._set_state("idle")
        if _ANDROID:
            self.resize(320, self.sizeHint().height())
        else:
            self.resize(580, self.sizeHint().height())

    # ---------- 状态机：idle / rec / play / done ----------
    def _set_state(self, state):
        self._state = state
        self.btn_start.setEnabled(state in ("idle", "done"))
        self.btn_start.setText("再测一次" if state == "done" else "开始测试")
        self.btn_ok.setVisible(state == "done")
        self.btn_replay.setVisible(state in ("play", "done"))
        self.btn_replay.setEnabled(state == "done")
        self.btn_replay.setText("回放中…" if state == "play" else "回放录音")
        if state == "idle":
            self.lb_state.setText("准备就绪")
        elif state == "done":
            self.lb_state.setText("能听清自己的声音吗？")

    def _start(self):
        self._cleanup()
        from .practice.recording import has_microphone
        if not has_microphone():
            self.lb_state.setText("未检测到麦克风，已暂停测试。")
            FluentMessageDialog.warning(
                self, "未检测到麦克风",
                "软件检测不到可用的麦克风，已暂停麦克风测试。",
                buttons=(("知道了", "primary", "ok"),))
            return
        try:
            from mobile.audio import Recorder
            self._rec = Recorder(self)
            ok, err = self._rec.start()
            if not ok:
                raise RuntimeError(err or "无法打开录音设备")
        except Exception as e:
            self._rec = None
            self.lb_state.setText(f"无法打开录音设备：{e}")
            FluentMessageDialog.warning(
                self, "无法打开麦克风",
                f"无法打开录音设备：{e}\n已暂停麦克风测试。",
                buttons=(("知道了", "primary", "ok"),))
            return
        self._recording = True
        self._left = self.SECONDS
        self.bar.setValue(0)
        self._set_state("rec")
        self.lb_state.setText(f"录音中… 剩余 {self._left} 秒")
        if self._tick is None:
            self._tick = QTimer(self)
            self._tick.timeout.connect(self._on_tick)
        self._tick.start(1000)

    def _on_tick(self):
        self._left -= 1
        if self._left > 0:
            self.lb_state.setText(f"录音中… 剩余 {self._left} 秒")
            self.bar.setValue(self.SECONDS - self._left)
            return
        self._tick.stop()
        self._finish_recording()

    def _finish_recording(self):
        self._recording = False
        pcm = b""
        try:
            if self._rec is not None:
                pcm = self._rec.stop() or b""
        except Exception:
            pcm = b""
        self._rec = None
        self.bar.setValue(self.SECONDS)
        if not pcm:
            self._set_state("done")
            self.lb_state.setText("没有录到声音，请检查麦克风权限后重试。")
            return
        try:
            fd, path = tempfile.mkstemp(prefix="solo_mic_", suffix=".wav")
            os.close(fd)
            with wave.open(path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(pcm)
            self._wav_path = path
            self._duration_ms = int(len(pcm) / 2 / SAMPLE_RATE * 1000)
            self._set_state("play")
            self.lb_state.setText("正在回放录音…")
            self._play(path)
            QTimer.singleShot(self._duration_ms + 400, self._after_play)
        except Exception as e:
            self._set_state("done")
            self.lb_state.setText(f"录音保存失败：{e}")

    def _play(self, path):
        try:
            from mobile.audio import AudioPlayer
            if self._player is None:
                self._player = AudioPlayer(self)
            self._player.play(path)
        except Exception as e:
            print("[MIC-TEST] 回放失败: %r" % (e,))

    def _replay(self):
        if not self._wav_path or not os.path.isfile(self._wav_path):
            self.lb_state.setText("录音已失效，请点「再测一次」重录。")
            return
        self._set_state("play")
        self.lb_state.setText("正在回放录音…")
        self._play(self._wav_path)
        QTimer.singleShot(self._duration_ms + 400, self._after_play)

    def _after_play(self):
        try:
            if not self.isVisible() or self._state != "play":
                return
            self._set_state("done")
        except Exception:
            pass

    def _finish_ok(self):
        self._cleanup()
        self.accept()
        if self.isVisible():
            self.hide()

    def _cleanup(self):
        self._recording = False
        try:
            if self._tick is not None:
                self._tick.stop()
        except Exception:
            pass
        try:
            if self._rec is not None:
                self._rec.stop(silent=True)
        except Exception:
            pass
        self._rec = None
        try:
            if self._player is not None:
                self._player.stop()
        except Exception:
            pass
        if self._wav_path:
            try:
                os.remove(self._wav_path)
            except Exception:
                pass
            self._wav_path = None

    def reject(self):
        self._cleanup()
        super().reject()

    def closeEvent(self, e):
        self._cleanup()
        super().closeEvent(e)
