#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""SoloTalk 中考版 2.8 — 单机版听说模考编辑器（广东中考题型）

依赖安装：pip install PyQt5 pyttsx3 sounddevice vosk python-mpv numpy scipy edge-tts
（edge-tts 为高质量神经语音，需联网；未安装或断网时自动回退系统 SAPI5 语音）

播放后端 = mpv（libmpv-2.dll）：「更多 → 模型检查」可查看/下载组件。
Vosk 英语模型请下载并解压到本脚本同级目录，或修改 solotalk/config.py 中的 MODEL_PATH。

题型：Part A 模仿朗读 / Part B 听选+回答 / Part C 信息转述+询问
评分：Levenshtein WER / Jaccard / keyword_coverage
分制：30分制 / 25分制，由编辑模式指定并随 .solo 包保存

本文件只做三件事：初始化运行环境、创建 QApplication、显示主窗口。
具体实现按职责拆分在 ``solotalk`` 包内，详见包内各模块文档字符串。
"""

import os
import sys

# 必须最先导入：注册 DLL 目录、安装诊断日志与异常钩子、切换工作目录
from solotalk import paths  # noqa: F401  (导入即产生副作用，勿删)

# ⚠️ 关键顺序：onnxruntime 必须在 PyQt5 / libmpv / sounddevice 等 DLL 之前加载
#   （否则 onnxruntime_pybind11_state 会抛「DLL 初始化例程失败」/访问冲突）。
#   之前 Qt 等 DLL 先加载时这里静默失败；之后批改阶段再 import onnxruntime 可能崩，
#   所以放在最前面、失败也记日志。
try:
    import onnxruntime as _ort_boot  # noqa: F401
    _ORT_VERSION = _ort_boot.__version__
except Exception as _e:  # pragma: no cover
    _ORT_VERSION = "—"
    print(f"[ORT] onnxruntime 预加载失败（语义批改将回退）：{_e}")

# ---- mpv 播放后端：必须在任何界面/音频模块之前定位 libmpv-2.dll 并 import mpv ----
from solotalk import mpv_backend  # noqa: E402
_MPV_OK = mpv_backend.init_mpv_backend()

from PyQt5.QtWidgets import QApplication  # noqa: E402
from PyQt5.QtGui import QIcon  # noqa: E402
from PyQt5.QtCore import QTimer  # noqa: E402

from solotalk.config import APP_VERSION, MODEL_PATH, SCORE_SCHEMES  # noqa: E402
from solotalk.paths import resolve_resource_file  # noqa: E402
from solotalk.tts import EDGE_TTS_AVAILABLE  # noqa: E402
from solotalk.ui import theme  # noqa: E402
from solotalk.ui.main_window import MainWindow  # noqa: E402

# 兼容旧代码/脚本从 main 直接引用这些名字
from solotalk.models import PracticeSession, SoloPackage  # noqa: F401,E402
from solotalk.scoring import compute_scores  # noqa: F401,E402
from solotalk.evaluation import evaluate_recordings  # noqa: F401,E402

STYLE_SHEET = theme.APP_STYLE_SHEET


def print_startup_banner():
    print("=" * 60)
    print(f"SoloTalk 中考版 v{APP_VERSION}")
    print(f"Vosk: {MODEL_PATH} {'√' if os.path.isdir(MODEL_PATH) else '✗ 未找到'}")
    print(f"TTS : edge-tts {'√ 可用' if EDGE_TTS_AVAILABLE else '✗ 未安装，将用系统 SAPI5'}")
    print(f"mpv : {'√ 可用' if mpv_backend.MPV_AVAILABLE else '✗ 不可用（可在「更多 → 模型检查」下载）'}")
    print(f"分制: {', '.join(k + '=' + v['name'] for k, v in SCORE_SCHEMES.items())}")
    print("=" * 60)


def package_from_argv(argv):
    """从启动参数中取出首个存在的 .solo / .zip 题目包路径（文件关联双击用）。"""
    for arg in argv[1:]:
        if arg.lower().endswith((".solo", ".zip")) and os.path.isfile(arg):
            return os.path.abspath(arg)
    return None


def _mpv_fatal_dialog():
    """mpv 组件缺失/加载失败时弹「无法启动」并返回退出码。"""
    from solotalk.ui.theme import (FluentMessageDialog, ICON_WARN)
    err = mpv_backend.MPV_LOAD_ERROR or {}
    title = err.get("title", "播放组件不可用")
    hint = err.get("hint", "")
    advice = err.get("advice", "")
    info = "\n".join(x for x in (hint, advice) if x) or \
        "可到「更多 → 模型检查」重新下载 mpv 组件。"
    FluentMessageDialog(
        None, "无法启动",
        f"播放组件不可用：{title}",
        informative=info,
        icon=ICON_WARN,
        buttons=(("退出", "primary", "quit"),)).exec_()
    return 1


def main():
    """程序入口：创建 QApplication 并进入事件循环，返回退出码。"""
    # 打包后 mpv 子进程：<exe> --mpv-worker 走独立播放进程入口（不加载界面）
    if "--mpv-worker" in sys.argv:
        from solotalk.mpv_process import _worker_main
        return _worker_main()

    print_startup_banner()

    # ⚠️ QApplication 必须先于任何 QWidget/QDialog 创建：组件检查的首次启动向导、
    #    「无法启动」弹窗都是 QWidget，早于 QApplication 创建会直接报
    #    "Must construct a QApplication before a QWidget"。
    app = QApplication(sys.argv)
    _app_icon = resolve_resource_file("icon.ico")
    if _app_icon:
        app.setWindowIcon(QIcon(_app_icon))
    app.setStyle("Fusion")
    theme.load_app_fonts()
    app.setFont(theme.ui_font(12))
    app.setStyleSheet(STYLE_SHEET)

    # 首次启动：缺组件就先下载（必须在 MainWindow 之前 —— 缺 mpv 时练习页创建会失败）
    from solotalk.models_mgr import ensure_components_at_startup, refresh_runtime_paths
    _ready, _deferred = ensure_components_at_startup()
    refresh_runtime_paths()
    # 组件装好后重新定位 libmpv（刚下载的 dll 此时才可加载）
    if not mpv_backend.MPV_AVAILABLE:
        mpv_backend.init_mpv_backend()
    if not _ready or not mpv_backend.MPV_AVAILABLE:
        if not mpv_backend.MPV_AVAILABLE:
            return _mpv_fatal_dialog()
        from solotalk.ui.theme import FluentMessageDialog, ICON_WARN
        FluentMessageDialog(
            None, "无法启动",
            "必需的组件（mpv 播放组件 / Vosk 语音模型）仍未安装，程序无法启动。",
            informative="可重新运行程序重试下载，或手动下载后放到「更多 → 模型检查」里显示的目录。",
            icon=ICON_WARN,
            buttons=(("退出", "primary", "quit"),)).exec_()
        return 1

    window = MainWindow()  # noqa: F841  (持有引用，防止被回收)
    startup_pkg = package_from_argv(sys.argv)
    if startup_pkg:
        # 双击 .solo 文件关联：弹四选一（练习 / 模考 / 专项训练 / 编辑）
        QTimer.singleShot(0, lambda p=startup_pkg: window.open_package_from_path(p))
    # 进软件后再补的组件（目前是 BGE）：后台静默下载 + 右下角小提示
    if _deferred:
        from solotalk.ui.model_setup import start_background_download
        QTimer.singleShot(3000, lambda: start_background_download(_deferred, window))
    theme.install_smooth_scroll()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
