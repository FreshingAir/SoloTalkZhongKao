# -*- coding: utf-8 -*-
"""模型/组件管理：存放路径、状态检查、按需下载（多源测速 / 断点续传 / 解压校验）。

三个组件：
    mpv   播放组件      libmpv-2.dll（Part A 视频与全部音频播放）
    vosk  Vosk 语音识别  vosk-model-small-en-us-0.15（离线语音识别，批改必需）
    bge   BGE 语义模型   bge-small-en-v1.5（Part B/C 语义相似度评分，可选）

存放根目录：设置项 model_root → 程序目录（可写时）→ %LOCALAPPDATA%\\SoloTalk\\models；
单个组件可用 model_dirs {key: root} 覆盖（优先于统一路径）。

下载：多源抽样测速排序 → .part 断点续传 → 解压/整理 → 校验。进度回调
progress(done, total, label)，done=-1 表示阶段提示。
"""

import os
import re
import sys
import json
import time
import shutil
import zipfile
import ctypes
import threading
import urllib.error
import urllib.parse
import urllib.request

from .paths import BASE_DIR, INTERNAL_DIR, SCRIPT_DIR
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
    "mpv": {"name": "mpv 播放组件", "desc": "Part A 视频与全部音频播放（必需）",
            "required": True, "size_hint": "约 115 MB",
            "home": "https://github.com/zhongfly/mpv-winbuild/releases"},
    "vosk": {"name": "Vosk 语音识别模型", "desc": "录音转文字（离线 STT，批改必需）",
             "required": True, "size_hint": "约 39 MB",
             "home": "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"},
    "bge": {"name": "BGE 语义模型", "desc": "Part B/C 语义相似度评分（可选，缺省回退关键词匹配）",
            "required": False, "size_hint": "约 133 MB",
            "home": "https://hf-mirror.com/Xenova/bge-small-en-v1.5"},
}

# ---------------- 下载地址 ----------------
_DOWNLOAD_UA = "SoloTalk Desktop (Windows)"
VOSK_MODEL_ZIP_URLS = [
    "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
]
_BGE_HF_HOSTS = ["https://hf-mirror.com", "https://huggingface.co"]
_BGE_REPO = "Xenova/bge-small-en-v1.5"
_BGE_FILES = ["config.json", "tokenizer.json", "tokenizer_config.json",
              "special_tokens_map.json", "vocab.txt", "quantize_config.json",
              "onnx/model.onnx"]

_MPV_RELEASES_API = "https://api.github.com/repos/zhongfly/mpv-winbuild/releases?per_page=5"
_MPV_SF_RSS = "https://sourceforge.net/projects/mpv-player-windows/rss?path=/libmpv"
_MPV_SF_DL = "https://downloads.sourceforge.net/project/mpv-player-windows/libmpv/{name}"
_MPV_VARIANT = "x86_64"
_MPV_SF_FALLBACK_NAME = "mpv-dev-x86_64-20261030-git-8e5a96fc45.7z"
_MPV_SF_FALLBACK_NAME_V3 = "mpv-dev-x86_64-v3-20261018-git-01e2533f31.7z"
_MPV_GH_PROXIES = ["https://gh-proxy.com/"]
# Win7 / Win8.0 专用的 libmpv-2.dll 构建：2023-09-24 起的构建开始导入 Win8+ API
# （GetSystemTimePreciseAsFileTime，之后还有 ole32!CoIncrementMTAUsage/CoDecrementMTAUsage 等），
# Win7 加载会报「无法定位输入点 ... 于动态链接库 ... 上」→ 固定到最后一个验证可加载的构建。
_MPV_WIN7_BUILD = "mpv-dev-x86_64-20230917-git-181eddc.7z"
_MPV_WIN7_FORBIDDEN_IMPORTS = frozenset((
    b"CoDecrementMTAUsage",
    b"CoIncrementMTAUsage",
    b"GetSystemTimePreciseAsFileTime",
    b"PathCchCanonicalizeEx",
    b"PathAllocCombine",
    b"WaitOnAddress",
    b"RoGetActivationFactory",
    b"GetDpiForMonitor",
))
_7Z_TOOL_URLS = ["https://www.7-zip.org/a/7zr.exe",
                 "https://downloads.sourceforge.net/project/sevenzip/7-Zip/24.09/7zr.exe"]
_MPV_PKG_DIRNAME = "mpv_pkg"
_VULKAN_LOADER_NAME = "vulkan-1.dll"
_VULKAN_LOADER_MIN = 100 * 1024


# ======================== 目录 / 路径 ========================
def _human_size(n):
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "—"
    if n >= 1024 * 1024 * 1024:
        return f"{n / 1073741824:.2f} GB"
    if n >= 1024 * 1024:
        return f"{n / 1048576:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{int(n)} B"


_DIR_SIZE_CACHE = {}


def dir_size(path):
    """目录总大小（进程内缓存，组件装好后由 refresh_runtime_paths 清空）。"""
    try:
        cached = _DIR_SIZE_CACHE.get(path)
        if cached is not None:
            return cached
    except Exception:
        pass
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(root, name))
                except Exception:
                    pass
    except Exception:
        pass
    try:
        _DIR_SIZE_CACHE[path] = total
    except Exception:
        pass
    return total


def _is_writable_dir(path):
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".solotalk_write_test")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("1")
        os.remove(probe)
        return True
    except Exception:
        return False


def _localappdata_root():
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(base, "SoloTalk", "models")


_MODEL_ROOT_CACHE = {"path": None}


def get_model_root(refresh=False):
    """模型存放根目录：① 用户设置 ② 程序目录（可写）③ %LOCALAPPDATA%\\SoloTalk\\models。"""
    if _MODEL_ROOT_CACHE["path"] and not refresh:
        return _MODEL_ROOT_CACHE["path"]
    saved = ""
    try:
        saved = str(load_settings().get(MODEL_ROOT_KEY, "") or "").strip()
    except Exception as e:
        print(f"[MODEL] 读取存放路径设置失败：{e}")
    if saved and os.path.isdir(saved):
        root = saved
    elif _is_writable_dir(BASE_DIR):
        root = BASE_DIR
    else:
        root = _localappdata_root()
        try:
            os.makedirs(root, exist_ok=True)
        except Exception:
            pass
    _MODEL_ROOT_CACHE["path"] = root
    return root


def set_model_root(path):
    """修改模型存放根目录 → 写设置 + 刷新运行时路径。返回 (是否成功, 说明)。"""
    path = (path or "").strip().strip('"')
    if not path:
        return False, "路径为空"
    if not os.path.isdir(path):
        return False, f"目录不存在：{path}"
    st = load_settings()
    st[MODEL_ROOT_KEY] = path
    if not save_settings(st):
        return False, "设置写入失败（程序目录可能不可写）"
    _MODEL_ROOT_CACHE["path"] = path
    refresh_runtime_paths()
    print(f"[MODEL] 模型存放根目录已改为: {path}")
    return True, f"已切换到 {path}（已重新校验）"


def _component_roots():
    try:
        d = load_settings().get(MODEL_DIRS_KEY) or {}
        return {str(k): str(v) for k, v in d.items() if isinstance(v, str) and v.strip()}
    except Exception as e:
        print(f"[MODEL] 读取单组件路径失败：{e}")
        return {}


def get_component_root(key):
    """该组件实际用的根目录：单组件设置优先，其次全局 model_root。"""
    try:
        p = _component_roots().get(key, "").strip()
        if p and os.path.isdir(p):
            return p
    except Exception:
        pass
    return get_model_root()


def set_component_root(key, path):
    """给单个组件单独指定存放位置（覆盖全局 model_root）。返回 (是否成功, 说明)。"""
    path = (path or "").strip().strip('"')
    if not path:
        return False, "路径为空"
    if not os.path.isdir(path):
        return False, f"目录不存在：{path}"
    norm = os.path.normpath(path)
    if os.path.basename(norm) == COMPONENT_DIRS[key] or _component_valid(key, norm):
        parent = os.path.dirname(norm)
        if parent and os.path.isdir(parent):
            path = parent
    st = load_settings()
    dirs = st.get(MODEL_DIRS_KEY) or {}
    dirs[key] = path
    st[MODEL_DIRS_KEY] = dirs
    if not save_settings(st):
        return False, "设置写入失败（程序目录可能不可写）"
    refresh_runtime_paths()
    print(f"[MODEL] 组件 {key} 存放位置已改为: {path} → {component_dir(key)}")
    return True, f"已切换到 {component_dir(key)}（已重新校验）"


def clear_component_root(key):
    """取消单组件覆盖，回到全局 model_root。"""
    st = load_settings()
    dirs = st.get(MODEL_DIRS_KEY) or {}
    if key in dirs:
        dirs.pop(key)
        if dirs:
            st[MODEL_DIRS_KEY] = dirs
        else:
            st.pop(MODEL_DIRS_KEY, None)
        save_settings(st)
    refresh_runtime_paths()
    return True, f"{COMPONENT_META[key]['name']} 已恢复使用统一存放路径"


def component_dir(key):
    """组件目录（随 model_root / 单组件设置变化，调用方每次取，不要缓存）。"""
    return os.path.join(get_component_root(key), COMPONENT_DIRS[key])


def _is_win_legacy():
    """Win8.1 之前（Win7 6.1 / Win8.0 6.2）：没有 Win8.1+ API，新版 libmpv 无法加载。"""
    if sys.platform != "win32":
        return False
    try:
        v = sys.getwindowsversion()
        return (v.major, v.minor) < (6, 3)
    except Exception:
        return False


_MPV_COMPAT_CACHE = {}


def _pe_imports_any(path, wanted):
    """PE 导入表里是否引用了 wanted 中的符号（纯字节解析，不加载 DLL，避免触发系统弹窗）。"""
    import struct
    with open(path, "rb") as f:
        data = f.read()
    if data[:2] != b"MZ":
        return False
    pe = struct.unpack_from("<I", data, 0x3c)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        return False
    nsec = struct.unpack_from("<H", data, pe + 6)[0]
    optsz = struct.unpack_from("<H", data, pe + 20)[0]
    opt = pe + 24
    magic = struct.unpack_from("<H", data, opt)[0]
    if magic not in (0x10b, 0x20b):
        return False
    is64 = magic == 0x20b
    dd = opt + (112 if is64 else 96)
    imp_rva = struct.unpack_from("<I", data, dd + 8)[0]
    if not imp_rva:
        return False
    sec = opt + optsz
    sections = []
    for i in range(nsec):
        vsz, va, rsz, raw = struct.unpack_from("<IIII", data, sec + i * 40 + 8)
        sections.append((va, vsz, raw, rsz))

    def r2o(rva):
        for va, vsz, raw, rsz in sections:
            if va <= rva < va + max(vsz, rsz):
                return raw + (rva - va)
        return None

    off = r2o(imp_rva)
    if off is None:
        return False
    step = 8 if is64 else 4
    fmt = "<Q" if is64 else "<I"
    high = 1 << (63 if is64 else 31)
    while off + 20 <= len(data):
        ilt, _ts, _fwd, name_rva, iat = struct.unpack_from("<IIIII", data, off)
        if not (ilt or name_rva or iat):
            break
        toff = r2o(ilt or iat)
        while toff is not None and toff + step <= len(data):
            val = struct.unpack_from(fmt, data, toff)[0]
            if not val:
                break
            if not (val & high):
                noff = r2o(val & 0x7fffffff)
                if noff is not None:
                    end = data.find(b"\0", noff + 2)
                    if end != -1 and data[noff + 2:end] in wanted:
                        return True
            toff += step
        off += 20
    return False


def _mpv_legacy_ok(dll_path):
    """旧版 Windows 上该 libmpv-2.dll 能否加载（查来源标记或 PE 导入表，不实际 LoadLibrary）。"""
    if not _is_win_legacy():
        return True
    try:
        marker = os.path.join(os.path.dirname(dll_path), "_mpv_src.txt")
        if os.path.isfile(marker):
            with open(marker, "r", encoding="utf-8", errors="ignore") as f:
                return f.read().strip() == _MPV_WIN7_BUILD
    except Exception:
        return True
    try:
        st = os.stat(dll_path)
        key = (dll_path, st.st_mtime_ns, st.st_size)
    except Exception:
        return True
    cached = _MPV_COMPAT_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        ok = not _pe_imports_any(dll_path, _MPV_WIN7_FORBIDDEN_IMPORTS)
    except Exception:
        ok = True
    _MPV_COMPAT_CACHE.clear()
    _MPV_COMPAT_CACHE[key] = ok
    return ok


def _component_valid(key, d):
    """目录里是否真有可用的组件（只查文件，不做加载）。"""
    try:
        if key == "vosk":
            return (os.path.isfile(os.path.join(d, "am", "final.mdl"))
                    and os.path.isdir(os.path.join(d, "graph")))
        if key == "bge":
            return (os.path.isfile(os.path.join(d, "model_optimized.onnx"))
                    or os.path.isfile(os.path.join(d, "onnx", "model.onnx")))
        if key == "mpv":
            p = os.path.join(d, "libmpv-2.dll")
            return (os.path.isfile(p) and os.path.getsize(p) > 1024 * 1024
                    and _mpv_legacy_ok(p))
    except Exception:
        return False
    return False


def _bundled_candidates(key):
    """打包内置的候选目录（_internal / 程序目录 / 脚本目录下的同名组件目录）。"""
    name = COMPONENT_DIRS[key]
    out = []
    for b in (INTERNAL_DIR, BASE_DIR, SCRIPT_DIR):
        if b:
            d = os.path.join(b, name)
            if d not in out:
                out.append(d)
    return out


def resolve_component_dir(key):
    """实际生效的目录：先看 model_root（用户指定/下载落点），再退回安装包内置的那一套。"""
    d = component_dir(key)
    if _component_valid(key, d):
        return d
    for alt in _bundled_candidates(key):
        if _component_valid(key, alt):
            return alt
    return d


# ======================== 状态检查 ========================
def _ort_version():
    """onnxruntime 版本号（读取已导入模块的版本，不主动导入）。

    ⚠️ onnxruntime 的 C 扩展必须在 PyQt5 / libmpv / sounddevice 等 DLL 之前加载，
    在界面进程中延迟 import 会与已加载的 CRT/DLL 冲突（进程直接崩溃），
    因此这里只在它已存在于 sys.modules 时报告版本，否则返回「—」。
    """
    mod = sys.modules.get("onnxruntime")
    if mod is None:
        return "—"
    return getattr(mod, "__version__", "—")


def _fastembed_available():
    """fastembed 能否使用（fastembed 依赖 onnxruntime；界面进程中不做首次导入）。"""
    if sys.modules.get("fastembed") is None:
        return False
    try:
        return hasattr(sys.modules["fastembed"], "TextEmbedding")
    except Exception:
        return False


def _semantic_available():
    """语义批改能否使用：fastembed（Win10 构建）或本地 onnxruntime + tokenizers（Win7 构建）。"""
    if _fastembed_available():
        return True
    try:
        import importlib.util as _u
        ort_ok = (sys.modules.get("onnxruntime") is not None
                  or _u.find_spec("onnxruntime") is not None
                  or os.path.isdir(os.path.join(INTERNAL_DIR, "onnxruntime")))
        tok_ok = (_u.find_spec("tokenizers") is not None
                  or os.path.isdir(os.path.join(INTERNAL_DIR, "tokenizers")))
        return bool(ort_ok and tok_ok)
    except Exception:
        return False

_MPV_DLL_DIR = None


def find_mpv_dll():
    """返回找到的 libmpv-2.dll 完整路径与所在目录，找不到返回 (None, None)。"""
    dirs = [component_dir("mpv")]
    for b in (INTERNAL_DIR, BASE_DIR, SCRIPT_DIR):
        if b:
            dirs.append(os.path.join(b, "mpv_dll"))
            dirs.append(b)
    for d in dirs:
        try:
            p = os.path.join(d, "libmpv-2.dll")
            if (os.path.isfile(p) and os.path.getsize(p) > 1024 * 1024
                    and _mpv_legacy_ok(p)):
                return p, d
        except Exception:
            continue
    return None, None


def _mpv_version_text():
    dll, _d = find_mpv_dll()
    size_txt = _human_size(os.path.getsize(dll)) if dll and os.path.isfile(dll) else "—"
    return f"dll {size_txt}", dll


def _mpv_pkg_dirs():
    out = []
    for b in (INTERNAL_DIR, BASE_DIR, SCRIPT_DIR):
        if not b:
            continue
        d = os.path.join(b, _MPV_PKG_DIRNAME)
        if d not in out:
            out.append(d)
    return out


def _find_bundled_mpv_7z():
    for d in _mpv_pkg_dirs():
        try:
            if not os.path.isdir(d):
                continue
            names = [f for f in sorted(os.listdir(d))
                     if f.startswith("mpv-dev-x86_64") and f.endswith(".7z")
                     and os.path.getsize(os.path.join(d, f)) > 5 * 1024 * 1024]
            if _is_win_legacy():
                for f in names:
                    if f == _MPV_WIN7_BUILD:
                        return os.path.join(d, f)
                continue
            for f in names:
                if "-v2-" not in f and "-v3-" not in f:
                    return os.path.join(d, f)
            for f in names:
                if _cpu_supports_avx2():
                    return os.path.join(d, f)
        except Exception:
            continue
    return None


def component_status(key):
    """统一状态查询：{"ok","name","path","version","detail","required","size_hint","home"}。"""
    meta = COMPONENT_META[key]
    st = {"key": key, "name": meta["name"], "desc": meta["desc"],
          "required": meta["required"], "size_hint": meta["size_hint"],
          "home": meta["home"], "ok": False, "path": "", "version": "—", "detail": ""}
    try:
        st["custom"] = bool(_component_roots().get(key, "").strip())
    except Exception:
        st["custom"] = False
    try:
        if key == "vosk":
            d = resolve_component_dir("vosk")
            st["path"] = d
            ok = (os.path.isfile(os.path.join(d, "am", "final.mdl"))
                  and os.path.isdir(os.path.join(d, "graph")))
            st["ok"] = ok
            st["version"] = "vosk-model-small-en-us-0.15"
            st["detail"] = (f"占用 {_human_size(dir_size(d))}" if ok
                            else "缺少 am/final.mdl 或 graph/ → 无法转写录音")
            if ok and d != component_dir("vosk"):
                st["detail"] += "（安装包内置）"
            try:
                import vosk  # noqa: F401
            except Exception:
                st["detail"] = "Python 包 vosk 未安装（pip install vosk）"
        elif key == "bge":
            d = resolve_component_dir("bge")
            st["path"] = d
            onnx = _bge_consolidate(d)
            st["ok"] = bool(onnx) or os.path.isfile(os.path.join(d, "onnx", "model.onnx"))
            st["version"] = f"bge-small-en-v1.5 · onnxruntime {_ort_version()}"
            st["detail"] = (f"占用 {_human_size(dir_size(d))}" if st["ok"]
                            else "缺少 model_optimized.onnx → Part B/C 回退关键词匹配")
            if st["ok"] and d != component_dir("bge"):
                st["detail"] += "（安装包内置）"
            if st["ok"] and not _semantic_available():
                st["detail"] += "（onnxruntime/tokenizers 不可用，语义评分不生效）"
        elif key == "mpv":
            dll, d = find_mpv_dll()
            st["path"] = d or component_dir("mpv")
            st["ok"] = bool(dll)
            ver, _ = _mpv_version_text()
            st["version"] = ver
            st["detail"] = "可播放视频/音频" if st["ok"] else "缺少 libmpv-2.dll → 无法播放"
            if not st["ok"]:
                _cur = os.path.join(component_dir("mpv"), "libmpv-2.dll")
                _bz = _find_bundled_mpv_7z()
                if os.path.isfile(_cur) and not _mpv_legacy_ok(_cur):
                    st["detail"] = "当前 libmpv-2.dll 不兼容 Windows 7（需要 Win8+ API）→ 请重新下载"
                elif _bz:
                    st["detail"] = ("安装包已带压缩包（首次启动本地解压，无需联网）"
                                    f"：{os.path.basename(_bz)}")
    except Exception as e:
        st["detail"] = f"检查失败：{e}"
    return st


def refresh_runtime_paths():
    """model_root 变化或组件装好后调用：清目录大小缓存 + 刷新运行时路径 + 丢弃 BGE 缓存。"""
    global _MPV_DLL_DIR
    _DIR_SIZE_CACHE.clear()
    try:
        from . import asr
        asr.MODEL_PATH = resolve_component_dir("vosk")
        asr._model_cache = None      # 让已加载的模型按新路径重建
    except Exception:
        pass
    _MPV_DLL_DIR = None
    dll, d = find_mpv_dll()
    if dll:
        _MPV_DLL_DIR = d
        if sys.platform == "win32":
            try:
                ctypes.windll.kernel32.AddDllDirectory(d)
            except Exception:
                try:
                    ctypes.windll.kernel32.SetDllDirectoryW(d)
                except Exception:
                    pass
                try:
                    os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
                except Exception:
                    pass
    try:
        from .semantic import release_bge_model
        release_bge_model()
    except Exception:
        pass
    # 组件刚装好 / 换了路径：只刷新 dll 所在目录的查找结果。
    # 注意：主进程不加载 libmpv（播放/探测都在 mpv 子进程里做），这里绝不 import mpv。
    print(f"[MODEL] 运行时路径刷新：model_root={get_model_root()} mpv={_MPV_DLL_DIR}")


# ======================== BGE 整理 ========================
def _bge_consolidate(d):
    """BGE 模型在磁盘上只保留根目录一份 model_optimized.onnx（省 126MB）。"""
    if not d or not os.path.isdir(d):
        return None
    dst = os.path.join(d, "model_optimized.onnx")
    raw = os.path.join(d, "onnx", "model.onnx")
    try:
        if os.path.isfile(raw):
            if not os.path.isfile(dst) or os.path.getsize(dst) == 0:
                os.replace(raw, dst)
                print("[BGE] 已把 onnx/model.onnx 移动为 model_optimized.onnx")
            else:
                os.remove(raw)
                print("[BGE] 已删除重复的 onnx/model.onnx（只保留根目录一份）")
        onnx_dir = os.path.dirname(raw)
        if os.path.isdir(onnx_dir) and not os.listdir(onnx_dir):
            os.rmdir(onnx_dir)
    except Exception as e:
        print(f"[BGE] 合并模型文件失败（不影响使用）: {e}")
    try:
        return dst if os.path.isfile(dst) and os.path.getsize(dst) > 0 else None
    except Exception:
        return None


# ======================== 下载工具 ========================
def _http_head_size(url, timeout=15):
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": _DOWNLOAD_UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return int(r.headers.get("Content-Length") or 0)
    except Exception:
        return 0


def _finalize_download(tmp, dest):
    """.part → 正式文件（Windows 杀软可能占用，重试几次）。"""
    for _i in range(6):
        try:
            os.replace(tmp, dest)
            return
        except Exception as e:
            print(f"[MODEL] 落盘重试 {_i + 1}/6：{e}")
            time.sleep(0.4)
    shutil.copy2(tmp, dest)
    try:
        os.remove(tmp)
    except Exception:
        pass


def _emit_progress(progress, done, total, label=""):
    """进度回调适配器：兼容 3 参数 (done,total,label) 与 2 参数 (done,total)。"""
    if not progress:
        return
    try:
        progress(done, total, label)
    except TypeError:
        try:
            progress(done, total)
        except Exception:
            pass
    except Exception:
        pass


def _http_download(url, dest, progress=None, cancel=None, chunk=262144, timeout=30):
    """单文件下载：断点续传（.part 续写）+ 进度回调 progress(done, total)。"""
    tmp = dest + ".part"
    done = os.path.getsize(tmp) if os.path.isfile(tmp) else 0
    total_expected = _http_head_size(url)
    if done and total_expected:
        if done > total_expected:
            try:
                os.remove(tmp)
            except Exception:
                pass
            done = 0
        elif done >= total_expected:
            _finalize_download(tmp, dest)
            return True
    headers = {"User-Agent": _DOWNLOAD_UA}
    if done:
        headers["Range"] = f"bytes={done}-"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            resumed = (getattr(r, "status", 200) == 206)
            if not resumed:
                done = 0
            try:
                total = int(r.headers.get("Content-Length") or 0)
            except Exception:
                total = 0
            if total and resumed:
                total += done
            mode = "ab" if resumed else "wb"
            os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
            with open(tmp, mode) as f:
                while True:
                    if cancel is not None and cancel.is_set():
                        f.flush()
                        raise RuntimeError("已取消")
                    buf = r.read(chunk)
                    if not buf:
                        break
                    f.write(buf)
                    done += len(buf)
                    if progress:
                        progress(done, total)
    except urllib.error.HTTPError as e:
        if getattr(e, "code", 0) in (400, 416, 501):
            try:
                os.remove(tmp)
            except Exception:
                pass
        raise
    if total_expected and done < total_expected:
        raise RuntimeError(f"下载不完整：{done}/{total_expected} 字节（下次会自动续传）")
    _finalize_download(tmp, dest)
    return True


_HOST_SPEED = {}
_HOST_SPEED_TS = 0.0
_HOST_SPEED_TTL = 600.0
_LAST_SOURCE = {}


def _host_of(url):
    try:
        return urllib.parse.urlparse(url).netloc.lower()
    except Exception:
        return url


def _pick_fastest(urls, sample=1536 << 10, timeout=7.0, progress=None, label="",
                  skip_head=False):
    """下载前给候选源做一次抽样测速，快的排前面（同 host 10 分钟内复用结果）。"""
    global _HOST_SPEED_TS
    urls = [u for u in (urls or []) if u]
    if len(urls) <= 1:
        return urls
    now = time.time()
    if now - _HOST_SPEED_TS > _HOST_SPEED_TTL:
        _HOST_SPEED.clear()
        _HOST_SPEED_TS = now
    scored, todo = [], []
    for u in urls:
        sp = _HOST_SPEED.get(_host_of(u))
        if sp is not None:
            scored.append((sp, u))
        else:
            todo.append(u)
    measured = False
    if todo:
        for i, u in enumerate(todo):
            _emit_progress(progress, -1, 0, f"{label}测速 {i + 1}/{len(todo)}")
            sz = 0 if skip_head else _http_head_size(u)
            if sz and sz < 256 * 1024:
                scored.append((0.0, u))
                continue
            t_start, t_first, got = time.time(), None, 0
            try:
                req = urllib.request.Request(
                    u, headers={"User-Agent": _DOWNLOAD_UA, "Range": f"bytes=0-{sample - 1}"})
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    while True:
                        buf = r.read(65536)
                        if not buf:
                            break
                        if t_first is None:
                            t_first = time.time()
                        got += len(buf)
                        if got >= sample or time.time() - t_first > timeout:
                            break
                sp = got / max(time.time() - t_first, 1e-6) if t_first else -1.0
                if t_first is None or got < 64 * 1024:
                    sp = -1.0
                print(f"[MODEL] 测速 {sp / 1048576:.2f} MB/s  {_host_of(u)}" if sp >= 0
                      else f"[MODEL] 测速失败 {_host_of(u)}")
            except Exception as e:
                sp = -1.0
                print(f"[MODEL] 测速失败 {_host_of(u)} → {type(e).__name__}: {e}")
            _HOST_SPEED[_host_of(u)] = sp
            scored.append((sp, u))
            measured = True
    scored.sort(key=lambda x: -x[0])
    order = [u for _s, u in scored]
    if measured and len(order) > 1:
        print(f"[MODEL] {label}源优先级：" + " → ".join(_host_of(u) for u in order))
    return order


def _download_with_retry(urls, dest, progress=None, cancel=None, attempts=3, label="",
                         pick=True, pick_skip_head=False):
    """多源 + 多次重试：先按测速结果给源排序，每个源最多 attempts 次，指数退避。"""
    urls = [u for u in (urls or []) if u]
    if pick and len(urls) > 1:
        urls = _pick_fastest(urls, progress=progress, label=label, skip_head=pick_skip_head)
    last = "无可用下载地址"
    for url in urls:
        for i in range(attempts):
            if cancel is not None and cancel.is_set():
                return False, "已取消"
            try:
                _emit_progress(progress, -1, 0, f"{label}第 {i + 1} 次尝试 · {_host_of(url)}")
                _http_download(
                    url, dest,
                    lambda d, t, _l=label: _emit_progress(progress, d, t, _l), cancel)
                _LAST_SOURCE[label] = (_host_of(url), url)
                _LAST_SOURCE[label.split(" ")[0]] = (_host_of(url), url)
                print(f"[MODEL] 最终下载源 {_host_of(url)}  （{label}）")
                return True, ""
            except Exception as e:
                last = f"{type(e).__name__}: {e}"
                print(f"[MODEL] 下载失败（{i + 1}/{attempts}）{url} → {last}")
            try:
                time.sleep(min(2 ** i, 5))
            except Exception:
                pass
    return False, last


# ======================== CPU / 7z / mpv ========================
def _cpu_family_model():
    if sys.platform != "win32":
        return "", -1, -1
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            vendor = winreg.QueryValueEx(k, "VendorIdentifier")[0].strip()
            ident = winreg.QueryValueEx(k, "Identifier")[0]
        fam = int(re.search(r"Family\s+(\d+)", ident).group(1))
        m = re.search(r"Model\s+(\d+)", ident)
        model = int(m.group(1)) if m else -1
        return vendor, fam, model
    except Exception:
        return "", -1, -1


def _cpu_has_avx():
    """Win7 没有 GetEnabledXStateFeatures（Win7 SP1 才带 AVX 上下文支持），探测失败按有 AVX 处理（保守用通用版 mpv）。"""
    try:
        _x = ctypes.windll.kernel32.GetEnabledXStateFeatures()
        if _x is None:
            return True
        return bool(int(_x) & 4)
    except Exception:
        return True


def _cpu_supports_avx2():
    try:
        vendor, fam, model = _cpu_family_model()
        if not _cpu_has_avx():
            return False
        if not vendor or fam < 0:
            return False
        if "GenuineIntel" in vendor or "Intel" in vendor:
            return (fam == 6 and model >= 60) or fam > 6
        if "AMD" in vendor or "AuthenticAMD" in vendor:
            return fam >= 23 or (fam == 21 and model >= 96)
        return False
    except Exception:
        return False


def _find_7z_tool():
    for name in ("7z.exe", "7za.exe", "7zr.exe"):
        p = shutil.which(name)
        if p:
            return p
        for base in [BASE_DIR] + _mpv_pkg_dirs():
            for cand in (os.path.join(base, name),
                         os.path.join(base, "_tools", name)):
                if os.path.isfile(cand):
                    return cand
    return None


def _ensure_7z_tool(progress=None, cancel=None):
    tool = _find_7z_tool()
    if tool:
        return tool
    dest = os.path.join(get_model_root(), "_tools", "7zr.exe")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    ok, err = _download_with_retry(_7Z_TOOL_URLS, dest, progress, cancel, attempts=2,
                                   label="解压工具")
    if not ok:
        raise RuntimeError(f"无法获取 7z 解压工具（{err}）")
    return dest


def _mpv_sf_urls():
    pat = r"(mpv-dev-" + _MPV_VARIANT + r"-\d{8}-git-[0-9a-f]+\.7z)"
    try:
        req = urllib.request.Request(_MPV_SF_RSS, headers={"User-Agent": _DOWNLOAD_UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            txt = r.read().decode("utf-8", "ignore")
        m = re.search(pat, txt)
        if m:
            return [_MPV_SF_DL.format(name=m.group(1))]
    except Exception as e:
        print(f"[MODEL] 查询 SourceForge 最新版失败：{e}")
    return [_MPV_SF_DL.format(name=_MPV_SF_FALLBACK_NAME)]


def _mpv_asset_urls():
    if _is_win_legacy():
        # Win7/Win8.0：最新构建导入了 Win8+ API（CoIncrementMTAUsage / GetSystemTimePreciseAsFileTime 等），
        # 加载即报「无法定位输入点 ...」→ 只下载固定验证可用的构建
        return [_MPV_SF_DL.format(name=_MPV_WIN7_BUILD)]
    urls = list(_mpv_sf_urls())
    gh = None
    try:
        req = urllib.request.Request(_MPV_RELEASES_API, headers={"User-Agent": _DOWNLOAD_UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read().decode("utf-8"))
        for rel in data:
            for a in rel.get("assets", []) or []:
                name = str(a.get("name", ""))
                if name.startswith("mpv-dev-" + _MPV_VARIANT + "-") and name.endswith(".7z"):
                    gh = a.get("browser_download_url")
                    break
            if gh:
                break
    except Exception as e:
        print(f"[MODEL] 查询 GitHub Release 失败：{e}")
    if gh:
        urls.append(gh)
        urls.extend(p + gh for p in _MPV_GH_PROXIES)
    if _cpu_supports_avx2() and _MPV_VARIANT == "x86_64":
        urls.append(_MPV_SF_DL.format(name=_MPV_SF_FALLBACK_NAME_V3))
    return urls


def _vulkan_loader_source():
    for d in _mpv_pkg_dirs():
        p = os.path.join(d, _VULKAN_LOADER_NAME)
        try:
            if os.path.isfile(p) and os.path.getsize(p) > _VULKAN_LOADER_MIN:
                return p
        except Exception:
            pass
    windir = os.environ.get("WINDIR") or "C:/Windows"
    p = os.path.join(windir, "System32", _VULKAN_LOADER_NAME)
    try:
        if os.path.isfile(p) and os.path.getsize(p) > _VULKAN_LOADER_MIN:
            return p
    except Exception:
        pass
    return None


def _ensure_vulkan_loader(dll_dir):
    if sys.platform != "win32" or not dll_dir:
        return False
    dst = os.path.join(dll_dir, _VULKAN_LOADER_NAME)
    try:
        if os.path.isfile(dst) and os.path.getsize(dst) > _VULKAN_LOADER_MIN:
            return True
        src = _vulkan_loader_source()
        if not src:
            return False
        shutil.copy2(src, dst)
        print(f"[MODEL] 已补 Vulkan loader：{dst} ← {src}")
        return True
    except Exception as e:
        print(f"[MODEL] 补 Vulkan loader 失败（不阻断启动）：{e}")
        return False


# ======================== 安装 ========================
def _install_mpv(progress=None, cancel=None):
    root = get_model_root()
    work = os.path.join(root, "_dl_mpv")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    arch = os.path.join(work, "mpv-dev.7z")
    bundled = _find_bundled_mpv_7z()
    if bundled:
        if progress:
            _emit_progress(progress, 1, 1, "使用安装包内置压缩包（无需联网）")
        _LAST_SOURCE["libmpv"] = ("安装包内置", bundled)
        arch = bundled
    else:
        ok, err = _download_with_retry(_mpv_asset_urls(), arch, progress, cancel, label="libmpv")
        if not ok:
            raise RuntimeError(f"下载失败：{err}")
    if progress:
        _emit_progress(progress, -1, 0, "准备解压工具")
    tool = _ensure_7z_tool(progress, cancel)
    if progress:
        _emit_progress(progress, -1, 0, "解压 libmpv-2.dll")
    import subprocess
    subprocess.run([tool, "x", "-bso0", "-bsp0", "-y", f"-o{work}", arch, "libmpv-2.dll"],
                   check=True, timeout=900,
                   creationflags=0x08000000 if sys.platform == "win32" else 0)
    found = None
    for r, _d, files in os.walk(work):
        if "libmpv-2.dll" in files:
            found = os.path.join(r, "libmpv-2.dll")
            break
    if not found or os.path.getsize(found) < 20 * 1024 * 1024:
        raise RuntimeError("解压后未找到有效的 libmpv-2.dll")
    target = component_dir("mpv")
    os.makedirs(target, exist_ok=True)
    shutil.copy2(found, os.path.join(target, "libmpv-2.dll"))
    _ensure_vulkan_loader(target)
    try:
        with open(os.path.join(target, "_mpv_src.txt"), "w", encoding="utf-8") as f:
            f.write(os.path.basename(arch))
    except Exception:
        pass
    shutil.rmtree(work, ignore_errors=True)
    print(f"[MODEL] mpv 安装完成：{os.path.join(target, 'libmpv-2.dll')}")


def _install_vosk(progress=None, cancel=None):
    root = get_model_root()
    work = os.path.join(root, "_dl_vosk")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    arch = os.path.join(work, "vosk.zip")
    ok, err = _download_with_retry(VOSK_MODEL_ZIP_URLS, arch, progress, cancel,
                                   label="Vosk 模型", pick=False)
    if not ok:
        raise RuntimeError(f"下载失败：{err}")
    if progress:
        _emit_progress(progress, -1, 0, "解压模型")
    ex = os.path.join(work, "extracted")
    with zipfile.ZipFile(arch) as z:
        z.extractall(ex)
    src = None
    for r, _d, files in os.walk(ex):
        if "final.mdl" in files and os.path.basename(r) == "am":
            src = os.path.dirname(r)
            break
    if not src:
        raise RuntimeError("压缩包里没有找到模型（am/final.mdl）")
    target = component_dir("vosk")
    if os.path.isdir(target):
        shutil.rmtree(target, ignore_errors=True)
    shutil.move(src, target)
    shutil.rmtree(work, ignore_errors=True)
    print(f"[MODEL] Vosk 模型安装完成：{target}")


def _install_bge(progress=None, cancel=None):
    target = component_dir("bge")
    os.makedirs(target, exist_ok=True)
    sizes = {}
    for rel in _BGE_FILES:
        sizes[rel] = _http_head_size(f"{_BGE_HF_HOSTS[0]}/{_BGE_REPO}/resolve/main/{rel}") or 0
    total = sum(sizes.values())
    done_base = 0
    for idx, rel in enumerate(_BGE_FILES):
        dest = os.path.join(target, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        urls = [f"{h}/{_BGE_REPO}/resolve/main/{rel}" for h in _BGE_HF_HOSTS]
        base = done_base
        cur = sizes.get(rel, 0)

        def cb(d, t, _base=base, _cur=cur, _idx=idx):
            if not progress:
                return
            got = _base + (d if d > 0 else 0)
            if _cur:
                progress(got, total, f"BGE 模型 {_idx + 1}/{len(_BGE_FILES)}")
            else:
                progress(_base, total, f"BGE 模型 {_idx + 1}/{len(_BGE_FILES)}")

        ok, err = _download_with_retry(urls, dest, cb, cancel, label=f"BGE {rel}")
        if not ok:
            raise RuntimeError(f"下载 {rel} 失败：{err}")
        done_base += os.path.getsize(dest) if os.path.isfile(dest) else cur
    if progress:
        _emit_progress(progress, -1, 0, "整理模型文件")
    _bge_consolidate(target)
    print(f"[MODEL] BGE 模型安装完成：{target}")


def install_component(key, progress=None, cancel=None):
    """下载并安装一个组件。返回 (ok, 说明)。安装完立即校验，校验不过视为失败。"""
    fn = {"vosk": _install_vosk, "bge": _install_bge, "mpv": _install_mpv}.get(key)
    if fn is None:
        return False, f"未知组件：{key}"
    before = dict(_LAST_SOURCE)
    try:
        fn(progress, cancel)
        refresh_runtime_paths()
        st = component_status(key)
        if not st["ok"]:
            return False, "安装完成但校验未通过，可重试或手动放置"
        hosts = []
        for lb, (h, _u) in _LAST_SOURCE.items():
            if lb not in before and h not in hosts:
                hosts.append(h)
        if hosts:
            src = "、".join(hosts)
            print(f"[MODEL] {COMPONENT_META[key]['name']} 最终下载源：{src}")
            return True, f"安装完成（来源 {src}）"
        return True, "安装完成"
    except Exception as e:
        print(f"[MODEL] 组件 {key} 安装失败：{type(e).__name__}: {e}")
        return False, f"{type(e).__name__}: {e}"


def ensure_components_at_startup():
    """首次启动：缺什么下载什么。返回 (能否启动, 进软件后要后台补下的组件)。

    分流：mpv/vosk 缺失必须在进主窗口前装好（模态向导）；bge 不挡启动，进软件后
    由后台任务补下。
    """
    try:
        missing = [k for k in COMPONENT_ORDER if not component_status(k)["ok"]]
    except Exception as e:
        print(f"[MODEL] 组件检查失败（跳过自动下载）：{e}")
        return True, []
    if not missing:
        return True, []
    blocking = [k for k in missing if COMPONENT_META[k].get("required")]
    deferred = [k for k in missing if not COMPONENT_META[k].get("required")]
    if deferred:
        print(f"[MODEL] 后台补下（不挡启动）：{deferred}")
    if not blocking:
        return True, deferred
    print(f"[MODEL] 缺失组件：{blocking} → 弹出首次启动下载向导")
    try:
        from .ui.model_setup import ModelSetupDialog
        dlg = ModelSetupDialog(blocking, first_run=True)
        dlg.exec_()
    except Exception as e:
        print(f"[MODEL] 首次启动下载向导失败：{e}")
        return False, []
    refresh_runtime_paths()
    still = [k for k in COMPONENT_ORDER
             if COMPONENT_META[k]["required"] and not component_status(k)["ok"]]
    if still:
        print(f"[MODEL] 必需组件仍缺失：{still}")
        return False, []
    deferred = [k for k in deferred if not component_status(k)["ok"]]
    return True, deferred
