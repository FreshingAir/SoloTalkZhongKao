# -*- coding: utf-8 -*-
"""Part A 模仿朗读流程（听指令 → 听短文/看视频 → 准备 → 朗读 → 录音结束）。

题目包有两种内容来源：
- audio_source_type == "tts"：电脑朗读短文文本（无视频时把文字显示在文本框）；
- 上传了视频/音频（partA_audio_path 为视频文件）：
    * 听短文阶段播放视频（有画面），文字显示仍展示原文；
    * 准备阶段只看文本；
    * 朗读阶段叠加视频画面（静音播放）并开始录音。
  视频时长优先用 mpv 探测，探测不到时退回固定 60 秒。
"""

import os



class PartAMixin:
    def _run_part_a(self):
        self._current_phase = "partA"
        self._step_index = 0
        self._partA_video_duration = 0
        path = getattr(self.pkg, "partA_audio_path", None)
        if path and os.path.exists(path):
            # 探测视频时长：走 mpv 子进程代理（主进程不加载 libmpv），探测不到就退回固定 60 秒
            try:
                player = getattr(self, "player", None)
                dur = None
                if player is not None and hasattr(player, "probe_duration"):
                    dur = player.probe_duration(path)
                self._partA_video_duration = int(round(float(dur or 0)))
            except Exception:
                self._partA_video_duration = 0
        self._exec_partA_step()

    def _partA_reading_text(self):
        """Part A 听短文/准备/朗读阶段要展示的原文。

        优先用编辑器里的“原文(隐藏)”，没有填写时退回电脑朗读用的短文文本；
        两者都为空则返回空串（界面只显示提示语）。
        """
        pkg = self.pkg
        text = (getattr(pkg, "partA_hidden_text", "") or "").strip()
        return text or (getattr(pkg, "partA_tts_text", "") or "").strip()

    def _partA_video_path(self):
        p = getattr(self.pkg, "partA_audio_path", None)
        if p and os.path.exists(p):
            return p
        return None

    def _partA_duration(self):
        """听短文阶段时长：视频/音频时长，探测不到时按 60 秒。"""
        d = getattr(self, "_partA_video_duration", 0) or 0
        return d if d > 0 else 60

    def _exec_partA_step(self):
        """Part A 的 5 个步骤，按 _step_index 顺序推进。"""
        self._update_nav_buttons()
        idx = self._step_index
        video = self._partA_video_path()
        text = self._partA_reading_text()
        if idx == 0:
            self.signal_update_display.emit(
                "Part A 模仿朗读",
                "听以下短文一遍，你有50秒钟的时间准备，然后模仿朗读。")
            self._start_tts("听以下短文一遍，你有50秒钟的时间准备，然后模仿朗读。",
                            self.signal_tts_next)
            self._set_tts_callback(self._next_partA_step)
        elif idx == 1:
            # 听短文阶段同步展示原文，便于边听边对照
            self.signal_update_display.emit("请认真听短文，注意语音语调。", text)
            if video:
                self._set_timer(self._partA_duration())
                self._play_video(video, silent=False, show_window=True,
                                 on_end=self._next_partA_step)
            else:
                self._play_audio_by_source(
                    self.pkg.partA_audio_source_type,
                    self.pkg.partA_tts_text,
                    self.pkg.partA_audio_path,
                    self._next_partA_step,
                    tts_audio_path=getattr(self.pkg, "partA_tts_audio_path", None))
        elif idx == 2:
            # 准备阶段起展示原文，便于对照短文准备朗读（倒计时胶囊 + 文本）
            self.signal_update_display.emit("请准备朗读", text)
            self._show_text_stage()
            self._set_timer(50)
        elif idx == 3:
            self.signal_update_display.emit("请开始模仿朗读", text)
            self._play_beep(self._begin_partA_record)
        else:
            self._stop_video()
            self._stop_recording()
            self.session.partA_recording = self._save_recording("PartA")
            self._advance_after_part("partA")

    def _begin_partA_record(self):
        """Part A 滴声结束后开始录音（60 秒）。"""
        video = self._partA_video_path()
        if video:
            # 滴声播完后再起视频（静音播放，不干扰录音），避免提示音与视频加载互相抢占
            self._play_video(video, silent=True, show_window=True)
        if not self._start_recording():
            return
        self._set_timer(60)

    def _next_partA_step(self):
        self._step_index += 1
        self._exec_partA_step()
