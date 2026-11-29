"""Вкладка «Обновления»: проверка, что нового и установка новой версии."""
from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

import utils
from .. import theme
from ..update import DownloadDialog, UpdateChecker
from ..widgets import GhostButton, GlassPanel
from .base import Page


class UpdatesPage(Page):
    """Отдельная вкладка для всего, что связано с обновлениями."""

    def __init__(self, controller, window):
        super().__init__(controller, window, title="Обновления",
                         subtitle="Проверка новых версий и установка")
        self._info: dict | None = None

        panel = GlassPanel(self, radius=theme.RADIUS_PANEL)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)

        current = QLabel(f"Установленная версия: {utils.APP_VERSION}", panel)
        current.setFont(theme.font(11, theme.QFont.Weight.DemiBold))
        current.setStyleSheet(f"color: {theme.C_TEXT};")
        layout.addWidget(current)

        self.status = QLabel("Нажмите «Проверить обновления», чтобы узнать о новой версии.",
                            panel)
        self.status.setWordWrap(True)
        self.status.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
        layout.addWidget(self.status)

        self.latest = QLabel("", panel)
        self.latest.setFont(theme.font(10, theme.QFont.Weight.DemiBold))
        self.latest.setStyleSheet(f"color: {theme.C_ACCENT_LIGHT};")
        layout.addWidget(self.latest)

        self.notes = QPlainTextEdit(panel)
        self.notes.setReadOnly(True)
        self.notes.setMinimumHeight(220)
        self.notes.setPlaceholderText("Здесь появится список изменений новой версии")
        self.notes.setStyleSheet(
            "QPlainTextEdit { background: rgba(10, 8, 24, 0.55);"
            " color: rgba(226, 214, 255, 0.92); border: 1px solid"
            " rgba(196,181,253,0.25); border-radius: 10px; padding: 8px; }")
        layout.addWidget(self.notes, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.check_button = GhostButton("Проверить обновления", panel,
                                        icon="refresh", height=38)
        self.check_button.clicked.connect(self.check)
        buttons.addWidget(self.check_button)
        self.download_button = GhostButton("Скачать и установить", panel,
                                           icon="play", height=38)
        self.download_button.setEnabled(False)
        self.download_button.clicked.connect(self.download)
        buttons.addWidget(self.download_button)
        layout.addLayout(buttons)

        self.add(panel)
        self._checker: UpdateChecker | None = None
        self._busy = False

    # ------------------------------------------------------------------
    def check(self) -> None:
        if self._busy:
            return
        self._busy = True
        self.status.setText("Проверяю обновления…")
        self.latest.setText("")
        self.download_button.setEnabled(False)
        self.check_button.setEnabled(False)
        # старый проверяльщик мог ещё работать: его сигналы больше не нужны
        previous = self._checker
        if previous is not None:
            try:
                previous.found.disconnect(self._on_found)
                previous.failed.disconnect(self._on_failed)
            except (RuntimeError, TypeError):
                pass
        self._checker = UpdateChecker(self)
        self._checker.found.connect(self._on_found)
        self._checker.failed.connect(self._on_failed)
        self._checker.check()

    def _finish_check(self) -> None:
        self._busy = False
        self.check_button.setEnabled(True)

    def _on_found(self, info: dict) -> None:
        self._finish_check()
        if str(info.get("version") or "").lstrip("vV") == str(utils.APP_VERSION):
            self.status.setText(f"Установлена актуальная версия {utils.APP_VERSION}")
            self.latest.setText("")
            self.notes.clear()
            self.download_button.setEnabled(False)
            return
        self._info = info
        self.status.setText("Доступна новая версия")
        published = str(info.get("published") or "")[:10]
        self.latest.setText(f"Новая версия: {info['version']}"
                            + (f" · опубликована {published}" if published else ""))
        self.notes.setPlainText(info.get("notes") or "Список изменений пуст")
        self.download_button.setEnabled(True)

    def _on_failed(self, reason: str) -> None:
        self._finish_check()
        self.status.setText(f"Обновлений нет: {reason}")
        self.download_button.setEnabled(False)

    def download(self) -> None:
        if not self._info:
            return
        target = Path(tempfile.gettempdir()) / (
            f"BlitzCustom-Setup-{self._info['version']}.exe")
        dialog = DownloadDialog(self.window, self._info["url"], target)
        dialog.start()
        if dialog.exec() and target.is_file():
            import subprocess

            script = Path(tempfile.gettempdir()) / "blitz_update.cmd"
            script.write_text(
                "@echo off\r\n"
                "timeout /t 2 /nobreak >nul\r\n"
                f'start "" "{target}"\r\n'
                'del "%~f0" >nul 2>&1\r\n',
                encoding="cp866", errors="ignore")
            subprocess.Popen(["cmd", "/c", str(script)],
                             creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                             | getattr(subprocess, "CREATE_NO_WINDOW", 0))
            from PySide6.QtWidgets import QApplication
            QApplication.quit()

    def on_show(self) -> None:
        super().on_show()
        if self._info is None:
            QTimer.singleShot(200, self.check)
