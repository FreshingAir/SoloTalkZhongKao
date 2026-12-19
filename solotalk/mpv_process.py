# -*- coding: utf-8 -*-
"""把 mpv 播放隔离到独立子进程：libmpv 偶发原生 access violation 时，界面进程不受影响。

协议（每行一个 JSON）：
  主进程 → 子进程（stdin）：{"cmd": "play"/"stop"/"set_volume"/"set_hwnd"/"seek"/
                              "get_pos"/"get_duration"/"quit", ...}
  子进程 → 主进程（stdout）：{"type": "ready"/"playing"/"ended"/"error"/"play_result"/
                              "pos"/"duration"/"bye", ...}
子进程 stderr 重定向到单独日志文件（stdout 只用于协议，避免启动横幅等噪音污染）。

子进程启动有两条路：
  1. 源码 / 普通 Python：`<python> -m solotalk.mpv_process`
  2. 打包后（frozen）：`<exe> --mpv-worker`（main.py 里识别此参数后进入同一入口）
"""

import os
import sys
import json
import time
import tempfile
import threading
import subprocess

# ---------- 子进程侧（libmpv 只在这里加载） ----------

_probe_player = None


def _get_probe_player():
    """惰性创建并复用探测用 mpv 实例（不 terminate，避免拖垮 worker 进程）。"""
    global _probe_player
    if _probe_player is not None:
        return _probe_player
    try:
        from . import mpv_backend
        if not mpv_backend.MPV_AVAILABLE:
            return None
        _probe_player = mpv_backend.mpv.MPV(
            vo="null", ao="null", idle=True, config=False,
            input_default_bindings=False, input_vo_keyboard=False,
            osc=False, osd_level=0, terminal="no", really_quiet="yes",
            start_event_thread=False,
        )
    except Exception:
        _probe_player = None
    return _probe_player


def _probe_file(path):
    """无窗口探测音视频时长（秒）；复用探测实例，用完 stop 不销毁。

    注意不能把 audio/video 都设为 "no"（那样 demuxer 拿不到 duration），
    也不能 terminate 实例（在 worker 进程里会偶发原生崩溃导致管道断开）。
    """
    try:
        p = _get_probe_player()
        if p is None or not path:
            return None
        try:
            p.command("loadfile", path, "replace")
            for _ in range(40):
                try:
                    d = p.duration
                except Exception:
                    d = None
                if d and d > 0:
                    return float(d)
                time.sleep(0.05)
        finally:
            try:
                p.command("stop")
            except Exception:
                pass
    except Exception:
        pass
    return None


def _worker_main():
    """子进程入口：stdin 读命令，stdout 回事件。"""
    # 子进程里协议通道用原始 fd：sys.stdout 一旦被 paths 的 console tee 包走就
    # 不再返回文本，所以先把 fd 1 复制一份独立的二进制流专门写给主进程。
    try:
        import faulthandler
        faulthandler.enable()
    except Exception:
        pass
    try:
        proto_fd = os.dup(1)
        proto_out = os.fdopen(proto_fd, "wb")
    except Exception:
        proto_out = None
    emit_lock = threading.Lock()

    def emit(obj):
        line = json.dumps(obj, ensure_ascii=False) + "\n"
        with emit_lock:
            if proto_out is not None:
                try:
                    proto_out.write(line.encode("utf-8"))
                    proto_out.flush()
                except Exception:
                    pass
            elif _emit is not None:
                try:
                    _emit(obj)
                except Exception:
                    pass

    global _emit
    _emit = emit
    try:
        sys.stdout = sys.stderr
    except Exception:
        pass

    try:
        from . import mpv_backend
        if not mpv_backend.MPV_AVAILABLE:
            mpv_backend.init_mpv_backend()
        if not mpv_backend.MPV_AVAILABLE:
            emit({"type": "fatal", "msg": "mpv unavailable"})
            return 1
        player = mpv_backend.MpvPlayer()
        # 不在这里提前创建 mpv 实例：此时还没收到主进程的 set_hwnd，
        # 无 wid 创建的实例会弹出一个独立的「No file - mpv」窗口。
        # 收到 set_hwnd 后再 prewarm（或首次 play 时按已绑定的 wid 创建）。
        player.on_ended = lambda: emit({"type": "ended"})
        player.on_playing = lambda: emit({"type": "playing"})
        # 提示音专用播放器：独立 mpv 实例（无窗口、无事件线程、播完即关文件），
        # 不与主播放器抢媒体，避免「对话刚播完 → loadfile 提示音」时 libmpv 崩溃
        sfx_player = mpv_backend.MpvPlayer(
            vo_override="null", keep_object_ref=True, keep_open="no")
        emit({"type": "ready"})
    except Exception as e:
        emit({"type": "fatal", "msg": f"init failed: {e}"})
        return 1

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            cmd = json.loads(line)
        except Exception:
            continue
        t = cmd.get("cmd")
        cid = cmd.get("id")
        if os.environ.get("SOLOTALK_MPV_DEBUG"):
            try:
                print(f"[WORKER] cmd={t} {cmd}", flush=True)
            except Exception:
                pass
        try:
            if t == "play":
                player.set_volume(int(cmd.get("volume", 100)))
                ok = player.play(cmd.get("path", ""))
                emit({"type": "play_result", "ok": bool(ok), "id": cid})
            elif t == "play_sfx":
                sfx_player.set_volume(int(cmd.get("volume", 100)))
                ok = sfx_player.play(cmd.get("path", ""))
                emit({"type": "play_result", "ok": bool(ok), "id": cid})
            elif t == "stop_sfx":
                sfx_player.stop()
            elif t == "stop":
                player.stop()
            elif t == "set_volume":
                player.set_volume(int(cmd.get("value", 100)))
            elif t == "set_hwnd":
                player.set_hwnd(int(cmd.get("hwnd") or 0))
                try:
                    # 拿到嵌入句柄后再创建 mpv 实例，避免在桌面上弹出独立的 mpv 窗口
                    player.prewarm()
                except Exception as e:
                    emit({"type": "error", "msg": f"prewarm failed: {e}", "id": cid})
            elif t == "seek":
                try:
                    player.seek(float(cmd.get("pos", 0)))
                except Exception:
                    pass
            elif t == "pause":
                try:
                    player.pause(bool(cmd.get("value", False)))
                except Exception:
                    pass
            elif t == "probe":
                try:
                    dur = _probe_file(cmd.get("path", ""))
                except Exception:
                    dur = None
                emit({"type": "probed", "value": dur, "id": cid})
            elif t == "get_state":
                try:
                    pos = player.get_pos()
                    dur = player.get_duration()
                    paused = player.is_paused()
                except Exception:
                    pos, dur, paused = None, None, False
                emit({"type": "state", "pos": pos, "duration": dur,
                      "paused": bool(paused), "id": cid})
            elif t == "get_pos":
                try:
                    pos = player.get_pos()
                except Exception:
                    pos = None
                emit({"type": "pos", "value": pos, "id": cid})
            elif t == "get_duration":
                try:
                    dur = player.get_duration()
                except Exception:
                    dur = None
                emit({"type": "duration", "value": dur, "id": cid})
            elif t == "quit":
                player.release()
                sfx_player.release()
                emit({"type": "bye"})
                break
        except Exception as e:
            emit({"type": "error", "msg": str(e), "id": cid})
    return 0


_emit = None


# ---------- 主进程侧（不加载 libmpv） ----------

def _worker_cmd():
    """构造子进程命令行。"""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--mpv-worker"]
    # 源码运行：直接跑本文件，并把项目根目录加进 sys.path（-m 依赖 cwd，不可靠）
    here = os.path.abspath(__file__)
    root = os.path.dirname(os.path.dirname(here))
    bootstrap = (
        "import sys, runpy; "
        f"sys.path.insert(0, {root!r}); "
        f"runpy.run_path({here!r}, run_name='__main__')"
    )
    return [sys.executable, "-c", bootstrap]


class MpvProcess:
    """主进程侧的 mpv 播放代理（子进程独占 libmpv）。"""

    def __init__(self):
        self._p = None
        self._ready = threading.Event()
        self._lock = threading.RLock()
        self.on_ended = None
        self.on_playing = None
        self._seq = 0
        self._pending = {}
        self._hwnd = None
        self._fatal = None

    # ----- 生命周期 -----
    def prewarm(self):
        with self._lock:
            if self._p is not None and self._p.poll() is None:
                return True
            self._drop_worker()
            env = os.environ.copy()
            env["SOLOTALK_MPV_WORKER"] = "1"
            env["PYTHONUNBUFFERED"] = "1"
            log_path = os.path.join(tempfile.gettempdir(), "solotalk_mpv_worker.log")
            try:
                log_file = open(log_path, "a", encoding="utf-8", errors="replace")
            except Exception:
                log_file = subprocess.DEVNULL
            try:
                self._p = subprocess.Popen(
                    _worker_cmd(),
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log_file,
                    env=env, text=True, encoding="utf-8", errors="replace", bufsize=1)
            except Exception as e:
                print(f"[MPV-PROC] 子进程启动失败: {e}")
                self._p = None
                return False
            finally:
                try:
                    if log_file is not subprocess.DEVNULL:
                        log_file.close()
                except Exception:
                    pass
            self._ready.clear()
            self._fatal = None
            t = threading.Thread(target=self._read_loop, args=(self._p,), daemon=True)
            t.start()
            if not self._ready.wait(timeout=25):
                print("[MPV-PROC] 等待子进程就绪超时")
                return False
            if self._fatal:
                print(f"[MPV-PROC] 子进程初始化失败: {self._fatal}")
                return False
            # 子进程重启后要重新把 Qt 视频窗口句柄交给它，否则新实例会弹出独立 mpv 窗口
            if self._hwnd:
                self._write_raw({"cmd": "set_hwnd", "hwnd": int(self._hwnd)})
            return True

    def _drop_worker(self):
        """丢弃子进程句柄并关闭管道，避免继续往失效管道写命令。"""
        p, self._p = self._p, None
        if p is None:
            return
        try:
            rc = p.poll()
            if rc is not None:
                print(f"[MPV-PROC] 子进程已退出，退出码={rc}")
        except Exception:
            pass
        try:
            if p.stdin is not None:
                p.stdin.close()
        except Exception:
            pass
        try:
            if p.poll() is None:
                p.kill()
        except Exception:
            pass

    def _write_raw(self, obj):
        """向子进程写一条 JSON 命令；失败返回 False。"""
        p = self._p
        if p is None or p.stdin is None:
            return False
        try:
            p.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
            p.stdin.flush()
            return True
        except Exception as e:
            print(f"[MPV-PROC] 写入命令失败: {e}")
            return False

    def _read_loop(self, p):
        try:
            for line in p.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                t = ev.get("type")
                if t == "ready":
                    self._ready.set()
                elif t == "fatal":
                    self._fatal = ev.get("msg", "fatal")
                    self._ready.set()
                elif t == "ended":
                    cb = self.on_ended
                    if cb:
                        try:
                            cb()
                        except Exception:
                            pass
                elif t == "playing":
                    cb = self.on_playing
                    if cb:
                        try:
                            cb()
                        except Exception:
                            pass
                elif t in ("play_result", "pos", "duration", "state", "probed", "error", "bye"):
                    with self._lock:
                        box = self._pending.pop(ev.get("id"), None)
                    if box is not None:
                        box[0] = ev
                        box[1].set()
        except Exception as e:
            print(f"[MPV-PROC] 读线程异常: {e}")
        finally:
            self._ready.set()
            # 子进程意外退出：唤醒所有等待者，避免界面卡死
            with self._lock:
                for box in self._pending.values():
                    try:
                        box[1].set()
                    except Exception:
                        pass

    def is_alive(self):
        return self._p is not None and self._p.poll() is None

    # ----- 命令 -----
    def _send(self, obj):
        with self._lock:
            for _ in range(2):
                if not self.is_alive():
                    if not self.prewarm():
                        return False
                if self._write_raw(obj):
                    return True
                # 写入失败（子进程已退出）：丢弃旧进程，重启后重试一次
                self._drop_worker()
            return False

    def _send_wait(self, obj, timeout=3.0):
        with self._lock:
            self._seq += 1
            seq = self._seq
            obj = dict(obj, id=seq)
            box = [None, threading.Event()]
            self._pending[seq] = box
        if not self._send(obj):
            with self._lock:
                self._pending.pop(seq, None)
            return None
        box[1].wait(timeout)
        with self._lock:
            self._pending.pop(seq, None)
        return box[0]

    def play(self, path, volume=100):
        ev = self._send_wait({"cmd": "play", "path": path, "volume": volume})
        return bool(ev and ev.get("ok"))

    def play_sfx(self, path, volume=100):
        """播放短音效/提示音（独立 mpv 实例，不影响主播放器）。"""
        ev = self._send_wait({"cmd": "play_sfx", "path": path, "volume": volume})
        return bool(ev and ev.get("ok"))

    def stop_sfx(self):
        return self._send({"cmd": "stop_sfx"})

    def stop(self):
        return self._send({"cmd": "stop"})

    def set_volume(self, vol):
        return self._send({"cmd": "set_volume", "value": int(vol)})

    def set_hwnd(self, hwnd):
        self._hwnd = int(hwnd or 0)
        return self._send({"cmd": "set_hwnd", "hwnd": self._hwnd})

    def seek(self, pos):
        return self._send({"cmd": "seek", "pos": float(pos)})

    def get_pos(self):
        ev = self._send_wait({"cmd": "get_pos"}, timeout=2.0)
        return ev.get("value") if ev else None

    def get_duration(self):
        ev = self._send_wait({"cmd": "get_duration"}, timeout=2.0)
        return ev.get("value") if ev else None

    def pause(self, on=True):
        return self._send({"cmd": "pause", "value": bool(on)})

    def is_paused(self):
        ev = self._send_wait({"cmd": "get_state"}, timeout=2.0)
        return bool(ev and ev.get("paused"))

    def is_playing(self):
        """是否正在播放（已加载媒体且未暂停）。"""
        ev = self._send_wait({"cmd": "get_state"}, timeout=2.0)
        if not ev:
            return False
        dur = ev.get("duration") or 0
        pos = ev.get("pos") or 0
        return bool(not ev.get("paused") and (dur > 0 or pos > 0))

    def probe_duration(self, path):
        """在子进程里无窗口探测一个媒体文件时长（秒）；失败返回 None。"""
        ev = self._send_wait({"cmd": "probe", "path": path}, timeout=6.0)
        return ev.get("value") if ev else None

    def release(self):
        """退出收尾：通知子进程退出并等待（超时则强制结束，避免残留）。"""
        try:
            self._send({"cmd": "quit"})
        except Exception:
            pass
        p = self._p
        if p is not None:
            try:
                p.wait(timeout=3)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        self._drop_worker()


_MPV_PROC = None
_MPV_PROC_LK = threading.Lock()


def get_mpv_process():
    global _MPV_PROC
    with _MPV_PROC_LK:
        if _MPV_PROC is None:
            _MPV_PROC = MpvProcess()
        return _MPV_PROC


if __name__ == "__main__":
    # 直接以脚本方式运行时没有包上下文：手动补上（bootstrap 已把项目根加进 sys.path）
    _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from solotalk.mpv_process import _worker_main as _wm
    sys.exit(_wm())
