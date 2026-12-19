# -*- coding: utf-8 -*-
"""版本更新检查与一键自动更新（多源回退 / 测速 / 断点续传 / 校验）。"""

import os
import re
import time
import json
import base64
import hashlib
import urllib.parse
import urllib.request

from PyQt5.QtCore import QThread, pyqtSignal

from .config import APP_VERSION
from .paths import BASE_DIR

UPDATE_INFO_URLS = [
    "https://api.github.com/repos/FreshingAir/SoloTalkZhongKao/contents/version.json?ref=main",
    "https://cdn.jsdelivr.net/gh/FreshingAir/SoloTalkZhongKao@master/version.json",
    "https://raw.githubusercontent.com/FreshingAir/SoloTalkZhongKao/master/version.json",
]
CHANNEL = "desktop"

# 更新包下载源：GitHub release 直连在国内常很慢，下面几个是通用加速前缀，
# 下载前先测速挑最快的；直连永远留在候选里（代理全挂时仍能下）。
_UPDATE_GH_PROXIES = [
    "https://gh-proxy.com/",
    "https://ghproxy.net/",
    "https://ghfast.top/",
]


def update_urls(setup_url):
    u = str(setup_url or "").strip()
    if not u:
        return []
    cands = [u]
    if "github.com/" in u:
        for pre in _UPDATE_GH_PROXIES:
            cand = pre + u
            if cand not in cands:
                cands.append(cand)
    return cands


def _update_dir():
    d = os.path.join(BASE_DIR, "updates")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def update_pkg_path(url, version=""):
    name = ""
    try:
        name = os.path.basename(urllib.parse.urlparse(url).path)
        name = urllib.parse.unquote(name)
    except Exception:
        name = ""
    if not name.lower().endswith(".exe"):
        name = f"SoloTalk_Setup_{version or 'new'}.exe"
    name = name.replace("\\", "_").replace("/", "_")
    return os.path.join(_update_dir(), name)


def local_pkg_ready(info):
    """本地是否已有与 info 匹配的安装包（大小一致才算），有则返回路径。"""
    url = str((info or {}).get("setup_url", "") or "")
    if not url:
        return ""
    p = update_pkg_path(url, str((info or {}).get("version", "")))
    if not os.path.isfile(p):
        return ""
    try:
        size = os.path.getsize(p)
    except OSError:
        return ""
    expect = int((info or {}).get("setup_size", 0) or 0)
    if expect and size != expect:
        return ""
    if size < 1024 * 1024:
        return ""
    return p


def cleanup_old_update_pkgs(max_age_days=14):
    """清理 updates 里确实用不上的安装包（与当前版本相同 / 超过 14 天未用）。"""
    d = _update_dir()
    try:
        names = os.listdir(d)
    except OSError:
        return

    def _ver_key(v):
        return tuple(int(x) for x in str(v).split(".") if x.strip().isdigit())

    now = time.time()
    for name in names:
        if not name.lower().endswith(".exe"):
            continue
        path = os.path.join(d, name)
        m = re.search(r"(\d+(?:\.\d+)+)", name)
        same = False
        if m:
            try:
                same = _ver_key(m.group(1)) == _ver_key(APP_VERSION)
            except Exception:
                same = False
        try:
            too_old = (now - os.path.getmtime(path)) > max_age_days * 86400
        except OSError:
            too_old = False
        if same or too_old:
            try:
                os.remove(path)
            except OSError:
                pass


class UpdateChecker(QThread):
    """按顺序尝试各更新源，发现新版本时发出 update_available 信号。"""

    update_available = pyqtSignal(dict)
    no_update = pyqtSignal()        # 已是最新（手动检查时给提示）
    check_failed = pyqtSignal(str)  # 所有源不可用 / 解析失败（手动检查时给提示）

    def run(self):
        data = None
        for url in UPDATE_INFO_URLS:
            try:
                _sep = "&" if "?" in url else "?"
                _url = f"{url}{_sep}t={int(time.time())}"
                req = urllib.request.Request(
                    _url, headers={"User-Agent": f"SoloTalk/{APP_VERSION}"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    text = resp.read().decode("utf-8")
                parsed = json.loads(text)
                if isinstance(parsed, dict) and parsed.get("encoding") == "base64" and "content" in parsed:
                    parsed = json.loads(base64.b64decode(parsed["content"]).decode("utf-8"))
                if not (isinstance(parsed, dict) and ("desktop" in parsed or "mobile" in parsed)):
                    raise ValueError("version.json 结构异常")
                data = parsed
                break
            except Exception as e:
                print(f"[UPDATE] 该源不可用: {url} ({e})")
        if data is None:
            self.check_failed.emit("无法连接更新服务器（所有更新源均不可用）")
            return
        try:
            info = data.get(CHANNEL, data.get("desktop", {}))
            if not info:
                self.check_failed.emit(f"更新信息缺少 {CHANNEL} 通道")
                return
            latest = str(info.get("version", ""))
            if latest and self._is_newer(latest, APP_VERSION):
                try:
                    setup_size = int(info.get("setup_size", 0) or 0)
                except Exception:
                    setup_size = 0
                self.update_available.emit({
                    "version": latest,
                    "notes": info.get("notes", ""),
                    "url": info.get("url", ""),
                    "setup_url": str(info.get("setup_url", "") or "").strip(),
                    "setup_size": setup_size,
                    "setup_sha256": str(info.get("setup_sha256", "") or "").strip(),
                })
            else:
                self.no_update.emit()
        except Exception as e:
            print(f"[UPDATE] 解析失败: {e}")
            self.check_failed.emit(f"解析更新信息失败：{e}")

    @staticmethod
    def _is_newer(latest, current):
        def _t(v):
            return tuple(int(x) for x in str(v).split(".") if x.strip().isdigit())
        try:
            return _t(latest) > _t(current)
        except Exception:
            return False


class UpdateDownloader(QThread):
    """下载新版安装包：多源测速 → .part 断点续传 → 校验大小与 sha256。"""

    updated = pyqtSignal(int, int)      # 已下载字节, 总字节
    downloaded = pyqtSignal(str)        # 落盘后的 exe 路径
    failed = pyqtSignal(str)

    def __init__(self, setup_url, dest, expect_size=0, expect_sha256=""):
        super().__init__()
        self.setup_url = setup_url
        self.dest = dest
        self.expect_size = int(expect_size or 0)
        self.expect_sha256 = (expect_sha256 or "").strip().lower()
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def _speed_probe(self, url, sample=256 * 1024, timeout=6.0):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": f"SoloTalk/{APP_VERSION}",
                              "Range": f"bytes=0-{sample - 1}"})
            t0 = time.monotonic()
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read(sample)
            dt = max(0.05, time.monotonic() - t0)
            return len(data) / dt
        except Exception:
            return -1.0

    def _pick_fastest(self, urls):
        if len(urls) <= 1:
            return urls
        best, best_speed = urls[0], -1.0
        for u in urls:
            s = self._speed_probe(u)
            if s > best_speed:
                best, best_speed = u, s
            if self._cancel:
                break
        return [best] + [u for u in urls if u != best]

    def run(self):
        try:
            urls = self._pick_fastest(update_urls(self.setup_url))
        except Exception:
            urls = update_urls(self.setup_url)
        last_err = ""
        for url in urls:
            if self._cancel:
                self.failed.emit("已取消")
                return
            try:
                self._download_one(url)
                self.downloaded.emit(self.dest)
                return
            except Exception as e:
                last_err = f"{type(e).__name__}: {e}"
                print(f"[UPDATE] 下载源失败: {url} ({last_err})")
        self.failed.emit(last_err or "所有下载源均不可用")

    def _download_one(self, url):
        os.makedirs(os.path.dirname(self.dest), exist_ok=True)
        part = self.dest + ".part"
        have = os.path.getsize(part) if os.path.isfile(part) else 0
        headers = {"User-Agent": f"SoloTalk/{APP_VERSION}"}
        if have > 0 and self.expect_size and have < self.expect_size:
            headers["Range"] = f"bytes={have}-"
        else:
            have = 0
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=60) as resp:
            total = int(resp.headers.get("Content-Length", "0") or "0")
            if resp.status == 206 and have:
                total += have
            elif resp.status != 206:
                have = 0
            if not total and self.expect_size:
                total = self.expect_size
            mode = "ab" if have else "wb"
            done = have
            with open(part, mode) as f:
                while True:
                    if self._cancel:
                        raise RuntimeError("已取消")
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    self.updated.emit(done, total)
        if self.expect_size and os.path.getsize(part) != self.expect_size:
            raise ValueError("下载文件大小与预期不一致")
        if self.expect_sha256:
            h = hashlib.sha256()
            with open(part, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            if h.hexdigest().lower() != self.expect_sha256:
                try:
                    os.remove(part)
                except OSError:
                    pass
                raise ValueError("下载文件 sha256 校验失败")
        os.replace(part, self.dest)
