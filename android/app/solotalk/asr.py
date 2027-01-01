# -*- coding: utf-8 -*-
"""离线语音识别（Vosk）——Android 版：用 ctypes 直接调用 vosk-android AAR 里的 libvosk.so C API。"""
import ctypes
import json
import os
import traceback
import wave

from .config import MODEL_PATH, SAMPLE_RATE

VOSK_AVAILABLE = False
_lib = None
_load_error = ""
_tried = False


def _candidate_paths():
    cands = ["libvosk.so"]
    try:
        from mobile import bridge
        nd = bridge.native_library_dir()
        if nd:
            p = os.path.join(nd, "libvosk.so")
            if p not in cands:
                cands.append(p)
        apk = bridge.apk_path()
        if apk:
            cands.append(apk + "!/lib/arm64-v8a/libvosk.so")
    except Exception:
        pass
    return cands


def load_lib():
    """加载 libvosk.so 并声明 C 函数原型；失败返回 None，错误信息见 load_error()。"""
    global _lib, VOSK_AVAILABLE, _load_error, _tried
    if _lib is not None:
        return _lib
    if _tried:
        return None
    _tried = True
    errors = []
    for name in _candidate_paths():
        try:
            lib = ctypes.CDLL(name)
            lib.vosk_model_new.argtypes = [ctypes.c_char_p]
            lib.vosk_model_new.restype = ctypes.c_void_p
            lib.vosk_model_free.argtypes = [ctypes.c_void_p]
            lib.vosk_model_free.restype = None
            lib.vosk_recognizer_new.argtypes = [ctypes.c_void_p, ctypes.c_float]
            lib.vosk_recognizer_new.restype = ctypes.c_void_p
            lib.vosk_recognizer_free.argtypes = [ctypes.c_void_p]
            lib.vosk_recognizer_free.restype = None
            lib.vosk_recognizer_accept_waveform.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            lib.vosk_recognizer_accept_waveform.restype = ctypes.c_int
            lib.vosk_recognizer_result.argtypes = [ctypes.c_void_p]
            lib.vosk_recognizer_result.restype = ctypes.c_char_p
            lib.vosk_recognizer_final_result.argtypes = [ctypes.c_void_p]
            lib.vosk_recognizer_final_result.restype = ctypes.c_char_p
            _lib = lib
            VOSK_AVAILABLE = True
            print("[VOSK] libvosk.so 加载成功: %s" % name)
            return lib
        except OSError as e:
            errors.append("%s -> %s" % (name, e))
    _load_error = " | ".join(errors)
    print("[VOSK] libvosk.so 加载失败: " + _load_error)
    return None


def load_error():
    return _load_error


class VoskModel(object):
    """libvosk 模型句柄的薄封装。"""

    def __init__(self, path):
        lib = load_lib()
        if lib is None:
            raise RuntimeError("libvosk.so 加载失败: " + _load_error)
        self._handle = lib.vosk_model_new(os.fsencode(path))
        if not self._handle:
            raise RuntimeError("vosk_model_new 失败: " + path)

    def __del__(self):
        try:
            if getattr(self, "_handle", None) and _lib is not None:
                _lib.vosk_model_free(self._handle)
                self._handle = None
        except Exception:
            pass


_model_cache = None
_model_cache_path = None
_model_load_error = ""


def model_error():
    return _model_load_error


def load_vosk_model():
    """加载 Vosk 模型；不可用时返回 None（同一路径只加载一次）。"""
    global _model_cache, _model_cache_path, _model_load_error
    if _model_cache is not None and _model_cache_path == MODEL_PATH:
        return _model_cache
    lib = load_lib()
    if lib is None:
        _model_load_error = "libvosk.so 加载失败: " + _load_error
        return None
    if not os.path.exists(MODEL_PATH):
        _model_load_error = "模型目录不存在: " + MODEL_PATH
        return None
    try:
        _model_cache = VoskModel(MODEL_PATH)
        _model_cache_path = MODEL_PATH
        _model_load_error = ""
        return _model_cache
    except Exception as e:
        _model_load_error = "%s\n%s" % (e, traceback.format_exc())
        print("[VOSK] 模型加载失败: " + _model_load_error)
        return None


def recognize_audio_file(filepath, model):
    """识别单个 wav 文件，返回文本；格式不符/失败时返回提示串或空串。"""
    if not model or not filepath or not isinstance(filepath, str) or not os.path.exists(filepath):
        return ""
    lib = _lib
    if lib is None:
        return ""
    try:
        wf = wave.open(filepath, 'rb')
    except Exception:
        return ""
    rec = None
    try:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getframerate() != SAMPLE_RATE:
            return "[格式不符]"
        rec = lib.vosk_recognizer_new(model._handle, ctypes.c_float(SAMPLE_RATE))
        if not rec:
            return "[识别失败]"
        result_text = ""
        while True:
            data = wf.readframes(4000)
            if len(data) == 0:
                break
            if lib.vosk_recognizer_accept_waveform(rec, data, len(data)):
                res = json.loads(lib.vosk_recognizer_result(rec).decode("utf-8"))
                result_text += res.get("text", "") + " "
        res = json.loads(lib.vosk_recognizer_final_result(rec).decode("utf-8"))
        result_text += res.get("text", "")
        return result_text.strip()
    except Exception as e:
        print("[VOSK] 识别异常: %r" % (e,))
        return "[识别失败]"
    finally:
        try:
            if rec:
                lib.vosk_recognizer_free(rec)
        except Exception:
            pass
        try:
            wf.close()
        except Exception:
            pass
