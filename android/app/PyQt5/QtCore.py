# -*- coding: utf-8 -*-
"""PyQt5.QtCore 兼容层（PySide6 实现）。"""
import sys as _sys
import PySide6.QtCore as _m
from PySide6.QtCore import *  # noqa: F401,F403

# PyQt5 独有：信号/属性声明别名 → PySide6 的 Signal/Slot/Property
from PySide6.QtCore import Signal as pyqtSignal, Slot as pyqtSlot, Property as pyqtProperty  # noqa: E402

# 把 PySide6.QtCore 的全部公开名都暴露出去（含未列入 __all__ 的）
for _n in dir(_m):
    if not _n.startswith("_"):
        globals().setdefault(_n, getattr(_m, _n))

# 某些旧代码会用到
if "QSignalMapper" not in globals():
    try:
        from PySide6.QtCore import QSignalMapper  # noqa: F401
    except Exception:
        pass
