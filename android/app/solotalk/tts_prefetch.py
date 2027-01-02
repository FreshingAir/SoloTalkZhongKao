# -*- coding: utf-8 -*-
"""题目包 TTS 预加载：打开题目包时把里面所有需要电脑朗读的文本提前合成好。

- 只处理「电脑朗读」来源的文本（audio_source_type == "tts"，或没有音频文件时的兜底）；
- 文本切分规则与练习页播放时完全一致（``build_voice_plan``），缓存键也一致，
  所以预热过的文件练习时可以直接命中缓存、无需等待；
- 后台线程池并行合成（edge-tts 联网），逐个文本完成后回调
  ``on_progress(done, total, ok_count)``；不改动界面。
- 结果存到模块级摘要，练习页打开题目包时据此判断「第一部分（Part A）TTS 是否
  已准备好」以及整体进度。
"""

import os
import threading

from . import tts

# 固定提示音（与练习页朗读时的文本、缓存键完全一致）：软件启动时后台预缓存
FIXED_PROMPTS = (
    "听以下短文一遍，你有50秒钟的时间准备，然后模仿朗读。",
    "听三段对话，每段播放两遍。各段播放前你有10秒钟的阅题时间。",
    "你将听到一段介绍。请根据所听到的内容和提示，在60秒钟内转述内容，包含全部要点。",
    "你希望了解更多信息，请根据以下提示提两个问题。每个问题有15秒钟的准备时间和8秒钟的提问时间。",
)


def _speakable_text(text, dialogue=True):
    """按与播放时相同的规划判断这段文本是否真的需要合成（无内容则返回空串）。"""
    if not (text or "").strip():
        return ""
    if not tts.build_voice_plan(text, dialogue):
        return ""
    return text


def collect_package_tts(pkg):
    """收集题目包里所有需要 TTS 的文本，返回 [{name, text, dialogue}]（保序去重）。"""
    if pkg is None:
        return []

    def _is_tts(source_type, audio_path, tts_audio_path=None):
        if source_type == "tts":
            # 保存题目包时已内嵌 TTS 音频 → 练习时直接播放，无需再合成
            return not (tts_audio_path and _safe_exists(tts_audio_path))
        # 选了「上传音频」但没文件 → 实际会回退 TTS（与练习页逻辑一致）
        return not (audio_path and _safe_exists(audio_path))

    def _safe_exists(p):
        import os
        try:
            return bool(p) and os.path.exists(p)
        except Exception:
            return False

    items = []

    def _add(name, text, dialogue=True):
        t = _speakable_text(text, dialogue)
        if t and not any(x["text"] == t for x in items):
            items.append({"name": name, "text": t, "dialogue": dialogue})

    # Part A 模仿朗读
    if _is_tts(getattr(pkg, "partA_audio_source_type", "tts"),
               getattr(pkg, "partA_audio_path", None),
               getattr(pkg, "partA_tts_audio_path", None)):
        _add("partA", getattr(pkg, "partA_tts_text", ""), dialogue=True)

    # Part B SecA 听选信息（双角色对话：W:/M: 标记）
    for i, seg in enumerate(getattr(pkg, "partB_secA", []) or []):
        if _is_tts(seg.get("audio_source_type"), seg.get("audio_path"),
                   seg.get("tts_audio_path")):
            _add(f"partB_secA_{i}", seg.get("tts_text", ""), dialogue=True)

    # Part B SecB 回答问题（独白）
    secB = getattr(pkg, "partB_secB", {}) or {}
    if _is_tts(secB.get("audio_source_type"), secB.get("audio_path"),
               secB.get("tts_audio_path")):
        _add("partB_secB", secB.get("tts_text", ""), dialogue=True)

    # Part C SecA 信息转述（听力材料）
    secA = getattr(pkg, "partC_secA", {}) or {}
    if _is_tts(secA.get("audio_source_type"), secA.get("audio_path"),
               secA.get("tts_audio_path")):
        _add("partC_secA", secA.get("tts_text", ""), dialogue=True)

    return items


# ---------------------------------------------------------------------------
# 保存题目包：把 TTS 朗读音频打进题目包（练习时直接播放，无需再次合成）
# ---------------------------------------------------------------------------

def _nonempty_file(path):
    try:
        return bool(path) and os.path.isfile(path) and os.path.getsize(path) > 0
    except Exception:
        return False


def package_tts_slots(pkg):
    """列出题目包中所有「电脑朗读」来源、且有可朗读文本的音频槽位。

    返回 [{name, text, dialogue, cur}]：name 用于生成包内音频文件名
    （partA / partB_secA_0 / partB_secB / partC_secA 等），cur 为该槽位
    当前记录的随包音频路径。与 collect_package_tts 不同：这里只看 TTS 来源。
    """
    if pkg is None:
        return []
    slots = []

    def _add(name, source_type, text, cur):
        if source_type != "tts":
            return
        t = _speakable_text(text, True)
        if t:
            slots.append({"name": name, "text": t, "dialogue": True, "cur": cur})

    _add("partA", getattr(pkg, "partA_audio_source_type", "tts"),
         getattr(pkg, "partA_tts_text", ""),
         getattr(pkg, "partA_tts_audio_path", None))
    for i, seg in enumerate(getattr(pkg, "partB_secA", []) or []):
        _add(f"partB_secA_{i}", seg.get("audio_source_type"), seg.get("tts_text"),
             seg.get("tts_audio_path"))
    secB = getattr(pkg, "partB_secB", {}) or {}
    _add("partB_secB", secB.get("audio_source_type"), secB.get("tts_text"),
         secB.get("tts_audio_path"))
    secA = getattr(pkg, "partC_secA", {}) or {}
    _add("partC_secA", secA.get("audio_source_type"), secA.get("tts_text"),
         secA.get("tts_audio_path"))
    return slots


def tts_bundle_filename(text, dialogue=True):
    """题目包内 TTS 音频的标准文件名：tts_<内容标识>.mp3（文本或角色设定变了名字就变）。"""
    return "tts_%s.mp3" % tts.tts_audio_key(text, dialogue)


def prepare_slot_audio(slot):
    """返回该槽位可直接打包的本地音频路径：优先全局缓存，其次已有随包音频。

    已有随包音频（例如重新打开保存过的题目包）只有文件名与当前文本的
    内容标识一致时才会复用，并顺带写入缓存，避免重复联网合成；都没有返回 None。
    """
    import shutil
    text, dialogue = slot["text"], slot.get("dialogue", True)
    cache_path = tts.tts_cached_path(text, dialogue)
    if _nonempty_file(cache_path):
        return cache_path
    cur = slot.get("cur")
    valid_names = (tts_bundle_filename(text, dialogue), os.path.basename(cache_path))
    if cur and os.path.basename(cur) in valid_names and _nonempty_file(cur):
        try:
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            shutil.copyfile(cur, cache_path)
            return cache_path
        except Exception:
            return cur
    return None


def pending_package_tts(slots):
    """过滤出还没有本地音频的文本（按文本去重），返回 [{name, text, dialogue}]。"""
    items, seen = [], set()
    for slot in slots:
        if prepare_slot_audio(slot):
            continue
        key = (slot["text"], slot.get("dialogue", True))
        if key in seen:
            continue
        seen.add(key)
        items.append({"name": slot["name"], "text": slot["text"],
                      "dialogue": slot.get("dialogue", True)})
    return items


def set_package_tts_slot_path(pkg, name, path):
    """把某个 TTS 槽位的随包音频路径写回 pkg。"""
    if name == "partA":
        pkg.partA_tts_audio_path = path
    elif name.startswith("partB_secA_"):
        try:
            idx = int(name[len("partB_secA_"):])
        except ValueError:
            return
        segs = getattr(pkg, "partB_secA", []) or []
        if 0 <= idx < len(segs):
            segs[idx]["tts_audio_path"] = path
    elif name == "partB_secB" and isinstance(getattr(pkg, "partB_secB", None), dict):
        pkg.partB_secB["tts_audio_path"] = path
    elif name == "partC_secA" and isinstance(getattr(pkg, "partC_secA", None), dict):
        pkg.partC_secA["tts_audio_path"] = path


def package_tts_audio_paths(pkg):
    """题目包里当前记录的全部随包 TTS 音频路径（用于写入 zip）。"""
    paths = []
    if pkg is None:
        return paths

    def _add(p):
        if p and p not in paths:
            paths.append(p)

    _add(getattr(pkg, "partA_tts_audio_path", None))
    for seg in getattr(pkg, "partB_secA", []) or []:
        _add(seg.get("tts_audio_path"))
    _add((getattr(pkg, "partB_secB", {}) or {}).get("tts_audio_path"))
    _add((getattr(pkg, "partC_secA", {}) or {}).get("tts_audio_path"))
    return paths


def finalize_package_tts(pkg, slots):
    """把各槽位准备好的 TTS 音频路径写回 pkg；没有音频（合成失败）的置 None。

    文本已清空 / 改为上传音频 / 非 TTS 来源的槽位，旧的随包音频路径一并清掉。
    返回 (成功数, 失败数)；slot["path"] 记录每个槽位最终使用的音频路径。
    """
    ok, failed = 0, 0
    for slot in slots:
        path = prepare_slot_audio(slot)
        slot["path"] = path
        set_package_tts_slot_path(pkg, slot["name"], path)
        if path:
            ok += 1
        else:
            failed += 1

    slot_names = {s["name"] for s in slots}
    if "partA" not in slot_names:
        pkg.partA_tts_audio_path = None
    for i, seg in enumerate(getattr(pkg, "partB_secA", []) or []):
        if f"partB_secA_{i}" not in slot_names:
            seg["tts_audio_path"] = None
    for attr, name in (("partB_secB", "partB_secB"), ("partC_secA", "partC_secA")):
        d = getattr(pkg, attr, None)
        if isinstance(d, dict) and name not in slot_names:
            d["tts_audio_path"] = None
    return ok, failed


def ensure_package_tts_audio(pkg, on_progress=None):
    """同步准备题目包的全部 TTS 音频并写回 pkg，返回 (成功数, 失败数)。

    已缓存（或包内已有匹配的音频）直接复用，缺的后台并行合成；阻塞到全部完成。
    界面保存题目包时用 package_tts_slots / pending_package_tts /
    finalize_package_tts 配合进度框实现同样的流程。
    """
    slots = package_tts_slots(pkg)
    pending = pending_package_tts(slots)
    if pending:
        done = threading.Event()
        task = TtsPrefetchTask(pending, on_progress=on_progress,
                               on_done=lambda _t: done.set())
        task.start()
        done.wait()
    return finalize_package_tts(pkg, slots)


class TtsPrefetchTask:
    """后台并行合成一组文本；可在任意时刻查询状态，可取消。"""

    def __init__(self, items, on_progress=None, on_done=None, parallel=3):
        self.items = list(items or [])
        self.on_progress = on_progress
        self.on_done = on_done
        self.parallel = max(1, int(parallel))
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self.total = len(self.items)
        self.done = 0
        self.ok = 0
        self.failed = 0
        self.results = []          # [(name, ok)]
        self._threads = []
        self._finished = False

    # ---------- 查询 ----------
    def is_finished(self):
        return self._finished or self._cancel.is_set()

    def progress(self):
        with self._lock:
            return self.done, self.total, self.ok

    def cancel(self):
        self._cancel.set()

    # ---------- 执行 ----------
    def start(self):
        if self.total == 0:
            self._finish()
            return self
        idx = 0
        workers = min(self.parallel, self.total)
        lock = threading.Lock()
        queue = list(range(self.total))

        def worker():
            while True:
                if self._cancel.is_set():
                    return
                with lock:
                    if not queue:
                        return
                    i = queue.pop(0)
                item = self.items[i]
                ok = False
                try:
                    out = tts.tts_cached_path(item["text"], item.get("dialogue", True))
                    ok = tts.tts_generate_audio(item["text"], out,
                                                item.get("dialogue", True))
                except Exception as e:
                    print(f"[TTS-PREFETCH] 合成失败 {item.get('name')}: {e}")
                    ok = False
                with self._lock:
                    self.done += 1
                    if ok:
                        self.ok += 1
                    else:
                        self.failed += 1
                    self.results.append((item.get("name", ""), ok))
                    d, t, k = self.done, self.total, self.ok
                if self.on_progress:
                    try:
                        self.on_progress(d, t, k)
                    except Exception:
                        pass

        for _ in range(workers):
            th = threading.Thread(target=worker, daemon=True)
            self._threads.append(th)
            th.start()
        watcher = threading.Thread(target=self._wait_all, daemon=True)
        watcher.start()
        return self

    def _wait_all(self):
        for th in self._threads:
            th.join()
        if not self._cancel.is_set():
            self._finish()
        else:
            self._finished = True

    def _finish(self):
        if self._finished:
            return
        self._finished = True
        if self.on_done:
            try:
                self.on_done(self)
            except Exception as e:
                print(f"[TTS-PREFETCH] on_done 回调异常: {e}")


def prefetch_prompt_audio():
    """软件启动时调用：后台预缓存固定提示音（已缓存的直接跳过）；返回 TtsPrefetchTask。"""
    items = [{"name": f"prompt_{i}", "text": t, "dialogue": True}
             for i, t in enumerate(FIXED_PROMPTS)]
    pending = []
    for it in items:
        try:
            p = tts.tts_cached_path(it["text"], True)
            cached = bool(p) and os.path.isfile(p) and os.path.getsize(p) > 0
        except Exception:
            cached = False
        if not cached:
            pending.append(it)
    if not pending:
        return None
    print(f"[TTS-PREFETCH] 启动预缓存提示音 {len(pending)} 段")
    return TtsPrefetchTask(pending).start()


def prefetch_package_tts(pkg, on_progress=None, on_done=None):
    """打开题目包时调用：收集并后台预热全部 TTS；返回 TtsPrefetchTask。"""
    items = collect_package_tts(pkg)
    task = TtsPrefetchTask(items, on_progress=on_progress, on_done=on_done)
    if items:
        print(f"[TTS-PREFETCH] 共 {len(items)} 段文本需要合成")
    return task.start()
