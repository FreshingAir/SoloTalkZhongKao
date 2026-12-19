# -*- coding: utf-8 -*-
"""首页右上角「麦克风测试」：独立录 5 秒 → 自动回放 → 可反复手动回放 → 确认退出。

完全不依赖练习页的状态机：录音直接走 sounddevice，回放用 Windows winsound 异步播临时 wav，
不写 recordings 目录，也不和练习页的播放器抢设备。
"""

import os
import tempfile
import wave

import numpy as np
import sounddevice as sd

from PyQt5.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton,
                             QProgressBar, QVBoxLayout)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QIcon

from ..config import SAMPLE_RATE
from ..paths import resolve_resource_file
from .theme import (ACCENT, ACCENT_DEEP, BG_BOT, BG_TOP, BD, CARD, ICON_MIC,
                    MUTED, SUB, TEXT, FluentMessageDialog, bind_font, panel,
                    svg_pixmap)


class MicTestDialog(QDialog):
    SECONDS = 5

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("麦克风测试")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        _ico = resolve_resource_file("icon.ico")
        if _ico:
            self.setWindowIcon(QIcon(_ico))
        self.setMinimumWidth(580)
        self._frames = []
        self._stream = None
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
        v.setContentsMargins(24, 22, 24, 18)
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
        s2 = QLabel("可反复点「回放录音」重听；听清后点「正常，完成」退出。")
        bind_font(s2, 12)
        s2.setStyleSheet(f"color:{MUTED};")
        col.addWidget(t)
        col.addWidget(s1)
        col.addWidget(s2)
        top.addLayout(col, 1)
        v.addLayout(top)
        v.addSpacing(18)

        card, cv = panel(CARD, BD, radius=14, margins=(18, 18, 18, 18), spacing=14)
        self.lb_state = QLabel("准备就绪")
        self.lb_state.setAlignment(Qt.AlignCenter)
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
            b.setMinimumWidth(104)
            bind_font(b, 13, medium=(b is self.btn_ok))
            b.setStyleSheet(primary if b is self.btn_ok else normal)
        self.btn_close.clicked.connect(lambda _c=False: self.reject())
        self.btn_replay.clicked.connect(lambda _c=False: self._replay())
        self.btn_ok.clicked.connect(lambda _c=False: self._finish_ok())
        self.btn_start.clicked.connect(lambda _c=False: self._start())
        for b in (self.btn_close, self.btn_replay, self.btn_ok, self.btn_start):
            foot.addWidget(b)
        v.addLayout(foot)
        self._set_state("idle")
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
        self._frames = []
        from .practice.recording import has_microphone
        if not has_microphone():
            self.lb_state.setText("未检测到麦克风，已暂停测试。")
            FluentMessageDialog.warning(
                self, "未检测到麦克风",
                "软件检测不到可用的麦克风，已暂停麦克风测试。",
                buttons=(("知道了", "primary", "ok"),))
            return
        try:
            self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1,
                                          dtype="int16", callback=self._on_audio)
            self._stream.start()
        except Exception as e:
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

    def _on_audio(self, indata, frames, time_info, status):
        if self._recording:
            self._frames.append(indata.copy())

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
        try:
            if self._stream is not None:
                self._stream.stop()
                self._stream.close()
        except Exception:
            pass
        self._stream = None
        self.bar.setValue(self.SECONDS)
        if not self._frames:
            self._set_state("done")
            self.lb_state.setText("没有录到声音，请检查麦克风权限后重试。")
            return
        try:
            data = np.concatenate(self._frames)
            fd, path = tempfile.mkstemp(prefix="solo_mic_", suffix=".wav")
            os.close(fd)
            with wave.open(path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(data.astype(np.int16).tobytes())
            self._wav_path = path
            self._duration_ms = int(len(data) / SAMPLE_RATE * 1000)
            self._set_state("play")
            self.lb_state.setText("正在回放录音…")
            self._play(path)
            QTimer.singleShot(self._duration_ms + 400, self._after_play)
        except Exception as e:
            self._set_state("done")
            self.lb_state.setText(f"录音保存失败：{e}")

    @staticmethod
    def _play(path):
        try:
            import winsound
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            return
        except Exception:
            pass
        try:
            with wave.open(path, "rb") as wf:
                rate = wf.getframerate()
                raw = wf.readframes(wf.getnframes())
            sd.play(np.frombuffer(raw, dtype=np.int16), rate)
        except Exception:
            pass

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
            if self._stream is not None:
                self._stream.stop()
                self._stream.close()
        except Exception:
            pass
        self._stream = None
        try:
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass
        try:
            sd.stop()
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
