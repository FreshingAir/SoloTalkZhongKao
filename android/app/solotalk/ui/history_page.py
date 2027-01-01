# -*- coding: utf-8 -*-
"""历史记录页：列表（标题 / 总分 / 分制 / 时间）、详情弹窗、重新批改、删除。"""

import os
import json
import tempfile
import zipfile
from pathlib import Path

from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PyQt5.QtGui import *

from ..asr import load_vosk_model
from ..config import DEFAULT_SCHEME, HISTORY_DIR, get_scheme
from ..evaluation import evaluate_recordings
from ..models import PracticeSession, SoloPackage
from ..scoring import compute_scores
from .theme import (ACCENT, ACCENT_DEEP, ACCENT_SOFT, BG_BOT, BG_TOP, BD, CARD,
                    DIV, ICON_CHART, ICON_DOC, ICON_WARN, IS_ANDROID, LINE, MUTED,
                    SUB, TEXT, ask, bind_font, card, hline, label, notify, panel,
                    score_color, score_row, secondary_button, svg_pixmap)


# 历史详情按需解压原题目包的缓存：(package_file, mtime) -> 临时目录
_PKG_EXTRACT_CACHE = {}


class _HistRow(QTreeWidgetItem):
    """历史列表行：让「总分」列按数值排序。"""

    SCORE_ROLE = Qt.UserRole + 1

    def __lt__(self, other):
        tw = self.treeWidget()
        if tw is not None and tw.sortColumn() == 1:
            a = self.data(1, self.SCORE_ROLE)
            b = other.data(1, self.SCORE_ROLE)
            try:
                return float(a) < float(b)
            except (TypeError, ValueError):
                return str(a) < str(b)
        return QTreeWidgetItem.__lt__(self, other)


class HistoryPage(QWidget):
    def __init__(self, main_window):
        super().__init__()
        self.main = main_window
        self.setObjectName("hsRoot")
        self.setStyleSheet(
            f"#hsRoot {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f" stop:0 {BG_TOP}, stop:1 {BG_BOT}); }}")

        root = QVBoxLayout(self)
        if IS_ANDROID:
            root.setContentsMargins(12, 14, 12, 12)
            root.setSpacing(10)
        else:
            root.setContentsMargins(28, 22, 28, 18)
            root.setSpacing(12)

        title = QLabel("练习历史记录")
        bind_font(title, 20, medium=True)
        title.setStyleSheet(f"color:{TEXT}; background:transparent;")
        sub = QLabel("双击查看详情 · 选中后可重新批改或删除")
        bind_font(sub, 12)
        sub.setStyleSheet(f"color:{SUB}; background:transparent;")
        root.addWidget(title)
        root.addWidget(sub)

        card_frame = QFrame()
        card_frame.setObjectName("hsCard")
        card_frame.setStyleSheet(
            f"#hsCard {{ background:{CARD}; border:1px solid {BD}; border-radius:14px; }}")
        cv = QVBoxLayout(card_frame)
        cv.setContentsMargins(4, 2, 4, 4)
        cv.setSpacing(0)

        self.list_widget = QTreeWidget()
        self.list_widget.setObjectName("hsTree")
        self.list_widget.setColumnCount(5)
        self.list_widget.setHeaderLabels(["标题", "总分", "分类", "分制", "时间"])
        self.list_widget.setRootIsDecorated(False)
        self.list_widget.setUniformRowHeights(True)
        self.list_widget.setAllColumnsShowFocus(True)
        self.list_widget.setIndentation(0)
        self.list_widget.setFrameShape(QFrame.NoFrame)
        self.list_widget.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list_widget.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list_widget.itemDoubleClicked.connect(lambda it, _c: self.view_detail(it))
        bind_font(self.list_widget, 14)

        hh = self.list_widget.header()
        hh.setSectionsMovable(False)
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.Fixed)
        hh.setSectionResizeMode(4, QHeaderView.Fixed)
        if IS_ANDROID:
            # 手机竖屏：隐藏「分制」列（列表里用不到），时间列只留 月-日 时:分，总分/分类列收窄
            hh.resizeSection(1, 66)
            hh.resizeSection(2, 50)
            hh.resizeSection(3, 0)
            hh.resizeSection(4, 102)
            self.list_widget.setColumnHidden(3, True)
            hh.setMinimumSectionSize(40)
        else:
            hh.resizeSection(1, 96)
            hh.resizeSection(2, 120)
            hh.resizeSection(3, 120)
            hh.resizeSection(4, 178)
            hh.setMinimumSectionSize(56)
        self.list_widget.headerItem().setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
        self.list_widget.headerItem().setTextAlignment(4, Qt.AlignRight | Qt.AlignVCenter)

        _hpad = "6px 4px 6px 6px" if IS_ANDROID else "6px 20px 6px 8px"
        _ipad = "6px" if IS_ANDROID else "8px"
        self.list_widget.setStyleSheet(f"""
            #hsTree {{ background:transparent; border:none; outline:none; }}
            #hsTree::item {{ height:44px; padding-left:{_ipad}; border:none; }}
            #hsTree::item:hover {{ background:#F2F8FD; }}
            #hsTree::item:selected {{ background:{ACCENT_SOFT}; color:{TEXT}; }}
            #hsTree QHeaderView {{ background:transparent; }}
            QHeaderView::section {{
                background:{CARD}; border:none;
                border-bottom:1px solid {LINE};
                border-right:1px solid {DIV};
                padding:{_hpad}; font-size:12px; color:{SUB};
            }}
            QHeaderView::section:last {{ border-right:none; }}
        """)
        cv.addWidget(self.list_widget)
        root.addWidget(card_frame, 1)

        btns = QHBoxLayout()
        btns.setSpacing(8 if IS_ANDROID else 10)
        for _b in (secondary_button("重新批改" if IS_ANDROID else "重新批改选中记录",
                                    self.reevaluate_selected),
                   secondary_button("删除" if IS_ANDROID else "删除选中记录",
                                    self.delete_selected, danger=True)):
            if IS_ANDROID:
                _b.setStyleSheet(_b.styleSheet().replace("padding:0 22px", "padding:0 10px"))
                _b.setMinimumWidth(0)
            btns.addWidget(_b)
        btns.addStretch(1)
        _back = secondary_button("返回主页", lambda: self.main.go_to(self.main.home_page))
        if IS_ANDROID:
            _back.setStyleSheet(_back.styleSheet().replace("padding:0 22px", "padding:0 10px"))
            _back.setMinimumWidth(0)
        btns.addWidget(_back)
        root.addLayout(btns)

    def showEvent(self, event):
        self.load_history()
        super().showEvent(event)

    # ---------- 列表 ----------
    def load_history(self):
        self.list_widget.clear()
        if not os.path.exists(HISTORY_DIR):
            self.list_widget.addTopLevelItem(self._empty_row())
            return
        files = sorted(Path(HISTORY_DIR).glob("history_*.json"), reverse=True)
        for f in files:
            try:
                with open(f, 'r', encoding='utf-8') as fh:
                    data = json.load(fh)
                sc = (data.get('evaluation') or {}).get('scores') or {}
                scheme_name = sc.get('scheme_name') or get_scheme(
                    data.get('scheme_key') or DEFAULT_SCHEME)['name']

                total = sc.get('total')
                total_max = sc.get('total_max')
                if total is None:
                    score_txt, score_fg, score_key = "—", MUTED, -1.0
                else:
                    score_fg = score_color(total, total_max or 0)
                    score_txt = f"{total:.1f}/{total_max}"
                    score_key = total

                ts = str(data.get('timestamp', ''))
                ts_clean = ts.split('.')[0].replace('T', ' ') if ts else ''

                mode = str(data.get('mode') or 'practice')
                parts = data.get('parts') or []
                if mode == 'special':
                    category = "专项" + ("·" + "".join(parts) if parts else "")
                elif mode == 'exam':
                    category = "模考"
                else:
                    category = "练习"

                it = _HistRow([str(data.get('package', '?')), score_txt, category,
                               scheme_name, ts_clean])
                if IS_ANDROID and len(ts_clean) >= 16:
                    # 手机：时间列窄，显示「MM-DD HH:MM」；标题过长时给出完整悬浮文本（ToolTip）
                    it.setText(4, ts_clean[5:16])
                    it.setToolTip(0, str(data.get('package', '?')))
                    it.setToolTip(4, ts_clean)
                it.setData(0, Qt.UserRole, str(f))
                it.setData(1, _HistRow.SCORE_ROLE, score_key)
                it.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
                it.setForeground(1, QBrush(QColor(score_fg)))
                it.setForeground(2, QBrush(QColor(SUB)))
                it.setTextAlignment(4, Qt.AlignRight | Qt.AlignVCenter)
                it.setForeground(4, QBrush(QColor(SUB)))
                it.setForeground(3, QBrush(Qt.transparent))
                self.list_widget.addTopLevelItem(it)

                wrap = QWidget()
                wrap.setStyleSheet("background:transparent;")
                wl = QHBoxLayout(wrap)
                wl.setContentsMargins(4, 5, 4, 5)
                tag = QLabel(scheme_name)
                tag.setObjectName("hsChip")
                tag.setAlignment(Qt.AlignCenter)
                tag.setFixedHeight(26)
                tag.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                bind_font(tag, 12)
                tag.setStyleSheet(
                    "#hsChip{background:#F2F8FD;border:1px solid #DCE9F3;"
                    "border-radius:9px;color:#283593;}")
                wl.addWidget(tag)
                self.list_widget.setItemWidget(it, 3, wrap)
            except Exception:
                pass

        if self.list_widget.topLevelItemCount() == 0:
            self.list_widget.addTopLevelItem(self._empty_row())
            return
        self.list_widget.setSortingEnabled(True)
        self.list_widget.sortByColumn(4, Qt.DescendingOrder)

    def _empty_row(self):
        empty = QTreeWidgetItem(["（暂无练习记录）", "", "", "", ""])
        empty.setDisabled(True)
        empty.setForeground(0, QBrush(QColor(MUTED)))
        return empty

    def _current_path(self):
        item = self.list_widget.currentItem()
        if not item:
            notify(self, "提示", "请先选择一条记录", icon=ICON_WARN)
            return None
        path = item.data(0, Qt.UserRole)
        if not path or not os.path.exists(path):
            return None
        return path

    # ---------- 删除 ----------
    def delete_selected(self):
        path = self._current_path()
        if not path:
            return
        if ask(self, "确认删除", "确定要删除该历史记录吗？",
               informative="删除后不可恢复。", danger=True, ok_text="删除"):
            try:
                os.remove(path)
                self.load_history()
            except Exception as e:
                notify(self, "删除失败", f"无法删除记录：{e}", icon=ICON_WARN)

    # ---------- 重新批改 ----------
    def reevaluate_selected(self):
        path = self._current_path()
        if not path:
            return
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception:
            notify(self, "文件损坏", "历史记录文件损坏，无法打开。", icon=ICON_WARN)
            return

        recs = data.get('recordings', {})
        pkg_dict = data.get('package_data', {})
        temp_pkg = SoloPackage()
        temp_pkg.from_dict(pkg_dict)

        sess = PracticeSession(data.get('package', ''))
        sess.partA_recording = recs.get('partA')
        sess.partB_secA_recordings = recs.get('partB_secA', [])
        sess.partB_secB_recordings = recs.get('partB_secB', [])
        sess.partC_secA_recording = recs.get('partC_secA')
        sess.partC_secB_recordings = recs.get('partC_secB', [])

        vosk_model = load_vosk_model()
        if not vosk_model:
            notify(self, "无法重新批改", "Vosk 模型不可用，无法重新批改。", icon=ICON_WARN)
            return
        scheme_key = data.get('scheme_key') or temp_pkg.meta.get('scheme', DEFAULT_SCHEME)
        parts = data.get('parts') if data.get('mode') == 'special' else None

        # 选择重新批改的槽位（全部勾选默认；可选部分重批）
        selection = self._ask_reevaluate_selection(recs)
        if selection is None:
            return
        existing = data.get('evaluation') or {}
        try:
            new_eval = evaluate_recordings(sess, temp_pkg, vosk_model,
                                           existing_eval=existing,
                                           selection=selection)
            new_eval['scores'] = compute_scores(new_eval, scheme_key, parts)
            data['evaluation'] = new_eval
            data['scheme_key'] = str(scheme_key)
            import datetime as _dt
            data['graded_at'] = _dt.datetime.now().isoformat()
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False, default=str)
        except Exception as e:
            notify(self, "重新批改失败", str(e), icon=ICON_WARN)
            return
        notify(self, "完成", "重新批改已完成。")
        self.load_history()

    def _ask_reevaluate_selection(self, recs):
        """弹窗勾选要重新批改的槽位；返回 selection 字典，取消返回 None。

        槽位：{"partA": True, "partB_secA": True, "partB_secB": True,
               "partC_secA": True, "partC_secB": True}；全部勾选等价于全量重批。
        """
        items = []
        if recs.get('partA'):
            items.append(("partA", "Part A 模仿朗读", "#1565C0"))
        if any(recs.get('partB_secA') or []):
            items.append(("partB_secA", "Part B SecA 听选信息", "#a04a4a"))
        if any(recs.get('partB_secB') or []):
            items.append(("partB_secB", "Part B SecB 回答问题", "#a04a4a"))
        if recs.get('partC_secA'):
            items.append(("partC_secA", "Part C SecA 信息转述", "#8a6d1f"))
        if any(recs.get('partC_secB') or []):
            items.append(("partC_secB", "Part C SecB 询问信息", "#8a6d1f"))
        if not items:
            notify(self, "无可批改内容", "该记录没有可重新批改的录音。", icon=ICON_WARN)
            return None
        dlg = QDialog(self)
        dlg.setWindowTitle("选择重新批改的部分")
        dlg.setWindowFlags(dlg.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        dlg.setMinimumWidth(300 if IS_ANDROID else 400)
        dlg.setObjectName("rgRoot")
        dlg.setStyleSheet(
            f"#rgRoot {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f" stop:0 {BG_TOP}, stop:1 {BG_BOT}); }}")
        root = QVBoxLayout(dlg)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(10)
        root.addWidget(label("选择重新批改的部分", 16, TEXT, medium=True, wrap=False))
        root.addWidget(label("勾选要重新批改的部分，未勾选的保持原评分。", 12, MUTED, wrap=True))
        cards = []
        for key, text, color in items:
            cb = QCheckBox(text)
            cb.setChecked(True)
            bind_font(cb, 13)
            cb.setStyleSheet(f"QCheckBox {{ color:{color}; padding:6px 4px; }}")
            root.addWidget(cb)
            cards.append((key, cb))
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(secondary_button("取消", dlg.reject))
        foot.addWidget(secondary_button("确定", dlg.accept))
        root.addLayout(foot)
        if dlg.exec_() != QDialog.Accepted:
            return None
        selection = {key: True for key, cb in cards if cb.isChecked()}
        if not selection:
            return None
        return selection

    # ---------- 详情 ----------
    def view_detail(self, item):
        path = item.data(0, Qt.UserRole)
        if not path or not os.path.exists(path):
            return
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        ev = data.get('evaluation') or {}
        sc = ev.get('scores') or {}
        pkg_name = str(data.get('package', '')) or "未命名题目包"
        ts = str(data.get('timestamp', '')).split('.')[0].replace('T', ' ')
        scheme_name = sc.get('scheme_name') or get_scheme(
            data.get('scheme_key') or DEFAULT_SCHEME)['name']
        # 分类（练习 / 模考 / 专项训练 + 选中篇目）
        mode = str(data.get('mode') or 'practice')
        parts = data.get('parts') or []
        if mode == 'special':
            category = "专项" + ("·" + "".join(parts) if parts else "")
            selected = set(parts)
        elif mode == 'exam':
            category = "模考"
            selected = None
        else:
            category = "练习"
            selected = None

        def _on(letter):
            return selected is None or letter in selected

        dlg = QDialog(self)
        dlg.setWindowTitle("练习详情")
        if IS_ANDROID:
            dlg.setMinimumSize(300, 480)
            dlg.resize(352, 760)
        else:
            dlg.setMinimumSize(760, 640)
        dlg.setWindowFlags(dlg.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        dlg.setObjectName("detailRoot")
        dlg.setStyleSheet(
            f"#detailRoot {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f" stop:0 {BG_TOP}, stop:1 {BG_BOT}); }}")

        root = QVBoxLayout(dlg)
        if IS_ANDROID:
            root.setContentsMargins(12, 12, 12, 10)
            root.setSpacing(10)
        else:
            root.setContentsMargins(24, 20, 24, 18)
            root.setSpacing(12)

        # ---- 头部：题目名 + 徽标 + 总分 ----
        head, hv = card()
        if IS_ANDROID:
            hv.setContentsMargins(14, 12, 14, 12)
        else:
            hv.setContentsMargins(20, 16, 20, 16)
        top = QHBoxLayout()
        top.setSpacing(10 if IS_ANDROID else 14)
        ic = QLabel()
        ic.setFixedSize(38, 38)
        ic.setAlignment(Qt.AlignCenter)
        ic.setPixmap(svg_pixmap(ICON_CHART, ACCENT_DEEP, 26))
        ic.setStyleSheet(f"background:{ACCENT_SOFT}; border-radius:19px;")
        top.addWidget(ic, 0, Qt.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(6)
        col.addWidget(label(pkg_name, 18, TEXT, medium=True, wrap=True))
        chips = QHBoxLayout()
        chips.setSpacing(8)
        chips.addWidget(self._tag(category), 0, Qt.AlignLeft)
        chips.addWidget(self._tag(scheme_name), 0, Qt.AlignLeft)
        if ts and not IS_ANDROID:
            chips.addWidget(self._tag(ts), 0, Qt.AlignLeft)
        chips.addStretch(1)
        col.addLayout(chips)
        if ts and IS_ANDROID:
            _tsl = label(ts, 11, MUTED, wrap=True)
            col.addWidget(_tsl)
        top.addLayout(col, 1)

        if sc:
            total = sc.get('total', 0)
            total_max = sc.get('total_max', 0)
            tcol = QVBoxLayout()
            tcol.setSpacing(0)
            tr = QHBoxLayout()
            tr.setSpacing(2)
            tr.addStretch(1)
            tr.addWidget(label(f"{total:.1f}", 24 if IS_ANDROID else 30,
                               score_color(total, total_max), bold=True, wrap=False))
            tr.addWidget(label(f"/{total_max}", 13, MUTED, wrap=False))
            tcol.addLayout(tr)
            tl = label("总分", 12, SUB, wrap=False)
            tl.setAlignment(Qt.AlignRight)
            tcol.addWidget(tl)
            top.addLayout(tcol)
        hv.addLayout(top)
        root.addWidget(head)

        body = QWidget()
        body.setStyleSheet("background:transparent;")
        bv = QVBoxLayout(body)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(12)

        detail = sc.get('detail', {}) if sc else {}
        part_rows = [
            ("partA", "Part A 模仿朗读", "#E3F2FD", "#D6E9FA", "#1565C0"),
            ("partB_secA", "Part B SecA 听选信息", "#F7DCDC", "#F0D2D2", "#a04a4a"),
            ("partB_secB", "Part B SecB 回答问题", "#F7DCDC", "#F0D2D2", "#a04a4a"),
            ("partC_secA", "Part C SecA 信息转述", "#FFFDE7", "#F5EFC8", "#8a6d1f"),
            ("partC_secB", "Part C SecB 询问信息", "#FFFDE7", "#F5EFC8", "#8a6d1f"),
        ]
        if detail:
            grid_card, gv = card("分项得分", ICON_CHART)
            grid = QGridLayout()
            grid.setSpacing(10)
            for i, (key, name, bg, bd, fg) in enumerate(part_rows):
                if key not in detail:
                    continue
                d = detail[key]
                score = float(d.get('score', 0) or 0)
                max_score = float(d.get('max', 0) or 0)
                f, pv = panel(bg, bd, margins=(14, 10, 14, 10), spacing=2)
                h = QHBoxLayout()
                h.setSpacing(6)
                h.addWidget(label(name, 13, fg, medium=True, wrap=False))
                h.addStretch(1)
                h.addWidget(label(f"{score:.1f}", 17, score_color(score, max_score),
                                  bold=True, wrap=False))
                h.addWidget(label(f"/{max_score:g}", 12, SUB, wrap=False))
                pv.addLayout(h)
                extra = []
                if d.get('coverage'):
                    extra.append(f"要点覆盖 {d['coverage']}")
                if d.get('items'):
                    extra.append(f"共 {d['items']} 题")
                if extra:
                    pv.addWidget(label(" · ".join(extra), 11, SUB, wrap=False))
                if IS_ANDROID:
                    grid.addWidget(f, i, 0)  # 手机：分项得分单列排布
                else:
                    grid.addWidget(f, i // 2, i % 2)
            gv.addLayout(grid)
            bv.addWidget(grid_card)

        # ---- Part A ----
        pa = ev.get('partA')
        if pa and _on("A"):
            content = QWidget()
            content.setStyleSheet("background:transparent;")
            cv = QVBoxLayout(content)
            cv.setContentsMargins(0, 0, 0, 0)
            cv.setSpacing(8)
            acc = float(pa.get('accuracy', 0) or 0) * 100
            wer = float(pa.get('wer', 0) or 0)
            cv.addWidget(self._metric_row("识别准确率", f"{acc:.1f}%",
                                          f"WER {wer:.2f}"))
            rec = (pa.get('recognized') or '').strip()
            cv.addWidget(self._quote(rec or "（未识别到朗读内容）"))
            bv.addWidget(self._section_card("Part A 模仿朗读", "#1565C0", content))
        # Part A 参考答案原文
        _pkg = data.get("package_data") or {}
        _pa = _pkg.get("partA", {}) or {}
        if _on("A") and (_pa.get("hidden_text") or "").strip():
            content = QWidget()
            content.setStyleSheet("background:transparent;")
            pv = QVBoxLayout(content)
            pv.setContentsMargins(0, 0, 0, 0)
            pv.setSpacing(6)
            pv.addWidget(self._quote_plain(_pa["hidden_text"].strip()))
            if _pa.get("audio"):
                pv.addWidget(self._media_replay(_pa["audio"], data, label="Part A 原文回放"))
            bv.addWidget(self._section_card("Part A 原文（参考答案）", "#1565C0", content))

        # ---- Part B SecA / SecB ----
        secA = ev.get('partB_secA') or []
        if secA and _on("B"):
            content = QWidget()
            content.setStyleSheet("background:transparent;")
            cv = QVBoxLayout(content)
            cv.setContentsMargins(0, 0, 0, 0)
            cv.setSpacing(7)
            for it in secA:
                per = 1.0
                sim = float(it.get('similarity', 0) or 0)
                pts = sim
                if detail.get('partB_secA', {}).get('max'):
                    d = detail['partB_secA']
                    per = d['max'] / max(1, d.get('items', 1))
                    pts = sim * per
                cv.addWidget(score_row(
                    f"对话 {it.get('seg', '?')} · 问题 {it.get('q', '?')}",
                    pts, per, score_color(pts, per), ACCENT,
                    extra=f"匹配度 {sim * 100:.0f}%"))
                cv.addWidget(self._answer_block(it.get('recognized'),
                                                it.get('correct'),
                                                corrects=it.get('corrects')))
            bv.addWidget(self._section_card("Part B SecA 听选信息", "#a04a4a", content))

        secB = ev.get('partB_secB') or []
        if secB and _on("B"):
            content = QWidget()
            content.setStyleSheet("background:transparent;")
            cv = QVBoxLayout(content)
            cv.setContentsMargins(0, 0, 0, 0)
            cv.setSpacing(7)
            for it in secB:
                per = 1.0
                sim = float(it.get('similarity', 0) or 0)
                pts = sim
                if detail.get('partB_secB', {}).get('max'):
                    d = detail['partB_secB']
                    per = d['max'] / max(1, d.get('items', 1))
                    pts = sim * per
                cv.addWidget(score_row(
                    f"问题 {it.get('q', '?')}", pts, per,
                    score_color(pts, per), ACCENT, extra=f"匹配度 {sim * 100:.0f}%"))
                cv.addWidget(self._answer_block(it.get('recognized'),
                                                it.get('correct'),
                                                corrects=it.get('corrects')))
            bv.addWidget(self._section_card("Part B SecB 回答问题", "#a04a4a", content))

        # ---- Part C ----
        pcA = ev.get('partC_secA')
        if pcA and _on("C"):
            content = QWidget()
            content.setStyleSheet("background:transparent;")
            cv = QVBoxLayout(content)
            cv.setContentsMargins(0, 0, 0, 0)
            cv.setSpacing(8)
            sim = pcA.get('semantic_sim')
            try:
                sim_txt = f"平均匹配度 {float(sim) * 100:.0f}%" if sim is not None else ""
            except (TypeError, ValueError):
                sim_txt = ""
            cv.addWidget(self._metric_row("要点覆盖", str(pcA.get('coverage', '0/0')), sim_txt))
            rec = (pcA.get('recognized') or '').strip()
            cv.addWidget(self._quote(rec or "（未识别到转述内容）"))
            pts = pcA.get('points') or []
            if pts:
                for pi, pv in enumerate(pts):
                    try:
                        pvf = float(pv)
                    except (TypeError, ValueError):
                        pvf = 0.0
                    cv.addWidget(self._metric_row(
                        f"要点 {pi + 1}", f"{pvf * 100:.0f}%",
                        "已覆盖" if pvf >= 0.80 else "未覆盖"))
            bv.addWidget(self._section_card("Part C SecA 信息转述", "#8a6d1f", content))

        pcB = ev.get('partC_secB') or []
        if pcB and _on("C"):
            content = QWidget()
            content.setStyleSheet("background:transparent;")
            cv = QVBoxLayout(content)
            cv.setContentsMargins(0, 0, 0, 0)
            cv.setSpacing(7)
            for it in pcB:
                per = 1.0
                sim = float(it.get('similarity', 0) or 0)
                pts = sim
                if detail.get('partC_secB', {}).get('max'):
                    d = detail['partC_secB']
                    per = d['max'] / max(1, d.get('items', 1))
                    pts = sim * per
                cv.addWidget(score_row(
                    f"提问 {it.get('q', '?')}", pts, per,
                    score_color(pts, per), ACCENT, extra=f"匹配度 {sim * 100:.0f}%"))
                cv.addWidget(self._answer_block(it.get('recognized'),
                                                it.get('correct'),
                                                corrects=it.get('corrects')))
            bv.addWidget(self._section_card("Part C SecB 询问信息", "#8a6d1f", content))

        # ---- 题目内容（原文与参考答案全览） ----
        content_card = self._pkg_content_card(data, _on)
        if content_card:
            bv.addWidget(content_card)

        # ---- 思维导图 ----
        mm_copy = data.get("mindmap_copy")
        if mm_copy and os.path.exists(mm_copy) and _on("C"):
            mm_card, mv = card("思维导图")
            pic = QLabel()
            pic.setAlignment(Qt.AlignCenter)
            pix = QPixmap(mm_copy)
            if not pix.isNull():
                pic.setPixmap(pix.scaled(640, 280, Qt.KeepAspectRatio,
                                         Qt.SmoothTransformation))
            mv.addWidget(pic)
            bv.addWidget(mm_card)

        bv.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background:transparent; border:none; }")
        scroll.viewport().setAutoFillBackground(False)
        scroll.viewport().setStyleSheet("background:transparent;")
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(secondary_button("关闭", dlg.accept))
        root.addLayout(foot)

        dlg.exec_()

    # ---------- 详情小组件 ----------
    @staticmethod
    def _tag(text):
        lb = label(text, 12, "#283593", wrap=False)
        lb.setStyleSheet(
            "#detailTag{background:#F2F8FD;border:1px solid #DCE9F3;border-radius:9px;"
            "color:#283593;padding:3px 10px;}")
        lb.setObjectName("detailTag")
        return lb

    def _section_card(self, title, color, body):
        f, v = card()
        head = QHBoxLayout()
        head.setSpacing(8)
        bar = QFrame()
        bar.setFixedSize(4, 16)
        bar.setStyleSheet(f"background:{color}; border-radius:2px;")
        head.addWidget(bar)
        head.addWidget(label(title, 15, TEXT, medium=True, wrap=False))
        head.addStretch(1)
        v.addLayout(head)
        v.addWidget(hline())
        v.addWidget(body)
        return f

    def _metric_row(self, name, value, extra=""):
        w = QWidget()
        w.setStyleSheet("background:transparent;")
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        h.addWidget(label(name, 13, SUB, wrap=False))
        h.addWidget(label(value, 14, TEXT, medium=True, wrap=False))
        if extra:
            h.addWidget(label(extra, 12, MUTED, wrap=False))
        h.addStretch(1)
        return w

    def _quote(self, text):
        f, v = panel("#F8FBFD", "#E6EEF5", margins=(12, 9, 12, 9))
        v.addWidget(label(text, 13, "#2C3E50", selectable=True))
        return f

    def _quote_plain(self, text):
        f, v = panel("#F8FBFD", "#E6EEF5", margins=(12, 9, 12, 9))
        v.addWidget(label(text, 13, "#2C3E50", selectable=True, wrap=True))
        return f

    def _resolve_pkg_media(self, rel, data):
        """题目内容卡里的相对媒体名 → 实际文件路径（原文回放用）。

        ① meta['temp_dir']：本次运行解压出来的目录；
        ② 历史里的 package_file → 懒解压一次，结果缓存在模块级缓存。
        """
        if not rel:
            return None
        if os.path.isabs(rel) and os.path.isfile(rel):
            return rel
        meta = (data.get("package_data") or {}).get("meta") or {}
        temp_dir = meta.get("temp_dir")
        if temp_dir:
            p = os.path.join(temp_dir, rel)
            if os.path.isfile(p):
                return p
        pkg_file = meta.get("package_file") or data.get("package_file")
        if pkg_file and os.path.isfile(pkg_file):
            try:
                key = (pkg_file, os.path.getmtime(pkg_file))
                d = _PKG_EXTRACT_CACHE.get(key)
                if d is None:
                    d = tempfile.mkdtemp(prefix="solotalk_hist_")
                    with zipfile.ZipFile(pkg_file, "r") as zf:
                        zf.extractall(d)
                    _PKG_EXTRACT_CACHE[key] = d
                p = os.path.join(d, rel)
                if os.path.isfile(p):
                    return p
            except Exception:
                return None
        return None

    def _media_replay(self, rel, data, label="原文回放", width=252):
        """原文回放：点击内嵌播放（有音频文件时），否则尝试用系统播放器打开。"""
        from .replay import AudioReplayWidget
        return AudioReplayWidget(lambda: self._resolve_pkg_media(rel, data),
                                 label=label, width=width)

    def _pkg_content_card(self, data, on):
        """题目内容卡片：原文 / 听力文本 / 参考答案全览（专项训练只显示选中篇目）。"""
        pkg = data.get("package_data") or {}
        if not pkg:
            return None

        card_w, cv = card("题目内容", ICON_DOC)
        added = [False]

        def _add(title, color, lines):
            rows = [str(x).strip() for x in lines if str(x).strip()]
            if not rows:
                return
            head = QHBoxLayout()
            head.setSpacing(8)
            bar = QFrame()
            bar.setFixedSize(4, 15)
            bar.setStyleSheet(f"background:{color}; border-radius:2px;")
            head.addWidget(bar)
            head.addWidget(label(title, 14, TEXT, medium=True, wrap=False))
            head.addStretch(1)
            cv.addLayout(head)
            for row in rows:
                cv.addWidget(label(row, 13, "#2C3E50", wrap=True, selectable=True))
            cv.addSpacing(6)
            added[0] = True

        pa = pkg.get("partA", {}) or {}
        if on("A"):
            _add("Part A 原文", "#1565C0", [pa.get("hidden_text", "")])

        if on("B"):
            lines = []
            for i, seg in enumerate(pkg.get("partB_secA", []) or []):
                if (seg.get("tts_text") or "").strip():
                    lines.append(f"对话 {i + 1}：{seg['tts_text'].strip()}")
                for qi, q in enumerate(seg.get("questions", []) or []):
                    lines.append(f"　问题{qi + 1}：{q.get('question_text', '')}"
                                 f"（参考答案：{q.get('correct_option_text', '')}）")
                if seg.get("audio"):
                    cv.addWidget(self._media_replay(seg["audio"], data,
                                                    label=f"对话 {i + 1} 原文回放"))
            secB = pkg.get("partB_secB") or {}
            if secB.get("audio"):
                cv.addWidget(self._media_replay(secB["audio"], data, label="独白原文回放"))
            if (secB.get("tts_text") or "").strip():
                lines.append(f"独白：{secB['tts_text'].strip()}")
            for qi, q in enumerate(secB.get("questions", []) or []):
                lines.append(f"　问题{qi + 1}：{q.get('question_text', '')}"
                             f"（参考答案：{q.get('hidden_answer', '')}）")
            _add("Part B 听力与参考答案", "#a04a4a", lines)

        if on("C"):
            secA = pkg.get("partC_secA") or {}
            lines = []
            if (secA.get("key_points") or "").strip():
                lines.append(f"要点提示：{secA['key_points'].strip()}")
            if (secA.get("hidden_answer_points") or "").strip():
                lines.append(f"参考答案要点：{secA['hidden_answer_points'].strip()}")
            secB = pkg.get("partC_secB") or {}
            if (secB.get("situation") or "").strip():
                lines.append(f"情景：{secB['situation'].strip()}")
            for qi, q in enumerate(secB.get("questions", []) or []):
                lines.append(f"　提问{qi + 1}：{q.get('cn_prompt', '')}"
                             f"（参考答案：{q.get('hidden_question', '')}）")
            _add("Part C 转述与询问", "#8a6d1f", lines)

        return card_w if added[0] else None

    def _answer_block(self, recognized, correct, corrects=None):
        w = QWidget()
        w.setStyleSheet("background:transparent;")
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 0, 12, 0)
        v.setSpacing(4)
        v.addWidget(label(f"你的回答：{recognized or '（未识别到内容）'}", 12, SUB,
                          selectable=True))
        refs = [str(x).strip() for x in (corrects or []) if str(x).strip()]
        if not refs and correct:
            refs = [str(correct).strip()]
        if refs:
            text = "\n".join(f"{i + 1}. {r}" for i, r in enumerate(refs))
            v.addWidget(label(f"参考答案：{text}", 12, ACCENT_DEEP, selectable=True))
        return w
