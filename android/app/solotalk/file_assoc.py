# -*- coding: utf-8 -*-
"""文件关联（Android 版）：不支持 .solo 桌面文件关联，接口与桌面版对齐。"""

EXT = ".solo"
PROG_ID = "SoloTalk.SoloPackage"
PROG_NAME = "SoloTalk 题目包"
ICON_NAME = "icon.ico"


def is_supported():
    return False


def is_registered():
    return False


def register():
    return False, "Android 版通过应用内「练习模式 → 选择题目包」打开 .solo 题目包。"


def unregister():
    return False, "Android 版无需解除文件关联。"


def refresh_shell():
    return False
