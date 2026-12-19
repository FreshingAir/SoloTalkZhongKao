# -*- coding: utf-8 -*-
"""mpv 播放后端（libmpv-2.dll + python-mpv），取代 pygame。

设计要点（与上游 SoloTalk 2.8 一致，踩过的坑都保留说明）：
  1. libmpv-2.dll 必须在 ``import mpv`` 之前能被找到：mpv.py 在导入时就用
     ctypes.util.find_library 找 dll（找不到直接抛 OSError）→ 先 add_dll_directory + 改 PATH。
  2. 目录不能叫 mpv（会遮蔽 ``import mpv`` 模块）→ 用 mpv_dll。
  3. 播完检测：用 ``keep_open=always`` + ``observe_property('eof-reached')``。
     keep_open=no 时自然播完会发 end-file reason=EOF，但每次 loadfile 都会销毁重建
     视频子窗口，高频切换下会偶发原生崩溃；stop/换文件只发 reason=2(ABORTED)，不能当"播完"。
  4. 退出收尾：不调 terminate()（进程退出阶段 terminate 会偶发原生崩溃），
     抑制 python-mpv 的 __del__，让实例随进程消失。
  5. 所有对 libmpv 句柄的调用串行（可重入锁）：并发 12 次 stop/loadfile 会段错误。

⚠️ 主进程不加载本模块（Win7 上主进程里 libmpv 的存在会干扰 Qt 的 DLL 依赖解析，
    报「DLL load failed while importing QtWidgets: 找不到指定的程序」）；所有播放
    都在独立子进程 solotalk/mpv_process.py 里进行，本模块只被子进程 import。

对外接口：
    MPV_AVAILABLE / MPV_LOAD_ERROR
    init_mpv_backend()          定位 dll 并导入 python-mpv
    MpvPlayer                    嵌入窗口播放器（set_hwnd / play / stop / pause ...）
    mpv_get_duration(path)       独立无窗口实例探测时长（异步，不阻塞）
    shutdown_mpv()               退出收尾
"""

import os
import sys
import time
import ctypes
import threading

from . import models_mgr as _mm

mpv = None
MPV_AVAILABLE = False
_MPV_DLL_DIR = None
MPV_LOAD_ERROR = None

_MPV_WINERR = {
    126: ("缺少依赖 DLL", "libmpv-2.dll 依赖的某个 DLL 不存在（常见：vulkan-1.dll / VC 运行库）。",
          "到「更多 → 模型检查」重新下载 mpv 组件；或安装 VC++ 运行库。"),
    127: ("缺少接口", "libmpv-2.dll 与 python-mpv 版本不匹配（找不到导出函数）。",
          "到「更多 → 模型检查」重新下载 mpv 组件。"),
    5: ("访问被拒绝", "某安全软件拦截了 libmpv-2.dll 的加载。",
        "把程序加入安全软件白名单后重试。"),
}


def _mpv_winerror(exc):
    """python-mpv 把 ctypes.CDLL 的原始 OSError 挂在 __cause__ 上，Windows 错误码在那里。"""
    e, n = exc, 0
    while e is not None and n < 6:
        code = getattr(e, "winerror", None)
        if code:
            return int(code)
        e = getattr(e, "__cause__", None) or getattr(e, "__context__", None)
        n += 1
    return None


def init_mpv_backend():
    """定位 libmpv-2.dll 并导入 python-mpv（顺序不能颠倒）。"""
    global mpv, MPV_AVAILABLE, _MPV_DLL_DIR, MPV_LOAD_ERROR
    MPV_LOAD_ERROR = None
    MPV_AVAILABLE = False
    dll, d = _mm.find_mpv_dll()
    if not dll:
        _MPV_DLL_DIR = None
        MPV_LOAD_ERROR = {
            "kind": "missing", "code": None, "title": "未找到 libmpv-2.dll",
            "hint": "已搜索 mpv_dll / mpv 子目录，没有找到可用的 libmpv-2.dll。",
            "advice": "到「更多 → 模型检查」重新下载 mpv 组件。",
        }
        print("[MPV] 未找到 libmpv-2.dll（已搜索 mpv_dll/ 与 mpv/ 子目录）→ 播放后端不可用")
        return False
    _MPV_DLL_DIR = d
    _mm._ensure_vulkan_loader(d)
    if sys.platform == "win32":
        try:
            os.add_dll_directory(d)
        except Exception:
            pass
        try:
            ctypes.windll.kernel32.SetDllDirectoryW(d)   # Win7 回退
        except Exception:
            pass
        os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
    try:
        import mpv as _mpv_mod
        mpv = _mpv_mod
        MPV_AVAILABLE = True
        try:
            _mpv_mod.MPV.__del__ = lambda self: None
        except Exception:
            pass
        print(f"[MPV] libmpv 就绪: {d}")
        return True
    except Exception as e:
        code = _mpv_winerror(e)
        title, hint, advice = _MPV_WINERR.get(
            code, ("未知原因", "libmpv-2.dll 存在但 Windows 拒绝加载，具体异常见诊断日志。",
                   "到「更多 → 模型检查」重新下载一次 mpv 组件。"))
        MPV_LOAD_ERROR = {"kind": "load", "code": code, "title": title,
                          "hint": hint, "advice": advice, "dll": dll, "text": str(e)}
        print(f"[MPV] python-mpv 导入失败 → 播放后端不可用：{e}")
        print(f"[MPV] Windows 错误码 = {code}（{title}） dll = {dll}")
        return False


def mpv_failure_text(include_head=True):
    """把 MPV_LOAD_ERROR 拼成给用户看的说明。"""
    err = MPV_LOAD_ERROR or {}
    parts = []
    if include_head:
        parts.append(f"{err.get('title', '播放组件不可用')}")
    if err.get("hint"):
        parts.append(err["hint"])
    if err.get("advice"):
        parts.append(err["advice"])
    if err.get("code"):
        parts.append(f"Windows 错误码 {err['code']}")
    return "\n".join(parts)


# ======================== 时长探测（独立无窗口实例） ========================
_probe_lk = threading.Lock()
_probe_player = None
_probe_path = None


def _probe_get_player():
    global _probe_player
    with _probe_lk:
        if _probe_player is None and MPV_AVAILABLE:
            try:
                _probe_player = mpv.MPV(
                    vo="null", ao="null", idle=True, config=False,
                    input_default_bindings=False, input_vo_keyboard=False,
                    audio_display="no", terminal="no", really_quiet="yes",
                    start_event_thread=False,
                )
                print("[MPV] 时长探测实例已就绪（无窗口/无声音）")
            except Exception as e:
                print(f"[MPV] 探测实例创建失败: {e}")
                _probe_player = None
        return _probe_player


def mpv_get_duration(path):
    """探测媒体时长（秒）；不可用 / 超时返回 0（主线程调用，不阻塞）。"""
    global _probe_path
    if not MPV_AVAILABLE or not path:
        return 0.0
    p = _probe_get_player()
    if p is None:
        return 0.0
    _probe_path = path
    try:
        with _probe_lk:
            p.command_async("loadfile", path, "replace")
    except Exception:
        return 0.0
    deadline = time.monotonic() + 4.0
    while time.monotonic() < deadline:
        try:
            with _probe_lk:
                if p.path != path:
                    time.sleep(0.05)
                    continue
                dur = p.duration
            if dur and float(dur) > 0:
                return float(dur)
        except Exception:
            pass
        time.sleep(0.05)
    return 0.0


def shutdown_mpv():
    """退出收尾：断开会话探测实例（不 terminate，理由见 MpvPlayer.release）。"""
    global _probe_player
    try:
        _probe_player = None
    except Exception:
        pass


# ======================== 播放器 ========================
def _default_vo():
    """默认视频输出：Win7 用 direct3d（老驱动上 d3d11/gpu 常失败），Win8+ 用 gpu。

    Win7 若显卡驱动支持 D3D11，也可设 SOLOTALK_MPV_VO=gpu 提升兼容性。
    """
    try:
        if sys.platform == "win32":
            ver = sys.getwindowsversion()
            if ver.major < 8:   # Win7 / Win8.0 之前：用 direct3d
                return "direct3d"
    except Exception:
        pass
    return "gpu"


class MpvPlayer:
    """嵌入 Qt 窗口的 mpv 播放器（一个程序一个实例，主线程同步调用）。

    方法：set_hwnd / play(path) / stop / pause / resume / get_pos / get_duration /
         is_playing / set_volume / release
    回调：on_ended（播完，跑在 mpv 事件线程 → 调用方须用信号转回主线程）
    """

    def __init__(self, vo_override=None, keep_object_ref=False, keep_open="always"):
        self._mpv = None
        self._wid = None
        self._applied_wid = None
        self._vo_override = vo_override
        self._keep_object_ref = keep_object_ref
        self._keep_open = keep_open
        self._lk = threading.RLock()      # 所有 libmpv 句柄调用串行
        self.on_ended = None
        self.on_playing = None
        self._ended_fired = True
        self._path = None
        self._paused = False
        self._keepalive = None

    # ---------- 内部 ----------
    def _ensure(self):
        with self._lk:
            if self._mpv is not None or not MPV_AVAILABLE:
                return self._mpv
            _vo = self._vo_override or os.environ.get("SOLOTALK_MPV_VO") or _default_vo()
            # 没有绑定窗口句柄时不强制建窗口（否则会弹出独立的「No file - mpv」窗口）
            _force_win = bool(self._wid) and os.environ.get(
                "SOLOTALK_MPV_FORCEWIN", "").lower() not in ("0", "no", "false", "off")
            opts = dict(
                vo=_vo,
                hwdec="no",                 # 禁硬解（硬解是嵌入窗口卡死诱因）
                keep_open=self._keep_open,  # 主播放器播完不关文件：视频窗口只建一次
                idle=True,
                config=False,
                input_default_bindings=False,
                input_vo_keyboard=False,
                osc=False,
                cursor_autohide="no",
                osd_level=0,
                volume=100,
                terminal="no",
                really_quiet="yes",
                force_window="yes" if _force_win else "no",
            )
            if self._wid and _vo != "null":
                opts["wid"] = int(self._wid)
            if self._keep_object_ref:
                # 短音效用实例：不启 python-mpv 事件线程（没有事件线程 → 没有异步 destroy 竞态）
                opts["start_event_thread"] = False
            t0 = time.time()
            self._mpv = mpv.MPV(**opts)
            try:
                self._mpv["background-color"] = "#FBFDFF"
            except Exception:
                pass
            self._applied_wid = self._wid
            if not self._keep_object_ref:
                self._mpv.event_callback("file-loaded")(self._on_file_loaded)
                self._mpv.event_callback("end-file")(self._on_end_file)
                self._mpv.observe_property("eof-reached", self._on_eof_reached)
            print(f"[MPV] 实例就绪 {1000 * (time.time() - t0):.0f}ms wid={self._wid}")
            return self._mpv

    # ---------- mpv 事件（跑在 python-mpv 事件线程，不能碰 Qt） ----------
    def _on_file_loaded(self, _event):
        self._ended_fired = False
        cb = self.on_playing
        if cb:
            try:
                cb()
            except Exception:
                pass

    def _on_end_file(self, event):
        try:
            reason = getattr(event.data, "reason", -1)
        except Exception:
            reason = -1
        if reason != 0:          # 0=EOF 自然播完；2=ABORTED（stop/换文件）
            return
        self._fire_ended()

    def _on_eof_reached(self, _name, value):
        if not value:
            return
        self._fire_ended()

    def _fire_ended(self):
        if self._ended_fired:
            return
        self._ended_fired = True
        cb = self.on_ended
        if cb:
            try:
                cb()
            except Exception:
                pass

    # ---------- 对外 ----------
    def prewarm(self):
        return self._ensure()

    def set_hwnd(self, hwnd):
        try:
            hwnd = int(hwnd) if hwnd else 0
        except Exception:
            hwnd = 0
        self._wid = hwnd or None
        with self._lk:
            if self._mpv is not None and self._wid and self._wid != self._applied_wid:
                try:
                    self._mpv.wid = int(self._wid)
                    self._applied_wid = self._wid
                except Exception:
                    pass

    def play(self, path):
        with self._lk:
            p = self._ensure()
            if p is None or not path:
                return False
            try:
                self._path = path
                self._paused = False
                self._ended_fired = True   # 等 file-loaded 重置
                # 同步发命令（libmpv 的 mpv_command 线程安全且很快）：
                # 异步 command_async 在「提示音/跳过」高频切换时会在事件线程里乱序处理，
                # 是闪退（access violation）的来源之一。
                p.command("loadfile", path, "replace")
                p.command("set", "pause", "no")
                p.command("set", "volume", 100)
                return True
            except Exception as e:
                print(f"[MPV] loadfile 失败: {e}")
                return False

    def stop(self):
        with self._lk:
            p = self._mpv
            if p is None:
                return
            try:
                # 同步 stop（libmpv 的 mpv_command 线程安全且很快）：若用 command_async，
                # 紧接着的 loadfile 可能在 stop 未生效时到达，导致播放器状态错乱
                p.command("stop")
            except Exception:
                pass
            self._path = None
            self._paused = False

    def pause(self, on=True):
        self._paused = bool(on)
        with self._lk:
            if self._mpv is not None:
                try:
                    self._mpv.pause = bool(on)
                except Exception:
                    pass

    def is_paused(self):
        return self._paused

    def set_volume(self, vol):
        try:
            v = int(vol)
        except (TypeError, ValueError):
            v = 100
        with self._lk:
            if self._mpv is not None:
                try:
                    self._mpv.volume = v
                except Exception:
                    pass

    def seek(self, seconds):
        with self._lk:
            if self._mpv is not None:
                try:
                    self._mpv.command_async("seek", float(seconds), "absolute")
                except Exception:
                    pass

    def _prop(self, name, default=None):
        p = self._mpv
        if p is None:
            return default
        try:
            with self._lk:
                v = getattr(p, name)
            return default if v is None else v
        except Exception:
            return default

    def get_pos(self):
        try:
            return float(self._prop("time_pos", 0.0) or 0.0)
        except (TypeError, ValueError):
            return 0.0

    def get_duration(self):
        try:
            return float(self._prop("duration", 0.0) or 0.0)
        except (TypeError, ValueError):
            return 0.0

    def is_active(self):
        """是否正在播放 / 暂停（用于判断能否 stop）。"""
        return bool(self._path)

    def release(self):
        """退出收尾：停播（故意不调 terminate，理由见模块文档）。

        keep_object_ref=True 的实例只停播、不删 python 对象：python-mpv 的事件线程还在
        等 libmpv 事件，对象一旦被回收（__del__ 被我们抑制后仍然 free 了底层内存）会
        触发 access violation —— 短音效播放器就属于这种"停用但不销毁"的实例。
        """
        with self._lk:
            if self._keep_object_ref:
                if self._mpv is not None:
                    try:
                        self._mpv.command("stop")
                    except Exception:
                        pass
                    self._path = None
                    self._paused = False
                return
            p, self._mpv = self._mpv, None
            if p is None:
                return
            try:
                p.command("stop")
            except Exception:
                pass
            self._keepalive = p  # 进程退出前保持实例存活，避免事件线程读已释放句柄
