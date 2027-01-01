# -*- coding: utf-8 -*-
"""Android 版播放后端：用 QtMultimedia 实现与桌面版 mpv_process 相同的播放器接口。

桌面版通过子进程 + libmpv 播放（mpv_process.get_mpv_process()），UI 层只依赖这些方法：
    prewarm / set_hwnd / play / play_sfx / stop_sfx / set_volume / stop / release
    on_ended / on_playing / pause / seek / get_pos / get_duration / is_playing / is_paused
    probe_duration
Android 不支持 libmpv，这里用 QMediaPlayer + QAudioOutput（音效另用一个实例）实现同名接口；
视频画面通过 QVideoSink 输出 QVideoFrame，由练习页的 video_frame 里的 QLabel 逐帧显示。
"""

import os
import time

from PySide6.QtCore import QObject, QEventLoop, QTimer, QUrl
try:
    from PySide6.QtMultimedia import (QAudioOutput, QMediaPlayer, QVideoSink)
    _MM_OK = True
    _MM_ERR = ""
except Exception as _e:  # 桌面/无多媒体库环境（仅用于开发期离屏联调）
    QAudioOutput = QMediaPlayer = QVideoSink = None
    _MM_OK = False
    _MM_ERR = repr(_e)


def _clamp_vol(vol):
    try:
        v = float(vol) / 100.0
    except Exception:
        v = 1.0
    return max(0.0, min(1.0, v))


class AndroidMpvProcess(QObject):
    """单例播放器代理：接口与桌面版 MpvProcess 对齐。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.on_ended = None
        self.on_playing = None
        self._hwnd = 0
        self._vol = 100
        self._token = 0
        self._active = False
        self._paused = False
        self._dur_ms = 0
        self._watchdog = QTimer(self)
        self._watchdog.setSingleShot(True)
        self._watchdog.timeout.connect(self._on_watchdog)
        self.video_sink = None
        if not _MM_OK:
            print("[ANDROID-MPV] QtMultimedia 不可用，播放进入模拟模式: %s" % _MM_ERR)
            self._player = self._out = self._sfx_player = self._sfx_out = None
            return

        self._player = QMediaPlayer(self)
        self._out = QAudioOutput(self)
        self._out.setVolume(1.0)
        self._player.setAudioOutput(self._out)
        self.video_sink = QVideoSink(self)
        try:
            self._player.setVideoSink(self.video_sink)
        except Exception:
            pass
        self._player.mediaStatusChanged.connect(self._on_status)
        self._player.errorOccurred.connect(self._on_error)

        self._sfx_player = QMediaPlayer(self)
        self._sfx_out = QAudioOutput(self)
        self._sfx_out.setVolume(1.0)
        self._sfx_player.setAudioOutput(self._sfx_out)
        self._sfx_player.mediaStatusChanged.connect(self._on_sfx_status)
        self._sfx_player.errorOccurred.connect(self._on_sfx_error)

    # ---------- 生命周期 ----------
    def prewarm(self):
        return True

    def release(self):
        try:
            self._watchdog.stop()
        except Exception:
            pass
        self._active = False
        self._paused = False
        self.on_ended = None
        self.on_playing = None
        if not _MM_OK:
            return
        for p in (self._player, self._sfx_player):
            try:
                p.stop()
                p.setSource(QUrl())
            except Exception:
                pass

    # ---------- 画布 / 音量 ----------
    def set_hwnd(self, hwnd):
        try:
            self._hwnd = int(hwnd or 0)
        except Exception:
            self._hwnd = 0
        return True

    def set_volume(self, vol):
        self._vol = int(vol)
        if _MM_OK:
            try:
                self._out.setVolume(_clamp_vol(vol))
            except Exception:
                pass
        return True

    # ---------- 播放 ----------
    def play(self, path, volume=None):
        try:
            if not path or not os.path.isfile(path):
                print("[ANDROID-MPV] 文件不存在: %r" % (path,))
                return False
            self._token += 1
            self._watchdog.stop()
            self._active = True
            self._paused = False
            self._dur_ms = 0
            if not _MM_OK:
                # 模拟：约 0.8 秒后自然结束，便于在开发机上自动跑通考试流程
                print("[ANDROID-MPV] (模拟播放) %s" % os.path.basename(path))
                self._watchdog.start(800)
                return True
            self._out.setVolume(_clamp_vol(self._vol if volume is None else volume))
            self._player.stop()
            self._player.setSource(QUrl.fromLocalFile(path))
            self._player.setPosition(0)
            self._player.play()
            print("[ANDROID-MPV] play %s" % os.path.basename(path))
            return True
        except Exception as e:
            print("[ANDROID-MPV] play 失败: %r" % (e,))
            return False

    def play_sfx(self, path, volume=100):
        try:
            if not path or not os.path.isfile(path):
                return False
            if not _MM_OK:
                return True
            self._sfx_player.stop()
            self._sfx_out.setVolume(_clamp_vol(volume))
            self._sfx_player.setSource(QUrl.fromLocalFile(path))
            self._sfx_player.play()
            return True
        except Exception as e:
            print("[ANDROID-MPV] play_sfx 失败: %r" % (e,))
            return False

    def stop_sfx(self):
        if _MM_OK:
            try:
                self._sfx_player.stop()
            except Exception:
                pass
        return True

    def stop(self):
        self._token += 1
        self._active = False
        self._paused = False
        try:
            self._watchdog.stop()
        except Exception:
            pass
        if _MM_OK:
            try:
                self._player.stop()
            except Exception:
                pass
        return True

    # ---------- 回放控件需要的查询 / 控制 ----------
    def get_pos(self):
        if not _MM_OK:
            return 0.0
        try:
            return max(0.0, self._player.position() / 1000.0)
        except Exception:
            return 0.0

    def get_duration(self):
        if not _MM_OK:
            return 0.0
        try:
            d = self._player.duration()
            if d and d > 0:
                return d / 1000.0
        except Exception:
            pass
        return (self._dur_ms / 1000.0) if self._dur_ms else 0.0

    def is_playing(self):
        return bool(self._active and not self._paused)

    def is_paused(self):
        return bool(self._active and self._paused)

    def pause(self, on=True):
        if not _MM_OK:
            self._paused = bool(on) and self._active
            return True
        try:
            if on:
                if self._active and not self._paused:
                    self._player.pause()
                    self._paused = True
            else:
                if self._active and self._paused:
                    self._player.play()
                    self._paused = False
        except Exception:
            pass
        return True

    def seek(self, seconds):
        if not _MM_OK:
            return True
        try:
            self._player.setPosition(int(max(0.0, float(seconds)) * 1000))
        except Exception:
            pass
        return True

    # ---------- 事件 ----------
    def _finish(self):
        if not self._active:
            return
        self._active = False
        self._paused = False
        try:
            self._watchdog.stop()
        except Exception:
            pass
        cb = self.on_ended
        if cb is not None:
            try:
                cb()
            except Exception as e:
                print("[ANDROID-MPV] on_ended 回调异常: %r" % (e,))

    def _on_watchdog(self):
        # 兜底：媒体结束事件偶尔丢失时，按已知时长强制结束，避免流程卡住
        if self._active and not self._paused:
            print("[ANDROID-MPV] watchdog 触发：强制结束")
            self._finish()

    def _on_status(self, status):
        try:
            st = QMediaPlayer.MediaStatus
            if status == st.LoadedMedia:
                try:
                    self._dur_ms = int(self._player.duration() or 0)
                except Exception:
                    self._dur_ms = 0
                print("[ANDROID-MPV] loaded dur=%dms" % self._dur_ms)
                if self._active and self._dur_ms > 0:
                    self._watchdog.start(self._dur_ms + 6000)
                cb = self.on_playing
                if cb is not None:
                    try:
                        cb()
                    except Exception:
                        pass
            elif status == st.EndOfMedia:
                self._finish()
            elif status == st.InvalidMedia:
                print("[ANDROID-MPV] InvalidMedia")
                self._finish()
        except Exception as e:
            print("[ANDROID-MPV] status 处理异常: %r" % (e,))

    def _on_error(self, err, errstr=""):
        print("[ANDROID-MPV] error %r %s" % (err, errstr))
        if self._active:
            QTimer.singleShot(0, self._finish)

    def _on_sfx_status(self, status):
        try:
            if status == QMediaPlayer.MediaStatus.EndOfMedia:
                self._sfx_player.stop()
        except Exception:
            pass

    def _on_sfx_error(self, err, errstr=""):
        print("[ANDROID-MPV] sfx error %r %s" % (err, errstr))

    # ---------- 时长探测（Part A 视频时长） ----------
    def probe_duration(self, path):
        if not path or not os.path.isfile(path) or not _MM_OK:
            return None
        probe = None
        loop = None
        try:
            probe = QMediaPlayer(self)
            loop = QEventLoop(self)
            state = {"done": False, "dur": 0}

            def _on_st(s):
                st = QMediaPlayer.MediaStatus
                if s in (st.LoadedMedia, st.BufferedMedia, st.BufferingMedia):
                    d = probe.duration()
                    if d and d > 0:
                        state["dur"] = d
                        state["done"] = True
                        loop.quit()
                elif s in (st.InvalidMedia, st.EndOfMedia):
                    state["done"] = True
                    loop.quit()

            probe.mediaStatusChanged.connect(_on_st)
            probe.errorOccurred.connect(lambda *_a: loop.quit())
            probe.setSource(QUrl.fromLocalFile(path))
            QTimer.singleShot(1800, loop.quit)
            loop.exec_()
            if state["dur"] > 0:
                return state["dur"] / 1000.0
        except Exception as e:
            print("[ANDROID-MPV] probe_duration 异常: %r" % (e,))
        finally:
            try:
                probe.stop()
                probe.setSource(QUrl())
                probe.deleteLater()
            except Exception:
                pass
        return None


_MPV_PROC = None


def get_mpv_process():
    global _MPV_PROC
    if _MPV_PROC is None:
        _MPV_PROC = AndroidMpvProcess()
    return _MPV_PROC


def _worker_main():
    """兼容入口：Android 版没有独立播放子进程。"""
    return 0
