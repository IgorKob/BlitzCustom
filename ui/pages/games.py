"""Страница мини-игр: выбор игры плитками и отдельный экран для игры."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..minigames import Minesweeper, Snake
from ..widgets import GhostButton, draw_icon
from .base import Page


class GameChooserTile(QWidget):
    """Квадратная плитка выбора игры с нарисованной обложкой."""

    clicked = Signal(str)

    def __init__(self, key: str, title: str, subtitle: str, accent: QColor,
                 parent=None, cover: str = ""):
        super().__init__(parent)
        self.key = key
        self._cover = None
        if cover:
            from utils import assets_dir
            path = assets_dir() / "games" / cover
            if path.is_file():
                from PySide6.QtGui import QPixmap
                pixmap = QPixmap(str(path))
                if not pixmap.isNull():
                    self._cover = pixmap
        self.title = title
        self.subtitle = subtitle
        self.accent = accent
        self._hover = 0.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(220, 220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def enterEvent(self, event) -> None:
        self._hover = 1.0
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = 0.0
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
                event.position().toPoint()):
            self.clicked.emit(self.key)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        side = min(self.width(), self.height())
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)

        from ..widgets import rounded_path
        path = rounded_path(rect, 18)
        painter.fillPath(path, QColor(14, 9, 32, 200))

        # обложка: градиент + крупный символ игры
        art = QRectF(rect.x() + 14, rect.y() + 14, rect.width() - 28,
                     rect.height() * 0.58)
        art_path = rounded_path(art, 14)
        painter.save()
        painter.setClipPath(art_path)
        if self._cover is not None:
            scaled = self._cover.scaled(art.size().toSize(),
                                        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                        Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap(int(art.center().x() - scaled.width() / 2),
                               int(art.center().y() - scaled.height() / 2), scaled)
        gradient = QLinearGradient(art.topLeft(), art.bottomRight())
        gradient.setColorAt(0.0, QColor(self.accent.red(), self.accent.green(),
                                        self.accent.blue(), 120))
        gradient.setColorAt(1.0, QColor(14, 8, 30, 215))
        painter.fillPath(art_path, gradient)
        painter.restore()

        centre = art.center()
        icon_size = QRectF(centre.x() - 28, centre.y() - 28, 56, 56)
        draw_icon(painter, "grid" if self.key == "mines" else "play", icon_size,
                  QColor(255, 255, 255, 220), 2.4)

        painter.setPen(QColor(0, 0, 0, 0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, int(40 + 80 * self._hover)), 1.2))
        painter.drawPath(path)

        painter.setPen(QColor(237, 233, 254))
        painter.setFont(theme.font(12, QFont.Weight.DemiBold))
        painter.drawText(QRectF(rect.x() + 16, art.bottom() + 8, rect.width() - 32, 24),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         self.title)
        painter.setPen(QColor(169, 163, 201))
        painter.setFont(theme.font(8))
        painter.drawText(QRectF(rect.x() + 16, art.bottom() + 32, rect.width() - 32, 20),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         self.subtitle)
        painter.end()


class GameView(QWidget):
    """Экран одной игры: назад, поле, заново и пауза."""

    back = Signal()

    def __init__(self, title: str, game, parent=None):
        super().__init__(parent)
        self.game = game
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(10)
        self.back_button = GhostButton("Назад", self, icon="back", height=36)
        self.back_button.clicked.connect(self._on_back)
        header.addWidget(self.back_button)

        caption = QLabel(title, self)
        caption.setFont(theme.font(11, QFont.Weight.DemiBold))
        caption.setStyleSheet(f"color: {theme.C_TEXT};")
        header.addWidget(caption)
        header.addStretch(1)
        layout.addLayout(header)

        layout.addWidget(game, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.restart_button = GhostButton("Заново", self, icon="refresh", height=36)
        self.restart_button.clicked.connect(self._restart)
        footer.addWidget(self.restart_button)
        self.pause_button = GhostButton("Пауза", self, icon="pause", height=36)
        self.pause_button.clicked.connect(self._toggle_pause)
        footer.addWidget(self.pause_button)
        footer.addStretch(1)
        layout.addLayout(footer)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.game.installEventFilter(self)

    def keyPressEvent(self, event) -> None:
        """Запасной путь: клавиши ловим прямо на экране игры."""
        if isinstance(self.game, Snake) and self.game.running:
            self.game.keyPressEvent(event)
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if (event.type() == QEvent.Type.KeyPress and self.game.running
                and isinstance(self.game, Snake)):
            self.game.keyPressEvent(event)
            return True
        return super().eventFilter(watched, event)

    def open(self) -> None:
        self.game.start()
        self.pause_button.setText("Пауза")
        self.game.setFocus()

    def close_game(self) -> None:
        self.game.stop()
        self.game._paused = False

    def _on_back(self) -> None:
        self.close_game()
        self.back.emit()

    def _restart(self) -> None:
        self.game.restart()
        self.game._paused = False
        self.pause_button.setText("Пауза")
        self.game.setFocus()

    def _toggle_pause(self) -> None:
        if self.game.paused:
            self.game.resume()
            self.pause_button.setText("Пауза")
            self.game.setFocus()
        else:
            self.game.pause()
            self.pause_button.setText("Продолжить")


class GamesPage(Page):
    """Сетка мини-игр и переход на экран выбранной игры."""

    def __init__(self, controller, window):
        super().__init__(controller, window, title="Мини-игры",
                         subtitle="Небольшая пауза между делом")

        self.stack = QStackedWidget(self)
        self.stack.setStyleSheet("background: transparent;")
        self.add(self.stack)

        chooser = QWidget()
        chooser.setStyleSheet("background: transparent;")
        grid = QGridLayout(chooser)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(16)

        self.mines_tile = GameChooserTile(
            "mines", "Сапёр 9×9", "10 мин · таймер 59 секунд",
            QColor(168, 85, 247), chooser, cover="mines.webp")
        self.snake_tile = GameChooserTile(
            "snake", "Змейка", "Счёт · стены · скорость",
            QColor(45, 212, 191), chooser, cover="snake.webp")
        grid.addWidget(self.mines_tile, 0, 0)
        grid.addWidget(self.snake_tile, 0, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(1, 1)
        self.stack.addWidget(chooser)

        self.mines_view = GameView("Сапёр 9×9", Minesweeper(self), self)
        self.snake_view = GameView("Змейка", Snake(self), self)
        for view in (self.mines_view, self.snake_view):
            view.back.connect(self._show_chooser)
            self.stack.addWidget(view)

        self.mines_tile.clicked.connect(lambda _k: self._open_view(self.mines_view))
        self.snake_tile.clicked.connect(lambda _k: self._open_view(self.snake_view))

    def _open_view(self, view: GameView) -> None:
        # одновременно работает только одна игра
        for other in (self.mines_view, self.snake_view):
            if other is not view:
                other.close_game()
        self.stack.setCurrentWidget(view)
        view.open()
        try:
            from ..sounds import play as _play_sound
            _play_sound("pick")
        except Exception:
            pass

    def _show_chooser(self) -> None:
        self.stack.setCurrentIndex(0)

    def on_show(self) -> None:
        super().on_show()
        self.stack.setCurrentIndex(0)
