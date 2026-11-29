"""Страница мини-игр: сапёр и змейка отдельной вкладкой."""
from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout

from ..minigames import GameTile, Minesweeper, Snake
from .base import Page


class GamesPage(Page):
    """Мини-игры вынесены с главной, чтобы не мешать основной работе."""

    def __init__(self, controller, window):
        super().__init__(controller, window, title="Мини-игры",
                         subtitle="Небольшая пауза между делом: сапёр и змейка")

        row = QHBoxLayout()
        row.setSpacing(14)
        self.mines_tile = GameTile("Сапёр 9×9", Minesweeper(self), self)
        self.snake_tile = GameTile("Змейка", Snake(self), self)
        row.addWidget(self.mines_tile, 1)
        row.addWidget(self.snake_tile, 1)
        self.add_layout(row)

    def on_show(self) -> None:
        super().on_show()
        # плитки получают размер только после показа — обновляем снимки
        for tile in (self.mines_tile, self.snake_tile):
            tile._snapshot = None
            tile.update()
