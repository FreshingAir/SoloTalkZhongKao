# -*- coding: utf-8 -*-
"""Android 版运行环境与资源路径（与桌面版 paths 同名同接口）。

目录约定：
    APP_DIR       应用解包目录（p4a 每次启动都会重建：资源、随包音频只读语义）
    DATA_DIR      持久化数据目录（模型 / 录音 / 历史 / 设置 / TTS 缓存），
                  由 main.py 通过环境变量 SOLOTALK_DATA_DIR 指定（files/solotalk_data）
    BASE_DIR      可写根目录 = DATA_DIR（兼容桌面版 `BASE_DIR` 语义）
    RESOURCES_DIR APP_DIR/resources（随包的模型 zip、示例题目包等）
"""

import os
import sys
import datetime

APP_DIR = os.environ.get("SOLOTALK_APP_DIR") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("SOLOTALK_DATA_DIR") or APP_DIR
BASE_DIR = DATA_DIR
SCRIPT_DIR = DATA_DIR
INTERNAL_DIR = os.path.join(APP_DIR, "_internal")
RESOURCES_DIR = os.path.join(APP_DIR, "resources")
MODELS_DIR = os.path.join(DATA_DIR, "models")

DIAG_LOG_PATH = os.path.join(DATA_DIR, "solotalk_diag.log")


def resolve_model_dir(name):
    """在 数据目录/models、数据目录、资源目录、APP 目录、当前工作目录 中查找模型目录。"""
    for base in (MODELS_DIR, BASE_DIR, RESOURCES_DIR, APP_DIR, os.getcwd()):
        p = os.path.join(base, name)
        if os.path.isdir(p):
            return p
    return os.path.join(MODELS_DIR, name)


def resolve_resource_file(name):
    """在 APP 目录（material / icon 等）、资源目录、数据目录 中查找单个资源文件。"""
    for base in (APP_DIR, RESOURCES_DIR, BASE_DIR, MODELS_DIR, os.getcwd()):
        p = os.path.join(base, name)
        if os.path.isfile(p):
            return p
    return None


def chdir_to_script_dir():
    if os.getcwd() != SCRIPT_DIR:
        try:
            os.chdir(SCRIPT_DIR)
        except Exception:
            pass


def log_exception(exc_type, exc_value, exc_tb):
    try:
        import traceback
        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    except Exception:
        tb_text = "%s: %s" % (exc_type, exc_value)
    msg = "\n[EXCEPTION] %s\n%s" % (
        datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), tb_text)
    try:
        with open(DIAG_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(msg + "\n")
    except Exception:
        pass
    try:
        print(msg)
    except Exception:
        pass


def install_exception_hook():
    sys.excepthook = log_exception


def install_console_tee():
    # Android 下 stdout 已被 main.py 的日志钩子接管，这里无需再分叉
    return None


def install_faulthandler():
    try:
        import faulthandler
        _fh_file = open(DIAG_LOG_PATH, "a", encoding="utf-8", buffering=1)
        faulthandler.enable(file=_fh_file, all_threads=True)
    except Exception:
        pass


def log_startup_banner():
    print("=== SoloTalk Android startup ===")
    print("log_path=%s" % DIAG_LOG_PATH)
    print("APP_DIR=%s" % APP_DIR)
    print("BASE_DIR=%s" % BASE_DIR)


chdir_to_script_dir()
