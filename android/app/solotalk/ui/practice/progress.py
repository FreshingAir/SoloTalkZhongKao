# -*- coding: utf-8 -*-
"""未完成考试的进度保存与恢复。

进度文件放在 history/progress_<mode>_<题目名>.json，退出时可选择续考。
"""

import os
import json
import datetime

from ...config import DEFAULT_SCHEME, HISTORY_DIR
from ...models import PracticeSession
from ..theme import FluentMessageDialog, ICON_HISTORY


class ProgressMixin:
    """进度文件的读写 / 清理 / 询问与恢复。"""

    # ---------- 进度文件 ----------
    def _progress_file_path(self):
        pkg = self.pkg or getattr(self.main, "current_package", None)
        pkg_name = pkg.meta.get("name", "untitled") if pkg else "untitled"
        safe = "".join(c for c in pkg_name if c.isalnum() or c in (" ", "-", "_")).rstrip().replace(" ", "_")
        if not safe:
            safe = "untitled"
        # 专项训练：不同篇目组合各自记进度，互不覆盖
        mode_key = (f"special_{self._parts_key()}"
                    if self.mode == "special" else self.mode)
        return os.path.join(HISTORY_DIR, f"progress_{mode_key}_{safe}.json")

    def _save_progress(self):
        if not self.pkg or not self.session:
            return
        try:
            data = {
                "mode": self.mode,
                "parts": (sorted(self.selected_parts)
                          if self.mode == "special" else None),
                "package": self.pkg.meta.get("name", ""),
                "scheme_key": self.scheme_key,
                "phase": self._current_phase,
                "step_index": self._step_index,
                "b_step": self._b_step,
                "c_step": self._c_step,
                "mic_test_active": self._current_phase == "mic" and self._is_recording,
                "prepare_text": getattr(self, "_prepare_text", ""),
                "recordings": {
                    "partA": self.session.partA_recording,
                    "partB_secA": self.session.partB_secA_recordings,
                    "partB_secB": self.session.partB_secB_recordings,
                    "partC_secA": self.session.partC_secA_recording,
                    "partC_secB": self.session.partC_secB_recordings,
                },
                "timestamp": datetime.datetime.now().isoformat(),
            }
            os.makedirs(HISTORY_DIR, exist_ok=True)
            with open(self._progress_file_path(), "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False, default=str)
        except Exception as e:
            print("保存进度失败：", e)

    def _load_progress(self):
        path = self._progress_file_path()
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print("读取进度失败：", e)
            return None

    def _clear_progress(self, delete_recordings=False):
        if delete_recordings:
            data = self._load_progress()
            if data:
                recs = data.get("recordings", {}) or {}
                paths = []
                for k in ("partA", "partC_secA"):
                    if recs.get(k):
                        paths.append(recs[k])
                for k in ("partB_secA", "partB_secB", "partC_secB"):
                    for p in (recs.get(k) or []):
                        if p:
                            paths.append(p)
                for p in paths:
                    try:
                        if p and os.path.exists(p):
                            os.remove(p)
                    except Exception:
                        pass
        path = self._progress_file_path()
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass

    def _describe_progress(self, data):
        mode_text = {"practice": "练习", "exam": "模考", "special": "专项训练"}.get(
            data.get("mode"), "练习")
        if data.get("mode") == "special" and data.get("parts"):
            mode_text += "（" + "、".join(data["parts"]) + "）"
        phase_map = {"mic": "试音阶段", "partA": "Part A", "partB": "Part B", "partC": "Part C"}
        phase = phase_map.get(data.get("phase", ""), data.get("phase", "未知"))
        ts = data.get("timestamp", "")
        ts_show = ts[:19].replace("T", " ") if ts else "未知"
        return f"模式：{mode_text}\n当前位置：{phase}\n保存时间：{ts_show}"

    def _check_and_prompt_progress(self):
        """进入练习前调用：有未完成进度则询问继续还是重来。"""
        saved = self._load_progress()
        if not saved:
            return
        mode_text = {"practice": "练习", "exam": "模考",
                     "special": "专项训练"}.get(self.mode, "练习")
        desc = self._describe_progress(saved)
        dlg = FluentMessageDialog(
            self, "恢复进度",
            f"检测到未完成的{mode_text}进度，是否从上次的位置继续？",
            informative=desc, icon=ICON_HISTORY,
            buttons=(("重新开始", "secondary", "restart"),
                     (f"继续{mode_text}", "primary", "continue")),
            default_key="continue")
        dlg.exec_()
        if dlg.clicked_key == "continue":
            self._restore_progress(saved)
        elif dlg.clicked_key == "restart":
            self._clear_progress(delete_recordings=True)
            self._reset_page_state()

    def _restore_progress(self, data):
        """按进度文件把考试状态机恢复到中断处。"""
        # 检测不到麦克风：弹窗提示并暂停流程，不进入恢复
        if not self._ensure_microphone():
            return
        self.pkg = self.main.current_package
        self.scheme_key = str(self.pkg.meta.get("scheme", DEFAULT_SCHEME))
        self.session = PracticeSession(self.pkg.meta.get("name", "练习"))
        if self.mode == "special":
            self.selected_parts = set(data.get("parts") or self.selected_parts)
        recs = data.get("recordings", {})
        self.session.partA_recording = recs.get("partA")
        self.session.partB_secA_recordings = recs.get("partB_secA", [])
        self.session.partB_secB_recordings = recs.get("partB_secB", [])
        self.session.partC_secA_recording = recs.get("partC_secA")
        self.session.partC_secB_recordings = recs.get("partC_secB", [])

        self._exam_active = True
        self._update_start_button_state()
        self._update_nav_buttons()
        if self.mode == "exam":
            self._enter_fullscreen()
            self._block_windows_key()

        phase = data.get("phase")
        self._step_index = data.get("step_index", 0)
        self._b_step = data.get("b_step", 0)
        self._c_step = data.get("c_step", 0)

        if phase == "mic":
            if self.mode == "special":
                # 专项训练免试音：直接进入第一个选中篇目
                self._start_first_selected_part()
                return
            self._prepare_text = data.get("prepare_text", "")
            self._prepare_phase()
            return
        if phase not in ("partA", "partB", "partC") or not self._phase_selected(phase):
            # 进度记录的篇目已不在本次选择范围（或旧格式），从头开跑选中篇目
            self._start_first_selected_part()
            return
        if phase == "partA":
            # 恢复进度到 Part A 前：等 Part A 的 TTS 就绪再继续，避免中途空等
            if not self._prefetch_partA_can_start():
                def _resume_partA():
                    if not getattr(self, "_exam_active", False):
                        return
                    self._current_phase = "partA"
                    self._step_index = 0
                    self._exec_partA_step()
                self._resume_partA_cb = _resume_partA
                return
            self._current_phase = "partA"
            self._step_index = 0
            self._exec_partA_step()
        elif phase == "partB":
            self._current_phase = "partB"
            self._run_part_b()
            self._b_step = max(0, min(self._b_step, len(self._b_moments)))
            self._exec_partB_step()
        elif phase == "partC":
            self._current_phase = "partC"
            self._c_step = 0
            self._exec_partC_step()
        else:
            self._prepare_phase()
