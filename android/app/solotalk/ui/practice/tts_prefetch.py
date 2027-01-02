# -*- coding: utf-8 -*-
"""题目包 TTS 预加载（练习页 Mixin）。

打开题目包（load_package_path → set_mode → _check_and_prompt_progress）时，
后台把所有「电脑朗读」文本提前合成好，避免开始考试后逐步等待合成。

规则：
- 第一部分（Part A）的 TTS 未就绪时，「开始练习/模考/专项训练」按钮置灰并提示
  「正在准备朗读音频…」；全部就绪后自动恢复可用；
- 其余部分（Part B / C）的 TTS 在后台继续合成，进度显示在提示文字里；
- 题目包切换 / 重新进入时取消旧任务、重新预热（已缓存的文本会瞬间命中缓存）。
"""

import os

from PyQt5.QtCore import pyqtSignal

from ...tts_prefetch import collect_package_tts, TtsPrefetchTask


class TtsPrefetchMixin:
    # 后台线程通过信号回到主线程刷新按钮（QTimer/QWidget 只能在主线程碰）
    signal_prefetch_progress = pyqtSignal(int, int, int)
    signal_prefetch_done = pyqtSignal()

    # ---------- 生命周期 ----------
    def _prefetch_init(self):
        """__init__ 里调用：初始化预加载状态并连接信号。"""
        self._prefetch_task = None
        self._prefetch_items = []
        self._prefetch_partA_ready = True
        self._prefetch_exam_blocked = False
        self._prefetch_done_count = 0
        self._prefetch_total = 0
        self.signal_prefetch_progress.connect(self._on_prefetch_progress)
        self.signal_prefetch_done.connect(self._on_prefetch_done)

    def prefetch_package_tts(self, pkg=None):
        """打开题目包时调用：后台预热全部 TTS，并控制开始按钮的可用性。"""
        pkg = pkg if pkg is not None else getattr(self, "pkg", None)
        self._cancel_prefetch()
        items = collect_package_tts(pkg) if pkg is not None else []
        self._prefetch_items = items

        # 筛选出还没缓存的文本（已缓存的直接命中，不用合成）
        from ... import tts as _tts
        pending = []
        for it in items:
            try:
                p = _tts.tts_cached_path(it["text"], it.get("dialogue", True))
                cached = bool(p) and os.path.isfile(p) and os.path.getsize(p) > 0
            except Exception:
                cached = False
            if not cached:
                pending.append(it)

        if not pending:
            # 全部已缓存：无需等待，按钮直接可用
            self._prefetch_partA_ready = True
            self._prefetch_exam_blocked = False
            self._prefetch_done_count = len(items)
            self._prefetch_total = len(items)
            self._set_prefetch_hint("")
            self._update_start_button_state()
            return None

        # Part A 是否仍在待合成列表中 → 未就绪则禁用开始按钮
        partA_pending = any(str(it.get("name", "")).startswith("partA") for it in pending)
        self._prefetch_partA_ready = not partA_pending
        self._prefetch_exam_blocked = partA_pending
        self._prefetch_done_count = len(items) - len(pending)
        self._prefetch_total = len(items)
        self._set_prefetch_hint(self._prefetch_text(len(items) - len(pending), len(items)))
        self._update_start_button_state()

        def _on_progress(done, total, ok):
            # 后台线程：只发信号，主线程处理（用 print 设断点排查崩溃）
            try:
                self.signal_prefetch_progress.emit(done, total, ok)
            except Exception as e:
                raise

        def _on_done(_task):
            try:
                self.signal_prefetch_done.emit()
            except Exception as e:
                raise

        # 并行度：Part A 优先（先合成它，尽快解锁开始按钮）
        pending.sort(key=lambda it: 0 if str(it.get("name", "")).startswith("partA") else 1)
        task = TtsPrefetchTask(pending, on_progress=_on_progress,
                               on_done=_on_done)
        self._prefetch_task = task
        task.start()
        return task

    def _cancel_prefetch(self):
        if getattr(self, "_prefetch_task", None) is not None:
            try:
                self._prefetch_task.cancel()
            except Exception:
                pass
        self._prefetch_task = None

    def _prefetch_partA_can_start(self):
        """开始考试的前置条件：第一部分（Part A）的 TTS 已就绪，或本次不练 Part A。

        专项训练只选 B/C 篇目时，Part A 不会被播放，不必等它。
        """
        if getattr(self, "_prefetch_partA_ready", True):
            return True
        # 专项训练未选 Part A 时可放行
        if getattr(self, "mode", "") == "special":
            selected = getattr(self, "selected_parts", None) or set()
            if "A" not in selected:
                return True
        return False

    # ---------- 状态文字 ----------
    @staticmethod
    def _prefetch_text(done, total):
        if total <= 0:
            return ""
        return f"正在准备朗读音频… ({done}/{total})"

    def _set_prefetch_hint(self, text):
        # 旧版在按钮行有单独的提示标签；新版与上游一致，不占底部按钮栏，
        # 改为在顶栏副标题里提示（有内容时显示，不覆盖题目文本）。
        lb = getattr(self, "prefetch_hint", None)
        if lb is not None:
            lb.setText(text)
            if text:
                lb.show()
            else:
                lb.hide()
            return
        sub = getattr(self, "sub_label", None)
        if sub is None:
            return
        if text:
            sub.setText(text)
        else:
            sub.setText("")

    # ---------- 信号槽（主线程） ----------
    def _on_prefetch_progress(self, done, total, ok):
        # done/total 是「待合成」的进度；换算成整体（含已缓存）
        all_total = max(getattr(self, "_prefetch_total", 0), total)
        done_all = all_total - total + done
        if done < total:
            self._set_prefetch_hint(self._prefetch_text(done_all, all_total))
        # Part A 就绪后释放开始按钮（其余部分可继续后台合成）
        if not getattr(self, "_prefetch_partA_ready", True):
            # Part A 在 pending 里排第一，done>=1 说明它已处理完
            if done >= 1:
                self._prefetch_partA_ready = True
                self._prefetch_exam_blocked = False
                self._update_start_button_state()

    def _on_prefetch_done(self):
        self._prefetch_task = None
        self._prefetch_partA_ready = True
        self._prefetch_exam_blocked = False
        self._prefetch_done_count = self._prefetch_total
        self._set_prefetch_hint("")
        self._update_start_button_state()
        # 若恢复进度时在等 Part A 的 TTS，这里接着进入 Part A
        cb = getattr(self, "_resume_partA_cb", None)
        if cb is not None:
            self._resume_partA_cb = None
            try:
                cb()
            except Exception as e:
                print(f"[TTS-PREFETCH] 恢复 Part A 失败: {e}")

    def _update_start_button_state(self):
        btn = getattr(self, "start_btn", None)
        if btn is None:
            return
        active = getattr(self, "_exam_active", False)
        if active:
            btn.setEnabled(False)
            return
        blocked = not self._prefetch_partA_can_start()
        if blocked:
            btn.setEnabled(False)
            btn.setToolTip("第一部分（Part A）的朗读音频还在准备中，请稍候…")
        else:
            btn.setEnabled(True)
            btn.setToolTip("")
