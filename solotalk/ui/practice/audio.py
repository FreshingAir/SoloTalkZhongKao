# -*- coding: utf-8 -*-
"""音频播放与 TTS：负责“放音”这一件事，不含考试流程。

播放后端是 mpv（libmpv-2.dll，见 solotalk/mpv_backend.py），取代了旧版 pygame.mixer：
mpv 可播视频/音频，也支持 Part A 的视频嵌入与原文回放。
"""

import os
import threading

from PyQt5.QtCore import QTimer

from ...paths import resolve_resource_file
from ...tts import (EDGE_TTS_AVAILABLE, tts_cached_path,
                    speak_blocking, tts_generate_audio)
from ..theme import ICON_WARN, notify


class AudioMixin:
    """TTS 异步生成 + mpv 播放 + 播放结束回调。"""

    # ---------- TTS 管理 ----------
    def _start_tts(self, text, signal=None, force_fallback=False, dialogue=True):
        self._cancel_tts()
        token = self._tts_token          # 本次任务代次，跳过/上一步会使其作废
        self._tts_stop_event = threading.Event()
        self._tts_thread = threading.Thread(
            target=self._tts_runner,
            args=(text, signal, force_fallback, dialogue, token))
        self._tts_thread.daemon = True
        self._tts_thread.start()

    def _tts_runner(self, text, signal, force_fallback=False, dialogue=True, token=None):
        """优先用 edge-tts 生成 mp3 再播放，失败则回退系统语音（阻塞朗读）。

        dialogue=True 时，文本里以 "W:" / "M:" 开头的行分别用女声 / 男声朗读。
        token 标识本次任务：用户已经跳过/返回时旧任务的结果不再播放，否则迟到的
        朗读会覆盖当前步骤，甚至把流程直接推进到下一步（例如直接进入录音）。
        生成的音频文件会保留下来，下次练习同一题目直接复用。
        """
        if token is not None and token != self._tts_token:
            return
        if not force_fallback and EDGE_TTS_AVAILABLE and text and text.strip():
            out = tts_cached_path(text, dialogue)
            if tts_generate_audio(text, out, dialogue):
                if token is not None and token != self._tts_token:
                    return          # 已过期：不播放，音频保留供下次复用
                self._tts_done_signal = signal
                self._tts_done_token = token
                self._tts_tmp_file = out
                self.signal_tts_file_ready.emit(
                    out, self._tts_token if token is None else token)
                return
        speak_blocking(text, self._tts_stop_event, dialogue)
        if signal and (token is None or token == self._tts_token):
            signal.emit()

    def _on_tts_file_ready(self, path, token=None):
        if self._teardown_done:
            return
        if token is not None and token != self._tts_token:
            # 过期任务（已被跳过/上一步取消）：不播放、不打断当前步骤，音频保留
            return
        if not path or not os.path.exists(path):
            sig = getattr(self, "_tts_done_signal", None)
            self._tts_done_signal = None
            self._tts_done_token = None
            if sig:
                sig.emit()
            return
        self._audio_callback = self._tts_file_done
        self._play_file(path)

    def _tts_file_done(self):
        token = getattr(self, "_tts_done_token", None)
        sig = getattr(self, "_tts_done_signal", None)
        self._tts_done_signal = None
        self._tts_done_token = None
        self._tts_tmp_file = None        # 音频文件保留，供下次练习复用
        if sig and (token is None or token == self._tts_token):
            sig.emit()

    def _cancel_tts(self):
        self._tts_token += 1             # 让在途任务作废，其完成信号将被忽略
        if self._tts_stop_event:
            self._tts_stop_event.set()
            self._tts_stop_event = None

    def _set_tts_callback(self, callback):
        self._tts_next_callback = callback
        try:
            self.signal_tts_next.disconnect()
        except Exception:
            pass
        self.signal_tts_next.connect(self._on_tts_next)

    def _on_tts_next(self):
        if self._teardown_done:
            return
        if self._tts_next_callback:
            cb = self._tts_next_callback
            self._tts_next_callback = None
            cb()

    # ---------- 通用音频 ----------
    def _speak_instruction(self, text, on_done):
        """播放一句口头指令，播完后执行 on_done。

        注意：这里必须把 signal_tts_next 作为“播放完成信号”传给 _start_tts。
        真实实现中 `_start_tts(text, None)` 播放结束后不会发出任何信号，
        会导致考试流程永久停在该步骤，所以引导语一律走本方法。
        """
        self._set_tts_callback(on_done)
        self._start_tts(text, self.signal_tts_next)

    def _play_audio_by_source(self, source_type, tts_text, audio_path, callback,
                              dialogue=True):
        """按题目包的音频来源（tts / audio）播放，结束后调用 callback。

        dialogue=True 时，TTS 文本里以 "W:" / "M:" 开头的行分别用女声 / 男声朗读。
        """
        if source_type == "tts":
            self._set_tts_callback(callback)
            self._start_tts(tts_text, self.signal_tts_next, dialogue=dialogue)
        else:
            if audio_path and os.path.exists(audio_path):
                self._audio_callback = callback
                self._play_file(audio_path)
            else:
                notify(self, "音频文件不存在", "该题目的音频文件缺失，本步骤已跳过。",
                       icon=ICON_WARN)
                callback()

    def _play_beep(self, callback, **kwargs):
        """开始录音前的提示音：播完再触发 callback（提示音缺失时立即触发）。

        提示音是过场音：播放时不切显示栈（Part A 视频画面、Part B/C 题目界面保持不动）。
        优先用 material/startRecordDing.mp3，找不到时退回 di.mp3；
        触发用定时器兜底（极短音频的结束事件可能延迟），定时器按「代次」作废，
        提示音期间被跳过/上一步/重开时不会误触发已过期的回调。
        提示音期间「跳过」按钮置灰（避免在过场音上操作引发竞态）。
        """
        self._cancel_beep_timer()
        self._beep_token += 1
        token = self._beep_token

        def _beep_cb(**kwargs):
            # 正被调用的回调标记当前提示音（避免在 fire_once 内部 _update_nav_buttons 时被当成过期）
            self._beep_running = True
            try:
                callback(**kwargs)
            finally:
                self._beep_running = False

        resolved = (resolve_resource_file(os.path.join("material", "startRecordDing.mp3"))
                    or resolve_resource_file(os.path.join("material", "di.mp3")))
        fired = [False]

        def fire_once():
            if token != self._beep_token:
                return          # 已被跳过 / 上一步 / 重开作废
            if fired[0]:
                return
            fired[0] = True
            self._beep_timer = None
            self._beep_pending = False
            self._update_nav_buttons()
            _beep_cb(**kwargs)

        if resolved and os.path.isfile(resolved):
            self._beep_pending = True
            self._update_nav_buttons()
            try:
                # 提示音直接走 mpv 子进程（与主播放器同一个隔离进程）：主进程不再碰 libmpv，
                # 提示音 / 跳过 / 视频高频切换也不会把界面带崩
                player = getattr(self, "player", None)
                if player is not None:
                    player.set_volume(100)
                    player.play(resolved)
            except Exception:
                pass
            # 按提示音真实时长计时（探测结果按文件缓存），播完再触发回调
            delay_ms = self._beep_duration_ms(resolved) + 120
            self._beep_timer = QTimer(self)
            self._beep_timer.setSingleShot(True)
            self._beep_timer.timeout.connect(fire_once)
            self._beep_timer.start(max(200, int(delay_ms)))
        else:
            _beep_cb(**kwargs)

    def _cancel_beep_timer(self):
        """作废正在等待的提示音定时器（不触发回调），并停掉短音效播放。"""
        if not getattr(self, "_beep_running", False):
            self._beep_token += 1
        t = getattr(self, "_beep_timer", None)
        if t is not None:
            try:
                t.stop()
            except Exception:
                pass
            self._beep_timer = None
        player = getattr(self, "player", None)
        if player is not None:
            try:
                player.stop()
            except Exception:
                pass
        self._beep_pending = False

    def _beep_duration_ms(self, path):
        """提示音时长（毫秒，带缓存）；探测失败按 800ms 兜底。"""
        cache = getattr(self, "_beep_dur_cache", None)
        if cache is None:
            cache = {}
            self._beep_dur_cache = cache
        try:
            st = os.stat(path)
            key = (st.st_mtime_ns, st.st_size)
        except Exception:
            key = None
        hit = cache.get(path)
        if hit and hit[0] == key:
            return hit[1]
        ms = 800
        # 提示音时长用子进程探测（主进程不加载 libmpv，Win7 上才不会再报 DLL 找不到）
        try:
            player = getattr(self, "player", None)
            dur = None
            if player is not None and hasattr(player, "probe_duration"):
                dur = player.probe_duration(path)
            if not dur:
                from ...mpv_process import get_mpv_process
                dur = get_mpv_process().probe_duration(path)
            dur = float(dur or 0)
            if dur > 0:
                ms = int(round(dur * 1000))
        except Exception:
            pass
        cache[path] = (key, ms)
        return ms

    def _stop_video(self):
        """停止当前播放（mpv：静音 → stop → 卸掉媒体）。"""
        try:
            self._audio_end_timer.stop()
        except Exception:
            pass
        player = getattr(self, "player", None)
        if player is None:
            return
        try:
            player.set_volume(0)
            player.stop()
            self._audio_callback = None
            player.set_volume(100)
        except Exception as e:
            print("[MPV] 停止播放失败：", e)

    def _play_file(self, path, on_end=None):
        """用 mpv 播放一个音视频文件；播完触发 _audio_callback。"""
        player = getattr(self, "player", None)
        if player is None:
            print("[MPV] 播放器未初始化，跳过播放：", path)
            cb = getattr(self, "_audio_callback", None)
            self._audio_callback = None
            if cb:
                QTimer.singleShot(0, cb)
            return
        try:
            self._audio_callback = on_end if on_end is not None else self._audio_callback
            self._ensure_video_hwnd()
            player.set_volume(100)
            if not player.play(path):
                raise RuntimeError("loadfile 失败")
        except Exception as e:
            print("播放失败：", e)
            cb = self._audio_callback
            self._audio_callback = None
            if cb:
                QTimer.singleShot(0, cb)

    # ---------- mpv 播放事件（由 mpv 事件线程经信号转回主线程） ----------
    def _ensure_video_hwnd(self):
        """把 mpv 的嵌入画布句柄绑定到播放器（始终绑 video_frame，避免另开独立窗口）。"""
        vf = getattr(self, "video_frame", None)
        if vf is None or getattr(self, "player", None) is None:
            return
        try:
            hwnd = int(vf.winId())
            if hwnd:
                self.player.set_hwnd(hwnd)
        except Exception:
            pass

    def _on_player_ended(self):
        """（主线程）mpv 播放自然结束：推进下一步。"""
        if self._teardown_done or not getattr(self, "_exam_active", False):
            return
        if self._audio_callback:
            cb = self._audio_callback
            self._audio_callback = None
            QTimer.singleShot(0, cb)
        elif getattr(self, "_vid_callback", None):
            cb = self._vid_callback
            self._vid_callback = None
            QTimer.singleShot(0, cb)

    def _on_player_playing(self):
        """（主线程）mpv 已加载并起播：目前无需处理，留作扩展点。"""
        return

    # ---------- Part A 视频播放（视频显示区 / 只放声不显示 / 静音播放） ----------
    def _show_video_stage(self):
        """把显示栈切到视频区（Part A 观看/朗读时显示视频画面）。"""
        stack = getattr(self, "display_stack", None)
        vc = getattr(self, "video_container", None)
        if stack is not None and vc is not None:
            if stack.currentWidget() is not vc:
                stack.setCurrentWidget(vc)

    def _show_text_stage(self):
        stack = getattr(self, "display_stack", None)
        td = getattr(self, "text_display", None)
        if stack is not None and td is not None:
            if stack.currentWidget() is not td:
                stack.setCurrentWidget(td)

    def _play_video(self, path, silent=False, show_window=True, on_end=None):
        """播放 Part A 视频：show_window=False 时只放声音（显示区保持文本），silent=True 静音。"""
        if not path or not os.path.exists(path):
            if on_end:
                QTimer.singleShot(0, on_end)
            return
        player = getattr(self, "player", None)
        if player is None:
            if on_end:
                QTimer.singleShot(0, on_end)
            return
        self._ensure_video_hwnd()
        if show_window:
            self._show_video_stage()
        else:
            self._show_text_stage()
        self._vid_callback = on_end
        player.set_volume(0 if silent else 100)
        if not player.play(path):
            if on_end:
                cb = self._vid_callback
                self._vid_callback = None
                QTimer.singleShot(0, cb)
            return
        if not silent:
            QTimer.singleShot(80, lambda: self._delayed_volume(100))

    def _delayed_volume(self, vol):
        if self._teardown_done:
            return
        player = getattr(self, "player", None)
        if player is not None:
            try:
                player.set_volume(vol)
            except Exception:
                pass
