# -*- coding: utf-8 -*-
"""首页：2×2 磁贴卡入口（练习 / 模考 / 编辑 / 历史）+ 更多入口，并负责加载 .solo 后进入练习/模考。"""

import json
import os
import zipfile
import tempfile

from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PyQt5.QtGui import *

from ..config import APP_VERSION
from .mic_test import MicTestDialog
from .special_dialog import SpecialPartsDialog
from .theme import (ACCENT, ACCENT_DEEP, ACCENT_SOFT, BD, BG_BOT, BG_TOP, CARD,
                    IS_ANDROID, TEXT, FluentMessageDialog, ICON_EDITOR, ICON_EXAM,
                    ICON_HISTORY, ICON_PRACTICE, ICON_WARN, bind_font, svg_pixmap)

TEXT_SUB = "#7A8A9A"


class HomePage(QWidget):
    """SecRandom 风格首页：天蓝渐变底 + 2×2 宽磁贴卡 + 单色线性图标。"""

    # 专项训练图标（准星/靶心，与首页线性图标同风格）
    ICON_SPECIAL = ["M12 3v3", "M12 18v3", "M3 12h3", "M18 12h3",
                    "M12 12m-5.5 0a5.5 5.5 0 1 0 11 0a5.5 5.5 0 1 0-11 0"]

    def __init__(self, main_window):
        super().__init__()
        self.main = main_window
        self.setObjectName("homeRoot")
        self.setStyleSheet(
            f"#homeRoot {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f" stop:0 {BG_TOP}, stop:1 {BG_BOT}); }}"
        )

        # 电脑版 40/34/40/24 + 330×104 磁贴；手机竖屏边距收窄、磁贴宽度随屏宽自适应（仍为 2×2 + 通栏）
        self._phone = IS_ANDROID
        self._margin = 20 if self._phone else 40
        root = QVBoxLayout(self)
        root.setContentsMargins(self._margin, 24 if self._phone else 34,
                                self._margin, 20 if self._phone else 24)
        root.setSpacing(0)

        # 右上角：麦克风测试（独立入口，不占开场流程）
        top_right = QHBoxLayout()
        top_right.addStretch(1)
        btn_mic = QPushButton("麦克风测试")
        btn_mic.setCursor(Qt.PointingHandCursor)
        btn_mic.setToolTip("独立录 5 秒并回放，确认麦克风是否正常")
        bind_font(btn_mic, 13)
        btn_mic.setStyleSheet(
            f"QPushButton {{ background:#FFFFFF; border:1px solid {BD};"
            f" border-radius:8px; padding:7px 14px; color:{ACCENT_DEEP}; }}"
            f"QPushButton:hover {{ background:{ACCENT_SOFT}; border:1px solid {ACCENT}; }}")
        btn_mic.clicked.connect(self._open_mic_test)
        top_right.addWidget(btn_mic)
        root.addLayout(top_right)
        root.addStretch(1)

        center = QVBoxLayout()
        center.setSpacing(0)

        title = QLabel("SoloTalk")
        title.setAlignment(Qt.AlignCenter)
        bind_font(title, 34 if self._phone else 40, medium=True)
        title.setStyleSheet(f"color:{TEXT}; background:transparent;")
        subtitle = QLabel("单机版英语听说模考编辑器 · 完全免费")
        subtitle.setAlignment(Qt.AlignCenter)
        subtitle.setWordWrap(True)
        bind_font(subtitle, 13 if self._phone else 14)
        subtitle.setStyleSheet(f"color:{TEXT_SUB}; background:transparent;")
        center.addWidget(title)
        center.addWidget(subtitle)
        center.addSpacing(20 if self._phone else 28)

        grid = QGridLayout()
        grid.setSpacing(12 if self._phone else 16)
        tile_practice = self._tile(ICON_PRACTICE, "练习模式", "可跳过 / 上一步，试音也能跳过")
        tile_practice.clicked.connect(lambda: self.load_and_start("practice"))
        tile_exam = self._tile(ICON_EXAM, "模考模式", "不可跳过 / 上一步，试音不能跳过")
        tile_exam.clicked.connect(lambda: self.load_and_start("exam"))
        tile_editor = self._tile(ICON_EDITOR, "编辑模式", "制作与导入题目包（.solo / .zip）")
        tile_editor.clicked.connect(lambda: self.main.go_to(self.main.editor_page))
        tile_history = self._tile(ICON_HISTORY, "历史记录", "查看往次成绩与录音回放")
        tile_history.clicked.connect(lambda: self.main.go_to(self.main.history_page))
        grid.addWidget(tile_practice, 0, 0)
        grid.addWidget(tile_exam, 0, 1)
        grid.addWidget(tile_editor, 1, 0)
        grid.addWidget(tile_history, 1, 1)
        # 专项训练：通栏磁贴（占满两列），与上方 2×2 同风格、独立成行强调
        tile_special = self._tile(self.ICON_SPECIAL, "专项训练",
                                  "任选 A / B / C 篇目组合 · 免试音 · 进度独立", wide=True)
        tile_special.clicked.connect(lambda: self.load_and_start("special"))
        grid.addWidget(tile_special, 2, 0, 1, 2)
        # 记录磁贴引用：窗口尺寸变化时按可用宽度重算每张磁贴的宽度（电脑版 330/676 不变）
        self._tiles = [(tile_practice, False), (tile_exam, False),
                       (tile_editor, False), (tile_history, False), (tile_special, True)]
        self._grid_gap = grid.spacing()
        self._apply_tile_sizes(self.width() or (360 if self._phone else 1024))

        grid_row = QHBoxLayout()
        grid_row.addStretch(1)
        grid_row.addLayout(grid)
        grid_row.addStretch(1)
        center.addLayout(grid_row)

        row = QHBoxLayout()
        row.addStretch(1)
        row.addLayout(center)
        row.addStretch(1)
        root.addLayout(row)
        root.addStretch(1)

        bottom = QHBoxLayout()
        btn_more = QPushButton("更多")
        btn_more.setCursor(Qt.PointingHandCursor)
        btn_more.setToolTip("关于 / 更新 / 意见反馈 / 使用须知")
        bind_font(btn_more, 13)
        btn_more.setStyleSheet(
            f"QPushButton {{ background:transparent; border:none; border-radius:6px;"
            f" padding:8px 12px; color:{ACCENT_DEEP}; }}"
            f"QPushButton:hover {{ background:{ACCENT_SOFT}; }}"
        )
        btn_more.clicked.connect(lambda: self.main.go_to(self.main.more_page))
        bottom.addWidget(btn_more)
        bottom.addStretch(1)
        ver = QLabel(f"v{APP_VERSION}")
        bind_font(ver, 12)
        ver.setStyleSheet(f"color:{TEXT_SUB};")
        bottom.addWidget(ver)
        root.addLayout(bottom)

    def _open_mic_test(self):
        dlg = MicTestDialog(self)
        dlg.exec_()

    @classmethod
    def _tile(cls, paths, name, desc, wide=False):
        """一张磁贴按钮（圆形图标 + 标题 + 说明）。

        wide=True 时占满两列（专项训练通栏用），高度略矮。
        宽度不写死：由 _apply_tile_sizes 按当前窗口宽度计算（电脑版 1024 宽时正好 330 / 676）。
        """
        b = QPushButton()
        b.setObjectName("homeTile")
        b.setFixedHeight(88 if wide else 104)
        b.setMinimumWidth(0)
        b.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b.setCursor(Qt.PointingHandCursor)
        b.setStyleSheet(
            f"#homeTile {{ background:{CARD}; border:1px solid {BD};"
            f" border-radius:14px; padding:0px; text-align:left; }}"
            f"#homeTile:hover {{ background:#FAFEFF; border:1px solid {ACCENT}; }}"
            f"#homeTile:pressed {{ background:{ACCENT_SOFT}; }}"
        )
        lay = QHBoxLayout(b)
        if IS_ANDROID:
            lay.setContentsMargins(12, 0, 10, 0)
            lay.setSpacing(10)
        else:
            lay.setContentsMargins(18, 0, 18, 0)
            lay.setSpacing(14)

        ic = QLabel()
        ic.setObjectName("homeIconBox")
        if IS_ANDROID:
            ic.setFixedSize(36, 36)
        else:
            ic.setFixedSize(40, 40)
        ic.setAlignment(Qt.AlignCenter)
        ic.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        if IS_ANDROID:
            ic.setStyleSheet(
                f"#homeIconBox {{ background:{ACCENT_SOFT}; border-radius:18px; border:none; }}")
            ic.setPixmap(svg_pixmap(paths, ACCENT_DEEP, 20))
        else:
            ic.setStyleSheet(
                f"#homeIconBox {{ background:{ACCENT_SOFT}; border-radius:20px; border:none; }}"
            )
            ic.setPixmap(svg_pixmap(paths, ACCENT_DEEP, 22))
        lay.addWidget(ic)

        txt = QVBoxLayout()
        txt.setSpacing(3)
        txt.addStretch(1)
        t = QLabel(name)
        bind_font(t, 15 if IS_ANDROID else 16, medium=True)
        t.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        t.setStyleSheet(f"color:{TEXT}; background:transparent;")
        d = QLabel(desc)
        bind_font(d, 11 if IS_ANDROID else 12)
        d.setWordWrap(IS_ANDROID)
        d.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        d.setStyleSheet(f"color:{TEXT_SUB}; background:transparent;")
        txt.addWidget(t)
        txt.addWidget(d)
        txt.addStretch(1)
        tw = QWidget()
        tw.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        tw.setLayout(txt)
        lay.addWidget(tw, 1)
        return b

    def _apply_tile_sizes(self, width):
        """按窗口可用宽度设置每张磁贴的宽度：电脑版 676 上限内与桌面一致（330/676），窄屏等比缩小。"""
        tiles = getattr(self, "_tiles", None)
        if not tiles:
            return
        gap = getattr(self, "_grid_gap", 16)
        avail = max(200, min(int(width) - 2 * self._margin, 676))
        half = max(96, (avail - gap) // 2)
        for tile, wide in tiles:
            tile.setFixedWidth(avail if wide else half)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_tile_sizes(event.size().width())

    def load_and_start(self, mode, path=None):
        """选择题目包 → 解包到临时目录 → 进入练习/模考/专项页。

        题目包支持 .solo 与 .zip（二者本质都是 zip）；专项训练会先弹出篇目选择。
        path 由文件关联（双击 .solo）传入时跳过文件对话框。
        """
        if path is None:
            if IS_ANDROID:
                # 手机没有桌面文件对话框：弹出应用内题目包列表（内置示例 + 用户目录）
                from .file_pick import pick_package
                path = pick_package(self)
            else:
                path, _ = QFileDialog.getOpenFileName(
                    self, "选择题目包", "",
                    "全部题目包 (*.solo *.zip);;SoloTalk 题目包 (*.solo);;ZIP 压缩包 (*.zip)")
        if path:
            self.load_package_path(path, mode)

    def load_package_path(self, path, mode="practice"):
        """加载指定路径的题目包并进入对应模式（双击 .solo 关联时由启动参数调用）。"""
        try:
            with zipfile.ZipFile(path, 'r') as zf:
                with zf.open('data.json') as f:
                    data = json.load(f)
                temp_dir = tempfile.mkdtemp(prefix="solotalk_")
                zf.extractall(temp_dir)
                self.main.current_package.from_dict(data, base_dir=temp_dir)
                self.main.current_package.meta['temp_dir'] = temp_dir
                self.main.current_package.meta["package_file"] = os.path.abspath(path)
            parts = None
            if mode == "special":
                dlg = SpecialPartsDialog(self.main.current_package, self)
                if dlg.exec_() != QDialog.Accepted:
                    return
                parts = dlg.selected_parts()
                if not parts:
                    return
                self.main.current_package.keep_only_parts(parts)
            pp = self.main.practice_page
            pp.pkg = self.main.current_package
            pp.set_mode(mode, parts)
            self.main.go_to(pp)
            pp.text_display.clear()
            # 打开题目包即开始后台预热全部 TTS（Part A 未就绪时开始按钮置灰）
            pp.prefetch_package_tts(self.main.current_package)
            pp._check_and_prompt_progress()
        except Exception as e:
            FluentMessageDialog(
                self, "加载失败", f"无法打开这个题目包：{str(e)}",
                icon=ICON_WARN, buttons=(("知道了", "primary", "ok"),)).exec_()


class PackageOpenDialog(QDialog):
    """拖入 / 双击题目包后的四选一：练习 / 模考 / 专项训练 / 编辑。"""

    _CARDS = [
        ("practice", "练习模式", "可跳过 / 上一步，做完后自动批改", ICON_PRACTICE,
         "#F2F8FD", "#283593"),
        ("exam", "模考模式", "全屏 · 不可跳过 / 上一步 · 不可中途退出", ICON_EXAM,
         "#FFF7E8", "#8A6D1F"),
        ("special", "专项训练", "任选 A / B / C 篇目组合 · 免试音 · 进度独立", HomePage.ICON_SPECIAL,
         "#F6F0FB", "#7B1FA2"),
        ("edit", "编辑模式", "打开并修改题目、音频与配图", ICON_EDITOR, "#EAF7EE", "#2E7D46"),
    ]

    def __init__(self, parent, path):
        super().__init__(parent)
        self.clicked_key = None
        self.setWindowTitle("打开题目包")
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setMinimumWidth(460)
        self.setObjectName("poRoot")
        self.setStyleSheet(
            f"#poRoot {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f" stop:0 {BG_TOP}, stop:1 {BG_BOT}); }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 18)
        v.setSpacing(12)
        name = os.path.basename(path or "")
        t = QLabel("选择打开方式")
        t.setAlignment(Qt.AlignCenter)
        bind_font(t, 24, medium=True)
        t.setStyleSheet(f"color:{TEXT}; background:transparent;")
        s = QLabel(name)
        s.setAlignment(Qt.AlignCenter)
        bind_font(s, 13)
        s.setStyleSheet(f"color:{TEXT_SUB}; background:transparent;")
        v.addWidget(t)
        v.addWidget(s)
        v.addSpacing(6)
        for key, title, desc, icon_paths, soft, deep in self._CARDS:
            b = QPushButton()
            b.setObjectName("poCard")
            b.setFixedHeight(76)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(
                f"#poCard {{ background:#FFFFFF; border:1px solid {BD};"
                f" border-radius:14px; padding:0px; text-align:left; }}"
                f"#poCard:hover {{ background:#FAFEFF; border:1px solid {ACCENT}; }}"
                f"#poCard:pressed {{ background:{ACCENT_SOFT}; }}")
            lay = QHBoxLayout(b)
            lay.setContentsMargins(16, 0, 16, 0)
            lay.setSpacing(14)
            ic = QLabel()
            ic.setFixedSize(40, 40)
            ic.setAlignment(Qt.AlignCenter)
            ic.setPixmap(svg_pixmap(icon_paths, deep, 22))
            ic.setStyleSheet(f"background:{soft}; border-radius:20px; border:none;")
            ic.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            lay.addWidget(ic)
            col = QVBoxLayout()
            col.setSpacing(3)
            tt = QLabel(title)
            bind_font(tt, 16, medium=True)
            tt.setStyleSheet(f"color:{TEXT}; background:transparent;")
            dd = QLabel(desc)
            bind_font(dd, 12)
            dd.setStyleSheet(f"color:{TEXT_SUB}; background:transparent;")
            col.addWidget(tt)
            col.addWidget(dd)
            cw = QWidget()
            cw.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            cw.setLayout(col)
            lay.addWidget(cw, 1)
            b.clicked.connect(lambda _=False, k=key: self._choose(k))
            v.addWidget(b)
        v.addSpacing(4)
        foot = QHBoxLayout()
        foot.addStretch(1)
        btn_cancel = QPushButton("取消")
        btn_cancel.setCursor(Qt.PointingHandCursor)
        btn_cancel.setFixedHeight(36)
        bind_font(btn_cancel, 13)
        btn_cancel.setStyleSheet(
            f"QPushButton {{ background:#FFFFFF; border:1px solid {BD};"
            f" border-radius:9px; padding:0 18px; color:{TEXT_SUB}; }}"
            f"QPushButton:hover {{ background:{ACCENT_SOFT}; }}")
        btn_cancel.clicked.connect(self.reject)
        foot.addWidget(btn_cancel)
        v.addLayout(foot)

    def _choose(self, key):
        self.clicked_key = key
        self.accept()
