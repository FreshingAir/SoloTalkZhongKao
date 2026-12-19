# -*- coding: utf-8 -*-
"""录音：麦克风采集与 wav 落盘。"""

import os
import wave
import datetime

import numpy as np
import sounddevice as sd

from ...config import RECORDINGS_DIR, SAMPLE_RATE
from ..theme import ICON_WARN, SUB, FluentMessageDialog


def has_microphone():
    """检测系统是否存在可用的音频输入设备（麦克风）。"""
    try:
        devices = sd.query_devices()
    except Exception:
        return False
    if isinstance(devices, dict):
        devices = [devices]
    for dev in devices or []:
        try:
            if int(dev.get("max_input_channels", 0)) > 0:
                return True
        except Exception:
            continue
    return False


class RecordingMixin:
    """把麦克风输入累积成帧，结束时写成 16bit/16kHz 单声道 wav。"""

    def _prompt_microphone_paused(self, message):
        """检测不到麦克风时的弹窗：暂停流程，返回 True 表示重试，False 表示退出本次练习。"""
        dlg = FluentMessageDialog(
            self, "未检测到麦克风", message,
            informative="请检查麦克风是否已连接并被系统识别；连接好后点「重试」，或退出本次练习。",
            icon=ICON_WARN, icon_color="#E6A23C",
            buttons=(("退出本次练习", "secondary", "exit"),
                     ("重试", "primary", "retry")),
            default_key="retry")
        dlg.exec_()
        return dlg.clicked_key == "retry"

    def _ensure_microphone(self):
        """开始练习前检测麦克风；未检测到则弹窗提示并暂停流程，等待用户重试或退出。"""
        if has_microphone():
            return True
        message = "软件检测不到可用的麦克风，已暂停当前流程。"
        while True:
            if not self._prompt_microphone_paused(message):
                return False
            if has_microphone():
                return True
            message = "仍未检测到可用的麦克风，请检查设备连接后重试。"

    def _start_recording(self):
        """开始录音；检测不到麦克风时弹窗提示并暂停流程。

        返回 True 表示录音已开始；False 表示用户选择退出本次练习，调用方应直接返回。
        """
        while True:
            # 不再先枚举设备（sd.query_devices 会阻塞主线程导致提示音后卡顿），
            # 直接尝试打开输入流；失败时再弹窗暂停流程
            self._audio_frames = []
            self._is_recording = True
            # 进度条分母交给紧接着的 _set_timer() 用真实秒数填
            self._rec_total = 0.0
            self._set_recording_foot(True)
            self._update_skip_label()
            self._update_nav_buttons()

            def callback(indata, frames, time_info, status):
                if self._is_recording:
                    self._audio_frames.append(indata.copy())

            stream = None
            try:
                stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1,
                                        dtype='int16', callback=callback)
                stream.start()
                self._stream = stream
                break
            except Exception as e:
                print(f"[REC] 无法打开麦克风: {e}")
                if stream is not None:
                    try:
                        stream.stop()
                        stream.close()
                    except Exception:
                        pass
                self._is_recording = False
                self.timer.stop()
                self._set_recording_foot(False)
                self._update_skip_label()
                self._update_nav_buttons()
                if not self._prompt_microphone_paused(
                        f"无法打开麦克风：{e}\n已暂停当前流程。"):
                    self.abort_exam()
                    return False

        if getattr(self, "display_stack", None) is None or \
                self.display_stack.currentWidget() != getattr(self, "video_container", None):
            self.sub_label.setText("● 录音中…")
            self.sub_label.setStyleSheet("color:#C0392B; background:transparent;")
        return True

    def _stop_recording(self):
        self._is_recording = False
        self._set_recording_foot(False)
        self._update_skip_label()
        self._update_nav_buttons()
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if getattr(self, "display_stack", None) is None or \
                self.display_stack.currentWidget() != getattr(self, "video_container", None):
            self.sub_label.setText("")
            self.sub_label.setStyleSheet("color:%s; background:transparent;" % SUB)

    def stop_recording(self):
        self._stop_recording()

    def _save_recording(self, label):
        """把当前缓冲写盘，返回文件路径；无音频数据时返回 None。"""
        package_name = self.pkg.meta.get('name', 'unknown') if self.pkg else 'unknown'
        safe_name = "".join(c for c in package_name
                            if c.isalnum() or c in (' ', '-', '_')).rstrip() or "untitled"
        base_dir = os.path.join(RECORDINGS_DIR, safe_name)
        os.makedirs(base_dir, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        fname = f"{safe_name}_{label}_{ts}.wav"
        path = os.path.join(base_dir, fname)
        if self._audio_frames:
            data = np.concatenate(self._audio_frames)
            with wave.open(path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(data.astype(np.int16).tobytes())
            return path
        return None

    def _finalize_current_recording(self):
        """录音中跳过/中途退出时，把当前已录内容保存到对应槽位（无数据则不动原槽位）。"""
        if not getattr(self, "_is_recording", False):
            return
        self._stop_recording()
        phase = self._current_phase
        if phase == "partA":
            path = self._save_recording("PartA")
            if path:
                self.session.partA_recording = path
        elif phase == "partB":
            moments = getattr(self, "_b_moments", []) or []
            idx = getattr(self, "_b_step", 0)
            if 0 <= idx < len(moments):
                m = moments[idx]
                t = m.get("t")
                if t == "secA_q":
                    seg, q = m.get("seg", 0), m.get("q", 0)
                    path = self._save_recording(f"PartB_SecA{seg + 1}_Q{q + 1}")
                    if path:
                        while len(self.session.partB_secA_recordings) <= seg * 2 + q:
                            self.session.partB_secA_recordings.append(None)
                        self.session.partB_secA_recordings[seg * 2 + q] = path
                elif t == "secB_q":
                    q = m.get("q", 0)
                    path = self._save_recording(f"PartB_SecB_Q{q + 1}")
                    if path:
                        while len(self.session.partB_secB_recordings) <= q:
                            self.session.partB_secB_recordings.append(None)
                        self.session.partB_secB_recordings[q] = path
        elif phase == "partC":
            if getattr(self, "_c_step", 0) == 6:
                path = self._save_recording("PartC_Retelling")
                if path:
                    self.session.partC_secA_recording = path
            elif (getattr(self, "_c_step", 0) >= 7
                  and getattr(self, "_secB_stage", "") == "record"):
                idx = getattr(self, "_secB_idx", 0)
                path = self._save_recording(f"PartC_SecB_Q{idx + 1}")
                if path:
                    while len(self.session.partC_secB_recordings) <= idx:
                        self.session.partC_secB_recordings.append(None)
                    self.session.partC_secB_recordings[idx] = path
