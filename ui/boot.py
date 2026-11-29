"""Загрузочный экран: показывается до основного окна.

Пока он виден, приложение читает настройки, находит игру и заранее
прорисовывает страницы — чтобы после запуска переключение вкладок было
плавным.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, Qt, QTimer, Property
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget

import utils


class BootScreen(QWidget):
    """Полноэкранная заставка с прогрессом загрузки."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setWindowTitle("BlitzCustom")

        self._progress = 0.0
        self._target = 0.0
        self._dots = 0
        self._status = "Загрузка ресурсов"
        self._art = self._load_art()
        self._art_scaled: QPixmap | None = None
        self._art_for = None

        self._tick = QTimer(self)
        self._tick.setInterval(60)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start()

    # ------------------------------------------------------------------
    def _load_art(self) -> QPixmap:
        base = utils.assets_dir()
        for name in ("boot.webp", "boot.png", "splash.webp", "hero.webp", "hero.png"):
            path = base / name
            if path.is_file():
                pixmap = QPixmap(str(path))
                if not pixmap.isNull():
                    return pixmap
        return QPixmap()

    def _background(self) -> QPixmap | None:
        if self._art.isNull():
            return None
        if self._art_scaled is None or self._art_for != self.size():
            self._art_scaled = self._art.scaled(
                self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation)
            self._art_for = self.size()
        return self._art_scaled

    # ------------------------------------------------------------------
    def _get_progress(self) -> float:
        return self._progress

    def _set_progress(self, value: float) -> None:
        self._progress = value
        self.update()

    progress = Property(float, _get_progress, _set_progress)

    def _on_tick(self) -> None:
        self._dots = (self._dots + 1) % 4
        if abs(self._progress - self._target) > 0.4:
            self._progress += (self._target - self._progress) * 0.18
        self.update()

    def set_progress(self, value: int, text: str | None = None) -> None:
        self._target = max(0.0, min(100.0, float(value)))
        if text:
            self._status = text
        QApplication.processEvents()

    # ------------------------------------------------------------------
    def show_centered(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.setGeometry(area)
        self.show()
        self.raise_()
        QApplication.processEvents()

    def finish(self) -> None:
        """Плавно убирает заставку."""
        self._tick.stop()
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(320)
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.finished.connect(self.close)
        self._fade.start()

    # ------------------------------------------------------------------
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        rect = QRectF(self.rect())

        # арт на весь экран
        painter.fillRect(rect, QColor(6, 3, 16))
        art = self._background()
        if art is not None:
            painter.setOpacity(1.0)
            painter.drawPixmap(int((rect.width() - art.width()) / 2),
                               int((rect.height() - art.height()) / 2), art)
            painter.setOpacity(1.0)

        # затемнение и фиолетовая дымка
        shade = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        shade.setColorAt(0.0, QColor(8, 4, 20, 40))
        shade.setColorAt(0.45, QColor(10, 5, 26, 120))
        shade.setColorAt(1.0, QColor(7, 3, 18, 200))
        painter.fillRect(rect, shade)

        # мягкая подложка под блок с логотипом и прогрессом
        halo = QRadialGradient(rect.center().x(), rect.center().y(),
                               rect.width() * 0.34)
        halo.setColorAt(0.0, QColor(8, 4, 22, 170))
        halo.setColorAt(1.0, QColor(8, 4, 22, 0))
        painter.fillRect(rect, halo)

        glow = QRadialGradient(rect.center().x(), rect.center().y() * 1.1,
                               rect.width() * 0.55)
        glow.setColorAt(0.0, QColor(139, 92, 246, 80))
        glow.setColorAt(1.0, QColor(139, 92, 246, 0))
        painter.fillRect(rect, glow)

        center_x = rect.center().x()
        center_y = rect.center().y()

        # логотип
        title_font = QFont(utils.font_family() if hasattr(utils, "font_family") else "Segoe UI",
                           64, QFont.Weight.DemiBold)
        title_font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 99)
        title_rect = QRectF(0, center_y - 150, rect.width(), 90)
        painter.setFont(title_font)
        for offset, alpha in ((6, 26), (3, 40)):
            painter.setPen(QColor(168, 85, 247, alpha))
            painter.drawText(title_rect.translated(0, offset),
                             int(Qt.AlignmentFlag.AlignCenter), "BlitzCustom")
        gradient = QLinearGradient(title_rect.topLeft(), title_rect.bottomRight())
        gradient.setColorAt(0.0, QColor(255, 255, 255))
        gradient.setColorAt(0.5, QColor(233, 224, 255))
        gradient.setColorAt(1.0, QColor(196, 181, 253))
        text_path = _text_path(painter, title_rect, "BlitzCustom", title_font)
        painter.fillPath(text_path, gradient)
        painter.setPen(QPen(QColor(196, 181, 253, 120), 1.0))
        painter.drawPath(text_path)

        # подпись
        sub_font = QFont()
        sub_font.setPointSizeF(19)
        sub_font.setItalic(True)
        painter.setFont(sub_font)
        painter.setPen(QColor(224, 214, 255, 235))
        painter.drawText(QRectF(0, center_y - 56, rect.width(), 40),
                         int(Qt.AlignmentFlag.AlignCenter), "Приятной игры, бака!")

        painter.setFont(QFont("Segoe UI", 9))
        painter.setPen(QColor(190, 182, 216, 180))
        painter.drawText(QRectF(0, center_y + 66, rect.width(), 20),
                         int(Qt.AlignmentFlag.AlignCenter),
                         f"BlitzCustom v{utils.APP_VERSION}")

        # полоса загрузки
        bar_width = min(560.0, rect.width() * 0.42)
        bar = QRectF(center_x - bar_width / 2, center_y + 10, bar_width, 10)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 28))
        painter.drawRoundedRect(bar, 5, 5)
        fill_width = bar_width * max(0.0, min(1.0, self._progress / 100.0))
        if fill_width > 0.5:
            fill = QRectF(bar.x(), bar.y(), max(10.0, fill_width), bar.height())
            grad = QLinearGradient(fill.topLeft(), fill.topRight())
            grad.setColorAt(0.0, QColor(147, 51, 234))
            grad.setColorAt(1.0, QColor(192, 132, 252))
            painter.setBrush(grad)
            painter.drawRoundedRect(fill, 5, 5)
            painter.setBrush(QColor(216, 180, 254, 200))
            painter.drawEllipse(QRectF(fill.right() - 5, fill.center().y() - 5, 10, 10))

        # статус со спиннером
        painter.setFont(QFont("Segoe UI", 10))
        painter.setPen(QColor(202, 196, 226, 210))
        dots = "." * self._dots
        text = f"{self._status}{dots}"
        metrics = painter.fontMetrics()
        text_width = metrics.horizontalAdvance(text)
        painter.drawText(QRectF(0, bar.bottom() + 16, rect.width(), 24),
                         int(Qt.AlignmentFlag.AlignCenter), text)
        self._paint_spinner(painter, center_x - text_width / 2 - 14,
                            bar.bottom() + 28)

        painter.end()

    def _paint_spinner(self, painter: QPainter, cx: float, cy: float) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(167, 139, 250, 220), 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        angle = (self._dots * 90) % 360
        rect = QRectF(cx - 7, cy - 7, 14, 14)
        painter.drawArc(rect, int(angle * 16), int(200 * 16))
        painter.restore()


def _text_path(painter: QPainter, rect: QRectF, text: str, font: QFont):
    """Контур текста для градиентной заливки."""
    from PySide6.QtGui import QFontMetricsF, QPainterPath

    metrics = QFontMetricsF(font)
    width = metrics.horizontalAdvance(text)
    x = rect.center().x() - width / 2
    baseline = rect.center().y() + metrics.capHeight() / 2
    path = QPainterPath()
    path.addText(x, baseline, font, text)
    return path
