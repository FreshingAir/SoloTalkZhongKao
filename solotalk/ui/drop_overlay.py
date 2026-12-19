# -*- coding: utf-8 -*-
"""拖入题目包（.solo / .zip）时盖满主窗口的「松手即可添加」回应层。

纯视觉层：WA_TransparentForMouseEvents 让它不参与命中测试，拖放事件仍落到 MainWindow。
"""

from PyQt5.QtWidgets import QWidget
from PyQt5.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve, QRectF, pyqtProperty
from PyQt5.QtGui import QPainter, QColor, QPen

from .theme import ACCENT, ACCENT_DEEP, ACCENT_SOFT, SUB, TEXT, svg_pixmap, ui_font

_ICON_DOWNLOAD = ["M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4",
                  "M7 10l5 5 5-5", "M12 15V3"]
_ICON_WARN = ["M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3"
              "L13.71 3.86a2 2 0 0 0-3.42 0z",
              "M12 9v4", "M12 17h.01"]


class DropHintOverlay(QWidget):
    """拖入题目包时的蒙层提示（磨砂快照 + 流动虚线 + 呼吸圆底 + 标题说明）。"""

    _PAD = 14
    _DASH_ON, _DASH_OFF = 7, 6
    _RING = 84

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._alpha = 0.0
        self._phase = 0.0
        self._valid = True
        self._title = ""
        self._sub = ""
        self._snap = None
        self._icon_ok = None
        self._icon_bad = None
        self._anim = QPropertyAnimation(self, b"alpha", self)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.finished.connect(self._on_fade_done)
        self._march = QTimer(self)
        self._march.setInterval(50)
        self._march.timeout.connect(self._tick)
        self.hide()

    def _get_alpha(self):
        return self._alpha

    def _set_alpha(self, value):
        self._alpha = max(0.0, min(1.0, float(value)))
        self.update()

    alpha = pyqtProperty(float, _get_alpha, _set_alpha)

    def _tick(self):
        self._phase += 2.0
        self.update()

    def _fade_to(self, target):
        target = 1.0 if target >= 0.5 else 0.0
        if abs(self._alpha - target) < 0.01:
            if target <= 0.0 and self.isVisible():
                self._march.stop()
                self.hide()
            return
        self._anim.stop()
        self._anim.setStartValue(self._alpha)
        self._anim.setEndValue(target)
        self._anim.setDuration(190 if target > self._alpha else 130)
        self._anim.start()

    def _on_fade_done(self):
        if self._alpha <= 0.001:
            self._march.stop()
            self.hide()

    def show_hint(self, valid, title, sub):
        self._valid = bool(valid)
        self._title = title
        self._sub = sub
        par = self.parentWidget()
        if not self.isVisible():
            try:
                self._snap = par.grab() if par is not None else None
            except Exception:
                self._snap = None
            if par is not None:
                self.setGeometry(par.rect())
            self.raise_()
            self.show()
        if not self._march.isActive():
            self._march.start()
        self._fade_to(1.0)

    def hide_hint(self):
        if self.isVisible():
            self._fade_to(0.0)

    def _icon(self, valid):
        attr = "_icon_ok" if valid else "_icon_bad"
        pm = getattr(self, attr)
        if pm is None:
            pm = svg_pixmap(_ICON_DOWNLOAD if valid else _ICON_WARN,
                            ACCENT_DEEP if valid else "#8B98A6", 38)
            setattr(self, attr, pm)
        return pm

    def paintEvent(self, event):
        a = self._alpha
        if a <= 0.001:
            return
        r = self.rect()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setOpacity(a)
        try:
            if self._snap is not None and not self._snap.isNull():
                p.drawPixmap(r, self._snap)
                p.fillRect(r, QColor(246, 250, 254, 233))
            else:
                p.fillRect(r, QColor(246, 250, 254, 252))

            pen = QPen(QColor(ACCENT_DEEP if self._valid else "#A3AFBB"), 2)
            pen.setDashPattern([self._DASH_ON, self._DASH_OFF])
            pen.setDashOffset(-(self._phase % (self._DASH_ON + self._DASH_OFF)))
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(
                QRectF(r).adjusted(self._PAD, self._PAD, -self._PAD, -self._PAD), 16, 16)

            rise = (1.0 - a) * 10.0
            cx = r.center().x()
            cy = r.center().y() - 12 + rise
            tri = (self._phase % 34.0) / 34.0
            pulse = 1.0 - abs(2.0 * tri - 1.0)
            d = float(self._RING)
            ring = QRectF(cx - d / 2, cy - d / 2, d, d)
            halo = QColor(ACCENT if self._valid else "#C6D0D9")
            halo.setAlpha(int(58 * (1.0 - pulse)))
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            pad = 6 + 10 * pulse
            p.drawEllipse(ring.adjusted(-pad, -pad, pad, pad))
            p.setBrush(QColor(ACCENT_SOFT if self._valid else "#F0F3F6"))
            p.drawEllipse(ring)
            ipm = self._icon(self._valid)
            if ipm is not None and not ipm.isNull():
                p.drawPixmap(int(round(cx - 19)), int(round(cy - 19)), ipm)

            top = ring.bottom() + 22
            p.setFont(ui_font(19, medium=True))
            p.setPen(QColor(TEXT))
            p.drawText(QRectF(r.left() + 36, top, r.width() - 72, 30),
                       Qt.AlignHCenter | Qt.AlignVCenter, self._title)
            p.setFont(ui_font(13))
            p.setPen(QColor(SUB))
            p.drawText(QRectF(r.left() + 36, top + 34, r.width() - 72, 62),
                       Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, self._sub)
        finally:
            p.end()
