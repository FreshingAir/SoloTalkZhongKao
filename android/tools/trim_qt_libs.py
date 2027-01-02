#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SoloTalk Android：按 analyze_qt.py 的闭包结果把未使用的 Qt 库移入备份目录（不删除，可回滚）。"""
import os
import re
import shutil
import sys
from pathlib import Path

BUILD_DIR = Path(os.environ.get("SOLOTALK_BUILD_DIR", "/home/huang/apps/solotalk"))
LIBDIR = Path(os.environ.get("SOLOTALK_LIBDIR",
                             str(BUILD_DIR / ".buildozer/android/platform/build-arm64-v8a/build/"
                                 "libs_collections/solotalk/arm64-v8a")))
REMOVE_LIST = Path(os.environ.get("SOLOTALK_TRIM_LIST", str(BUILD_DIR / ".qt_trim_remove.txt")))
BACKUP = Path(os.environ.get("SOLOTALK_TRIM_BACKUP", str(BUILD_DIR / ".qt_trim_backup/libs")))

if not LIBDIR.is_dir():
    sys.exit("libs_collections 目录不存在: %s" % LIBDIR)
if not REMOVE_LIST.is_file():
    sys.exit("缺少裁剪清单，请先运行 analyze_qt.py: %s" % REMOVE_LIST)

BACKUP.mkdir(parents=True, exist_ok=True)
moved = []
for line in REMOVE_LIST.read_text(encoding="utf-8").splitlines():
    f = line.strip()
    if not f:
        continue
    src = LIBDIR / f
    if src.is_file():
        shutil.move(str(src), str(BACKUP / f))
        moved.append(f)

# 清理被移除模块对应的 android-dependencies.xml（保留仍有 .so 的模块）
kept_mods = set()
for f in os.listdir(LIBDIR):
    m = re.match(r"libQt6(\w+)_arm64-v8a\.so$", f)
    if m:
        kept_mods.add(m.group(1))
xml_moved = 0
for f in list(os.listdir(LIBDIR)):
    m = re.match(r"Qt6(\w+)_arm64-v8a-android-dependencies\.xml$", f)
    if m and m.group(1) not in kept_mods:
        shutil.move(str(LIBDIR / f), str(BACKUP / f))
        xml_moved += 1

rest = [f for f in os.listdir(LIBDIR) if f.endswith(".so")]
print("trim_qt_libs: moved %d .so + %d xml -> %s | remaining %d .so, %.1f MB" % (
    len(moved), xml_moved, BACKUP, len(rest),
    sum(os.path.getsize(os.path.join(LIBDIR, f)) for f in rest) / 1e6))
