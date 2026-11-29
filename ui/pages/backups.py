"""Страница «Резервные копии»: список копий и восстановление."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .. import theme
from ..widgets import GhostButton, GlassPanel
from .base import Page
from utils import human_size


class BackupRow(GlassPanel):
    """Строка списка резервных копий."""

    def __init__(self, page: "BackupsPage", item: dict):
        super().__init__(page, radius=theme.RADIUS_CARD, hoverable=True)
        self.page = page
        self.item = item
        self.setMinimumHeight(66)

        row = QHBoxLayout(self)
        row.setContentsMargins(18, 10, 14, 10)
        row.setSpacing(12)

        text = QWidget()
        text.setStyleSheet("background: transparent;")
        column = QVBoxLayout(text)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)

        name = QLabel(item.get("map") or item.get("code", ""))
        name.setFont(theme.font(10, QFont.Weight.DemiBold))
        name.setStyleSheet(f"color: {theme.C_TEXT};")
        column.addWidget(name)

        when = time.strftime("%d.%m.%Y %H:%M", time.localtime(item.get("created_at", 0)))
        detail = QLabel(f"{when} · файлов: {item.get('files', 0)} · "
                        f"{human_size(int(item.get('size') or 0))}")
        detail.setFont(theme.font(8))
        detail.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
        column.addWidget(detail)

        row.addWidget(text, 1)

        restore = GhostButton("Восстановить", self, icon="refresh", height=34)
        restore.clicked.connect(lambda: page.restore_one(item["code"]))
        row.addWidget(restore)


class BackupsPage(Page):
    def __init__(self, controller, window):
        super().__init__(controller, window, title="Резервные копии",
                         subtitle="Оригинальные файлы сохраняются перед первой заменой")
        self._rows_host = QWidget()
        self._rows_host.setStyleSheet("background: transparent;")
        self._rows = QVBoxLayout(self._rows_host)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(8)

        self.toolbar = QWidget()
        self.toolbar.setStyleSheet("background: transparent;")
        toolbar = QHBoxLayout(self.toolbar)
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.addStretch(1)
        self.restore_all_button = GhostButton("Восстановить всё", self.toolbar,
                                              icon="refresh", height=38)
        self.restore_all_button.clicked.connect(self.controller.restore_everything)
        toolbar.addWidget(self.restore_all_button)

        self.add(self.toolbar, animate=False)
        self.add(self._rows_host, animate=False)
        self.empty = QLabel("Резервных копий пока нет. Они появятся после первого применения.")
        self.empty.setFont(theme.font(9))
        self.empty.setStyleSheet(f"color: {theme.C_TEXT_MUTED}; margin: 10px 6px;")
        self.add(self.empty, animate=False)
        # refresh вызывает окно после restore_finished: своя подписка давала
        # двойную перестройку списка

    # ------------------------------------------------------------------
    def restore_one(self, code: str) -> None:
        self.controller.restore([code])

    def refresh(self) -> None:
        while self._rows.count():
            item = self._rows.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        items = self.controller.backup_items()
        for item in items:
            self._rows.addWidget(BackupRow(self, item))

        sound_items = self._sound_items()
        if sound_items:
            title = QLabel("Звуки")
            title.setFont(theme.section_font())
            title.setStyleSheet(f"color: {theme.C_TEXT_DIM}; margin: 10px 6px 2px;")
            self._rows.addWidget(title)
            for entry in sound_items:
                self._rows.addWidget(self._sound_row(entry))

        has_any = bool(items or sound_items)
        self.empty.setVisible(not has_any)
        # «Восстановить всё» возвращает только ресурсы карт и интерфейса:
        # звуки восстанавливаются кнопкой в своей строке
        self.restore_all_button.setEnabled(bool(items))
        if sound_items and not items:
            self.restore_all_button.setToolTip(
                "Звуки восстанавливаются кнопкой в строке ниже — по одному файлу.")
        else:
            self.restore_all_button.setToolTip("")

    def _sound_items(self) -> list[dict]:
        import sounds_game
        try:
            return sounds_game.list_sound_backups()
        except Exception:
            return []

    def _sound_row(self, entry: dict) -> QWidget:
        """Строка резервной копии звука с кнопкой восстановления."""
        row = GlassPanel(self._rows_host, radius=theme.RADIUS_CARD)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(theme.SPACE_MD, theme.SPACE_SM, theme.SPACE_MD, theme.SPACE_SM)
        layout.setSpacing(theme.SPACE_SM)

        title = QLabel(entry["name"])
        title.setFont(theme.body_strong_font())
        layout.addWidget(title)

        size = QLabel(f"{entry['size'] / 1024:.0f} КБ")
        size.setFont(theme.caption_font())
        size.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
        layout.addWidget(size)

        layout.addStretch(1)
        button = GhostButton("Восстановить", row, icon="refresh", height=32)
        button.clicked.connect(lambda _=False, name=entry["name"]: self._restore_sound(name))
        layout.addWidget(button)
        return row

    def _restore_sound(self, name: str) -> None:
        import sounds_game
        data = self._data_dir()
        if data is None:
            self.window.show_toast("Сначала укажите папку игры в настройках.", "error")
            return
        try:
            target = sounds_game.restore_sound_backup(name, data)
        except Exception as exc:
            self.window.show_toast(f"Не удалось восстановить: {exc}", "error")
            return
        if target is None:
            self.window.show_toast("Файл игры с таким именем не найден.", "error")
            return
        self.window.show_toast(f"Восстановлен {name}. Перезапустите игру.", "ok")
        self.refresh()

    def _data_dir(self):
        from pathlib import Path
        game = self.controller.game
        if game is not None and game.found:
            return Path(game.data_dir)
        root = self.controller.settings.get("game_root")
        data = Path(root) / "Data" if root else None
        return data if data and data.is_dir() else None

    def on_show(self) -> None:
        self.refresh()
        super().on_show()
