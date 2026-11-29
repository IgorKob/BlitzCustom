"""Страница мини-игр: выбор плитками и отдельный экран с игрой слева."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QLinearGradient, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..minigames import Minesweeper, Snake
from ..widgets import GhostButton, NoWheelSlider, draw_icon, rounded_path
from .base import Page


class GameChooserTile(QWidget):
    """Большая квадратная плитка выбора игры со стеклянной рамкой."""

    clicked = Signal(str)

    def __init__(self, key: str, title: str, subtitle: str, accent: QColor,
                 parent=None, cover: str = ""):
        super().__init__(parent)
        self.key = key
        self.title = title
        self.subtitle = subtitle
        self.accent = accent
        self._hover = 0.0
        self._cover: QPixmap | None = None
        if cover:
            from utils import assets_dir
            path = assets_dir() / "games" / cover
            if path.is_file():
                pixmap = QPixmap(str(path))
                if not pixmap.isNull():
                    self._cover = pixmap
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(340, 340)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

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
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        path = rounded_path(rect, 20)

        # стеклянная подложка
        painter.fillPath(path, QColor(14, 9, 32, 205))

        # обложка на всю плитку с мягким затемнением снизу
        painter.save()
        painter.setClipPath(path)
        if self._cover is not None:
            scaled = self._cover.scaled(rect.size().toSize(),
                                        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                        Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap(int(rect.center().x() - scaled.width() / 2),
                               int(rect.center().y() - scaled.height() / 2), scaled)
        shade = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        shade.setColorAt(0.0, QColor(10, 6, 24, 40))
        shade.setColorAt(0.55, QColor(10, 6, 24, 130))
        shade.setColorAt(1.0, QColor(10, 6, 24, 225))
        painter.fillRect(rect, shade)
        painter.restore()

        # преломление по кромке: светлая линия сверху, цветная по бокам
        edge = QLinearGradient(rect.topLeft(), rect.topRight())
        edge.setColorAt(0.0, QColor(255, 255, 255, 0))
        edge.setColorAt(0.5, QColor(255, 255, 255, int(120 + 70 * self._hover)))
        edge.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(QPen(edge, 1.4))
        painter.drawLine(rect.topLeft() + QRectF(0, 1, 0, 0).topLeft(),
                         rect.topRight())
        frame = QLinearGradient(rect.topLeft(), rect.bottomRight())
        frame.setColorAt(0.0, QColor(self.accent.red(), self.accent.green(),
                                     self.accent.blue(), int(120 + 80 * self._hover)))
        frame.setColorAt(1.0, QColor(148, 120, 255, int(50 + 60 * self._hover)))
        painter.setPen(QPen(frame, 1.4))
        painter.drawPath(path)

        painter.setPen(QColor(242, 238, 255))
        painter.setFont(theme.font(13, QFont.Weight.DemiBold))
        painter.drawText(QRectF(rect.x() + 18, rect.bottom() - 62, rect.width() - 36, 28),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         self.title)
        painter.setPen(QColor(206, 198, 235))
        painter.setFont(theme.font(9))
        painter.drawText(QRectF(rect.x() + 18, rect.bottom() - 34, rect.width() - 36, 22),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         self.subtitle)
        painter.end()


class ControlPanel(QWidget):
    """Панель управления игрой справа от поля."""

    def __init__(self, game, parent=None):
        super().__init__(parent)
        self.game = game
        self.setFixedWidth(280)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 4, 4, 4)
        layout.setSpacing(10)

        self.walls = None
        self.obstacles = None
        self.density = None
        self.speed = None
        self.density_label = None
        self.speed_label = None

        if isinstance(game, Snake):
            self.walls = QCheckBox("Стены (со смертью об край)", self)
            self.walls.toggled.connect(self._toggle_walls)
            layout.addWidget(self.walls)

            self.obstacles = QCheckBox("Препятствия", self)
            self.obstacles.toggled.connect(self._toggle_obstacles)
            layout.addWidget(self.obstacles)

            self.density_label = QLabel("Плотность: 3", self)
            layout.addWidget(self.density_label)
            self.density = NoWheelSlider(Qt.Orientation.Horizontal, self)
            self.density.setRange(0, 10)
            self.density.setValue(3)
            self.density.valueChanged.connect(self._change_density)
            layout.addWidget(self.density)

            self.speed_label = QLabel("Скорость: 1.0×", self)
            layout.addWidget(self.speed_label)
            self.speed = NoWheelSlider(Qt.Orientation.Horizontal, self)
            self.speed.setRange(1, 50)
            self.speed.setValue(10)
            self.speed.valueChanged.connect(self._change_speed)
            layout.addWidget(self.speed)

            hint = QLabel("WASD или стрелки — поворот", self)
        else:
            hint = QLabel("Левый клик открывает клетку,\nправый ставит флажок", self)
            self.walls = None

        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
        layout.addWidget(hint)
        layout.addStretch(1)

    # ------------------------------------------------------------ события
    def _toggle_walls(self, checked: bool) -> None:
        self.game.walls = bool(checked)

    def _toggle_obstacles(self, checked: bool) -> None:
        self.game.obstacles_on = bool(checked)
        if self.game.running:
            self.game.restart()

    def _change_density(self, value: int) -> None:
        self.game.obstacle_density = int(value)
        self.density_label.setText(f"Плотность: {value}")

    def _change_speed(self, value: int) -> None:
        speed = value / 10
        self.game.set_speed(speed)
        if self.speed_label is not None:
            self.speed_label.setText(f"Скорость: {speed:.1f}×")

    def _toggle_reveal(self, checked: bool) -> None:
        self.game.reveal_all = bool(checked)
        self.game.update()


class GameScreen(QWidget):
    """Экран игры: поле слева, управление справа, кнопки под полем."""

    back = Signal()

    def __init__(self, title: str, game, parent=None):
        super().__init__(parent)
        self.game = game
        self._shortcuts: list[QShortcut] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        self.back_button = GhostButton("Назад", self, icon="back", height=36)
        self.back_button.clicked.connect(self._on_back)
        header.addWidget(self.back_button)
        caption = QLabel(title, self)
        caption.setFont(theme.font(11, QFont.Weight.DemiBold))
        caption.setStyleSheet(f"color: {theme.C_TEXT};")
        header.addWidget(caption)
        header.addStretch(1)
        layout.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(14)
        game.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        body.addWidget(game, 1)
        self.panel = ControlPanel(game, self)
        body.addWidget(self.panel, 0)
        body.setAlignment(self.panel, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(body, 1)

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
        game.installEventFilter(self)
        if isinstance(game, Snake):
            self._install_shortcuts()

    def _install_shortcuts(self) -> None:
        bindings = {
            "W": (-1, 0), "A": (0, -1), "S": (1, 0), "D": (0, 1),
            "Up": (-1, 0), "Left": (0, -1), "Down": (1, 0), "Right": (0, 1),
        }
        for key, move in bindings.items():
            shortcut = QShortcut(QKeySequence(key), self)
            # WidgetWithChildrenShortcut: клавиши работают только пока экран игры
            # на виду, а не во всём приложении (иначе WASD «съедали» ввод в поиске)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.setEnabled(False)
            shortcut.activated.connect(lambda mv=move: self._send(mv))
            self._shortcuts.append(shortcut)

    def _set_shortcuts_enabled(self, enabled: bool) -> None:
        for shortcut in self._shortcuts:
            shortcut.setEnabled(enabled)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._set_shortcuts_enabled(True)

    def hideEvent(self, event) -> None:
        self._set_shortcuts_enabled(False)
        if self.game.running:
            self.close_game()
        super().hideEvent(event)

    def _send(self, move) -> None:
        if (self.game.running and not self.game.paused
                and isinstance(self.game, Snake)):
            self.game.move(move)

    def keyPressEvent(self, event) -> None:
        if (isinstance(self.game, Snake) and self.game.running
                and not self.game.paused):
            self.game.keyPressEvent(event)
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if (event.type() == QEvent.Type.KeyPress and self.game.running
                and not self.game.paused and isinstance(self.game, Snake)):
            self.game.keyPressEvent(event)
            return True
        return super().eventFilter(watched, event)

    # ------------------------------------------------------------ действия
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
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Expanding)
        self.add(self.stack, animate=False)
        self.body.setStretchFactor(self.stack, 1)

        chooser = QWidget()
        chooser.setStyleSheet("background: transparent;")
        grid = QGridLayout(chooser)
        grid.setContentsMargins(0, 10, 0, 0)
        grid.setSpacing(22)
        grid.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)

        self.mines_tile = GameChooserTile(
            "mines", "Сапёр 9×9", "10 мин · таймер 59 секунд",
            QColor(168, 85, 247), chooser, cover="mines.webp")
        self.snake_tile = GameChooserTile(
            "snake", "Змейка", "Счёт · стены · препятствия · скорость",
            QColor(45, 212, 191), chooser, cover="snake.webp")
        grid.addWidget(self.mines_tile, 0, 0)
        grid.addWidget(self.snake_tile, 0, 1)
        self.stack.addWidget(chooser)

        self.mines_view = GameScreen("Сапёр 9×9", Minesweeper(self), self)
        self.snake_view = GameScreen("Змейка", Snake(self), self)
        for view in (self.mines_view, self.snake_view):
            view.back.connect(self._show_chooser)
            self.stack.addWidget(view)

        self.mines_tile.clicked.connect(lambda _k: self._open_view(self.mines_view))
        self.snake_tile.clicked.connect(lambda _k: self._open_view(self.snake_view))
        self._watch_paused = False

    def _open_view(self, view: GameScreen) -> None:
        for other in (self.mines_view, self.snake_view):
            if other is not view:
                other.close_game()
        self._hold_window_poll(True)
        self.stack.setCurrentWidget(view)
        view.open()

    def _show_chooser(self) -> None:
        self._hold_window_poll(False)
        self.stack.setCurrentIndex(0)

    def _hold_window_poll(self, hold: bool) -> None:
        """Приостанавливает фоновую проверку игры, пока идёт мини-игра.

        Окно раз в 4 секунды запускает tasklist в главном потоке (~0.4 с
        на слабой машине): во время змейки это заметный рывок. Пока открыт
        экран игры, проверка не нужна; после возврата она включается снова.
        """
        timer = getattr(self.window, "_game_watch", None)
        if timer is None or hold == self._watch_paused:
            return
        try:
            if hold:
                self._watch_paused = bool(timer.isActive())
                if self._watch_paused:
                    timer.stop()
            else:
                self._watch_paused = False
                timer.start()
        except RuntimeError:      # окно уже удалено
            self._watch_paused = False

    def hideEvent(self, event) -> None:
        # ушли со страницы — фоновая проверка игры должна снова работать
        self._hold_window_poll(False)
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # поле игры должно занимать почти всю высоту вкладки
        self.stack.setMinimumHeight(max(420, self.height() - 96))

    def on_show(self) -> None:
        super().on_show()
        self.stack.setCurrentIndex(0)
