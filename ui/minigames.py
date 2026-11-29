"""Мини-игры на главном экране: сапёр 9×9 и змейка.

Плитка изначально заблюрена и показывает кнопку «Поиграть». После нажатия
блюр снимается, кнопка исчезает, снизу появляется «Стоп».
"""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QKeySequence, QPainter, QPen, QPixmap,
                           QShortcut)
from PySide6.QtWidgets import (
    QCheckBox,
    QGraphicsBlurEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from . import sounds, theme

_active: "MiniGame | None" = None
_active_game: "MiniGame | None" = None
_tiles: list = []


def register_tile(tile) -> None:
    _tiles.append(tile)


def stop_others(tile) -> None:
    """Останавливает все плитки, кроме указанной."""
    for other in list(_tiles):
        if other is not tile and other.game.running:
            other._stop()


def stop_active() -> None:
    """Останавливает игру, запущенную на экране мини-игр (если она идёт)."""
    game = _active_game
    if game is None:
        return
    try:
        if game.running:
            game.stop()
    except RuntimeError:      # виджет уже удалён
        pass


class MiniGame(QWidget):
    """Общая часть: старт, остановка и сигнал об окончании."""

    finished = Signal()
    CELL = 26

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(9 * self.CELL, 9 * self.CELL)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._running = False
        self._paused = False

    def start(self) -> None:
        global _active, _active_game
        _active_game = self
        if _active is not None and _active is not self:
            stop_others(None)
        _active = self
        self._running = True
        self.reset_game()
        self.update()

    def stop(self) -> None:
        self._running = False
        self.update()

    def restart(self) -> None:
        """Начать заново, не останавливая игру."""
        self.reset_game()
        self._paused = False
        self.update()

    def pause(self) -> None:
        """Замораживает игру."""
        self._paused = True
        self._stop_timers()
        self.update()

    def resume(self) -> None:
        """Продолжает игру после паузы."""
        self._paused = False
        self._start_timers()
        self.update()

    def _stop_timers(self) -> None:
        pass

    def _start_timers(self) -> None:
        pass

    @property
    def paused(self) -> bool:
        return getattr(self, "_paused", False)

    @property
    def running(self) -> bool:
        return self._running

    def reset_game(self) -> None:
        """Переопределяется в наследниках."""


# --------------------------------------------------------------------------
# сапёр
# --------------------------------------------------------------------------
class Minesweeper(MiniGame):
    """Сапёр 9×9 со счётчиком времени и журналом партий."""

    SIZE = 9
    MINES = 10
    TIME_LIMIT = 59

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.history: list[tuple[bool, str]] = []
        self.reveal_all = False
        self.time_left = self.TIME_LIMIT
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self.reset_game()

    def reset_game(self) -> None:
        self.field = [[0] * self.SIZE for _ in range(self.SIZE)]
        self.opened = [[False] * self.SIZE for _ in range(self.SIZE)]
        self.flags = [[False] * self.SIZE for _ in range(self.SIZE)]
        self.lost = False
        self.won = False
        self.time_left = self.TIME_LIMIT
        mines = random.sample(range(self.SIZE * self.SIZE), self.MINES)
        for index in mines:
            self.field[index // self.SIZE][index % self.SIZE] = -1
        for row in range(self.SIZE):
            for col in range(self.SIZE):
                if self.field[row][col] != -1:
                    self.field[row][col] = self._neighbours(row, col)

    def start(self) -> None:
        super().start()
        self.time_left = self.TIME_LIMIT
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        super().stop()

    def restart(self) -> None:
        super().restart()
        self._timer.start()

    def _stop_timers(self) -> None:
        self._timer.stop()

    def _start_timers(self) -> None:
        if self.running and not self.lost and not self.won:
            self._timer.start()

    def _tick(self) -> None:
        if not self.running or self.lost or self.won:
            self._timer.stop()
            return
        self.time_left -= 1
        if self.time_left <= 0:
            self._finish(False, "время вышло")
        self.update()

    def _finish(self, won: bool, reason: str = "") -> None:
        self.won = won
        self.lost = not won
        self._timer.stop()
        sounds.play("success" if won else "boom")
        if not won:
            QTimer.singleShot(2000, self._auto_restart)
        self.history.insert(0, (won, reason or ("победа" if won else "взрыв")))
        self.history = self.history[:6]
        self.update()

    def _auto_restart(self) -> None:
        if not self.running:
            return
        self.reset_game()
        self.time_left = self.TIME_LIMIT
        self._timer.start()
        self.update()

    def _neighbours(self, row: int, col: int) -> int:
        count = 0
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                r, c = row + dr, col + dc
                if 0 <= r < self.SIZE and 0 <= c < self.SIZE and self.field[r][c] == -1:
                    count += 1
        return count

    def _reveal(self, row: int, col: int) -> None:
        if self.opened[row][col] or self.flags[row][col] or self.lost or self.won:
            return
        queue = [(row, col)]
        while queue:
            r, c = queue.pop()
            if self.opened[r][c] or self.flags[r][c]:
                continue
            self.opened[r][c] = True
            if self.field[r][c] != 0:
                continue
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    nr, nc = r + dr, c + dc
                    if (0 <= nr < self.SIZE and 0 <= nc < self.SIZE
                            and not self.opened[nr][nc]):
                        queue.append((nr, nc))

    def _check_win(self) -> None:
        for row in range(self.SIZE):
            for col in range(self.SIZE):
                if self.field[row][col] != -1 and not self.opened[row][col]:
                    return
        if not self.lost:
            self._finish(True)

    def _board_rect(self) -> QRectF:
        side = min(self.width() * 0.62, self.height())
        return QRectF(0, 0, side, side)

    def mousePressEvent(self, event) -> None:
        if not self.running or self.lost or self.won:
            return
        rect = self._board_rect()
        step = rect.width() / self.SIZE
        col = int((event.position().x() - rect.x()) // step)
        row = int((event.position().y() - rect.y()) // step)
        if not (0 <= row < self.SIZE and 0 <= col < self.SIZE):
            return
        if event.button() == Qt.MouseButton.RightButton:
            if not self.opened[row][col]:
                self.flags[row][col] = not self.flags[row][col]
                sounds.play("step")
        else:
            if self.field[row][col] == -1 and not self.flags[row][col]:
                self._finish(False, "взрыв")
            else:
                sounds.play("step")
                self._reveal(row, col)
                self._check_win()
        self.update()

    def _draw_mine(self, painter: QPainter, rect: QRectF) -> None:
        center = rect.center()
        radius = rect.width() * 0.24
        painter.setPen(QPen(QColor(255, 255, 255, 200), 2.0))
        for index in range(8):
            angle = index * math.pi / 4
            start = QPointF(center.x() + math.cos(angle) * radius * 0.8,
                            center.y() + math.sin(angle) * radius * 0.8)
            end = QPointF(center.x() + math.cos(angle) * radius * 1.5,
                          center.y() + math.sin(angle) * radius * 1.5)
            painter.drawLine(start, end)
        painter.setPen(QPen(QColor(255, 255, 255, 220), 1.6))
        painter.setBrush(QColor(220, 38, 38, 255))
        painter.drawEllipse(center, radius, radius)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 110))
        painter.drawEllipse(QPointF(center.x() - radius * 0.3, center.y() - radius * 0.35),
                            radius * 0.22, radius * 0.22)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self._board_rect()
        step = rect.width() / self.SIZE

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(8, 6, 20, 160))
        painter.drawRoundedRect(rect.adjusted(-6, -6, 6, 6), 12, 12)

        for row in range(self.SIZE):
            for col in range(self.SIZE):
                cell = QRectF(rect.x() + col * step + 1.5,
                              rect.y() + row * step + 1.5, step - 3, step - 3)
                painter.setPen(Qt.PenStyle.NoPen)
                if self.opened[row][col]:
                    painter.setBrush(QColor(255, 255, 255, 12))
                    border = None
                else:
                    painter.setBrush(QColor(255, 255, 255, 26))
                    border = QColor(255, 255, 255, 18)
                painter.drawRoundedRect(cell, 5, 5)
                if border is not None:
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(border, 1.0))
                    painter.drawRoundedRect(cell.adjusted(0.5, 0.5, -0.5, -0.5), 5, 5)
                    painter.setPen(Qt.PenStyle.NoPen)

                if self.opened[row][col] and self.field[row][col] > 0:
                    colors = [None, "#7DD3FC", "#34D399", "#FBBF24", "#FB923C",
                              "#F87171", "#F472B6", "#C4B5FD", "#E5E7EB"]
                    painter.setPen(QColor(colors[self.field[row][col]]))
                    painter.setFont(QFont(theme.resolve_font_family(),
                                          max(9, int(step * 0.44)), QFont.Weight.DemiBold))
                    painter.drawText(cell, int(Qt.AlignmentFlag.AlignCenter),
                                     str(self.field[row][col]))
                elif self.flags[row][col]:
                    painter.setPen(QColor(250, 204, 21))
                    painter.setFont(QFont(theme.resolve_font_family(),
                                          max(9, int(step * 0.44))))
                    painter.drawText(cell, int(Qt.AlignmentFlag.AlignCenter), "⚑")
                if (self.lost or self.reveal_all) and self.field[row][col] == -1:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(239, 68, 68, 60))
                    painter.drawRoundedRect(cell, 5, 5)
                    self._draw_mine(painter, cell)

        panel_x = rect.right() + 18
        painter.setPen(QColor(237, 233, 254, 225))
        painter.setFont(theme.font(26, QFont.Weight.DemiBold))
        painter.drawText(QRectF(panel_x, 0, self.width() - panel_x, 42),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         f"{max(0, self.time_left)} с")
        painter.setPen(QColor(169, 163, 201, 200))
        painter.setFont(theme.font(8))
        painter.drawText(QRectF(panel_x, 42, self.width() - panel_x, 18),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         "до конца партии")
        painter.setFont(theme.font(8))
        y = 76
        painter.setPen(QColor(169, 163, 201, 170))
        painter.drawText(QRectF(panel_x, y, self.width() - panel_x, 16),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         "журнал партий")
        y += 20
        for won, reason in self.history:
            color = QColor(74, 222, 128) if won else QColor(248, 113, 113)
            painter.setPen(color)
            painter.setFont(theme.font(8, QFont.Weight.Medium))
            text = ("победа" if won else "поражение") + f" · {reason}"
            painter.drawText(QRectF(panel_x, y, self.width() - panel_x, 16),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                             text)
            y += 18
        painter.end()


# --------------------------------------------------------------------------
# змейка
# --------------------------------------------------------------------------
class Snake(MiniGame):
    """Змейка: WASD и стрелки, препятствия, стены, скорость."""

    SIZE = 15
    BASE_INTERVAL = 100
    # виртуальные коды Windows (VK_*): не зависят от раскладки клавиатуры
    _VK_MOVES = {
        0x26: (-1, 0), 0x57: (-1, 0),   # Up, W
        0x28: (1, 0), 0x53: (1, 0),     # Down, S
        0x25: (0, -1), 0x41: (0, -1),   # Left, A
        0x27: (0, 1), 0x44: (0, 1),     # Right, D
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.walls = False
        self.obstacles_on = False
        self.obstacle_density = 3
        self.speed = 1.0
        self.score = 0
        self.obstacles: set[tuple[int, int]] = set()
        self._board_cache: QPixmap | None = None
        self._board_for = None
        self._queue: list[tuple[int, int]] = []
        self._timer = QTimer(self)
        self._timer.setInterval(self.BASE_INTERVAL)
        self._timer.timeout.connect(self._tick)
        # сторож: если таймер по какой-то причине встал — поднимаем его снова
        self._watch = QTimer(self)
        self._watch.setInterval(600)
        self._watch.timeout.connect(self._watchdog)
        self.reset_game()

    def _watchdog(self) -> None:
        if not self.running or self.paused or self.dead:
            return
        if not self._timer.isActive():
            import logging
            logging.getLogger("blitz").info("Змейка: таймер перезапущен сторожем")
            self._timer.start()

    def reset_game(self) -> None:
        middle = self.SIZE // 2
        self.body = [(middle, 3), (middle, 2), (middle, 1)]
        self.direction = (0, 1)
        self._queue = []
        self.score = 0
        self.dead = False
        self.obstacles = set()
        if self.obstacles_on:
            self._spawn_obstacles()
        self.food = self._new_food()
        self._apply_speed()
        self._board_cache = None

    def _apply_speed(self) -> None:
        interval = max(20, int(self.BASE_INTERVAL / max(0.1, self.speed)))
        self._timer.setInterval(interval)

    def _spawn_obstacles(self) -> None:
        """Ставит препятствия по плотности: от 0 до ~20% поля.

        Даже на максимуме остаётся достаточно свободных клеток, чтобы играть.
        """
        area = self.SIZE * self.SIZE
        density = max(0, min(10, int(self.obstacle_density)))
        if density <= 0:
            return
        target = int(area * 0.02 * density)
        target = min(target, int(area * 0.20))
        attempts = 0
        while len(self.obstacles) < target and attempts < target * 12:
            attempts += 1
            row = random.randint(0, self.SIZE - 1)
            col = random.randint(0, self.SIZE - 1)
            if (row, col) in self.body or (row, col) in self.obstacles:
                continue
            # не застраиваем стартовую зону рядом с головой
            head = self.body[0]
            if abs(row - head[0]) + abs(col - head[1]) < 3:
                continue
            self.obstacles.add((row, col))

    def _new_food(self) -> tuple[int, int]:
        # занятые клетки — множеством: иначе каждый съеденный плод
        # перебирает 225 клеток и ищет их в растущем списке тела (O(n·m))
        occupied = set(self.body)
        occupied.update(self.obstacles)
        free = [(r, c) for r in range(self.SIZE) for c in range(self.SIZE)
                if (r, c) not in occupied]
        return random.choice(free) if free else (0, 0)

    def set_speed(self, value: float) -> None:
        self.speed = max(0.1, min(5.0, value))
        self._apply_speed()

    def start(self) -> None:
        super().start()
        self._timer.start()
        self._watch.start()
        self.setFocus()

    def stop(self) -> None:
        self._timer.stop()
        self._watch.stop()
        super().stop()

    def restart(self) -> None:
        super().restart()
        self._timer.start()
        self._watch.start()
        self.setFocus()

    def _stop_timers(self) -> None:
        self._timer.stop()
        self._watch.stop()

    def _start_timers(self) -> None:
        if self.running and not self.dead:
            self._timer.start()
            self._watch.start()

    def _tick(self) -> None:
        if not self.running or self.dead or self.paused:
            self._timer.stop()
            return
        if self._queue:
            self.direction = self._queue.pop(0)
        head = self.body[0]
        new_head = (head[0] + self.direction[0], head[1] + self.direction[1])
        if self.walls:
            if not 0 <= new_head[0] < self.SIZE or not 0 <= new_head[1] < self.SIZE:
                self._die()
                return
        else:
            new_head = (new_head[0] % self.SIZE, new_head[1] % self.SIZE)
        if self._body_hit(new_head) or new_head in self.obstacles:
            self._die()
            return
        self.body.insert(0, new_head)
        if new_head == self.food:
            self.score += 1
            sounds.play("eat")
            self.food = self._new_food()
        else:
            self.body.pop()
        self.update()

    def _body_hit(self, cell: tuple[int, int]) -> bool:
        """Столкновение с телом: клетка хвоста освобождается в этот же тик.

        Вариант без среза self.body[:-1]: срез создавал копию списка
        на каждом тике, а длина тела растёт всю партию.
        """
        if cell not in self.body:
            return False
        return self.body.index(cell) != len(self.body) - 1

    def _die(self) -> None:
        self.dead = True
        self._timer.stop()
        sounds.play("boom")
        self.update()

    def move(self, move: tuple[int, int]) -> None:
        """Применяет нажатие направления (из клавиш или горячих клавиш)."""
        last = self._queue[-1] if self._queue else self.direction
        if move != last and (move[0] != -last[0] or move[1] != -last[1]):
            self._queue.append(move)
            if len(self._queue) > 3:
                self._queue.pop(0)

    def keyPressEvent(self, event) -> None:
        # nativeVirtualKey() не зависит от раскладки: WASD работают и на русской
        move = self._VK_MOVES.get(int(event.nativeVirtualKey() or 0))
        if move is None:
            moves = {
                Qt.Key.Key_Up: (-1, 0), Qt.Key.Key_W: (-1, 0),
                Qt.Key.Key_Down: (1, 0), Qt.Key.Key_S: (1, 0),
                Qt.Key.Key_Left: (0, -1), Qt.Key.Key_A: (0, -1),
                Qt.Key.Key_Right: (0, 1), Qt.Key.Key_D: (0, 1),
            }
            move = moves.get(event.key())
        if move is not None:
            self.move(move)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # поле занимает почти всю доступную площадь
        side = min(self.width() - 8, self.height() - 40)
        rect = QRectF(4, 34, side, side)
        step = side / self.SIZE

        # ключ обязан учитывать не только число препятствий, но и их позиции,
        # иначе после «Заново» на экране остаётся старая сетка
        key = (int(rect.width()), int(rect.height()), frozenset(self.obstacles))
        if self._board_cache is None or self._board_for != key:
            board = QPixmap(self.size())
            board.fill(Qt.GlobalColor.transparent)
            bp = QPainter(board)
            bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            bp.setPen(Qt.PenStyle.NoPen)
            bp.setBrush(QColor(255, 255, 255, 22))
            bp.drawRoundedRect(rect.adjusted(-4, -4, 4, 4), 10, 10)
            bp.setPen(QPen(QColor(255, 255, 255, 16), 1))
            for index in range(1, self.SIZE):
                bp.drawLine(QPointF(rect.x() + index * step, rect.y()),
                            QPointF(rect.x() + index * step, rect.bottom()))
                bp.drawLine(QPointF(rect.x(), rect.y() + index * step),
                            QPointF(rect.right(), rect.y() + index * step))
            bp.setPen(Qt.PenStyle.NoPen)
            bp.setBrush(QColor(148, 163, 184, 190))
            for row, col in self.obstacles:
                bp.drawRoundedRect(
                    QRectF(rect.x() + col * step + 1.5, rect.y() + row * step + 1.5,
                           step - 3, step - 3), 4, 4)
            bp.end()
            self._board_cache = board
            self._board_for = key
        painter.drawPixmap(0, 0, self._board_cache)

        # тело змейки: градиент от головы к хвосту, скругления крупнее
        total = max(1, len(self.body))
        for index, (row, col) in enumerate(self.body):
            fade = 1.0 - index / (total * 1.6)
            cell = QRectF(rect.x() + col * step + 1.5, rect.y() + row * step + 1.5,
                          step - 3, step - 3)
            body_color = QColor(
                int(45 + 30 * (1 - fade)), int(212 - 60 * (1 - fade)),
                int(191 - 40 * (1 - fade)), int(120 + 105 * fade))
            painter.setBrush(body_color)
            painter.setPen(QPen(QColor(10, 40, 40, 90), 1.0))
            radius = min(10.0, step * 0.34)
            painter.drawRoundedRect(cell.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
            painter.setPen(Qt.PenStyle.NoPen)
            if index == 0:
                painter.setBrush(QColor(255, 255, 255, 55))
                painter.drawRoundedRect(cell.adjusted(step * 0.18, step * 0.14,
                                                      -step * 0.34, -step * 0.46),
                                        radius * 0.5, radius * 0.5)
            if index == 0:
                painter.setBrush(QColor(12, 8, 28, 235))
                eye = step * 0.14
                painter.drawEllipse(QPointF(cell.center().x() - step * 0.16,
                                            cell.center().y() - step * 0.10), eye, eye)
                painter.drawEllipse(QPointF(cell.center().x() + step * 0.16,
                                            cell.center().y() - step * 0.10), eye, eye)
                # красный язычок впереди головы
                painter.setBrush(QColor(239, 68, 68, 230))
                painter.setPen(Qt.PenStyle.NoPen)
                tongue = step * 0.16
                dx, dy = self.direction
                tip_x = cell.center().x() + dx * (step * 0.62)
                tip_y = cell.center().y() + dy * (step * 0.62)
                base_x = cell.center().x() + dx * (step * 0.32)
                base_y = cell.center().y() + dy * (step * 0.32)
                poly = [
                    QPointF(base_x - dy * tongue, base_y + dx * tongue),
                    QPointF(tip_x, tip_y),
                    QPointF(base_x + dy * tongue, base_y - dx * tongue),
                ]
                painter.drawPolygon(poly)
                painter.setBrush(QColor(45, 212, 191, 225))

        # яблоко: круг с листиком
        food_cell = QRectF(rect.x() + self.food[1] * step + 2,
                           rect.y() + self.food[0] * step + 2, step - 4, step - 4)
        painter.setBrush(QColor(248, 113, 113, 240))
        painter.drawEllipse(food_cell.adjusted(1, 1, -1, -1))
        painter.setBrush(QColor(74, 222, 128, 230))
        painter.drawEllipse(QPointF(food_cell.center().x() + step * 0.14,
                                    food_cell.top() + step * 0.10),
                            step * 0.11, step * 0.06)

        painter.setPen(QColor(237, 233, 254, 230))
        painter.setFont(theme.font(10, QFont.Weight.DemiBold))
        painter.drawText(QRectF(0, 0, self.width(), 22),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         f"Очки: {self.score}")
        painter.setPen(QColor(169, 163, 201, 190))
        painter.setFont(theme.font(8))
        painter.drawText(QRectF(0, 0, self.width(), 22),
                         int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                         "WASD / стрелки")
        if self.dead:
            painter.setBrush(QColor(10, 6, 24, 190))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 12, 12)
            painter.setPen(QColor(248, 113, 113))
            painter.setFont(theme.font(16, QFont.Weight.DemiBold))
            painter.drawText(rect.adjusted(0, -18, 0, -18),
                             int(Qt.AlignmentFlag.AlignCenter), "Игра окончена")
            painter.setPen(QColor(226, 214, 255))
            painter.setFont(theme.font(10))
            painter.drawText(rect.adjusted(0, 22, 0, 22),
                             int(Qt.AlignmentFlag.AlignCenter),
                             "Нажмите «Заново», чтобы сыграть ещё")
        painter.end()


def handle_global_key(event) -> bool:
    """Перехват клавиш на уровне приложения: работает при любом фокусе."""
    game = _active_game
    if game is not None and game.running and isinstance(game, Snake):
        game.keyPressEvent(event)
        return True
    for tile in list(_tiles):
        if tile.game.running and isinstance(tile.game, Snake):
            tile.game.keyPressEvent(event)
            return True
    return False


class GameTile(QWidget):
    """Плитка с игрой: блюр, кнопка «Поиграть», снизу панель управления."""

    def __init__(self, title: str, game: MiniGame, parent=None, walls: bool = False):
        super().__init__(parent)
        self.game = game
        self.setMinimumHeight(360)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(game, 1)

        self.footer = QWidget(self)
        self.footer.setFixedHeight(74)
        footer = QVBoxLayout(self.footer)
        footer.setContentsMargins(2, 0, 2, 0)
        footer.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        self.walls_box = None
        self.obstacles_box = None
        self.speed = None

        if isinstance(game, Snake):
            self.obstacles_box = QCheckBox("Препятствия", self.footer)
            self.obstacles_box.setStyleSheet("color: rgba(237, 233, 254, 0.7);")
            self.obstacles_box.stateChanged.connect(self._toggle_obstacles)
            top_row.addWidget(self.obstacles_box)

            self.walls_box = QCheckBox("Стены", self.footer)
            self.walls_box.setChecked(walls)
            self.walls_box.setStyleSheet("color: rgba(237, 233, 254, 0.7);")
            self.walls_box.stateChanged.connect(self._toggle_walls)
            top_row.addWidget(self.walls_box)

        top_row.addStretch(1)

        self.restart_button = QPushButton("Заново", self.footer)
        self.restart_button.setFixedSize(110, 30)
        self.restart_button.clicked.connect(self._restart)
        self.restart_button.hide()
        top_row.addWidget(self.restart_button)

        self.stop_button = QPushButton("Стоп", self.footer)
        self.stop_button.setFixedSize(110, 30)
        self.stop_button.clicked.connect(self._stop)
        self.stop_button.hide()
        top_row.addWidget(self.stop_button)
        footer.addLayout(top_row)

        if isinstance(game, Snake):
            speed_row = QHBoxLayout()
            speed_row.setSpacing(8)
            label = QLabel("Скорость", self.footer)
            label.setStyleSheet("color: rgba(237, 233, 254, 0.7);")
            speed_row.addWidget(label)
            self.speed = QSlider(Qt.Orientation.Horizontal, self.footer)
            self.speed.setRange(1, 50)
            self.speed.setValue(10)
            self.speed.setFixedHeight(18)
            self.speed.valueChanged.connect(self._change_speed)
            speed_row.addWidget(self.speed, 1)
            self.speed_label = QLabel("1.0×", self.footer)
            self.speed_label.setStyleSheet("color: rgba(237, 233, 254, 0.7);")
            self.speed_label.setFixedWidth(42)
            speed_row.addWidget(self.speed_label)
            footer.addLayout(speed_row)

        layout.addWidget(self.footer, 0)

        self._snapshot = None
        self._snapshot_for = None
        game.hide()

        self.play_button = QPushButton("Поиграть", self)
        self.play_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_button.setFixedSize(150, 40)
        self.play_button.clicked.connect(self._start)

        self.title = None
        game.finished.connect(self._stop)
        register_tile(self)
        self._shortcuts = []
        if isinstance(game, Snake):
            self._install_shortcuts()

    # --- горячие клавиши: работают при любом фокусе ---
    def _install_shortcuts(self) -> None:
        bindings = {
            "W": (-1, 0), "A": (0, -1), "S": (1, 0), "D": (0, 1),
            "Up": (-1, 0), "Left": (0, -1), "Down": (1, 0), "Right": (0, 1),
        }
        for key, move in bindings.items():
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.activated.connect(lambda mv=move: self._send(mv))
            self._shortcuts.append(shortcut)

    def _send(self, move) -> None:
        if self.game.running and isinstance(self.game, Snake):
            self.game.move(move)

    def _toggle_walls(self, _state) -> None:
        if isinstance(self.game, Snake):
            self.game.walls = bool(self.walls_box.isChecked())

    def _toggle_obstacles(self, _state) -> None:
        if isinstance(self.game, Snake):
            self.game.obstacles_on = bool(self.obstacles_box.isChecked())
            if self.game.running:
                self.game.restart()

    def _change_speed(self, value: int) -> None:
        speed = value / 10
        if isinstance(self.game, Snake):
            self.game.set_speed(speed)
        if self.speed_label is not None:
            self.speed_label.setText(f"{speed:.1f}×")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self.game.running and self._snapshot is None:
            QTimer.singleShot(0, self._refresh_snapshot)

    def _refresh_snapshot(self) -> None:
        """Готовит размытый снимок поля: дешевле, чем эффект размытия Qt."""
        if self.game.isVisible():
            pixmap = self.game.grab()
        else:
            self.game.show()
            pixmap = self.game.grab()
            self.game.hide()
        if pixmap.isNull():
            self._snapshot = None
            return
        small = pixmap.scaled(max(2, pixmap.width() // 26),
                              max(2, pixmap.height() // 26),
                              Qt.AspectRatioMode.IgnoreAspectRatio,
                              Qt.TransformationMode.SmoothTransformation)
        blurred = small.scaled(pixmap.size(),
                               Qt.AspectRatioMode.IgnoreAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
        # легкое затемнение, чтобы кнопка «Поиграть» читалась
        painter = QPainter(blurred)
        painter.fillRect(blurred.rect(), QColor(10, 6, 24, 90))
        painter.end()
        self._snapshot = blurred
        self._snapshot_for = self.size()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.game.running:
            return
        # снимок готовим отдельным тактом: grab() внутри paintEvent опасен
        if self._snapshot is None or self._snapshot_for != self.size():
            self._snapshot_for = self.size()
            QTimer.singleShot(0, self._refresh_snapshot)
            return
        painter = QPainter(self)
        painter.drawPixmap(self.game.pos(), self._snapshot)
        painter.end()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._snapshot = None
        area_height = self.height() - self.footer.height() - 6
        self.play_button.move((self.width() - self.play_button.width()) // 2,
                              (area_height - self.play_button.height()) // 2)
        self.play_button.raise_()

    def eventFilter(self, watched, event) -> bool:
        if (event.type() == QEvent.Type.KeyPress and self.game.running
                and isinstance(self.game, Snake)):
            self.game.keyPressEvent(event)
            return True
        return super().eventFilter(watched, event)

    def _start(self) -> None:
        stop_others(self)
        self.play_button.hide()
        self.game.show()
        self.stop_button.show()
        self.restart_button.show()
        self.game.start()
        self.game.setFocus()

    def _restart(self) -> None:
        self.game.restart()

    def _stop(self) -> None:
        self.game.stop()
        self.stop_button.hide()
        self.restart_button.hide()
        self._snapshot = None
        self.game.hide()
        self.play_button.show()
        self.play_button.raise_()
        self.update()
