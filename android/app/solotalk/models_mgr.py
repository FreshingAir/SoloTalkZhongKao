# -*- coding: utf-8 -*-
"""组件管理（Android 版）：Vosk / BGE 模型随 APK 内置、mpv 由 QtMultimedia 取代。

对外接口与桌面版 models_mgr 保持一致（UI 的「更多 → 模型检查」照常可用）：
- vosk / bge 首次启动由 mobile.store.ensure_runtime() 解压到数据目录 models/；
- mpv 在 Android 上始终「正常」（QtMultimedia 播放）；
- install_component 不联网下载，直接返回已内置状态。
"""

import ctypes
import os
import shutil
import sys

from .paths import BASE_DIR, INTERNAL_DIR, SCRIPT_DIR, MODELS_DIR
from .settings import load_settings, save_settings

MODEL_ROOT_KEY = "model_root"
MODEL_DIRS_KEY = "model_dirs"
COMPONENT_DIRS = {
    "vosk": "vosk-model-small-en-us-0.15",
    "bge": "bge-small-en-v1.5",
    "mpv": "mpv_dll",
}
COMPONENT_ORDER = ("mpv", "vosk", "bge")
COMPONENT_META = {
    "mpv": {"name": "mpv 播放组件", "desc": "Part A 视频与全部音频播放（Android 由 QtMultimedia 提供）",
            "required": True, "size_hint": "随 APK 内置",
            "home": "https://github.com/zhongfly/mpv-winbuild/releases"},
    "vosk": {"name": "Vosk 语音识别模型", "desc": "录音转文字（离线 STT，批改必需）",
             "required": True, "size_hint": "约 39 MB",
             "home": "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"},
    "bge": {"name": "BGE 语义模型", "desc": "Part B/C 语义相似度评分（可选，缺省回退关键词匹配）",
            "required": False, "size_hint": "约 133 MB",
            "home": "https://hf-mirror.com/Xenova/bge-small-en-v1.5"},
}

_LAST_SOURCE = {}
_DIR_SIZE_CACHE = {}
_MODEL_ROOT_CACHE = {"path": None}


def _human_size(n):
    try:
        n = float(n)
    except Exception:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            if unit == "B":
                return "%d %s" % (int(n), unit)
            return "%.1f %s" % (n, unit)
        n /= 1024.0
    return ""


def dir_size(path):
    try:
        key = (path, os.path.getmtime(path))
    except Exception:
        key = (path, 0)
    if key in _DIR_SIZE_CACHE:
        return _DIR_SIZE_CACHE[key]
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for fn in files:
                try:
                    total += os.path.getsize(os.path.join(root, fn))
                except Exception:
                    pass
    except Exception:
        pass
    _DIR_SIZE_CACHE[key] = total
    return total


def _is_writable_dir(path):
    try:
        if not path or not os.path.isdir(path):
            return False
        probe = os.path.join(path, ".solotalk_write_test")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
        return True
    except Exception:
        return False


def get_model_root(refresh=False):
    if _MODEL_ROOT_CACHE["path"] and not refresh:
        return _MODEL_ROOT_CACHE["path"]
    root = ""
    try:
        root = (load_settings().get(MODEL_ROOT_KEY) or "").strip()
    except Exception:
        root = ""
    if not root or not os.path.isdir(root):
        root = MODELS_DIR
    try:
        os.makedirs(root, exist_ok=True)
    except Exception:
        pass
    _MODEL_ROOT_CACHE["path"] = root
    return root


def set_model_root(path):
    path = (path or "").strip()
    if not path or not os.path.isdir(path) or not _is_writable_dir(path):
        return False, "请选择已存在且可写的目录"
    try:
        data = load_settings()
        data[MODEL_ROOT_KEY] = path
        save_settings(data)
    except Exception as e:
        return False, "保存设置失败：%s" % e
    _MODEL_ROOT_CACHE["path"] = path
    _DIR_SIZE_CACHE.clear()
    return True, "已切换到 %s" % path


def _component_roots():
    try:
        d = load_settings().get(MODEL_DIRS_KEY) or {}
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def get_component_root(key):
    custom = (_component_roots().get(key) or "").strip()
    if custom and os.path.isdir(custom):
        return custom
    return component_dir(key)


def component_dir(key):
    return os.path.join(get_model_root(), COMPONENT_DIRS.get(key, key))


def set_component_root(key, path):
    path = (path or "").strip()
    if not path or not os.path.isdir(path) or not _is_writable_dir(path):
        return False, "请选择已存在且可写的目录"
    try:
        data = load_settings()
        dirs = data.get(MODEL_DIRS_KEY)
        if not isinstance(dirs, dict):
            dirs = {}
        dirs[key] = path
        data[MODEL_DIRS_KEY] = dirs
        save_settings(data)
    except Exception as e:
        return False, "保存设置失败：%s" % e
    return True, "已设置 %s 的存放位置：%s" % (COMPONENT_META[key]["name"], path)


def clear_component_root(key):
    try:
        data = load_settings()
        dirs = data.get(MODEL_DIRS_KEY)
        if isinstance(dirs, dict) and key in dirs:
            dirs.pop(key, None)
            data[MODEL_DIRS_KEY] = dirs
            save_settings(data)
        return True
    except Exception:
        return False


def _bge_consolidate(d):
    try:
        for name in ("model_optimized.onnx", "model.onnx"):
            p = os.path.join(d, name)
            if os.path.isfile(p):
                return p
        src = os.path.join(d, "onnx", "model.onnx")
        if os.path.isfile(src):
            for name in ("model_optimized.onnx", "model.onnx"):
                dst = os.path.join(d, name)
                if not os.path.isfile(dst):
                    try:
                        shutil.copy2(src, dst)
                        return dst
                    except Exception:
                        pass
    except Exception:
        pass
    return None


def resolve_component_dir(key):
    custom = (_component_roots().get(key) or "").strip()
    if custom and os.path.isdir(custom):
        return custom
    return component_dir(key)


def find_mpv_dll():
    """Android 播放由 QtMultimedia 提供（无 dll）。返回 (名称, 目录)。"""
    return "QtMultimedia", "QtMultimedia"


def _ort_version():
    return "onnxruntime-android 1.32.0 (libonnxruntime.so)"


def _fastembed_available():
    return False


def _semantic_available():
    try:
        from mobile import ort_embedder  # noqa: F401
        return True
    except Exception:
        return False


def component_status(key):
    meta = COMPONENT_META[key]
    st = {"key": key, "name": meta["name"], "desc": meta["desc"],
          "required": meta["required"], "size_hint": meta["size_hint"],
          "home": meta["home"], "ok": False, "path": "", "version": "—", "detail": ""}
    st["custom"] = bool((_component_roots().get(key) or "").strip())
    try:
        if key == "vosk":
            d = resolve_component_dir("vosk")
            st["path"] = d
            ok = (os.path.isfile(os.path.join(d, "am", "final.mdl"))
                  and os.path.isdir(os.path.join(d, "graph")))
            st["ok"] = ok
            st["version"] = "vosk-model-small-en-us-0.15"
            st["detail"] = ("占用 %s" % _human_size(dir_size(d))) if ok else "缺少 am/final.mdl 或 graph/"
            if ok:
                st["detail"] += "（随 APK 内置 · libvosk.so ctypes 调用）"
        elif key == "bge":
            d = resolve_component_dir("bge")
            st["path"] = d
            onnx = _bge_consolidate(d)
            st["ok"] = bool(onnx) or os.path.isfile(os.path.join(d, "onnx", "model.onnx"))
            st["version"] = "bge-small-en-v1.5 · %s" % _ort_version()
            st["detail"] = ("占用 %s" % _human_size(dir_size(d))) if st["ok"] else "缺少 model_optimized.onnx → Part B/C 回退关键词匹配"
            if st["ok"]:
                st["detail"] += "（随 APK 内置 · ctypes 调用 libonnxruntime.so）"
        elif key == "mpv":
            st["path"] = "QtMultimedia"
            st["ok"] = True
            st["version"] = "QtMultimedia (Android)"
            st["detail"] = "由 QtMultimedia 提供音频/视频播放"
    except Exception as e:
        st["detail"] = "检查失败：%s" % e
    return st


def refresh_runtime_paths():
    global _MPV_DLL_DIR
    _DIR_SIZE_CACHE.clear()
    try:
        from . import asr
        asr.MODEL_PATH = resolve_component_dir("vosk")
        asr._model_cache = None
    except Exception:
        pass
    try:
        from .semantic import release_bge_model
        release_bge_model()
    except Exception:
        pass
    print("[MODEL] 运行时路径刷新：model_root=%s" % get_model_root())


def install_component(key, progress=None, cancel=None):
    """Android 版组件随 APK 内置，无需联网下载；返回当前校验结果。"""
    if key not in COMPONENT_META:
        return False, "未知组件：%s" % key
    try:
        if progress:
            progress(1.0, 1.0, "已内置")
    except Exception:
        pass
    st = component_status(key)
    if st["ok"]:
        return True, "Android 版组件随 APK 内置，无需下载（%s）" % st["version"]
    return False, "组件未就绪：%s" % (st["detail"] or key)


def ensure_components_at_startup():
    """启动检查：Android 版组件随 APK 内置，缺了也不联网下载。返回 (能否启动, 待补列表)。"""
    try:
        missing = [k for k in COMPONENT_ORDER if not component_status(k)["ok"]]
    except Exception as e:
        print("[MODEL] 组件检查失败（跳过）：%s" % e)
        return True, []
    if missing:
        print("[MODEL] 缺失组件（Android 不自动下载）：%s" % missing)
    return True, []


def get_models_dir():
    return MODELS_DIR


_MPV_DLL_DIR = None
