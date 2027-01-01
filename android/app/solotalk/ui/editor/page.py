# -*- coding: utf-8 -*-
"""编辑模式主页面：顶部信息卡（名称/作者/分制/操作）+ 三个 Part 页签。"""

import os
import json
import shutil
import zipfile
import tempfile

from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PyQt5.QtGui import *

from ...config import DEFAULT_SCHEME, SCORE_SCHEMES
from ...models import SoloPackage
from ...tts_prefetch import (TtsPrefetchTask, finalize_package_tts,
                             package_tts_audio_paths, package_tts_slots,
                             pending_package_tts, set_package_tts_slot_path,
                             tts_bundle_filename)
from ..theme import (ACCENT_DEEP, BG_BOT, BG_TOP, BD, FluentSelect, ICON_EDITOR,
                     ICON_OK, ICON_WARN, IS_ANDROID, SUB, TEXT, bind_font, notify,
                     svg_pixmap)
from ..file_pick import pick_open, pick_save
from .part_a import PartAEditor
from .part_b import PartBEditor
from .part_c import PartCEditor


class EditorPage(QWidget):
    # 后台线程合成 TTS 时经信号把进度/完成转回主线程（QProgressDialog/QEventLoop 只能在主线程操作）
    signal_tts_progress = pyqtSignal(int, int, int)
    signal_tts_done = pyqtSignal()

    def __init__(self, main_window):
        super().__init__()
        self.main = main_window
        self.pkg = self.main.current_package
        self._tts_dlg = None
        self._tts_loop = None
        self.signal_tts_progress.connect(self._on_tts_progress)
        self.signal_tts_done.connect(self._on_tts_done)
        self.setup_ui()

    def setup_ui(self):
        self.setObjectName("editorRoot")
        self.setStyleSheet(
            f"#editorRoot {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f" stop:0 {BG_TOP}, stop:1 {BG_BOT}); }}")

        layout = QVBoxLayout(self)
        if IS_ANDROID:
            layout.setContentsMargins(10, 10, 10, 10)
            layout.setSpacing(8)
        else:
            layout.setContentsMargins(24, 20, 24, 18)
            layout.setSpacing(12)

        # ---------- 顶部信息卡 ----------
        bar = QFrame()
        bar.setObjectName("editorBar")
        bar.setStyleSheet(
            f"#editorBar {{ background:#FFFFFF; border:1px solid {BD}; border-radius:14px; }}")
        outer = QVBoxLayout(bar)
        if IS_ANDROID:
            outer.setContentsMargins(10, 10, 10, 10)
            outer.setSpacing(8)
        else:
            outer.setContentsMargins(18, 14, 18, 14)
            outer.setSpacing(10)

        title_row = QHBoxLayout()
        title_row.setSpacing(6 if IS_ANDROID else 10)
        ic = QLabel()
        if IS_ANDROID:
            ic.setFixedSize(28, 28)
            ic.setAlignment(Qt.AlignCenter)
            ic.setPixmap(svg_pixmap(ICON_EDITOR, ACCENT_DEEP, 18))
            ic.setStyleSheet("background:#E8F6FF; border-radius:14px;")
        else:
            ic.setFixedSize(34, 34)
            ic.setAlignment(Qt.AlignCenter)
            ic.setPixmap(svg_pixmap(ICON_EDITOR, ACCENT_DEEP, 24))
            ic.setStyleSheet("background:#E8F6FF; border-radius:17px;")
        title_row.addWidget(ic)
        t = QLabel("编辑模式")
        bind_font(t, 15 if IS_ANDROID else 16, medium=True)
        t.setStyleSheet(f"color:{TEXT};")
        title_row.addWidget(t)
        title_row.addStretch(1)
        btn_new = self._btn("新建", self.new_package)
        btn_open = self._btn("打开题目包" if not IS_ANDROID else "打开", self.open_package)
        btn_save = self._primary("保存", self.save_package)
        btn_back = self._btn("返回主页", lambda: self.main.go_to(self.main.home_page))
        if IS_ANDROID:
            # 手机：第一行只放图标+标题，四个操作按钮并排放下方一行
            outer.addLayout(title_row)
            btn_row = QHBoxLayout()
            btn_row.setSpacing(6)
            for _b in (btn_new, btn_open, btn_save, btn_back):
                btn_row.addWidget(_b)
            btn_row.addStretch(1)
            outer.addLayout(btn_row)
        else:
            title_row.addWidget(btn_new)
            title_row.addWidget(btn_open)
            title_row.addWidget(btn_save)
            title_row.addWidget(btn_back)
            outer.addLayout(title_row)

        self.name_edit = QLineEdit(self.pkg.meta.get("name", ""))
        self.name_edit.setPlaceholderText("题目包名称")
        self.name_edit.setMinimumWidth(180 if not IS_ANDROID else 0)
        self.author_edit = QLineEdit(self.pkg.meta.get("author", ""))
        self.author_edit.setPlaceholderText("题目作者（可选）")
        self.author_edit.setMinimumWidth(150 if not IS_ANDROID else 0)
        self.anonymous_check = QCheckBox("匿名")
        self.anonymous_check.setChecked(self.pkg.meta.get("anonymous", False))

        self.scheme_combo = FluentSelect(min_width=150 if not IS_ANDROID else 96)
        for key, sc in SCORE_SCHEMES.items():
            self.scheme_combo.addItem(sc["name"], key)
        _cur = str(self.pkg.meta.get("scheme", DEFAULT_SCHEME))
        for i, (key, _sc) in enumerate(SCORE_SCHEMES.items()):
            if key == _cur:
                self.scheme_combo.setCurrentIndex(i)
                break

        if IS_ANDROID:
            # 手机：名称 / 作者 / 分制 三行排布，输入框整行宽
            fields = QGridLayout()
            fields.setHorizontalSpacing(8)
            fields.setVerticalSpacing(6)
            for r, (text, widget) in enumerate((("名称", self.name_edit),
                                                ("作者", self.author_edit),
                                                ("分制", self.scheme_combo))):
                lb = QLabel(text)
                bind_font(lb, 12)
                lb.setStyleSheet(f"color:{SUB};")
                lb.setFixedWidth(34)
                fields.addWidget(lb, r, 0)
                if widget is self.author_edit:
                    ar = QHBoxLayout()
                    ar.setSpacing(8)
                    ar.addWidget(widget, 1)
                    ar.addWidget(self.anonymous_check)
                    fields.addLayout(ar, r, 1)
                else:
                    fields.addWidget(widget, r, 1)
            fields.setColumnStretch(1, 1)
            outer.addLayout(fields)
        else:
            fields = QHBoxLayout()
            fields.setSpacing(10)
            for text, widget in (("名称", self.name_edit), ("作者", self.author_edit),
                                 ("评分分制", self.scheme_combo)):
                lb = QLabel(text)
                bind_font(lb, 13)
                lb.setStyleSheet(f"color:{SUB};")
                fields.addWidget(lb)
                fields.addWidget(widget, 1 if widget is not self.scheme_combo else 0)
                if widget is self.author_edit:
                    fields.addWidget(self.anonymous_check)
            fields.addStretch(1)
            outer.addLayout(fields)
        layout.addWidget(bar)

        # ---------- 页签 ----------
        self.tabs = QTabWidget()
        self.partA_widget = PartAEditor(self.pkg)
        self.partB_widget = PartBEditor(self.pkg)
        self.partC_widget = PartCEditor(self.pkg)
        if IS_ANDROID:
            self.tabs.tabBar().setExpanding(True)
            self.tabs.addTab(self.partA_widget, "A 模仿朗读")
            self.tabs.addTab(self.partB_widget, "B 信息获取")
            self.tabs.addTab(self.partC_widget, "C 转述询问")
        else:
            self.tabs.addTab(self.partA_widget, "Part A 模仿朗读")
            self.tabs.addTab(self.partB_widget, "Part B 信息获取")
            self.tabs.addTab(self.partC_widget, "Part C 信息转述及询问")
        layout.addWidget(self.tabs, 1)

    def _btn(self, text, slot):
        b = QPushButton(text)
        b.setCursor(Qt.PointingHandCursor)
        b.setFixedHeight(32 if IS_ANDROID else 34)
        if IS_ANDROID:
            b.setMinimumWidth(0)
        bind_font(b, 12 if IS_ANDROID else 13)
        _pad = "0 8px" if IS_ANDROID else "0 16px"
        b.setStyleSheet(
            f"QPushButton {{ background:#FFFFFF; border:1px solid {BD};"
            f" border-radius:8px; padding:{_pad}; color:{SUB}; }}"
            f"QPushButton:hover {{ background:#F4F9FD; color:{TEXT}; }}")
        b.clicked.connect(slot)
        return b

    def _primary(self, text, slot):
        b = QPushButton(text)
        b.setCursor(Qt.PointingHandCursor)
        b.setFixedHeight(32 if IS_ANDROID else 34)
        if IS_ANDROID:
            b.setMinimumWidth(0)
        bind_font(b, 12 if IS_ANDROID else 13, medium=True)
        _pad = "0 10px" if IS_ANDROID else "0 18px"
        b.setStyleSheet(
            f"QPushButton {{ background:{ACCENT_DEEP}; border:none; border-radius:8px;"
            f" padding:{_pad}; color:#FFFFFF; font-weight:bold; }}"
            f"QPushButton:hover {{ background:#66CCFF; }}")
        b.clicked.connect(slot)
        return b

    def new_package(self):
        self.main.current_package = SoloPackage()
        self.pkg = self.main.current_package
        self.name_edit.setText("")
        self.author_edit.setText("")
        self.anonymous_check.setChecked(False)
        self.scheme_combo.setCurrentIndex(
            max(0, self.scheme_combo.findData(DEFAULT_SCHEME)))
        self.partA_widget.pkg = self.pkg
        self.partB_widget.set_package(self.pkg)
        self.partC_widget.set_package(self.pkg)
        self.partA_widget.refresh()
        self.partB_widget.refresh()
        self.partC_widget.refresh()

    def open_package(self):
        """打开题目包：.solo 与 .zip 本质都是 zip，统一按 zip 解析。"""
        if IS_ANDROID:
            path = pick_open(self, "打开题目包", [".solo", ".zip"])
        else:
            path, _ = QFileDialog.getOpenFileName(
                self, "打开题目包", "",
                "全部题目包 (*.solo *.zip);;SoloTalk 题目包 (*.solo);;ZIP 压缩包 (*.zip)")
        if path:
            try:
                with zipfile.ZipFile(path, 'r') as zf:
                    with zf.open('data.json') as f:
                        data = json.load(f)
                    temp_dir = tempfile.mkdtemp(prefix="solotalk_")
                    zf.extractall(temp_dir)
                    self.pkg.from_dict(data, base_dir=temp_dir)
                    self.pkg.meta['temp_dir'] = temp_dir
                self.name_edit.setText(self.pkg.meta.get("name", ""))
                self.author_edit.setText(self.pkg.meta.get("author", ""))
                self.anonymous_check.setChecked(self.pkg.meta.get("anonymous", False))
                _s = str(self.pkg.meta.get("scheme", DEFAULT_SCHEME))
                for i, key in enumerate(SCORE_SCHEMES.keys()):
                    if key == _s:
                        self.scheme_combo.setCurrentIndex(i)
                        break
                # 保证所有子编辑器都指向同一个（已载入数据的）题目包对象
                self.partA_widget.pkg = self.pkg
                self.partB_widget.set_package(self.pkg)
                self.partC_widget.set_package(self.pkg)
                self.partA_widget.refresh()
                self.partB_widget.refresh()
                self.partC_widget.refresh()
            except Exception as e:
                notify(self, "打开失败", f"无法打开题目包：{e}", icon=ICON_WARN)

    def save_package(self):
        """把界面内容写回 pkg 并打包（zip：data.json + 音频 + 内嵌 TTS 音频 + 思维导图）。

        TTS（电脑朗读）来源的题目在保存时自动把朗读音频打进题目包：已合成过的
        直接复用本地缓存，缺的现场合成；之后练习时直接播放包内音频，无需再次生成。
        支持 .solo 与 .zip 两种后缀：未写后缀时按所选类型补全，默认 .solo。
        """
        if IS_ANDROID:
            path = pick_save(self, "保存题目包",
                             (self.name_edit.text() or "题目包") + ".solo", ".solo")
            if not path:
                return
        else:
            path, selected = QFileDialog.getSaveFileName(
                self, "保存题目包", "",
                "SoloTalk 题目包 (*.solo);;ZIP 压缩包 (*.zip)")
            if not path:
                return
        if not os.path.splitext(path)[1]:
            path += ".zip" if "zip" in (selected or "").lower() else ".solo"
        self.pkg.meta["name"] = self.name_edit.text() or "Untitled"
        self.pkg.meta["author"] = ("匿名" if self.anonymous_check.isChecked()
                                   else self.author_edit.text())
        self.pkg.meta["anonymous"] = self.anonymous_check.isChecked()
        self.pkg.meta["scheme"] = self.scheme_combo.currentData() or DEFAULT_SCHEME
        self.partA_widget.save_to_pkg()
        self.partB_widget.save_to_pkg()
        self.partC_widget.save_to_pkg()

        tts_ok, tts_failed = 0, 0
        stage_dir = None
        try:
            # 1) 准备全部 TTS 朗读音频：缓存命中 / 复用已有随包音频，缺的后台合成
            slots = package_tts_slots(self.pkg)
            pending = pending_package_tts(slots)
            if pending:
                self._run_tts_generation(pending)
            tts_ok, tts_failed = finalize_package_tts(self.pkg, slots)

            # 2) 包内使用固定文件名 tts_<内容标识>.mp3；临时目录仅用于本次打包
            if tts_ok > 0:
                stage_dir = tempfile.mkdtemp(prefix="solotalk_pack_")
                for slot in slots:
                    src = slot.get("path")
                    if not src or not os.path.isfile(src):
                        continue
                    staged = os.path.join(stage_dir, tts_bundle_filename(
                        slot["text"], slot.get("dialogue", True)))
                    shutil.copyfile(src, staged)
                    set_package_tts_slot_path(self.pkg, slot["name"], staged)

            # 3) 写入 zip
            with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zf:
                zf.writestr('data.json', json.dumps(self.pkg.to_dict(), indent=2, ensure_ascii=False))

                def _add(p, bucket, seen):
                    if p and os.path.exists(p) and p not in seen:
                        seen.add(p)
                        bucket.append(p)

                audio_files, seen = [], set()
                _add(self.pkg.partA_audio_path, audio_files, seen)
                for seg in self.pkg.partB_secA:
                    _add(seg.get("audio_path"), audio_files, seen)
                _add(self.pkg.partB_secB.get("audio_path"), audio_files, seen)
                _add(self.pkg.partC_secA.get("audio_path"), audio_files, seen)
                for tp in package_tts_audio_paths(self.pkg):
                    _add(tp, audio_files, seen)
                for ap in audio_files:
                    zf.write(ap, os.path.basename(ap))
                mm = self.pkg.partC_secA.get("mindmap_image")
                if mm and os.path.exists(mm):
                    zf.write(mm, os.path.basename(mm))

            extra = []
            if tts_ok > 0:
                extra.append(f"已内嵌 {tts_ok} 段朗读音频")
            if tts_failed > 0:
                extra.append(f"{tts_failed} 段朗读音频生成失败（可能是网络问题），"
                             f"练习时会自动重新合成")
            notify(self, "保存成功", f"题目包已保存至：{path}",
                   informative="；".join(extra), icon=ICON_OK)
        except Exception as e:
            notify(self, "保存失败", str(e), icon=ICON_WARN)
        finally:
            if stage_dir:
                shutil.rmtree(stage_dir, ignore_errors=True)

    # ---------- 保存时生成 TTS 音频 ----------
    def _on_tts_progress(self, done, total, ok):
        dlg = self._tts_dlg
        if dlg is None:
            return
        try:
            total = max(1, int(total))
            dlg.setMaximum(total)
            dlg.setValue(max(0, min(int(done), total)))
            dlg.setLabelText(f"正在生成朗读音频… ({max(0, min(int(done), total))}/{total})")
        except Exception:
            pass

    def _on_tts_done(self):
        loop = self._tts_loop
        if loop is not None:
            loop.quit()

    def _run_tts_generation(self, items):
        """弹出进度框，后台并行合成缺失的朗读音频，全部完成（成功或失败）后返回。"""
        total = len(items)
        if total <= 0:
            return
        dlg = QProgressDialog(f"正在生成朗读音频… (0/{total})", "", 0, total, self)
        dlg.setWindowTitle("保存题目包")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setCancelButton(None)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)
        dlg.show()
        loop = QEventLoop(self)
        self._tts_dlg = dlg
        self._tts_loop = loop
        try:
            task = TtsPrefetchTask(
                items,
                on_progress=lambda d, t, k: self.signal_tts_progress.emit(d, t, k),
                on_done=lambda _t: self.signal_tts_done.emit())
            task.start()
            loop.exec_()
        finally:
            self._tts_dlg = None
            self._tts_loop = None
            try:
                dlg.close()
                dlg.deleteLater()
            except Exception:
                pass
