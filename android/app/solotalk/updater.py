# -*- coding: utf-8 -*-
"""更新检查（Android 版）：不检查桌面版更新，接口与桌面版 updater 对齐。

UpdateChecker 是 QThread，start() 后在 run() 里直接发出 no_update，
UI 的 _check_update / _on_update_none 流程保持原样（启动自动检查静默，手动检查提示已是最新）。
"""

import os

from PyQt5.QtCore import QThread, pyqtSignal

from .config import APP_VERSION
from .paths import BASE_DIR


def update_urls(setup_url):
    return [setup_url] if setup_url else []


def _update_dir():
    d = os.path.join(BASE_DIR, "updates")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def update_pkg_path(url, version=""):
    return os.path.join(_update_dir(), "SoloTalk-Android-%s.apk" % (version or "latest"))


def local_pkg_ready(info):
    return None


def cleanup_old_update_pkgs(max_age_days=14):
    return 0


class UpdateChecker(QThread):
    update_available = pyqtSignal(dict)
    no_update = pyqtSignal()
    check_failed = pyqtSignal(str)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

    def run(self):
        print("[UPDATE] Android 版由应用商店/安装包更新，当前版本 v%s，跳过在线检查" % APP_VERSION)
        self.no_update.emit()


class UpdateDownloader(QThread):
    updated = pyqtSignal(int, int)
    downloaded = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, setup_url, dest, expect_size=0, expect_sha256="", *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._setup_url = setup_url
        self._dest = dest
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        self.failed.emit("Android 版不支持应用内自动更新，请通过安装包更新。")
