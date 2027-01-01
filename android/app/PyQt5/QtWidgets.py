# -*- coding: utf-8 -*-
"""PyQt5.QtWidgets 兼容层（PySide6 实现）。

Qt6 把 QAction / QActionGroup / QShortcut 挪到了 QtGui，PyQt5 时代它们还在 QtWidgets，
桌面代码里有 `from PyQt5.QtWidgets import QAction` 的写法，这里补回去。
"""
import PySide6.QtWidgets as _m
from PySide6.QtWidgets import *  # noqa: F401,F403
from PySide6.QtGui import QAction, QActionGroup, QShortcut  # noqa: F401

for _n in dir(_m):
    if not _n.startswith("_"):
        globals().setdefault(_n, getattr(_m, _n))
