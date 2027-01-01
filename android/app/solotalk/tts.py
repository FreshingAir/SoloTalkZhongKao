# -*- coding: utf-8 -*-
"""语音合成（Android 离线版）。

Android 不能联网合成（也没有系统 SAPI），所以沿用桌面版同样的缓存键与接口：
- 朗读音频按「文本 + 分角色」的 sha1 命名（cache_v3_<sha1>.mp3），存放在数据目录 tts_cache；
- 随包的离线朗读音频（resources/tts_cache 或 APP 目录 tts_cache，文件名相同）在首次用到时
  复制进缓存目录，之后与桌面版一样命中缓存直接播放；
- 文本在随包里没有对应离线音频时：tts_generate_audio 返回 False，speak_blocking 立即返回
  （不阻塞、不朗读），考试流程照常继续。
对外接口与桌面版 tts.py 完全一致。
"""

import os
import re
import sys
import time
import shutil
import hashlib
import threading

from .paths import BASE_DIR, APP_DIR, RESOURCES_DIR

# 离线缓存可用（让 audio.py 走「生成 → 播放 mp3」这条路）
EDGE_TTS_AVAILABLE = True

TTS_EDGE_VOICE = "en-US-JennyNeural"
TTS_EDGE_VOICE_EN = "en-US-JennyNeural"
TTS_EDGE_VOICE_ZH = "zh-CN-XiaoxiaoNeural"
EDGE_VOICES = {
    "en": {"F": "en-US-JennyNeural", "M": "en-US-GuyNeural"},
    "zh": {"F": "zh-CN-XiaoxiaoNeural", "M": "zh-CN-YunxiNeural"},
}

TTS_EDGE_DIR = os.path.join(BASE_DIR, "tts_cache")

_CJK_RE = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]')
_LATIN_RE = re.compile(r'[A-Za-z]')
_SENT_SPLIT_RE = re.compile(r'(?<=[。！？；…])\s*|(?<=[.!?;:])\s+')
_SPEAKABLE_RE = re.compile(r'[0-9A-Za-z\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]')
_SPEAKER_RE = re.compile(r'^\s*([WMwm])\s*[:：]\s*')

_CACHE_PREFIX = "cache_v3_"
_CACHE_LOCKS = {}
_CACHE_LOCKS_GUARD = threading.Lock()


def _cache_lock(key):
    with _CACHE_LOCKS_GUARD:
        lk = _CACHE_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _CACHE_LOCKS[key] = lk
        return lk


def detect_language(text):
    if text and _CJK_RE.search(text):
        return "zh"
    return "en"


def split_by_language(text):
    segments = []
    cur_lang = None
    buf = []
    for ch in text or "":
        if _CJK_RE.match(ch):
            lang = "zh"
        elif _LATIN_RE.match(ch):
            lang = "en"
        else:
            lang = cur_lang or "en"
        if lang != cur_lang and buf:
            segments.append((cur_lang, "".join(buf)))
            buf = []
        cur_lang = lang
        buf.append(ch)
    if buf:
        segments.append((cur_lang, "".join(buf)))
    return [(lang, chunk) for lang, chunk in segments if chunk.strip()]


def split_by_speaker(text):
    lines = (text or "").splitlines()
    if not any(_SPEAKER_RE.match(ln) for ln in lines):
        return [(None, text)]
    blocks = []
    cur_gender = None
    for ln in lines:
        m = _SPEAKER_RE.match(ln)
        if m:
            cur_gender = "F" if m.group(1).upper() == "W" else "M"
            content = ln[m.end():].strip()
        else:
            content = ln.strip()
        if not content:
            continue
        if blocks and blocks[-1][0] == cur_gender:
            blocks[-1][1] = blocks[-1][1] + " " + content
        else:
            blocks.append([cur_gender, content])
    return [(gender, chunk) for gender, chunk in blocks]


def build_voice_plan(text, dialogue=True):
    blocks = split_by_speaker(text) if dialogue else [(None, text)]
    plan = []
    for gender, block in blocks:
        for lang, chunk in split_by_language(block):
            if plan and plan[-1][0] == lang and plan[-1][1] == gender:
                plan[-1][2] = plan[-1][2] + " " + chunk
            else:
                plan.append([lang, gender, chunk])
    return [(lang, gender, chunk) for lang, gender, chunk in plan
            if _SPEAKABLE_RE.search(chunk)]


def _cache_key(text, dialogue):
    raw = ("v2|D1|" if dialogue else "v2|D0|") + (text or "")
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _cache_path(key):
    return os.path.join(TTS_EDGE_DIR, _CACHE_PREFIX + key + ".mp3")


def tts_audio_key(text, dialogue=True):
    return _cache_key(text, dialogue)


def _bundle_path(key):
    """随包的离线朗读音频：resources/tts_cache 或 APP 目录 tts_cache 下同名文件。"""
    name = _CACHE_PREFIX + key + ".mp3"
    for base in (os.path.join(RESOURCES_DIR, "tts_cache"),
                 os.path.join(APP_DIR, "tts_cache")):
        p = os.path.join(base, name)
        if os.path.isfile(p) and os.path.getsize(p) > 0:
            return p
    return None


def _nonempty(path):
    try:
        return bool(path) and os.path.isfile(path) and os.path.getsize(path) > 0
    except Exception:
        return False


def _seed_cache(key):
    """缓存缺失但随包带了离线音频：复制到缓存目录；返回缓存路径或 None。"""
    cache = _cache_path(key)
    if _nonempty(cache):
        return cache
    src = _bundle_path(key)
    if not src:
        return None
    try:
        os.makedirs(TTS_EDGE_DIR, exist_ok=True)
        tmp = cache + ".part"
        shutil.copyfile(src, tmp)
        os.replace(tmp, cache)
        return cache if _nonempty(cache) else None
    except Exception as e:
        print("[TTS] 复制随包朗读音频失败: %r" % (e,))
        return None


def tts_cached_path(text, dialogue=True):
    key = _cache_key(text, dialogue)
    try:
        os.makedirs(TTS_EDGE_DIR, exist_ok=True)
    except Exception:
        pass
    p = _seed_cache(key)
    return p or _cache_path(key)


def tts_generate_audio(text, out_path, dialogue=True):
    """离线：命中缓存或随包音频即把文件放到 out_path 并返回 True，否则返回 False。"""
    if not (text and text.strip()):
        return False
    key = _cache_key(text, dialogue)
    with _cache_lock(key):
        src = _seed_cache(key)
        if not src:
            return False
        try:
            if os.path.abspath(src) != os.path.abspath(out_path):
                d = os.path.dirname(os.path.abspath(out_path))
                if d:
                    os.makedirs(d, exist_ok=True)
                shutil.copyfile(src, out_path)
            return _nonempty(out_path)
        except Exception as e:
            print("[TTS] 写出朗读音频失败: %r" % (e,))
            return False


def split_sentences(text):
    parts = _SENT_SPLIT_RE.split((text or "").strip())
    return [p.strip() for p in parts if p and p.strip()]


# ---------- 系统语音（Android 的 QtTextToSpeech → 系统 TTS 引擎） ----------
# 随包离线音频没有命中的文本，退回系统语音朗读（与桌面版退回 SAPI/pyttsx3 的行为对应）。
try:
    from PyQt5.QtCore import QObject, QTimer, pyqtSignal
    if sys.platform == "android":
        # Android 端 QtTextToSpeech 原生插件依赖的 Java 类未随包提供，
        # 调用 stop()/say() 会触发 JNI 崩溃（GetMethodID NULL jclass）。
        # 提示音均取自随包离线缓存，未命中的文本保持静默，流程照常推进。
        raise RuntimeError("QtTextToSpeech disabled on Android")
    from PySide6.QtTextToSpeech import QTextToSpeech
    _QTTS_OK = True
except Exception as _e:  # 开发机/无 TTS 模块环境：保持静默
    _QTTS_OK = False
    QObject = object
    print("[TTS] QtTextToSpeech 不可用，未命中离线音频的文本将静默跳过: %r" % (_e,))


class _TtsBridge(QObject if _QTTS_OK else type("_Noop", (), {})):
    _req = pyqtSignal(str)
    _stop_req = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._engine = None
        self._done = threading.Event()
        self._req.connect(self._on_req)
        self._stop_req.connect(self._on_stop)

    def _ensure(self):
        if self._engine is not None:
            return self._engine
        try:
            try:
                engines = QTextToSpeech.availableEngines()
            except Exception:
                engines = []
            print("[TTS-QT] available engines=%r" % (engines,))
            if engines:
                self._engine = QTextToSpeech(self)
            else:
                self._engine = QTextToSpeech(self)
            try:
                self._engine.stateChanged.connect(self._on_state)
            except Exception:
                pass
            print("[TTS-QT] engine created, state=%r" % (self._engine.state(),))
        except Exception as e:
            print("[TTS-QT] 创建引擎失败: %r" % (e,))
            self._engine = None
        return self._engine

    def _on_state(self, _state):
        try:
            if self._engine is not None and self._engine.state() == QTextToSpeech.State.Ready:
                self._done.set()
        except Exception:
            pass

    def _on_req(self, text):
        eng = self._ensure()
        if eng is None:
            self._done.set()
            return
        try:
            try:
                eng.stop()
            except Exception:
                pass
            lang = detect_language(text)
            from PySide6.QtCore import QLocale
            try:
                eng.setLocale(QLocale(QLocale.English, QLocale.UnitedStates)
                              if lang == "en" else QLocale(QLocale.Chinese, QLocale.China))
            except Exception:
                pass
            try:
                eng.setRate(0.95)
            except Exception:
                pass
            self._done.clear()
            eng.say(text)
            print("[TTS-QT] say %d chars (%s)" % (len(text), lang))
            QTimer.singleShot(400, lambda: self._check_started(0))
        except Exception as e:
            print("[TTS-QT] say 失败: %r" % (e,))
            self._done.set()

    def _check_started(self, tries):
        try:
            if self._engine is None:
                self._done.set()
                return
            st = self._engine.state()
            if st == QTextToSpeech.State.Ready:
                # 可能还没开始，再等几轮；超过 1.2 秒仍 Ready 视为朗读结束/未开始
                if tries >= 3:
                    self._done.set()
                else:
                    QTimer.singleShot(400, lambda: self._check_started(tries + 1))
        except Exception:
            self._done.set()

    def _on_stop(self):
        try:
            if self._engine is not None:
                self._engine.stop()
        except Exception:
            pass
        self._done.set()

    def speak(self, text, stop_event=None):
        self._done.clear()
        self._req.emit(text)
        limit = max(4.0, min(45.0, len(text) * 0.09 + 4.0))
        t0 = time.time()
        while not self._done.is_set():
            if stop_event is not None and stop_event.is_set():
                self._stop_req.emit()
                break
            if time.time() - t0 > limit:
                self._stop_req.emit()
                break
            self._done.wait(0.05)


_BRIDGE = None
_BRIDGE_LOCK = threading.Lock()


def _get_bridge():
    global _BRIDGE
    if _BRIDGE is None:
        with _BRIDGE_LOCK:
            if _BRIDGE is None:
                try:
                    _BRIDGE = _TtsBridge()
                except Exception as e:
                    print("[TTS-QT] 初始化桥接失败: %r" % (e,))
                    _BRIDGE = False
    return _BRIDGE


def speak_blocking(text, stop_event=None, dialogue=True):
    """没有随包离线音频时，用系统 TTS 引擎朗读（阻塞到读完 / 被取消 / 超时）。"""
    if not (text and text.strip()):
        return None
    if not _QTTS_OK:
        return None
    if stop_event is not None and stop_event.is_set():
        return None
    try:
        br = _get_bridge()
        if br:
            br.speak(text, stop_event)
    except Exception as e:
        print("[TTS-QT] speak_blocking 异常: %r" % (e,))
    return None
