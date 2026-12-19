# -*- coding: utf-8 -*-
"""Windows 文件关联：把 .solo 题目包关联到本程序。

只写入 HKEY_CURRENT_USER，无需管理员权限。关联后双击 .solo 会以
``<exe> "<路径>"`` 启动，main.py 解析启动参数后直接进入练习模式。
"""

import os
import sys

from .paths import BASE_DIR, resolve_resource_file

EXT = ".solo"
PROG_ID = "SoloTalk.SoloPackage"
PROG_NAME = "SoloTalk 题目包"
ICON_NAME = "icon.ico"

_CLASSES = r"Software\Classes"
_EXT_KEY = _CLASSES + "\\" + EXT
_PROG_KEY = _CLASSES + "\\" + PROG_ID
_ICON_KEY = _PROG_KEY + r"\DefaultIcon"
_CMD_KEY = _PROG_KEY + r"\shell\open\command"


def is_supported():
    """文件关联仅支持 Windows。"""
    return sys.platform == "win32"


def _launch():
    """返回 (承载图标的程序, 打开命令模板)。

    打包后直接用 exe；源码运行时用 pythonw + main.py，避免双击弹控制台。
    """
    exe = os.path.abspath(sys.executable)
    if getattr(sys, "frozen", False):
        return exe, f'"{exe}" "%1"'
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    runner = pyw if os.path.isfile(pyw) else exe
    script = os.path.join(BASE_DIR, "main.py")
    return runner, f'"{runner}" "{script}" "%1"'


def _icon_ref():
    ico = resolve_resource_file(ICON_NAME)
    if ico:
        return f'"{ico}",0'
    return f'"{_launch()[0]}",0'


def _read_value(subkey, name=""):
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def _write_value(subkey, value, name=""):
    import winreg

    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0,
                            winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)


def is_registered():
    """判断 .solo 当前是否已关联到本程序（且指向当前这份程序）。"""
    if not is_supported():
        return False
    if _read_value(_EXT_KEY) != PROG_ID:
        return False
    actual = (_read_value(_CMD_KEY) or "").strip().lower()
    expected = _launch()[1].strip().lower()
    return actual == expected


def register():
    """写入 .solo 关联，返回 (是否成功, 失败原因)。"""
    if not is_supported():
        return False, "当前系统不是 Windows，无法关联 .solo 文件。"
    try:
        _write_value(_EXT_KEY, PROG_ID)
        _write_value(_PROG_KEY, PROG_NAME)
        _write_value(_ICON_KEY, _icon_ref())
        _write_value(_CMD_KEY, _launch()[1])
    except OSError as e:
        return False, f"写入注册表失败：{e}"
    _refresh_shell()
    return True, ""


def _refresh_shell():
    """通知资源管理器刷新图标与关联缓存。"""
    try:
        import ctypes

        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass
