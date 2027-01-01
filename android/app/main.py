# -*- coding: utf-8 -*-
"""SoloTalk Android 入口：启动与电脑版相同的 PyQt 界面（PySide6 通过 PyQt5 兼容层加载）。"""

import os
import sys
import time
import traceback


def _setup_paths(here):
    if here not in sys.path:
        sys.path.insert(0, here)


def _install_log(data_root):
    log_path = os.path.join(data_root, "solotalk_android.log")
    try:
        os.makedirs(data_root, exist_ok=True)
    except Exception:
        pass

    def _log(msg):
        line = time.strftime("[%H:%M:%S] ") + str(msg)
        try:
            print("SOLOTALK " + line)
        except Exception:
            pass
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    try:
        from mobile.util import set_log_path, log
        set_log_path(log_path)
    except Exception:
        log = _log
    return log


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    _setup_paths(here)
    # p4a 的 Qt 引导每次启动都会重建 files/app（重新解包 private.tar），
    # 用户数据（模型、题目包、录音、历史、日志、TTS 缓存）必须放在它外面，否则重启就丢。
    data_root = os.path.join(os.path.dirname(here), "solotalk_data")
    try:
        os.makedirs(data_root, exist_ok=True)
    except Exception:
        data_root = here
    os.environ["SOLOTALK_DATA_DIR"] = data_root
    os.environ.setdefault("SOLOTALK_APP_DIR", here)
    # Android 没有可写的 /tmp：临时解包（题目包、历史媒体、导出缓存）统一放到数据目录 tmp/
    _tmp = os.path.join(data_root, "tmp")
    try:
        os.makedirs(_tmp, exist_ok=True)
        os.environ["TMPDIR"] = _tmp
        os.environ["TEMP"] = _tmp
        os.environ["TMP"] = _tmp
        import tempfile
        tempfile.tempdir = _tmp
    except Exception:
        pass
    log = _install_log(data_root)
    log("=== SoloTalk Android (桌面 UI 版) 启动 === app=%s data=%s" % (here, data_root))

    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except Exception:
        log("[WARN] 设置屏幕缩放策略失败: " + traceback.format_exc())

    # 首次启动：解压内置模型与示例题目包（已解压过会瞬时跳过）
    try:
        from mobile.store import ensure_runtime
        ensure_runtime(data_root, progress=lambda m: log("[BOOT] " + m))
    except Exception:
        log("[BOOT] ensure_runtime 失败: " + traceback.format_exc())

    try:
        from PyQt5.QtWidgets import QApplication
        from PyQt5.QtGui import QIcon
        from solotalk.paths import resolve_resource_file
        from solotalk.config import APP_VERSION
        from solotalk.ui import theme
        from solotalk.ui.main_window import MainWindow

        app = QApplication(sys.argv)
        app.setApplicationName("SoloTalk")
        app.setApplicationDisplayName("SoloTalk")
        _ico = resolve_resource_file("icon.ico")
        if _ico:
            app.setWindowIcon(QIcon(_ico))
        app.setStyle("Fusion")
        theme.load_app_fonts()
        app.setFont(theme.ui_font(12))
        app.setStyleSheet(theme.APP_STYLE_SHEET)

        # 麦克风运行时权限：未授权就弹系统授权框
        try:
            from mobile import bridge
            st = bridge.has_record_permission()
            log("[PERM] 录音权限=%r" % (st,))
            if st is not True:
                bridge.request_record_permission(lambda ok: log("[PERM] 授权回调=%r" % (ok,)))
        except Exception:
            log("[PERM] 权限检查异常: " + traceback.format_exc())

        try:
            from solotalk.models_mgr import ensure_components_at_startup, refresh_runtime_paths
            ensure_components_at_startup()
            refresh_runtime_paths()
        except Exception:
            log("[MODEL] 启动检查异常: " + traceback.format_exc())

        window = MainWindow()  # noqa: F841

        try:
            from solotalk.tts_prefetch import prefetch_prompt_audio
            prefetch_prompt_audio()
        except Exception:
            log("[TTS-PREFETCH] 预缓存提示音失败: " + traceback.format_exc())

        theme.install_smooth_scroll()

        def _excepthook(etype, value, tb):
            log("UNCAUGHT: " + "".join(traceback.format_exception(etype, value, tb)))
        sys.excepthook = _excepthook
        try:
            scr = app.primaryScreen()
            log("[BOOT] version=%s platform=%s screen=%sx%s dpr=%s" % (
                APP_VERSION, app.platformName(),
                scr.size().width() if scr else "?",
                scr.size().height() if scr else "?",
                scr.devicePixelRatio() if scr else "?"))
        except Exception:
            pass
        rc = app.exec_()
        log("=== SoloTalk 退出 rc=%s ===" % rc)
        return rc
    except Exception:
        log("FATAL main: " + traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
