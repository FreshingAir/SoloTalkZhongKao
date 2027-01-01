# -*- coding: utf-8 -*-
"""Android 音频：播放（QMediaPlayer）与录音（QAudioSource → 16k 单声道 PCM16 wav）。"""
import array
import os
import sys
import wave

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtMultimedia import (QAudioFormat, QAudioOutput, QAudioSource,
                                  QMediaDevices, QMediaPlayer)

from .util import log

TARGET_RATE = 16000


class AudioPlayer(QObject):
    """mpv 播放器的 Android 替代：QMediaPlayer + QAudioOutput。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._player = QMediaPlayer(self)
        self._out = QAudioOutput(self)
        self._out.setVolume(1.0)
        self._player.setAudioOutput(self._out)
        self._cb = None
        self._token = 0
        self._dur_ms = 0
        self._player.mediaStatusChanged.connect(self._on_status)
        self._player.errorOccurred.connect(self._on_error)

    def play(self, path, on_done=None, fallback_ms=0):
        self.stop()
        self._token += 1
        token = self._token
        self._cb = on_done
        log("[PLAY] %s" % path)
        try:
            self._player.setSource(QUrl.fromLocalFile(path))
            self._player.play()
        except Exception as e:
            log("[PLAY] 异常: %r" % (e,))
            QTimer.singleShot(100, lambda t=token: self._finish(t))
            return
        if fallback_ms and fallback_ms > 0:
            QTimer.singleShot(fallback_ms, lambda t=token: self._finish(t))

    def stop(self):
        self._token += 1
        self._cb = None
        try:
            self._player.stop()
        except Exception:
            pass

    def _on_status(self, status):
        try:
            st = QMediaPlayer.MediaStatus
            if status == st.EndOfMedia:
                self._finish(self._token)
            elif status == st.InvalidMedia:
                log("[PLAY] InvalidMedia")
                self._finish(self._token)
            elif status == st.LoadedMedia:
                self._dur_ms = int(self._player.duration() or 0)
                log("[PLAY] loaded duration=%d ms" % self._dur_ms)
                if self._dur_ms > 0 and self._cb is not None:
                    token = self._token
                    QTimer.singleShot(self._dur_ms + 6000,
                                      lambda t=token: self._finish(t))
        except Exception as e:
            log("[PLAY] status 处理异常: %r" % (e,))

    def _on_error(self, err, errstr=""):
        log("[PLAY] error %r %s" % (err, errstr))
        self._finish(self._token)

    def _finish(self, token):
        if token != self._token:
            return
        cb = self._cb
        self._cb = None
        if cb is not None:
            QTimer.singleShot(0, cb)


def _convert_to_16k_mono_int16(raw, rate, channels, sample_format_name, endian="<"):
    """把采集到的 PCM 转成 16k 单声道 int16。"""
    if channels == 1 and rate == TARGET_RATE and "Int16" in sample_format_name:
        usable = len(raw) // 2 * 2
        return raw[:usable]
    name = sample_format_name
    if "Float" in name:
        a = array.array("f")
        a.frombytes(raw[:len(raw) // 4 * 4])
        samples = [float(x) for x in a]
    elif "Int32" in name:
        a = array.array("i")
        a.frombytes(raw[:len(raw) // 4 * 4])
        samples = [x / 2147483648.0 for x in a]
    elif "Int16" in name:
        a = array.array("h")
        a.frombytes(raw[:len(raw) // 2 * 2])
        samples = [x / 32768.0 for x in a]
    else:  # UInt8
        samples = [(b - 128) / 128.0 for b in raw]
    if channels > 1:
        n = len(samples) // channels
        samples = [sum(samples[i * channels:(i + 1) * channels]) / channels for i in range(n)]
    if rate != TARGET_RATE and rate > 0 and samples:
        n_out = int(len(samples) * TARGET_RATE / rate)
        step = rate / float(TARGET_RATE)
        out = [0.0] * n_out
        ns = len(samples)
        for i in range(n_out):
            pos = i * step
            j = int(pos)
            frac = pos - j
            s0 = samples[j] if j < ns else 0.0
            s1 = samples[j + 1] if j + 1 < ns else s0
            out[i] = s0 + (s1 - s0) * frac
        samples = out
    a = array.array("h", [max(-32768, min(32767, int(x * 32767.0))) for x in samples])
    if sys.byteorder == "big":
        a.byteswap()
    return a.tobytes()


class Recorder(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._source = None
        self._io = None
        self._buf = bytearray()
        self._rate = TARGET_RATE
        self._channels = 1
        self._sfmt_name = "Int16"
        self.active = False
        self.last_error = ""
        self._on_ready = self._read_ready

    def start(self):
        self.stop(silent=True)
        self._buf = bytearray()
        self.last_error = ""
        dev = QMediaDevices.defaultAudioInput()
        if dev.isNull():
            self.last_error = "未检测到麦克风输入设备"
            log("[REC] " + self.last_error)
            return False, self.last_error
        log("[REC] device=%s desc=%s" % (dev.id() and bytes(dev.id()).decode("utf-8", "ignore"), dev.description()))
        fmt = QAudioFormat()
        fmt.setSampleRate(TARGET_RATE)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not dev.isFormatSupported(fmt):
            pref = dev.preferredFormat()
            log("[REC] 16k 不支持，改用设备偏好 rate=%s ch=%s fmt=%s"
                % (pref.sampleRate(), pref.channelCount(), pref.sampleFormat()))
            fmt = QAudioFormat()
            fmt.setSampleRate(pref.sampleRate())
            fmt.setChannelCount(1)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            if not dev.isFormatSupported(fmt):
                fmt = pref
        self._rate = int(fmt.sampleRate())
        self._channels = int(fmt.channelCount())
        self._sfmt_name = str(fmt.sampleFormat())
        try:
            self._source = QAudioSource(dev, fmt, self)
            try:
                self._source.setVolume(1.0)
            except Exception:
                pass
            self._io = self._source.start()
            if self._io is None:
                self.last_error = "QAudioSource.start 返回空（可能缺少录音权限或被占用）"
                log("[REC] " + self.last_error)
                self._source = None
                return False, self.last_error
            self._io.readyRead.connect(self._on_ready)
            self.active = True
            log("[REC] started rate=%d ch=%d fmt=%s" % (self._rate, self._channels, self._sfmt_name))
            return True, ""
        except Exception as e:
            self.last_error = "录音启动异常: %r" % (e,)
            log("[REC] " + self.last_error)
            self.stop(silent=True)
            return False, self.last_error

    def _read_ready(self):
        try:
            if self._io is None:
                return
            data = self._io.readAll()
            if data is not None and len(data) > 0:
                self._buf.extend(bytes(data))
        except Exception as e:
            log("[REC] read 异常: %r" % (e,))

    def stop(self, silent=False):
        was = self.active
        self.active = False
        if self._io is not None:
            try:
                self._io.readyRead.disconnect(self._on_ready)
            except Exception:
                pass
            try:
                rest = self._io.readAll()
                if rest is not None and len(rest) > 0:
                    self._buf.extend(bytes(rest))
            except Exception:
                pass
            self._io = None
        if self._source is not None:
            try:
                self._source.stop()
            except Exception:
                pass
            self._source = None
        raw = bytes(self._buf)
        self._buf = bytearray()
        if silent:
            return b""
        if was:
            log("[REC] stopped raw_bytes=%d" % len(raw))
        if not raw:
            return b""
        try:
            pcm = _convert_to_16k_mono_int16(raw, self._rate, self._channels, self._sfmt_name)
            log("[REC] converted pcm16k_bytes=%d" % len(pcm))
            return pcm
        except Exception as e:
            log("[REC] 转换异常: %r" % (e,))
            return b""


def save_wav(path, pcm16_bytes, rate=TARGET_RATE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm16_bytes)
