# -*- coding: utf-8 -*-
"""专项训练：选择要练习的篇目（Part A / B / C）。

只负责“让用户勾选篇目”这一件事；勾选结果交给首页裁剪题目包并交给练习页
（PracticePage.set_mode("special", parts)）按选定篇目走流程。
"""

from PyQt5.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton,
                             QVBoxLayout, QWidget)
from PyQt5.QtCore import Qt

from .theme import (ACCENT, ACCENT_DEEP, ACCENT_SOFT, BD, BG_BOT, BG_TOP,
                    CARD, ICON_CHECK, IS_ANDROID, MUTED, SUB, TEXT, bind_font,
                    svg_pixmap)

# (key, 标题, 说明)
_SPECIAL_PARTS = [
    ("A", "Part A 模仿朗读", "听短文后模仿朗读，练语音语调"),
    ("B", "Part B 信息获取", "听选信息 + 回答问题，练听力抓取"),
    ("C", "Part C 信息转述及询问", "信息转述 + 询问信息，练组织与表达"),
]


class SpecialPartsDialog(QDialog):
    """勾选篇目；题目包里没有内容的篇目会置灰不可选。"""

    def __init__(self, pkg, parent=None):
        super().__init__(parent)
        self.setWindowTitle("专项训练 · 选择篇目")
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setMinimumWidth(320 if IS_ANDROID else 460)
        self.setObjectName("spRoot")
        self.setStyleSheet(
            f"#spRoot {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f" stop:0 {BG_TOP}, stop:1 {BG_BOT}); }}")

        self._cards = {}
        self._checks = {}

        root = QVBoxLayout(self)
        if IS_ANDROID:
            root.setContentsMargins(14, 14, 14, 12)
        else:
            root.setContentsMargins(26, 22, 26, 18)
        root.setSpacing(0)

        title = QLabel("专项训练")
        title.setAlignment(Qt.AlignCenter)
        bind_font(title, 20 if IS_ANDROID else 24, medium=True)
        title.setStyleSheet(f"color:{TEXT}; background:transparent;")
        sub = QLabel("只练你选的篇目 · 免试音 · 进度独立记忆")
        sub.setAlignment(Qt.AlignCenter)
        sub.setWordWrap(IS_ANDROID)
        bind_font(sub, 12 if IS_ANDROID else 13)
        sub.setStyleSheet(f"color:{SUB}; background:transparent;")
        root.addWidget(title)
        root.addWidget(sub)
        root.addSpacing(18)

        bar = QHBoxLayout()
        bar.addStretch(1)
        for text, slot in (("全选", self._select_all), ("清空", self._clear_all)):
            b = QPushButton(text)
            b.setCursor(Qt.PointingHandCursor)
            bind_font(b, 12)
            b.setStyleSheet(
                f"QPushButton {{ background:#FFFFFF; border:1px solid {BD};"
                f" border-radius:8px; padding:6px 14px; color:{ACCENT_DEEP}; }}"
                f"QPushButton:hover {{ background:{ACCENT_SOFT}; }}")
            b.clicked.connect(slot)
            bar.addWidget(b)
        root.addLayout(bar)
        root.addSpacing(12)

        avail = self._availability(pkg)
        body = QVBoxLayout()
        body.setSpacing(12)
        for key, name, desc in _SPECIAL_PARTS:
            body.addWidget(self._make_card(key, name, desc, avail[key]))
        root.addLayout(body)
        root.addStretch(1)

        foot = QHBoxLayout()
        foot.setSpacing(10)
        btn_cancel = QPushButton("取消")
        btn_cancel.setCursor(Qt.PointingHandCursor)
        bind_font(btn_cancel, 14)
        btn_cancel.setStyleSheet(
            f"QPushButton {{ background:#FFFFFF; border:1px solid {BD};"
            f" border-radius:10px; padding:10px 18px; color:{SUB}; }}"
            f"QPushButton:hover {{ background:#F4F9FD; }}")
        btn_cancel.clicked.connect(self.reject)
        self.btn_start = QPushButton("开始专项训练")
        self.btn_start.setCursor(Qt.PointingHandCursor)
        bind_font(self.btn_start, 14, medium=True)
        self.btn_start.setStyleSheet(
            f"QPushButton {{ background:{ACCENT_DEEP}; border:none;"
            f" border-radius:10px; padding:10px 18px; color:#FFFFFF; font-weight:bold; }}"
            f"QPushButton:hover {{ background:{ACCENT}; }}"
            f"QPushButton:disabled {{ background:{MUTED}; }}")
        self.btn_start.clicked.connect(self.accept)
        foot.addStretch(1)
        foot.addWidget(btn_cancel)
        foot.addWidget(self.btn_start)
        root.addSpacing(14)
        root.addLayout(foot)

        self._refresh_start_state()

    @staticmethod
    def _availability(pkg):
        """判断题目包里各篇目是否有内容可练。"""
        if pkg is None:
            return {"A": False, "B": False, "C": False}
        secB = pkg.partB_secB or {}
        secA = pkg.partC_secA or {}
        secB_c = pkg.partC_secB or {}
        return {
            "A": bool((pkg.partA_tts_text or "").strip() or pkg.partA_audio_path),
            "B": bool(pkg.partB_secA
                      or (secB.get("tts_text") or "").strip()
                      or secB.get("audio_path")
                      or secB.get("questions")),
            "C": bool((secA.get("tts_text") or "").strip()
                      or secA.get("audio_path")
                      or (secA.get("key_points") or "").strip()
                      or secB_c.get("questions")),
        }

    def _make_card(self, key, name, desc, enabled):
        b = QPushButton()
        b.setObjectName("spCard")
        b.setCheckable(True)
        b.setEnabled(enabled)
        b.setFixedHeight(86 if IS_ANDROID else 78)
        b.setCursor(Qt.PointingHandCursor if enabled else Qt.ArrowCursor)
        b.setStyleSheet(
            f"#spCard {{ background:{CARD}; border:1px solid {BD};"
            f" border-radius:14px; padding:0px; text-align:left; }}"
            f"#spCard:enabled:checked {{ background:{ACCENT_SOFT};"
            f" border:1.5px solid {ACCENT_DEEP}; }}"
            f"#spCard:disabled {{ background:#F2F5F8; border:1px dashed {BD}; }}"
            f"#spCard:hover:enabled {{ border:1px solid {ACCENT}; }}")
        lay = QHBoxLayout(b)
        if IS_ANDROID:
            lay.setContentsMargins(10, 0, 10, 0)
            lay.setSpacing(10)
        else:
            lay.setContentsMargins(16, 0, 16, 0)
            lay.setSpacing(14)

        badge = QLabel(key)
        badge.setFixedSize(38 if IS_ANDROID else 44, 38 if IS_ANDROID else 44)
        badge.setAlignment(Qt.AlignCenter)
        bind_font(badge, 17 if IS_ANDROID else 20, medium=True)
        badge.setStyleSheet(
            f"background:{ACCENT_SOFT}; color:{ACCENT_DEEP};"
            f" border-radius:{(38 if IS_ANDROID else 44) // 2}px; padding:0px;")
        lay.addWidget(badge)

        txt = QVBoxLayout()
        txt.setSpacing(4)
        t = QLabel(name)
        bind_font(t, 14 if IS_ANDROID else 15, medium=True)
        t.setStyleSheet(f"color:{TEXT}; background:transparent;")
        d = QLabel(desc if enabled else desc + "（本题包暂无此篇内容）")
        d.setWordWrap(IS_ANDROID)
        bind_font(d, 11 if IS_ANDROID else 12)
        d.setStyleSheet(f"color:{SUB if enabled else MUTED}; background:transparent;")
        txt.addWidget(t)
        txt.addWidget(d)
        tw = QWidget()
        tw.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        tw.setLayout(txt)
        lay.addWidget(tw, 1)

        check = QLabel()
        check.setFixedSize(24, 24)
        check.setAlignment(Qt.AlignCenter)
        check.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        check.setPixmap(svg_pixmap(ICON_CHECK, ACCENT_DEEP, 20))
        check.setVisible(False)
        lay.addWidget(check)

        b.toggled.connect(lambda on, k=key: self._on_toggle(k, on))
        self._cards[key] = b
        self._checks[key] = check
        return b

    def _on_toggle(self, key, on):
        self._checks[key].setVisible(on)
        self._refresh_start_state()

    def _refresh_start_state(self):
        sel = len(self.selected_parts())
        self.btn_start.setEnabled(sel > 0)
        self.btn_start.setText(f"开始专项训练（已选 {sel} 篇）" if sel else "开始专项训练")

    def _select_all(self):
        for card in self._cards.values():
            if card.isEnabled():
                card.setChecked(True)

    def _clear_all(self):
        for card in self._cards.values():
            card.setChecked(False)

    def selected_parts(self):
        return [k for k, card in self._cards.items() if card.isChecked()]
