#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SoloTalk Android：分析 libs_collections 里原生库的 NEEDED 依赖闭包。

PySide6 配方会把整套 Qt 库（Quick/QML/Charts/Designer/FFmpeg...）都拷进 libs 目录，
这里从应用真正会加载的入口（Python 绑定、Qt 插件、第三方原生库）出发，
沿 readelf NEEDED 计算运行时必需的库集合，其余库交给 trim_qt_libs.py 移走。
"""
import os
import re
import subprocess
import sys
from pathlib import Path

BUILD_DIR = Path(os.environ.get("SOLOTALK_BUILD_DIR", "/home/huang/apps/solotalk"))
LIBDIR = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get(
    "SOLOTALK_LIBDIR",
    str(BUILD_DIR / ".buildozer/android/platform/build-arm64-v8a/build/"
        "libs_collections/solotalk/arm64-v8a")))
REMOVE_LIST = Path(os.environ.get("SOLOTALK_TRIM_LIST", str(BUILD_DIR / ".qt_trim_remove.txt")))
KEEP_LIST = Path(os.environ.get("SOLOTALK_TRIM_KEEP", str(BUILD_DIR / ".qt_trim_keep.txt")))

if not LIBDIR.is_dir():
    sys.exit("libs_collections 目录不存在: %s" % LIBDIR)

files = {f for f in os.listdir(LIBDIR) if f.endswith(".so")}
needed = {}
for f in sorted(files):
    p = os.path.join(LIBDIR, f)
    try:
        out = subprocess.run(["readelf", "-d", p], capture_output=True, text=True, timeout=30).stdout
    except Exception:
        out = ""
    deps = re.findall(r"\(NEEDED\)\s+Shared library:\s+\[([^\]]+)\]", out)
    needed[f] = [d for d in deps if d in files]

ROOTS = [
    # Python 与打包基础（p4a 生成的解释器启动库等一律保留）
    "libpythonbin.so", "libpython3.14.so",
    "libffi.so", "libssl.so", "libcrypto.so", "libsqlite3.so", "libc++_shared.so",
    # 自研原生库 / 模型
    "libvosk.so", "libonnxruntime.so", "libsolotalk_ort.so",
    # PySide6 绑定与运行时
    "QtCore.abi3.so", "QtGui.abi3.so", "QtWidgets.abi3.so", "QtMultimedia.abi3.so",
    "QtSvg.abi3.so", "QtTextToSpeech.abi3.so", "libpyside6.abi3.so", "libshiboken6.abi3.so",
    # Qt 插件
    "libplugins_platforms_qtforandroid_arm64-v8a.so",
    "libplugins_multimedia_androidmediaplugin_arm64-v8a.so",
    "libplugins_imageformats_qjpeg_arm64-v8a.so",
    "libplugins_imageformats_qsvg_arm64-v8a.so",
    "libplugins_imageformats_qico_arm64-v8a.so",
    "libplugins_imageformats_qgif_arm64-v8a.so",
    "libplugins_imageformats_qwebp_arm64-v8a.so",
    "libplugins_iconengines_qsvgicon_arm64-v8a.so",
    "libplugins_texttospeech_qttexttospeech_android_arm64-v8a.so",
]

keep = set()
stack = [r for r in ROOTS if r in files]
while stack:
    x = stack.pop()
    if x in keep:
        continue
    keep.add(x)
    for d in needed.get(x, []):
        if d not in keep:
            stack.append(d)


def sz(f):
    return os.path.getsize(os.path.join(LIBDIR, f))


# 只裁剪 Qt 模块与 Qt 自带 FFmpeg 相关库；其余（python/p4a/SDL/第三方）无条件保留
TRIM_PREFIXES = ("libQt6", "Qt6", "libplugins_", "libav", "libswscale", "libswresample")
removable = sorted(f for f in files - keep if f.startswith(TRIM_PREFIXES))
print("libs total=%d size=%.1f MB | keep=%d size=%.1f MB | trim=%d size=%.1f MB" % (
    len(files), sum(sz(f) for f in files) / 1e6,
    len(keep), sum(sz(f) for f in keep) / 1e6,
    len(removable), sum(sz(f) for f in removable) / 1e6))
REMOVE_LIST.write_text("\n".join(removable) + ("\n" if removable else ""), encoding="utf-8")
KEEP_LIST.write_text("\n".join(sorted(keep)) + "\n", encoding="utf-8")
