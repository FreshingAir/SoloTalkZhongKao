# -*- coding: utf-8 -*-
"""更多页：左侧导航 + 右侧单栏内容（个性化 / 模型检查 / 关于 / 更新&下载 / 意见反馈 / 使用须知 / 文件关联）。"""

import os

from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PyQt5.QtGui import *

from .. import file_assoc
from ..config import APP_VERSION
from ..paths import resolve_resource_file
from ..settings import save_settings
from .theme import (ACCENT, ACCENT_DEEP, ACCENT_SOFT, BD, CARD, FluentMessageDialog,
                    FluentSelect, ICON_CHAT, IS_ANDROID,
                    ICON_DOC, ICON_DOWNLOAD, ICON_GEAR, ICON_INFO, ICON_OK, ICON_PKG,
                    ICON_WARN, MUTED, SUB, TEXT, _UI_FONT, available_font_choices,
                    bind_font, notify, svg_pixmap)

# 外链集中在此，日后改地址只改这一处
REPO_URL = "https://github.com/FreshingAir/SoloTalkZhongKao"
RELEASES_URL = "https://github.com/FreshingAir/SoloTalkZhongKao/releases"
BILIBILI_URL = "https://space.bilibili.com/1667914290"
QQ_JOIN_URL = "https://qm.qq.com/q/o4Yfw2jsDm"
QQ_GROUP_NO = "1091799764"
QR_FILENAME = "qq_group_qr.jpg"
ICON_FILENAME = "icon.ico"
LABEL_W = 58 if IS_ANDROID else 96


class _PhoneNav(QWidget):
    """手机竖屏顶部两行导航（显式按钮网格，避免 QListWidget 横向流式布局把中文标题省略成「个…」）。"""
    currentRowChanged = pyqtSignal(int)

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self._row = -1
        self._buttons = []
        _short = {"个性化": "个性化", "模型检查": "模型", "关于": "关于",
                  "更新&下载地址": "更新下载", "意见反馈": "反馈",
                  "使用须知&声明": "须知", "文件关联": "关联"}
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(2)
        grid.setVerticalSpacing(2)
        for idx, (icon_paths, name) in enumerate(items):
            label = _short.get(name, name)
            b = QPushButton(label)
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setIcon(QIcon(svg_pixmap(icon_paths, "#5C6B7A", 14)))
            b.setIconSize(QSize(14, 14))
            b.setFixedHeight(34)
            b.setMinimumWidth(0)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            bind_font(b, 12)
            b.setStyleSheet(
                f"QPushButton {{ border:none; border-radius:8px; background:transparent;"
                f" color:#55606b; padding:0px 2px; text-align:center; }}"
                f"QPushButton:checked {{ background:{ACCENT_SOFT}; color:{ACCENT_DEEP}; }}")
            b.setToolTip(name)
            b.clicked.connect(lambda _checked=False, i=idx: self.setCurrentRow(i))
            r = 0 if idx < 4 else 1
            c = idx if idx < 4 else idx - 4
            grid.addWidget(b, r, c)
            self._buttons.append(b)
        for c in range(4):
            grid.setColumnStretch(c, 1)

    def setCurrentRow(self, row):
        if not (0 <= row < len(self._buttons)) or row == self._row:
            return
        self._row = row
        for i, b in enumerate(self._buttons):
            b.setChecked(i == row)
        self.currentRowChanged.emit(row)

    def currentRow(self):
        return self._row


class MorePage(QWidget):
    NAV_ITEMS = [
        (ICON_GEAR, "个性化"),
        (ICON_PKG, "模型检查"),
        (ICON_INFO, "关于"),
        (ICON_DOWNLOAD, "更新&下载地址"),
        (ICON_CHAT, "意见反馈"),
        (ICON_DOC, "使用须知&声明"),
        (ICON_GEAR, "文件关联"),
    ]

    def _make_nav(self, horizontal=False):
        if horizontal:
            # 手机竖屏：左侧 188px 导航改为顶部两行按钮网格（同一套图标+文字+选中高亮）
            self.nav = _PhoneNav(self.NAV_ITEMS)
            self.nav.currentRowChanged.connect(self._on_nav)
            return self.nav
        self.nav = QListWidget()
        self.nav.setFrameShape(QFrame.NoFrame)
        if False:
            pass
        else:
            self.nav.setStyleSheet(
                "QListWidget { background:transparent; border:none; outline:none; padding:10px 0; }"
                "QListWidget::item { height:44px; margin:2px 10px; border-radius:8px;"
                " color:#55606b; font-size:14px; }"
                "QListWidget::item:hover { background:#edf1f4; }"
                f"QListWidget::item:selected {{ background:{ACCENT_SOFT}; color:{ACCENT_DEEP}; }}")
            for icon_paths, name in self.NAV_ITEMS:
                item = QListWidgetItem(f"    {name}")
                item.setIcon(QIcon(svg_pixmap(icon_paths, "#5C6B7A", 18)))
                item.setSizeHint(QSize(0, 44))
                self.nav.addItem(item)
        self.nav.currentRowChanged.connect(self._on_nav)
        return self.nav

    def __init__(self, main_window):
        super().__init__()
        self.main = main_window

        self.stack = QStackedWidget()
        self.stack.addWidget(self._scroll(self._page_personalize()))
        self.stack.addWidget(self._scroll(self._page_models()))
        self.stack.addWidget(self._scroll(self._page_about()))
        self.stack.addWidget(self._scroll(self._page_update()))
        self.stack.addWidget(self._scroll(self._page_feedback()))
        self.stack.addWidget(self._scroll(self._page_terms()))
        self.stack.addWidget(self._scroll(self._page_file_assoc()))

        if IS_ANDROID:
            # 手机竖屏：顶部「导航 + 返回主页」横条，下方整宽内容区
            root = QVBoxLayout(self)
            root.setContentsMargins(0, 0, 0, 0)
            root.setSpacing(0)
            bar = QFrame()
            bar.setObjectName("moreTop")
            bar.setStyleSheet(
                "QFrame#moreTop { background:#f7f9fb; border:none;"
                " border-bottom:1px solid #e6ebef; }")
            bv = QHBoxLayout(bar)
            bv.setContentsMargins(4, 4, 8, 4)
            bv.setSpacing(4)
            bv.addWidget(self._make_nav(horizontal=True), 1)
            btn_back = QPushButton("返回主页")
            btn_back.setCursor(Qt.PointingHandCursor)
            btn_back.setFixedHeight(34)
            btn_back.setMinimumWidth(0)
            bind_font(btn_back, 12)
            btn_back.setStyleSheet(
                "QPushButton { padding:0 8px; border:1px solid #cfd8dc;"
                " border-radius:8px; background:white; color:#55606b; }"
                "QPushButton:pressed { background:#f4f7f9; color:#2c3e50; }")
            btn_back.clicked.connect(lambda: self.main.go_to(self.main.home_page))
            bv.addWidget(btn_back, 0, Qt.AlignVCenter)
            root.addWidget(bar)

            right = QWidget()
            rv = QVBoxLayout(right)
            rv.setContentsMargins(12, 10, 12, 10)
            rv.setSpacing(8)
            rv.addWidget(self.stack, 1)
            root.addWidget(right, 1)
        else:
            root = QHBoxLayout(self)
            root.setContentsMargins(0, 0, 0, 0)
            root.setSpacing(0)

            # ---------- 左侧导航 ----------
            left = QFrame()
            left.setObjectName("moreSide")
            left.setFixedWidth(188)
            left.setStyleSheet(
                "QFrame#moreSide { background:#f7f9fb; border:none;"
                " border-right:1px solid #e6ebef; }")
            lv = QVBoxLayout(left)
            lv.setContentsMargins(0, 0, 0, 0)
            lv.setSpacing(0)
            self._make_nav(horizontal=False)
            lv.addWidget(self.nav, 1)

            sep = QFrame()
            sep.setFixedHeight(1)
            sep.setStyleSheet("background:#e6ebef;")
            sep_row = QHBoxLayout()
            sep_row.setContentsMargins(18, 0, 18, 0)
            sep_row.addWidget(sep)
            lv.addLayout(sep_row)

            foot = QWidget()
            fv = QVBoxLayout(foot)
            fv.setContentsMargins(18, 12, 18, 16)
            btn_back = QPushButton("返回主页")
            btn_back.setCursor(Qt.PointingHandCursor)
            bind_font(btn_back, 13)
            btn_back.setStyleSheet(
                "QPushButton { padding:7px 0; border:1px solid #cfd8dc;"
                " border-radius:8px; background:white; color:#55606b; }"
                "QPushButton:hover { background:#f4f7f9; color:#2c3e50; }")
            btn_back.clicked.connect(lambda: self.main.go_to(self.main.home_page))
            fv.addWidget(btn_back)
            lv.addWidget(foot)
            root.addWidget(left)

            # ---------- 右侧内容 ----------
            right = QWidget()
            rv = QVBoxLayout(right)
            rv.setContentsMargins(26, 22, 26, 20)
            rv.setSpacing(10)
            rv.addWidget(self.stack, 1)
            root.addWidget(right, 1)

        self.nav.setCurrentRow(1)
        self.setLayout(root)

    def _on_nav(self, row):
        if 0 <= row < self.stack.count():
            self.stack.setCurrentIndex(row)
        if row == 1:
            try:
                self._refresh_model_page()
            except Exception:
                pass
        if row == len(self.NAV_ITEMS) - 1:
            self._refresh_assoc()

    # ---------- 通用小组件 ----------
    def _page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 2, 2, 2)
        v.setSpacing(12)
        v.setAlignment(Qt.AlignTop)
        return w, v

    def _scroll(self, inner):
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        sc.viewport().setAutoFillBackground(False)
        sc.viewport().setStyleSheet("background: transparent;")
        sc.setWidget(inner)
        return sc

    def _heading(self, text, size=20):
        lb = QLabel(text)
        bind_font(lb, size, medium=True)
        lb.setStyleSheet(f"color:{TEXT};")
        return lb

    def _sub(self, text, size=18):
        lb = QLabel(f"<span style='color:{ACCENT_DEEP};'>▍</span>{text}")
        lb.setWordWrap(True)
        lb.setTextFormat(Qt.RichText)
        bind_font(lb, size, medium=True)
        lb.setStyleSheet(f"color:{TEXT};")
        return lb

    def _para(self, text, size=14, color=SUB):
        lb = QLabel(text)
        lb.setWordWrap(True)
        lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
        bind_font(lb, size)
        lb.setStyleSheet(f"color:{color};")
        return lb

    def _primary_btn(self, label, slot):
        btn = QPushButton(label)
        btn.setCursor(Qt.PointingHandCursor)
        bind_font(btn, 14, medium=True)
        btn.setStyleSheet(
            f"QPushButton {{ padding:8px 22px; border:none; border-radius:8px;"
            f" background:{ACCENT_DEEP}; color:white; font-weight:bold; }}"
            f"QPushButton:hover {{ background:{ACCENT}; }}")
        btn.clicked.connect(slot)
        return btn

    def _secondary_btn(self, label, slot=None):
        btn = QPushButton(label)
        btn.setCursor(Qt.PointingHandCursor)
        bind_font(btn, 13)
        btn.setStyleSheet(
            f"QPushButton {{ padding:5px 16px; border:1px solid #cfd8dc;"
            f" border-radius:6px; background:white; color:#55606b; }}"
            f"QPushButton:hover {{ background:#f4f7f9; color:#2c3e50; }}")
        if slot is not None:
            btn.clicked.connect(slot)
        return btn

    def _link_row(self, links, center=False):
        row = QHBoxLayout()
        row.setSpacing(4)
        if center:
            row.addStretch(1)
        for i, (label, url) in enumerate(links):
            if i:
                sep = QLabel("·")
                sep.setStyleSheet("color:#b8c2cc; font-size:14px;")
                row.addWidget(sep)
            btn = QPushButton(label)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFlat(True)
            bind_font(btn, 14)
            btn.setStyleSheet(
                f"QPushButton {{ border:none; background:transparent; color:{ACCENT_DEEP};"
                f" padding:2px 6px; }}"
                f"QPushButton:hover {{ color:{ACCENT}; }}")
            btn.clicked.connect(lambda _=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            row.addWidget(btn)
        if center:
            row.addStretch(1)
        return row

    def _info_value(self, value):
        ed = QLineEdit(value)
        ed.setReadOnly(True)
        ed.setCursorPosition(0)
        bind_font(ed, 13)
        return ed

    def _info_row(self, label, value=None, btn_label=None, slot=None,
                  primary_btn=False):
        row = QHBoxLayout()
        row.setSpacing(10)
        lb = QLabel(label)
        lb.setFixedWidth(LABEL_W)
        lb.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        bind_font(lb, 14)
        lb.setStyleSheet("color:#55606b;")
        row.addWidget(lb)
        if value is not None:
            row.addWidget(self._info_value(value), 1)
        if btn_label is not None:
            row.addWidget(self._primary_btn(btn_label, slot) if primary_btn
                          else self._secondary_btn(btn_label, slot))
        row.addStretch(1)
        return row

    # ---------- 模型检查 ----------
    def _page_models(self):
        """组件状态 + 存放路径管理。

        三个组件不随安装包分发，首次启动按需下载；这里可以查看各自是否装好、
        版本/体积、所在目录，改存放根目录（改完立即逐个校验），以及单独重装。
        """
        from .. import models_mgr as _mm
        w, v = self._page()
        v.addWidget(self._heading("模型检查"))
        v.addWidget(self._para(
            "语音识别、语义评分、播放这三个组件不随安装包分发，首次启动时按需下载；"
            "下载一次即可离线使用。这里可查看状态与版本、更改存放目录、单独重装。",
            13, "#7f8c8d"))

        v.addWidget(self._sub("存放路径"))
        self.ed_model_root = QLineEdit()
        self.ed_model_root.setReadOnly(False)
        self.ed_model_root.setPlaceholderText("选择组件存放的根目录")
        self.ed_model_root.setStyleSheet(
            "QLineEdit { border:1px solid #d5dee6; border-radius:8px; padding:7px 10px;"
            " background:white; color:#2c3e50; font-size:13px; }"
            "QLineEdit:focus { border:1px solid #66CCFF; }")
        self.ed_model_root.setMinimumHeight(36)
        btn_browse = self._ghost_btn("浏览…", self._browse_model_root)
        btn_apply = self._ghost_btn("应用并校验", self._apply_model_root, primary=True)
        if IS_ANDROID:
            # 手机：路径输入框整行，两个按钮放下一行（靠右）
            v.addWidget(self.ed_model_root)
            brow0 = QHBoxLayout()
            brow0.setSpacing(8)
            brow0.addStretch(1)
            brow0.addWidget(btn_browse)
            brow0.addWidget(btn_apply)
            v.addLayout(brow0)
        else:
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addWidget(self.ed_model_root, 1)
            row.addWidget(btn_browse)
            row.addWidget(btn_apply)
            v.addLayout(row)
        v.addWidget(self._para(
            "默认与程序同目录（和 recordings / history 同级）；程序目录不可写时自动改到"
            " %LOCALAPPDATA%\\SoloTalk\\models。改到新目录后会立即校验三个组件是否完好，"
            "缺失的可直接下载到新目录。"
            "想让某个组件单独放（比如 bge 放移动硬盘），用该组件卡片上的「更改路径」——"
            "单独指定的优先于上面的统一路径。", 12, "#7f8c8d"))
        self.lb_model_hint = self._para("", 12, "#7f8c8d")
        v.addWidget(self.lb_model_hint)

        self.box_model_cards = QVBoxLayout()
        self.box_model_cards.setSpacing(10)
        v.addLayout(self.box_model_cards)

        btn_refresh = self._ghost_btn("重新检测", self._refresh_model_page)
        rrow = QHBoxLayout()
        rrow.addStretch(1)
        rrow.addWidget(btn_refresh)
        v.addLayout(rrow)
        v.addStretch(1)

        self._refresh_model_page()
        return w

    def _ghost_btn(self, label, slot, primary=False):
        b = QPushButton(label)
        b.setCursor(Qt.PointingHandCursor)
        b.setFixedHeight(34 if IS_ANDROID else 36)
        b.setMinimumWidth(0 if IS_ANDROID else 116)
        bind_font(b, 12 if IS_ANDROID else 13, medium=primary)
        b.setStyleSheet(FluentMessageDialog._btn_qss("primary" if primary else "secondary"))
        b.clicked.connect(lambda _checked=False: slot())
        return b

    def _clear_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
            else:
                sub = it.layout()
                if sub is not None:
                    self._clear_layout(sub)

    def _refresh_model_page(self):
        """重新读取三个组件状态并重建卡片（改路径 / 下载 / 手动检测后调用）。"""
        from .. import models_mgr as _mm
        try:
            root = _mm.get_model_root()
        except Exception:
            root = ""
        if hasattr(self, "ed_model_root"):
            self.ed_model_root.setText(root)
        if not hasattr(self, "box_model_cards"):
            return
        self._clear_layout(self.box_model_cards)
        oks = []
        for key in _mm.COMPONENT_ORDER:
            try:
                st = _mm.component_status(key)
            except Exception as e:
                print(f"[MODEL] 状态检查失败 {key}: {e}")
                continue
            oks.append((_mm.COMPONENT_META[key]["name"], st["ok"]))
            self.box_model_cards.addWidget(self._model_card(st))
        if hasattr(self, "lb_model_hint"):
            if oks:
                good = sum(1 for _, ok in oks if ok)
                miss = "、".join(n for n, ok in oks if not ok)
                self.lb_model_hint.setText(
                    f"已校验：{good}/{len(oks)} 个组件就位"
                    + (f"；缺失 {miss}，可在下方点「下载」安装到当前目录。" if miss else "。"))
            else:
                self.lb_model_hint.setText("")

    def _model_card(self, st):
        from .. import models_mgr as _mm
        card = QFrame()
        card.setObjectName("mcCard")
        card.setStyleSheet(
            f"QFrame#mcCard {{ background:{CARD}; border:1px solid {BD};"
            f" border-radius:12px; }}")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(7)

        head = QHBoxLayout()
        head.setSpacing(10)
        name = QLabel(st["name"])
        bind_font(name, 15, medium=True)
        name.setStyleSheet(f"color:{TEXT};")
        head.addWidget(name)
        head.addStretch(1)
        ok = bool(st["ok"])
        chip = QLabel("正常" if ok else "未安装")
        chip.setAlignment(Qt.AlignCenter)
        chip.setFixedSize(62, 24)
        bind_font(chip, 12)
        bg, fg, bd = (("#E7F6EC", "#1E8449", "#B7E1C7") if ok
                      else ("#FDECEC", "#C0392B", "#F5C6C6"))
        chip.setStyleSheet(
            f"background:{bg}; color:{fg}; border:1px solid {bd}; border-radius:12px;")
        head.addWidget(chip)
        lay.addLayout(head)

        desc = QLabel(st["desc"])
        bind_font(desc, 12)
        desc.setStyleSheet(f"color:{MUTED};")
        desc.setWordWrap(True)
        lay.addWidget(desc)

        _ver = st["version"]
        if ok and st["key"] in ("vosk", "bge") and os.path.isdir(st["path"] or ""):
            _sz = _mm._human_size(_mm.dir_size(st["path"]))
            if _sz:
                _ver = f"{_ver} · {_sz}"
        vl = QLabel(f"版本 / 体积：{_ver}")
        bind_font(vl, 12)
        vl.setStyleSheet(f"color:{SUB};")
        vl.setWordWrap(True)
        lay.addWidget(vl)
        path_lb = QLabel(f"路径：{st['path'] or '—'}"
                         f"{'（单独指定）' if st.get('custom') else ''}")
        bind_font(path_lb, 12)
        path_lb.setStyleSheet(f"color:{SUB};")
        path_lb.setWordWrap(True)
        path_lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(path_lb)
        if not ok:
            dl = QLabel(f"说明：{st['detail']}")
            bind_font(dl, 12)
            dl.setStyleSheet("color:#C0392B;")
            dl.setWordWrap(True)
            lay.addWidget(dl)

        brow = QHBoxLayout()  # 占位（桌面端保留原样，手机端改用上面的两列网格）
        key = st["key"]

        def _download(_k=key):
            from .model_setup import ModelSetupDialog
            dlg = ModelSetupDialog([_k], self)
            dlg.exec_()
            self._refresh_model_page()

        def _open_dir(_p=st["path"]):
            d = _p if os.path.isdir(_p or "") else _mm.get_model_root()
            if not os.path.isdir(d):
                FluentMessageDialog(self, "目录不存在", f"目录不存在：{d}",
                                    buttons=(("知道了", "primary", "ok"),)).exec_()
                return
            QDesktopServices.openUrl(QUrl.fromLocalFile(d))

        def _manual(_u=st["home"]):
            if _u:
                QDesktopServices.openUrl(QUrl(_u))

        def _pick_dir(_k=key):
            if IS_ANDROID:
                FluentMessageDialog(
                    self, "存放目录", "Android 版组件固定存放在应用数据目录的 models/ 下，无需单独指定。",
                    buttons=(("知道了", "primary", "ok"),)).exec_()
                return
            cur = st["path"] or _mm.get_component_root(_k)
            d = QFileDialog.getExistingDirectory(
                self, f"选择「{_mm.COMPONENT_META[_k]['name']}」的存放位置",
                cur if os.path.isdir(cur or "") else (_mm.get_model_root() or "."))
            if not d:
                return
            okk, msg = _mm.set_component_root(_k, d)
            self._refresh_model_page()
            if not okk:
                FluentMessageDialog(self, "切换失败", msg,
                                    buttons=(("知道了", "primary", "ok"),)).exec_()

        def _reset_dir(_k=key):
            _mm.clear_component_root(_k)
            self._refresh_model_page()

        _btns = [self._ghost_btn("下载" if not ok else "重新下载", _download,
                                 primary=not ok),
                 self._ghost_btn("打开目录", _open_dir),
                 self._ghost_btn("更改路径", _pick_dir)]
        if st.get("custom"):
            _btns.append(self._ghost_btn("恢复默认", _reset_dir))
        if not ok:
            _btns.append(self._ghost_btn("手动下载页", _manual))
        if IS_ANDROID:
            # 手机：卡片按钮按两列网格排布（一行放不下四个）
            grid = QGridLayout()
            grid.setHorizontalSpacing(6)
            grid.setVerticalSpacing(6)
            for i, _b in enumerate(_btns):
                grid.addWidget(_b, i // 2, i % 2)
            lay.addLayout(grid)
        else:
            brow = QHBoxLayout()
            brow.setSpacing(10)
            brow.addStretch(1)
            for _b in _btns:
                brow.addWidget(_b)
            lay.addLayout(brow)
        return card

    def _browse_model_root(self):
        from .. import models_mgr as _mm
        if IS_ANDROID:
            FluentMessageDialog(
                self, "存放目录", "Android 版组件固定存放在应用数据目录的 models/ 下。",
                informative=_mm.get_model_root(),
                buttons=(("知道了", "primary", "ok"),)).exec_()
            return
        cur = self.ed_model_root.text().strip() or _mm.get_model_root()
        d = QFileDialog.getExistingDirectory(self, "选择组件存放目录", cur)
        if not d:
            return
        self.ed_model_root.setText(d)
        self._apply_model_root()

    def _apply_model_root(self):
        from .. import models_mgr as _mm
        path = self.ed_model_root.text().strip()
        ok, msg = _mm.set_model_root(path)
        self._refresh_model_page()
        if not ok:
            FluentMessageDialog(self, "切换失败", msg,
                                informative="请选择已存在且可写的目录。",
                                buttons=(("知道了", "primary", "ok"),)).exec_()
            return
        print(f"[MODEL] 用户修改组件存放目录：{msg}")

    # ---------- 个性化 ----------
    def _page_personalize(self):
        w, v = self._page()
        v.addWidget(self._sub("界面字体"))
        v.addWidget(self._para("换一个你看着舒服的字体，改动立即生效，并会记到下次启动。",
                               13, "#6b7785"))

        card = QFrame()
        card.setObjectName("pfCard")
        card.setStyleSheet(
            f"#pfCard {{ background:{CARD}; border:1px solid #e6ebef; border-radius:10px; }}")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(20, 18, 20, 18)
        cv.setSpacing(12)

        row = QHBoxLayout()
        row.setSpacing(10)
        lb = QLabel("字体")
        lb.setFixedWidth(LABEL_W)
        bind_font(lb, 14)
        lb.setStyleSheet(f"color:{TEXT};")
        row.addWidget(lb)

        self.cmb_font = FluentSelect(min_width=120 if IS_ANDROID else 300)
        cur = _UI_FONT.get("choice")
        sel = 0
        for i, (name, fam) in enumerate(available_font_choices()):
            self.cmb_font.addItem(name, fam)
            if fam == cur:
                sel = i
        self.cmb_font.setCurrentIndex(sel)
        self.cmb_font.changed.connect(self._on_font_changed)
        row.addWidget(self.cmb_font)
        row.addStretch(1)
        cv.addLayout(row)

        pv = QLabel("预览")
        bind_font(pv, 13)
        pv.setStyleSheet("color:#6b7785;")
        cv.addWidget(pv)

        prev = QFrame()
        prev.setObjectName("pfPrev")
        prev.setStyleSheet(
            "#pfPrev { background:#f7f9fb; border:1px solid #eaf0f4; border-radius:8px; }")
        pvv = QVBoxLayout(prev)
        pvv.setContentsMargins(16, 14, 16, 14)
        pvv.setSpacing(6)
        for text, size_px, medium, color in (
            ("SoloTalk 英语听说模考", 20, True, TEXT),
            ("Part A Reading Aloud　模仿朗读", 14, False, "#2c3e50"),
            ("单机版英语听说模考编辑器 · 断网可用", 12, False, "#7a8a9a"),
        ):
            lb2 = QLabel(text)
            bind_font(lb2, size_px, medium=medium)
            lb2.setStyleSheet(f"color:{color}; background:transparent;")
            pvv.addWidget(lb2)
        cv.addWidget(prev)

        v.addWidget(card)
        return w

    def _on_font_changed(self, fam):
        if not self.main.set_ui_font(fam):
            print("[FONT] 切换失败，字体保持原样")

    # ---------- 关于 ----------
    def _page_about(self):
        w, v = self._page()

        icon_lb = QLabel()
        icon_lb.setAlignment(Qt.AlignCenter)
        _icon_path = resolve_resource_file(ICON_FILENAME)
        _pix = QIcon(_icon_path).pixmap(96, 96) if _icon_path else QPixmap()
        if not _pix.isNull():
            icon_lb.setPixmap(_pix)
        else:
            # 没有随包图标时用同色系线性图标占位，保持版面完整
            icon_lb.setFixedSize(96, 96)
            icon_lb.setStyleSheet(
                f"background:{ACCENT_SOFT}; border-radius:24px;")
            icon_lb.setPixmap(svg_pixmap(ICON_PKG, ACCENT_DEEP, 48))
        v.addWidget(icon_lb, 0, Qt.AlignHCenter)

        name = QLabel("SoloTalk")
        name.setAlignment(Qt.AlignCenter)
        bind_font(name, 26, medium=True)
        name.setStyleSheet(f"color:{TEXT};")
        v.addWidget(name)

        ver = QLabel(f"v{APP_VERSION}")
        ver.setAlignment(Qt.AlignCenter)
        ver.setFixedWidth(66)
        bind_font(ver, 13)
        ver.setStyleSheet(
            "color:#55606b; background:#eef2f5; border-radius:11px; padding:4px 0;")
        ver_row = QHBoxLayout()
        ver_row.addStretch(1)
        ver_row.addWidget(ver)
        ver_row.addStretch(1)
        v.addLayout(ver_row)

        desc = QLabel("单机版英语听说模考编辑器 · 完全免费 · 开源")
        desc.setAlignment(Qt.AlignCenter)
        bind_font(desc, 14)
        desc.setStyleSheet("color:#7f8c8d;")
        v.addWidget(desc)

        v.addLayout(self._link_row([
            ("源码仓库", REPO_URL),
            ("哔哩哔哩主页", BILIBILI_URL),
            ("Github 发布页", RELEASES_URL),
        ], center=True))

        v.addSpacing(4)
        v.addWidget(self._para("作者：晖落然（FallingLighty）、cheng、咸鱼、FreshingAir", size=14))
        v.addWidget(self._para(
            "适用地区：佛山、中山、珠海、广州、湛江、茂名、阳江、清远、韶关、潮州、"
            "揭阳、云浮、梅州、江门（改革后）、惠州（改革后）、深圳（25分）、东莞（25分）。",
            size=13, color="#7f8c8d"))
        v.addStretch(1)
        return w

    # ---------- 更新&下载 ----------
    def _page_update(self):
        w, v = self._page()
        v.addWidget(self._heading("版本更新"))
        v.addWidget(self._para("发现新版本后可点「立即更新」自动下载安装包（带进度、断点续传、校验完整性）；"
                               "也可以前往发布页手动下载。",
                               13, "#7f8c8d"))

        v.addWidget(self._para(f"当前版本：SoloTalk 中考版 {APP_VERSION}", size=15))
        v.addWidget(self._para("运行平台：" + ("Android（Qt for Android · PySide6）" if IS_ANDROID
                                              else "电脑（Windows）"), size=15))
        v.addWidget(self._para("运行模式：模考（不可跳过 / 不可返回） / 练习（可跳过、可返回）",
                               size=15))

        row = QHBoxLayout()
        row.setSpacing(14)
        row.addWidget(self._primary_btn("检查更新",
                                        lambda: self.main._check_update(manual=True)))
        self.chk_auto_update = QCheckBox("启动时自动检查更新")
        self.chk_auto_update.setCursor(Qt.PointingHandCursor)
        self.chk_auto_update.setChecked(bool(self.main.settings.get("auto_check_update", True)))
        bind_font(self.chk_auto_update, 13)
        self.chk_auto_update.setStyleSheet("QCheckBox { color:#55606b; }")
        self.chk_auto_update.toggled.connect(self._on_auto_update_toggled)
        row.addWidget(self.chk_auto_update)
        row.addStretch(1)
        v.addLayout(row)

        v.addSpacing(10)
        v.addWidget(self._heading("下载地址"))
        v.addLayout(self._info_row(
            "QQ群：", btn_label=f"点击加入群聊(QQ：{QQ_GROUP_NO})",
            slot=lambda: QDesktopServices.openUrl(QUrl(QQ_JOIN_URL)), primary_btn=True))
        v.addLayout(self._info_row(
            "发布页：", btn_label="前往发布页",
            slot=lambda: QDesktopServices.openUrl(QUrl(RELEASES_URL)), primary_btn=True))

        v.addStretch(1)
        return w

    def _on_auto_update_toggled(self, checked):
        self.main.settings["auto_check_update"] = bool(checked)
        save_settings(self.main.settings)

    # ---------- 意见反馈 ----------
    def _page_feedback(self):
        w, v = self._page()
        v.addWidget(self._heading("意见反馈"))
        v.addWidget(self._para("使用中遇到问题、或想提功能建议，欢迎进 QQ 群反馈。",
                               13, "#7f8c8d"))
        v.addWidget(self._para("QQ 群：SoloTalkの创意工坊", size=15))
        v.addWidget(self._para(f"群号：{QQ_GROUP_NO}", size=15, color="#7f8c8d"))

        join_row = QHBoxLayout()
        join_row.addWidget(self._primary_btn(
            "点击加入群聊", lambda: QDesktopServices.openUrl(QUrl(QQ_JOIN_URL))))
        join_row.addStretch(1)
        v.addLayout(join_row)

        qr_row = QHBoxLayout()
        qr_row.addStretch(1)
        _qr = resolve_resource_file(QR_FILENAME)
        if _qr:
            _qrpix = QPixmap(_qr)
            if not _qrpix.isNull():
                pic = QLabel()
                pic.setPixmap(_qrpix.scaledToWidth(210, Qt.SmoothTransformation))
                qr_row.addWidget(pic)
        qr_row.addStretch(1)
        v.addLayout(qr_row)

        cap = QLabel(f"扫一扫，加入 QQ 交流群（群号 {QQ_GROUP_NO}）")
        cap.setAlignment(Qt.AlignCenter)
        bind_font(cap, 13)
        cap.setStyleSheet("color:#95a5a6;")
        v.addWidget(cap)
        v.addStretch(1)
        return w

    # ---------- 使用须知 ----------
    def _page_terms(self):
        w, v = self._page()

        v.addWidget(self._sub("联网说明"))
        v.addWidget(self._para(
            "录音识别与批改全部在本地完成，断网也能完整考完；联网时会自动启用更自然的"
            "在线朗读语音，并在启动时检查一次新版本（可在「更新&下载地址」里关闭）。",
            size=14))

        v.addWidget(self._sub("适用人群"))
        for line in [
            "1、想提前体验听说考试流程，但学校还未购买 E 听说 E 卡的学生",
            "2、学校未强制，且用不上 E 听说复杂功能的学生",
            "3、真的买不起 E 听说 E 卡的学生",
        ]:
            v.addWidget(self._para(line, size=14))

        v.addSpacing(10)
        v.addWidget(self._sub("使用须知"))
        for line in [
            "1、为保障题目原创权，题目署名一经保存不可更改，请慎重",
            "2、Part C 要点请用英文逗号隔开，否则无法识别",
            "3、批改结果基于离线语音识别，仅供参考",
            "4、评分分制（30 / 25）由题目作者在编辑模式中指定，随 .solo 包分发",
            "5、朗读音频会缓存在本机，同一题目再次练习可直接复用（跳过朗读也保留）",
            "6、中途返回主页相当于暂停，再次打开同一题目会从当前位置继续",
            "7、电脑版请使用全英文路径",
        ]:
            v.addWidget(self._para(line, size=14))

        v.addSpacing(10)
        v.addWidget(self._sub("免责声明"))
        v.addWidget(self._para(
            "本软件为自制、免费、非商用、开源的英语听说练习工具，用于提前体验考试流程；"
            "批改可能存在不够准确的情况，请不要把它当作备考的唯一依据。", size=14))
        v.addWidget(self._para(
            "题库需要大家共同创作，欢迎在 QQ 群分享与反馈题目。", size=14))

        v.addStretch(1)
        return w

    # ---------- 文件关联 ----------
    def _page_file_assoc(self):
        w, v = self._page()
        v.addWidget(self._heading("文件关联"))
        v.addWidget(self._para(
            "把 .solo 题目包关联到 SoloTalk 后，在资源管理器中双击即可直接用本程序"
            "打开并进入练习，无需先启动软件再选文件。", size=14))

        card = QFrame()
        card.setObjectName("assocCard")
        card.setStyleSheet(
            f"#assocCard {{ background:{CARD}; border:1px solid #e6ebef; border-radius:10px; }}")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(20, 18, 20, 18)
        cv.setSpacing(12)

        self.lbl_assoc_status = QLabel()
        self.lbl_assoc_status.setWordWrap(True)
        bind_font(self.lbl_assoc_status, 14)
        cv.addWidget(self.lbl_assoc_status)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.btn_assoc = self._primary_btn("关联 .solo 文件", self._do_register_assoc)
        row.addWidget(self.btn_assoc)
        row.addStretch(1)
        cv.addLayout(row)

        v.addWidget(card)
        v.addWidget(self._para(
            "关联只写入当前用户，不需要管理员权限。若系统此前已用别的程序打开 .solo，"
            "可在文件右键「打开方式」中把 SoloTalk 设为默认。", size=13, color="#7f8c8d"))
        v.addStretch(1)
        self._refresh_assoc()
        return w

    def _refresh_assoc(self):
        if not file_assoc.is_supported():
            self.lbl_assoc_status.setText("当前系统不是 Windows，无法设置文件关联。")
            self.lbl_assoc_status.setStyleSheet("color:#C0392B;")
            self.btn_assoc.setEnabled(False)
            return
        if file_assoc.is_registered():
            self.lbl_assoc_status.setText(
                "当前状态：已关联，双击 .solo 文件即可用 SoloTalk 打开。")
            self.lbl_assoc_status.setStyleSheet("color:#2E7D32;")
            self.btn_assoc.setText("重新关联")
        else:
            self.lbl_assoc_status.setText("当前状态：未关联。")
            self.lbl_assoc_status.setStyleSheet("color:#7f8c8d;")
            self.btn_assoc.setText("关联 .solo 文件")
        self.btn_assoc.setEnabled(True)

    def _do_register_assoc(self):
        ok, message = file_assoc.register()
        self._refresh_assoc()
        if ok:
            notify(self, "关联成功", "已将 .solo 题目包关联到 SoloTalk。",
                   informative="现在双击 .solo 文件即可直接打开。", icon=ICON_OK)
        else:
            notify(self, "关联失败", message or "无法写入注册表。", icon=ICON_WARN)
