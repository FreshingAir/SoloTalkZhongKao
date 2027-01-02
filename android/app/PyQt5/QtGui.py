# -*- coding: utf-8 -*-
"""PyQt5.QtGui 兼容层（PySide6 实现）。"""
import PySide6.QtGui as _m
from PySide6.QtGui import *  # noqa: F401,F403

for _n in dir(_m):
    if not _n.startswith("_"):
        globals().setdefault(_n, getattr(_m, _n))
