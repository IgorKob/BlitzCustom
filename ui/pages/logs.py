"""Страница журнала: показывает лог текущего запуска и предыдущие."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import utils
from .. import theme
from ..widgets import GhostButton, GlassPanel
from .base import Page


class LogsPage(Page):
    """Отдельная вкладка с журналом событий приложения."""

    def __init__(self, controller, window):
        super().__init__(controller, window, title="Журнал",
                         subtitle="События приложения: запуск игры, замена файлов, ошибки")
        self._file: Path | None = None

        toolbar = QWidget()
        toolbar.setStyleSheet("background: transparent;")
        row = QHBoxLayout(toolbar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        self.path_label = QLabel("")
        self.path_label.setFont(theme.font(8))
        self.path_label.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
        row.addWidget(self.path_label)
        row.addStretch(1)

        self.refresh_button = GhostButton("Обновить", toolbar, icon="refresh", height=36)
        self.refresh_button.clicked.connect(self.refresh)
        row.addWidget(self.refresh_button)

        self.folder_button = GhostButton("Открыть папку", toolbar, icon="folder", height=36)
        self.folder_button.clicked.connect(self._open_folder)
        row.addWidget(self.folder_button)

        self.add(toolbar, animate=False)

        panel = GlassPanel(self, radius=theme.RADIUS_PANEL)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(14, 12, 14, 14)

        self.view = QPlainTextEdit(panel)
        self.view.setReadOnly(True)
        self.view.setFont(QFont("Consolas", 9))
        self.view.setStyleSheet(
            "QPlainTextEdit { background: rgba(10, 8, 24, 0.55);"
            " color: #D9D4F0; border: 1px solid rgba(255,255,255,0.08);"
            " border-radius: 10px; padding: 8px; }")
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.view.setMinimumHeight(420)
        panel_layout.addWidget(self.view, 1)
        self.add(panel, animate=False)
        # панель журнала занимает всё оставшееся место страницы
        self.body.setStretchFactor(panel, 1)
        panel.setMinimumHeight(460)
        panel.setSizePolicy(QSizePolicy.Policy.Expanding,
                            QSizePolicy.Policy.Expanding)

        # обновляем содержимое раз в 2 секунды, пока вкладка открыта
        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._refresh_if_visible)
        self._file: Path | None = None
        self._offset = 0

    # ------------------------------------------------------------------
    def _log_file(self) -> Path | None:
        folder = utils.subdir("logs")
        try:
            files = sorted(folder.glob("blitz_*.log"), reverse=True)
        except OSError:
            return None
        return files[0] if files else None

    def _refresh_if_visible(self) -> None:
        if self.isVisible():
            self.refresh()

    def refresh(self) -> None:
        path = self._log_file()
        changed_file = path != getattr(self, "_file", None)
        self._file = path
        if path is None:
            self.path_label.setText("Журнал пока пуст")
            self.view.setPlainText("")
            return
        try:
            with open(path, "rb") as handle:
                size = handle.seek(0, 2)
                start = 0 if changed_file else getattr(self, "_offset", 0)
                if size < start:          # файл пересоздали или обрезали
                    start = 0
                handle.seek(start)
                chunk = handle.read().decode("utf-8", errors="replace")
                self._offset = size
        except OSError as exc:
            self.path_label.setText(f"Не удалось прочитать журнал: {exc}")
            return
        self.path_label.setText(str(path))
        if changed_file:
            self.view.setPlainText(chunk)
        elif chunk:
            # дописываем только новое: полный перечитывание не даёт
            # просматривать журнал и выделять строки
            bar = self.view.verticalScrollBar()
            at_bottom = bar.value() >= bar.maximum() - 4
            self.view.appendPlainText(chunk.rstrip("\n"))
            if at_bottom:
                bar = self.view.verticalScrollBar()
                bar.setValue(bar.maximum())
            return
        bar = self.view.verticalScrollBar()
        if changed_file or bar.value() >= bar.maximum() - 4:
            bar.setValue(bar.maximum())

    def _open_folder(self) -> None:
        folder = utils.subdir("logs")
        if folder.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def on_show(self) -> None:
        self.refresh()
        self._timer.start()
        super().on_show()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)
