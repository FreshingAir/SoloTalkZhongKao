# -*- coding: utf-8 -*-
"""原文回放控件：历史详情里回放题目原音频（内嵌播放，带进度条与时间）。

resolve 是调用方传的闭包：() -> 绝对路径或 None（详情记录里只有相对文件名，
base_dir 可能要现场解压原题目包）。播放走 mpv（与练习页同一套后端，独立实例），
无音频 / 打不开时退回系统默认播放器。
"""

import os
import time

from PyQt5.QtWidgets import QFrame, QHBoxLayout, QPushButton, QSlider, QLabel
from PyQt5.QtCore import Qt, QTimer, QUrl, QSize
from PyQt5.QtGui import QDesktopServices, QIcon

from .. import mpv_backend
from .theme import bind_font, svg_pixmap

_ICON_AUDIO = ["M11 5L6 9H2v6h4l5 4V5z", "M15.54 8.46a5 5 0 0 1 0 7.07"]
_ICON_VIDEO = ["M5 3l14 9-14 9V3z"]

_REPLAY_ACTIVE = None


def _fmt_mmss(sec):
    try:
        sec = max(0, int(float(sec)))
    except (TypeError, ValueError):
        return "0:00"
    return f"{sec // 60}:{sec % 60:02d}"


class _ReplayPlayer:
    """历史详情用的独立 mpv 实例（无窗口，只放声音）。

    带一个读属性的短超时，避免 mpv 未就绪时属性访问阻塞界面。
    """

    def __init__(self):
        self._p = None
        self._path = None
        self._ended = False

    def _ensure(self):
        if self._p is not None:
            return self._p
        if not mpv_backend.MPV_AVAILABLE:
            return None
        try:
            self._p = mpv_backend.mpv.MPV(
                vo="null", ao="auto", idle=True, config=False,
                input_default_bindings=False, input_vo_keyboard=False,
                osc=False, osd_level=0, terminal="no", really_quiet="yes",
                keep_open="always",
            )
        except Exception as e:
            print(f"[REPLAY] mpv 回放实例创建失败: {e}")
            self._p = None
        return self._p

    def load(self, path):
        p = self._ensure()
        if p is None:
            return False
        try:
            self._path = path
            self._ended = False
            p.command_async("loadfile", path, "replace")
            p.command_async("set", "pause", "no")
            p.command_async("set", "volume", 100)
            return True
        except Exception as e:
            print(f"[REPLAY] loadfile 失败: {e}")
            return False

    def _prop(self, name, default=None):
        p = self._p
        if p is None:
            return default
        try:
            v = getattr(p, name)
            return default if v is None else v
        except Exception:
            return default

    def pos(self):
        try:
            return float(self._prop("time_pos", 0.0) or 0.0)
        except (TypeError, ValueError):
            return 0.0

    def duration(self):
        try:
            return float(self._prop("duration", 0.0) or 0.0)
        except (TypeError, ValueError):
            return 0.0

    def busy(self):
        return bool(self._prop("core-idle", True) is False)

    def pause(self, on):
        if self._p is not None:
            try:
                self._p.pause = bool(on)
            except Exception:
                pass

    def paused(self):
        try:
            return bool(self._p.pause) if self._p is not None else False
        except Exception:
            return False

    def seek(self, seconds):
        if self._p is not None:
            try:
                self._p.command_async("seek", float(seconds), "absolute")
            except Exception:
                pass

    def stop(self):
        if self._p is not None:
            try:
                self._p.command_async("stop")
            except Exception:
                pass
        self._path = None
        self._ended = False

    def drop(self):
        """让实例随进程消失（不 terminate，避免退出阶段原生崩溃）。"""
        self.stop()
        self._p = None


_REPLAY_PLAYER = None


def _replay_player():
    global _REPLAY_PLAYER
    if _REPLAY_PLAYER is None and mpv_backend.MPV_AVAILABLE:
        _REPLAY_PLAYER = _ReplayPlayer()
    return _REPLAY_PLAYER


def replay_shutdown():
    """退出收尾：断开独立回放实例。"""
    global _REPLAY_PLAYER, _REPLAY_ACTIVE
    try:
        if _REPLAY_PLAYER is not None:
            _REPLAY_PLAYER.drop()
    except Exception:
        pass
    _REPLAY_PLAYER = None
    _REPLAY_ACTIVE = None


class AudioReplayWidget(QFrame):
    """一行「原文回放」按钮 + 进度条 + 时间。"""

    def __init__(self, resolve, label="原文回放", width=252, external=False, tint="#1565C0"):
        super().__init__()
        self._resolve = resolve
        self._path = None
        self._label = label
        self._external = external
        self._playing = False
        self._dragging = False
        self._pos = 0.0
        self._dur = 0.0
        self._seek_hold = 0.0
        self.setObjectName("replayRow")
        self.setStyleSheet("#replayRow{background:transparent;border:none;}")
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(9)

        self.btn = QPushButton(label)
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.setFixedHeight(30)
        bind_font(self.btn, 11, medium=True)
        self.btn.setIcon(QIcon(svg_pixmap(_ICON_VIDEO if external else _ICON_AUDIO, tint, 14)))
        self.btn.setIconSize(QSize(15, 15))
        self.btn.clicked.connect(lambda _c=False: self.toggle())
        self.btn.setStyleSheet(
            f"QPushButton {{ background:rgba(21,101,192,0.07);"
            f" border:1px solid rgba(21,101,192,0.30); border-radius:8px;"
            f" padding:0 12px; color:{tint}; }}"
            f"QPushButton:hover {{ background:rgba(21,101,192,0.13);"
            f" border-color:rgba(21,101,192,0.55); }}")
        h.addWidget(self.btn)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setValue(0)
        self.slider.setFixedHeight(16)
        self.slider.setStyleSheet(
            f"QSlider::groove:horizontal {{ background:rgba(21,101,192,0.16);"
            f" height:4px; border-radius:2px; }}"
            f"QSlider::sub-page:horizontal {{ background:{tint}; border-radius:2px; }}"
            f"QSlider::handle:horizontal {{ width:11px; height:11px; margin:-4px 0;"
            f" background:{tint}; border:2px solid #FFFFFF; border-radius:8px; }}")
        self.slider.sliderPressed.connect(self._on_drag_start)
        self.slider.sliderMoved.connect(self._on_drag_move)
        self.slider.sliderReleased.connect(self._on_drag_end)
        h.addWidget(self.slider, 1)

        self.time = QLabel("0:00 / 0:00")
        bind_font(self.time, 11)
        self.time.setStyleSheet(f"background:transparent; color:{tint};")
        h.addWidget(self.time)
        self.slider.setVisible(False)
        self.time.setVisible(False)
        self.setFixedWidth(width)

        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._tick)

    # ---------- 状态 ----------
    def _reset_ui(self, tip=None):
        self._playing = False
        self._dragging = False
        self._seek_hold = 0.0
        if self._timer.isActive():
            self._timer.stop()
        self.btn.setText(self._label)
        self.slider.setVisible(False)
        self.time.setVisible(False)
        self.slider.blockSignals(True)
        self.slider.setValue(0)
        self.slider.blockSignals(False)
        self.time.setText(tip or "0:00 / 0:00")

    def _safe_resolve(self):
        if self._path is None:
            try:
                self._path = self._resolve()
            except Exception as e:
                print(f"[REPLAY] 解析媒体路径失败: {e}")
                self._path = False
        return self._path or None

    def _open_externally(self, tip="用系统播放器打开"):
        path = self._safe_resolve()
        if not path or not os.path.isfile(path):
            self.btn.setText("找不到媒体")
            return
        try:
            self._path = None        # 允许下次重新解析
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception:
            self.btn.setText("无法打开")

    # ---------- 动作 ----------
    def toggle(self):
        global _REPLAY_ACTIVE
        if self._external:
            self._open_externally()
            return
        p = _replay_player()
        if _REPLAY_ACTIVE is not None and _REPLAY_ACTIVE is not self:
            _REPLAY_ACTIVE.stop(quiet=True)
        if self._playing:
            if p is None:
                self._reset_ui()
                return
            try:
                if p.busy():
                    now_paused = p.paused()
                    p.pause(not now_paused)
                    self.btn.setText("继续" if not now_paused else "暂停")
                    return
            except Exception as e:
                print(f"[REPLAY] 切换暂停失败: {e}")
            self._reset_ui()
            return
        path = self._safe_resolve()
        if not path or not os.path.isfile(path):
            self._open_externally()
            return
        self._start(p or _replay_player(), path)

    def _start(self, p, path):
        global _REPLAY_ACTIVE
        if p is None or not p.load(path):
            self._open_externally()
            return
        _REPLAY_ACTIVE = self
        self._playing = True
        self._dragging = False
        self._pos = 0.0
        self._dur = 0.0
        self._seek_hold = 0.0
        self.btn.setText("暂停")
        self.slider.setVisible(True)
        self.time.setVisible(True)
        self._tick()
        self._timer.start()

    def stop(self, quiet=False):
        global _REPLAY_ACTIVE
        p = _replay_player()
        if self._playing and p is not None:
            try:
                p.stop()
            except Exception:
                pass
        self._reset_ui()
        if _REPLAY_ACTIVE is self:
            _REPLAY_ACTIVE = None
        if not quiet:
            self.time.setText("0:00 / 0:00")

    # ---------- 进度 ----------
    def _on_drag_start(self):
        self._dragging = True
        self._seek_hold = 0.0

    def _on_drag_move(self, value):
        self._dragging = True
        if self._dur <= 0:
            return
        self._pos = value / 1000.0 * self._dur
        self.time.setText(f"{_fmt_mmss(self._pos)} / {_fmt_mmss(self._dur)}")

    def _on_drag_end(self):
        self._dragging = False
        if not self._playing or self._dur <= 0:
            return
        p = _replay_player()
        if p is not None:
            p.seek(self._pos)
        self._seek_hold = time.monotonic() + 0.5
        self.time.setText(f"{_fmt_mmss(self._pos)} / {_fmt_mmss(self._dur)}")

    def _tick(self):
        if not self._playing:
            return
        p = _replay_player()
        if p is None:
            self._reset_ui()
            return
        dur = p.duration()
        if dur > 0:
            self._dur = dur
        if self._dragging or time.monotonic() < self._seek_hold:
            if self._dur > 0:
                if not self._dragging:
                    self.slider.blockSignals(True)
                    self.slider.setValue(int(self._pos / self._dur * 1000))
                    self.slider.blockSignals(False)
                self.time.setText(f"{_fmt_mmss(self._pos)} / {_fmt_mmss(self._dur)}")
            return
        pos = p.pos()
        if self._dur > 0 and pos >= self._dur - 0.05:
            self.stop()
            return
        if not p.busy() and self._dur > 0 and pos <= 0.0:
            self.stop()
            return
        self._pos = pos
        if self._dur > 0:
            self.slider.blockSignals(True)
            self.slider.setValue(int(min(1.0, pos / self._dur) * 1000))
            self.slider.blockSignals(False)
        self.time.setText(f"{_fmt_mmss(pos)} / {_fmt_mmss(self._dur)}")

    def hideEvent(self, e):
        if self._playing:
            self.stop(quiet=True)
        super().hideEvent(e)
