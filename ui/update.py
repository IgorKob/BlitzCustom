"""Проверка обновлений на GitHub и загрузка новой версии."""
from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QMovie, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import utils
from . import theme

API_URL = "https://api.github.com/repos/IgorKob/BlitzCustom/releases/latest"


def _version_tuple(text: str) -> tuple[int, ...]:
    raw = "".join(ch for ch in text if ch.isdigit() or ch == ".")
    parts = [int(part) for part in raw.split(".") if part.isdigit()]
    return tuple(parts) or (0,)


class UpdateChecker(QObject):
    """Фоновая проверка последнего релиза."""

    found = Signal(dict)

    def check(self) -> None:
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self) -> None:
        try:
            request = urllib.request.Request(
                API_URL, headers={"User-Agent": "BlitzCustom", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(request, timeout=12) as response:
                data = json.loads(response.read().decode("utf-8"))
        except Exception:
            return
        tag = str(data.get("tag_name") or "").lstrip("vV")
        if not tag:
            return
        if _version_tuple(tag) <= _version_tuple(utils.APP_VERSION):
            return
        installer = ""
        for asset in data.get("assets") or []:
            name = str(asset.get("name", ""))
            if name.lower().endswith(".exe"):
                installer = str(asset.get("browser_download_url", ""))
                break
        if not installer:
            return
        self.found.emit({
            "version": tag,
            "notes": str(data.get("body") or "")[:600],
            "url": installer,
            "page": str(data.get("html_url") or ""),
        })


# --------------------------------------------------------------------------
class _GlassDialog(QDialog):
    """Окно в оформлении приложения."""

    def __init__(self, parent=None, title: str = ""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(520)
        self.setStyleSheet(f"""
            QDialog {{
                background: #120B2A;
                border: 1px solid rgba(196, 181, 253, 0.35);
                border-radius: 18px;
            }}
            QLabel {{ color: #EDE9FE; }}
            QPushButton {{
                color: #EDE9FE;
                background: rgba(139, 92, 246, 0.30);
                border: 1px solid rgba(196, 181, 253, 0.45);
                border-radius: 12px;
                padding: 10px 22px;
                font-weight: 600;
            }}
            QPushButton:hover {{ background: rgba(139, 92, 246, 0.50); }}
            QProgressBar {{
                background: rgba(255, 255, 255, 0.12);
                border: none;
                border-radius: 6px;
                height: 10px;
                text-align: center;
                color: transparent;
            }}
            QProgressBar::chunk {{
                background: #A855F7;
                border-radius: 6px;
            }}
        """)


class UpdateDialog(_GlassDialog):
    """Предложение обновиться."""

    def __init__(self, parent, info: dict):
        super().__init__(parent, "Доступно обновление")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 20)
        layout.setSpacing(12)

        title = QLabel(f"Вышла версия {info['version']}", self)
        title.setFont(theme.font(15, theme.QFont.Weight.DemiBold))
        layout.addWidget(title)

        text = QLabel("Обновить программу сейчас? Все настройки и резервные "
                      "копии сохранятся.", self)
        text.setWordWrap(True)
        text.setStyleSheet("color: rgba(237, 233, 254, 0.75);")
        layout.addWidget(text)

        if info.get("notes"):
            notes = QLabel(info["notes"], self)
            notes.setWordWrap(True)
            notes.setMaximumHeight(120)
            notes.setStyleSheet("color: rgba(196, 181, 253, 0.85); font-size: 11px;")
            layout.addWidget(notes)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        later = QPushButton("Позже", self)
        later.clicked.connect(self.reject)
        buttons.addWidget(later)
        update = QPushButton(f"Обновить до {info['version']}", self)
        update.clicked.connect(self.accept)
        buttons.addWidget(update)
        layout.addLayout(buttons)


class DownloadDialog(_GlassDialog):
    """Загрузка обновления с гифкой и прогрессом."""

    def __init__(self, parent, url: str, target: Path):
        super().__init__(parent, "Обновление BlitzCustom")
        self.url = url
        self.target = target
        self.cancelled = False
        self.error = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        self.picture = QLabel(self)
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setFixedHeight(220)
        gif = utils.assets_dir() / "update.gif"
        if gif.is_file():
            self._movie = QMovie(str(gif))
            self._movie.jumpToFrame(0)
            frame = self._movie.currentPixmap().size()
            if frame.height() > 0:
                scale = 220 / frame.height()
                self._movie.setScaledSize(frame * scale)
            self.picture.setMovie(self._movie)
            self._movie.start()
        layout.addWidget(self.picture)

        caption = QLabel("Программа обновляется, подожди, будь медленнее…", self)
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        caption.setFont(theme.font(11, theme.QFont.Weight.DemiBold))
        caption.setWordWrap(True)
        layout.addWidget(caption)

        self.bar = QProgressBar(self)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        layout.addWidget(self.bar)

        self.status = QLabel("Подключаюсь к GitHub…", self)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setStyleSheet("color: rgba(237, 233, 254, 0.65); font-size: 11px;")
        layout.addWidget(self.status)

    def start(self) -> None:
        threading.Thread(target=self._download, daemon=True).start()

    def _download(self) -> None:
        try:
            request = urllib.request.Request(self.url, headers={"User-Agent": "BlitzCustom"})
            with urllib.request.urlopen(request, timeout=60) as response:
                total = int(response.headers.get("Content-Length") or 0)
                done = 0
                with open(self.target, "wb") as handle:
                    while True:
                        if self.cancelled:
                            return
                        chunk = response.read(65536)
                        if not chunk:
                            break
                        handle.write(chunk)
                        done += len(chunk)
                        if total:
                            percent = int(done * 100 / total)
                            QTimer.singleShot(0, lambda p=percent: self._progress(p))
            QTimer.singleShot(0, self.accept)
        except Exception as exc:          # noqa: BLE001 - покажем ошибку
            self.error = str(exc)
            QTimer.singleShot(0, self.reject)

    def _progress(self, percent: int) -> None:
        self.bar.setValue(percent)
        self.status.setText(f"Скачано {percent}%")
