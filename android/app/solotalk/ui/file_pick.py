# -*- coding: utf-8 -*-
"""Android 文件选择替代：系统没有桌面式文件对话框，这里用应用内列表选择。

- pick_package(parent)：选择题目包（内置示例题目包 resources/packages + 用户目录 solotalk_data/packages）
- pick_open(parent, title, patterns)：编辑模式里选素材（题目包 / 音频 / 图片）
- pick_save(parent, title, default_name, suffix)：保存题目包到 solotalk_data/export/<文件名>
桌面版（非 Android）不走这里，仍然用 QFileDialog。
"""

import glob
import os
import zipfile

from PyQt5.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QPushButton, QVBoxLayout)
from PyQt5.QtCore import Qt, QSize

from ..paths import BASE_DIR, RESOURCES_DIR
from .theme import (ACCENT, ACCENT_DEEP, ACCENT_SOFT, BD, BG_BOT, BG_TOP, CARD,
                    IS_ANDROID, SUB, TEXT, FluentMessageDialog, bind_font)


def _export_dir():
    d = os.path.join(BASE_DIR, "export")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def _user_pkg_dir():
    d = os.path.join(BASE_DIR, "packages")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def builtin_packages():
    out = []
    for base in (os.path.join(RESOURCES_DIR, "packages"), _user_pkg_dir(),
                 os.path.join(BASE_DIR, "import")):
        try:
            for p in sorted(glob.glob(os.path.join(base, "*.solo")) +
                            glob.glob(os.path.join(base, "*.zip"))):
                if p not in out:
                    out.append(p)
        except Exception:
            pass
    return out


def _pkg_title(path):
    """从 .solo 里读题目名称与模式分类，读不到就退回文件名。"""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            import json
            with zf.open("data.json") as f:
                data = json.load(f)
        name = str(data.get("name") or os.path.basename(path))
        n_a = 1 if (data.get("partA") or {}).get("hidden_text") or data.get("partA") else 0
        n_b = len(((data.get("partB_secA") or {}).get("questions") or [])) if isinstance(data.get("partB_secA"), dict) else 0
        return name
    except Exception:
        return os.path.splitext(os.path.basename(path))[0]


class _PickDialog(QDialog):
    def __init__(self, parent, title, hint="", with_name=False, default_name=""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.chosen = None
        self.setMinimumWidth(300)
        self.resize(340, 560)
        self.setObjectName("pickRoot")
        self.setStyleSheet(
            f"#pickRoot {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f" stop:0 {BG_TOP}, stop:1 {BG_BOT}); }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 16, 16, 14)
        v.setSpacing(10)
        t = QLabel(title)
        bind_font(t, 16, medium=True)
        t.setStyleSheet(f"color:{TEXT}; background:transparent;")
        v.addWidget(t)
        if hint:
            h = QLabel(hint)
            h.setWordWrap(True)
            bind_font(h, 12)
            h.setStyleSheet(f"color:{SUB}; background:transparent;")
            v.addWidget(h)
        self.list = QListWidget()
        self.list.setObjectName("pickList")
        self.list.setStyleSheet(
            f"#pickList {{ background:{CARD}; border:1px solid {BD}; border-radius:10px;"
            f" outline:none; }}"
            f"#pickList::item {{ height:46px; padding:0 10px; color:{TEXT}; font-size:14px;"
            f" border-bottom:1px solid #EEF3F7; }}"
            f"#pickList::item:selected {{ background:{ACCENT_SOFT}; color:{ACCENT_DEEP}; }}")
        self.list.itemDoubleClicked.connect(lambda _it: self._ok())
        v.addWidget(self.list, 1)
        self.name_edit = None
        if with_name:
            self.name_edit = QLineEdit(default_name)
            self.name_edit.setPlaceholderText("文件名（不含后缀）")
            self.name_edit.setStyleSheet(
                f"QLineEdit {{ background:#FFFFFF; border:1px solid {BD}; border-radius:8px;"
                f" padding:8px 10px; color:{TEXT}; font-size:14px; }}")
            v.addWidget(self.name_edit)
        foot = QHBoxLayout()
        foot.addStretch(1)
        btn_cancel = QPushButton("取消")
        btn_ok = QPushButton("确定")
        for b in (btn_cancel, btn_ok):
            b.setFixedHeight(36)
            b.setMinimumWidth(84)
            b.setCursor(Qt.PointingHandCursor)
            bind_font(b, 13, medium=(b is btn_ok))
        btn_cancel.setStyleSheet(
            f"QPushButton {{ background:#FFFFFF; border:1px solid {BD}; border-radius:9px;"
            f" color:{SUB}; }}")
        btn_ok.setStyleSheet(
            f"QPushButton {{ background:{ACCENT}; border:none; border-radius:9px;"
            f" color:#FFFFFF; font-weight:bold; }}")
        btn_cancel.clicked.connect(self.reject)
        btn_ok.clicked.connect(self._ok)
        foot.addWidget(btn_cancel)
        foot.addWidget(btn_ok)
        v.addLayout(foot)

    def add_item(self, text, data, sub=""):
        it = QListWidgetItem(text if not sub else "%s\n%s" % (text, sub))
        it.setData(Qt.UserRole, data)
        it.setSizeHint(QSize(0, 46 if not sub else 58))
        self.list.addItem(it)

    def _ok(self):
        if self.name_edit is not None and self.list.currentItem() is None:
            name = self.name_edit.text().strip()
            if name:
                self.chosen = name
                self.accept()
            return
        it = self.list.currentItem()
        if it is not None:
            self.chosen = it.data(Qt.UserRole)
            self.accept()


if not IS_ANDROID:
    def pick_package(parent):
        path, _ = QFileDialog.getOpenFileName(
            parent, "选择题目包", "",
            "全部题目包 (*.solo *.zip);;SoloTalk 题目包 (*.solo);;ZIP 压缩包 (*.zip)")
        return path or None

    def pick_open(parent, title, patterns):
        flt = " ".join("*%s" % p for p in patterns)
        path, _ = QFileDialog.getOpenFileName(parent, title, "", "文件 (%s)" % flt)
        return path or None

    def pick_save(parent, title, default_name, suffix):
        path, _ = QFileDialog.getSaveFileName(parent, title, default_name)
        return path or None
else:
    def pick_package(parent):
        dlg = _PickDialog(parent, "选择题目包",
                          "内置示例题目包 + 用户目录（solotalk_data/packages、solotalk_data/import）里的 .solo / .zip。")
        for p in builtin_packages():
            sub = "内置示例" if os.path.join(RESOURCES_DIR, "packages") in p else "用户目录"
            dlg.add_item(_pkg_title(p), p, sub + " · " + os.path.basename(p))
        if dlg.list.count() == 0:
            FluentMessageDialog(
                parent, "没有题目包",
                "没有找到可用的题目包。",
                informative="可把 .solo 文件放到应用数据目录的 packages 或 import 文件夹，或在「编辑模式」新建后保存到 export 文件夹。",
                buttons=(("知道了", "primary", "ok"),)).exec_()
            return None
        if dlg.exec_() != QDialog.Accepted:
            return None
        return dlg.chosen

    def pick_open(parent, title, patterns):
        cand_dirs = [os.path.join(RESOURCES_DIR, "packages"), _export_dir(), _user_pkg_dir(),
                     os.path.join(BASE_DIR, "import"), os.path.join(BASE_DIR, "media")]
        dlg = _PickDialog(parent, title,
                          "可选目录：%s" % "；".join(os.path.basename(d) for d in cand_dirs))
        for d in cand_dirs:
            try:
                for fn in sorted(os.listdir(d)):
                    fp = os.path.join(d, fn)
                    if not os.path.isfile(fp):
                        continue
                    if any(fn.lower().endswith(ext.lower()) for ext in patterns):
                        dlg.add_item(fn, fp, os.path.basename(d))
            except Exception:
                pass
        if dlg.list.count() == 0:
            FluentMessageDialog(
                parent, "没有可用文件",
                "所选类型的文件不存在。",
                informative="可把素材放到应用数据目录的 media 子目录：\n%s" % os.path.join(BASE_DIR, "media"),
                buttons=(("知道了", "primary", "ok"),)).exec_()
            return None
        if dlg.exec_() != QDialog.Accepted:
            return None
        return dlg.chosen

    def pick_save(parent, title, default_name, suffix):
        d = _export_dir()
        stem = default_name or "题目包"
        dlg = _PickDialog(parent, title,
                          "保存到：%s（应用数据目录，可在文件管理器/电脑 adb 中取用）" % d,
                          with_name=True, default_name=stem)
        if dlg.exec_() != QDialog.Accepted or not dlg.chosen:
            return None
        name = dlg.chosen
        if not name.lower().endswith((".solo", ".zip")):
            name += suffix
        return os.path.join(d, name)
