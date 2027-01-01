# -*- coding: utf-8 -*-
"""PyQt5.QtSvg 兼容层（PySide6 实现）。"""
import PySide6.QtSvg as _m
from PySide6.QtSvg import *  # noqa: F401,F403

for _n in dir(_m):
    if not _n.startswith("_"):
        globals().setdefault(_n, getattr(_m, _n))
