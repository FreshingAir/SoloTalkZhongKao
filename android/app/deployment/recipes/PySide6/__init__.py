# Copyright (C) 2023 The Qt Company Ltd.
# SPDX-License-Identifier: LicenseRef-Qt-Commercial OR LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only
# SoloTalk Android: patched PySide6 recipe
#  - 使用 NDK r30 的 libc++_shared.so（PySide6 6.12.1 的 abi3 绑定需要 std::__ndk1::__hash_memory）
#  - 额外打包 QtMultimedia 绑定与 androidmedia 插件
#  - 打包 android_libs 下的第三方原生库：libvosk.so (vosk-android AAR)、libonnxruntime*.so (onnxruntime-android AAR)
from __future__ import annotations

import os
import shutil
import zipfile
from pathlib import Path

from pythonforandroid.logger import info
from pythonforandroid.recipe import PythonRecipe

# 所有路径均可由 android/build_android.sh 通过环境变量覆盖，便于在任意目录/机器上构建
_BUILD_DIR = Path(os.environ.get("SOLOTALK_BUILD_DIR", "/home/huang/apps/solotalk"))
_WHEEL_DIR = Path(os.environ.get("SOLOTALK_WHEEL_DIR", "/home/huang/android-wheels"))
EXTRA_LIBS_DIR = Path(os.environ.get("SOLOTALK_ANDROID_LIBS",
                                      str(_BUILD_DIR / "android_libs" / "arm64-v8a")))
EXTRA_LIBCXX = Path(os.environ.get("SOLOTALK_LIBCXX", str(EXTRA_LIBS_DIR / "libc++_shared.so")))
EXTRA_MODULES = ["QtMultimedia", "QtSvg", "QtTextToSpeech"]
EXTRA_PLUGINS = [
    "libplugins_multimedia_androidmediaplugin",
    "libplugins_imageformats_qjpeg",
    "libplugins_imageformats_qsvg",
    "libplugins_imageformats_qico",
    "libplugins_imageformats_qgif",
    "libplugins_imageformats_qwebp",
    "libplugins_iconengines_qsvgicon",
    "libplugins_texttospeech_qttexttospeech_android",
]


def safe_extractall(zip_ref: zipfile.ZipFile, target_path: Path) -> None:
    resolved_target = target_path.resolve()
    for member in zip_ref.infolist():
        member_path = (target_path / member.filename).resolve()
        if not member_path.is_relative_to(resolved_target):
            raise RuntimeError(
                f"Refusing to extract '{member.filename}': "
                f"path resolves outside the extraction directory"
            )
        zip_ref.extract(member, target_path)


class PySideRecipe(PythonRecipe):
    version = '6.12.1'
    wheel_path = str(_WHEEL_DIR / 'pyside6-6.12.1-6.12.1-cp310-abi3-android_aarch64.whl')
    depends = ["shiboken6"]
    call_hostpython_via_targetpython = False
    install_in_hostpython = False

    def build_arch(self, arch):
        libs_dir = Path(self.ctx.get_libs_dir(arch.arch))

        if EXTRA_LIBCXX.exists():
            info("Copying libc++_shared.so (NDK r30, with __hash_memory) ...")
            libcpp_path = EXTRA_LIBCXX
        else:
            info("Copying libc++_shared.so from NDK sysroot ...")
            libcpp_path = Path(f"{self.ctx.ndk.sysroot_lib_dir}/{arch.command_prefix}/libc++_shared.so")
        shutil.copyfile(libcpp_path, libs_dir / "libc++_shared.so")

        info(f"Installing {self.name} into site-packages")
        with zipfile.ZipFile(self.wheel_path, "r") as zip_ref:
            info("Unzip wheels and copy into {}".format(self.ctx.get_python_install_dir(arch.arch)))
            safe_extractall(zip_ref, Path(self.ctx.get_python_install_dir(arch.arch)))

        pyside_dir = Path(f"{self.ctx.get_python_install_dir(arch.arch)}/PySide6")
        lib_dir = pyside_dir / "Qt" / "lib"

        info("Copying Qt libraries to be loaded on startup")
        shutil.copytree(lib_dir, libs_dir, dirs_exist_ok=True)
        shutil.copyfile(pyside_dir / "libpyside6.abi3.so", libs_dir / "libpyside6.abi3.so")

        for mod in ["QtCore", "QtGui", "QtWidgets"] + EXTRA_MODULES:
            src = pyside_dir / f"{mod}.abi3.so"
            if src.exists():
                shutil.copyfile(src, libs_dir / f"{mod}.abi3.so")
                info(f"Copied binding {mod}.abi3.so")
            else:
                info(f"WARNING: binding not found: {src}")

        plugin_path = (pyside_dir / "Qt" / "plugins" / "platforms" /
                       f"libplugins_platforms_qtforandroid_{arch.arch}.so")
        if plugin_path.exists():
            shutil.copyfile(plugin_path, libs_dir / plugin_path.name)

        plugins_root = pyside_dir / "Qt" / "plugins"
        for stem in EXTRA_PLUGINS:
            found = list(plugins_root.glob(f"*/{stem}_{arch.arch}.so"))
            if not found:
                info(f"WARNING: plugin not found: {stem}")
            for src in found:
                shutil.copyfile(src, libs_dir / src.name)
                info(f"Copied plugin {src.name}")

        # 第三方原生库（vosk-android / onnxruntime-android / r30 libc++ 覆盖）
        if EXTRA_LIBS_DIR.is_dir():
            for f in sorted(EXTRA_LIBS_DIR.iterdir()):
                if f.suffix == ".so":
                    shutil.copyfile(f, libs_dir / f.name)
                    info(f"Copied extra native lib {f.name}")


recipe = PySideRecipe()
