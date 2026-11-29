"""Проверка обновлений на GitHub и загрузка новой версии."""
from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QMovie
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QFrame,
    QPushButton,
    QVBoxLayout,
)

import utils
from . import theme

API_URL = "https://api.github.com/repos/IgorKob/BlitzCustom/releases/latest"
VERSION_URL = "https://raw.githubusercontent.com/IgorKob/BlitzCustom/main/version.json"


def _parse_date(value: str):
    """Разбирает ISO-дату публикации релиза."""
    import datetime as _dt

    raw = str(value or "").strip()
    if not raw:
        return None
    raw = raw.replace("Z", "+00:00")
    try:
        parsed = _dt.datetime.fromisoformat(raw)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(_dt.timezone.utc).replace(tzinfo=None)
        return parsed
    except ValueError:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f"):
        try:
            return _dt.datetime.strptime(raw, fmt)
        except ValueError:
            continue
    try:
        return _dt.datetime.fromtimestamp(float(raw))
    except (TypeError, ValueError, OSError):
        return None


def _build_time():
    """Дата сборки текущей версии."""
    return _parse_date(getattr(utils, "BUILD_TIME", ""))


def _version_tuple(text: str) -> tuple[int, ...]:
    """0.7a -> (0, 0, 7, 1): буква считается младшим разрядом."""
    result: list[int] = []
    for part in str(text).split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        letters = "".join(ch for ch in part if ch.isalpha()).lower()
        result.append(int(digits) if digits else 0)
        # буквы сравниваются как последовательность: g < gfix < h
        for letter in letters:
            result.append(ord(letter) - 96)
        result.append(0)
    return tuple(result) or (0,)


class UpdateChecker(QObject):
    """Фоновая проверка последнего релиза."""

    found = Signal(dict)
    failed = Signal(str)

    def check(self) -> None:
        threading.Thread(target=self._worker, daemon=True).start()

    # ------------------------------------------------------------------
    def _from_manifest(self) -> dict | None:
        """Основной путь: version.json в репозитории (без лимитов API)."""
        import time
        # обходим кэш CDN: добавляем метку времени
        url = f"{VERSION_URL}?t={int(time.time())}"
        request = urllib.request.Request(
            url, headers={"User-Agent": "BlitzCustom", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(request, timeout=12) as response:
            data = json.loads(response.read().decode("utf-8"))
        return {
            "tag_name": data.get("version", ""),
            "body": data.get("notes", ""),
            "html_url": data.get("page", ""),
            "published_at": data.get("published", ""),
            "assets": [{"name": (data.get("installer", "").rsplit("/", 1) or [""])[-1],
                        "browser_download_url": data.get("installer", "")}],
        }

    def _from_api(self) -> dict | None:
        request = urllib.request.Request(
            API_URL, headers={"User-Agent": "BlitzCustom",
                              "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))

    def _from_redirect(self) -> str | None:
        """Запасной путь без API: узнаём тег по редиректу страницы релиза."""
        url = "https://github.com/IgorKob/BlitzCustom/releases/latest"
        request = urllib.request.Request(url, headers={"User-Agent": "BlitzCustom"})
        with urllib.request.urlopen(request, timeout=15) as response:
            final = response.geturl()
        if "/tag/" in final:
            return final.rsplit("/tag/", 1)[1].strip("/")
        return None

    def _worker(self) -> None:
        import logging
        log = logging.getLogger("blitz")

        data: dict | None = None
        reason = ""
        # 1. version.json — самый быстрый и надёжный путь
        try:
            data = self._from_manifest()
        except Exception as exc:      # noqa: BLE001 - пробуем API
            reason = f"manifest: {exc}"
            log.warning("Проверка через version.json не удалась: %s", exc)
            try:
                data = self._from_api()
            except Exception as api_exc:   # noqa: BLE001 - пробуем редирект
                reason += f"; api: {api_exc}"
                log.warning("Проверка обновлений через API не удалась: %s", api_exc)

        if data is not None:
            tag = str(data.get("tag_name") or "").lstrip("vV")
            installer = ""
            for asset in data.get("assets") or []:
                if str(asset.get("name", "")).lower().endswith(".exe"):
                    installer = str(asset.get("browser_download_url", ""))
                    break
            notes = str(data.get("body") or "")[:600]
            page = str(data.get("html_url") or "")
        else:
            try:
                tag = self._from_redirect()
            except Exception as exc:   # noqa: BLE001 - сеть недоступна
                self.failed.emit(f"нет связи с GitHub ({reason or exc})")
                return
            if not tag:
                self.failed.emit("не удалось определить последнюю версию")
                return
            installer = ("https://github.com/IgorKob/BlitzCustom/releases/download/"
                         f"{tag}/BlitzCustom-Setup-{tag}.exe")
            notes = ""
            page = f"https://github.com/IgorKob/BlitzCustom/releases/tag/{tag}"

        if not tag:
            self.failed.emit("GitHub не вернул версию релиза")
            return
        published = _parse_date((data or {}).get("published_at", ""))
        built = _build_time()
        newer = None
        if published is not None and built is not None:
            # надёжнее сравнивать даты публикации, а не строки версий
            newer = published > built
        if newer is None:
            newer = _version_tuple(tag) > _version_tuple(utils.APP_VERSION)
        if not newer:
            self.failed.emit(f"установлена актуальная версия {utils.APP_VERSION}")
            return
        if not installer:
            self.failed.emit("в релизе нет файла установщика")
            return
        log.info("Доступно обновление: %s -> %s", utils.APP_VERSION, tag)
        self.found.emit({"version": tag, "notes": notes, "url": installer,
                         "page": page,
                         "published": (data or {}).get("published_at", "")})


# --------------------------------------------------------------------------
class _GlassDialog(QDialog):
    """Своё окно в оформлении приложения: без системной рамки и иконок."""

    def __init__(self, parent=None, title: str = ""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumWidth(540)

        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._panel = QFrame(self)
        self._panel.setObjectName("panel")
        self._panel.setStyleSheet("""
            QFrame#panel {
                background: #120B2A;
                border: 1px solid rgba(196, 181, 253, 0.40);
                border-radius: 20px;
            }
            QLabel { color: #EDE9FE; }
            QPushButton {
                color: #EDE9FE;
                background: rgba(139, 92, 246, 0.30);
                border: 1px solid rgba(196, 181, 253, 0.45);
                border-radius: 12px;
                padding: 10px 22px;
                font-weight: 600;
            }
            QPushButton:hover { background: rgba(139, 92, 246, 0.55); }
            QProgressBar {
                background: rgba(255, 255, 255, 0.12);
                border: none;
                border-radius: 6px;
                min-height: 10px;
                max-height: 10px;
                text-align: center;
                color: transparent;
            }
            QProgressBar::chunk { background: #A855F7; border-radius: 6px; }
        """)
        self._outer.addWidget(self._panel)
        self.layout = QVBoxLayout(self._panel)
        self.layout.setContentsMargins(26, 18, 26, 22)
        self.layout.setSpacing(12)

        # только крестик закрытия
        top = QHBoxLayout()
        top.addStretch(1)
        self.close_button = QPushButton("✕", self._panel)
        self.close_button.setFixedSize(30, 30)
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.setStyleSheet(
            "QPushButton { padding: 0; border-radius: 15px; font-size: 14px; }")
        self.close_button.clicked.connect(self.reject)
        top.addWidget(self.close_button)
        self.layout.addLayout(top)

    # окно закреплено по центру экрана: перетаскивание отключено



class UpdateDialog(_GlassDialog):
    """Предложение обновиться."""

    def __init__(self, parent, info: dict):
        super().__init__(parent, "Доступно обновление")

        published = str(info.get("published") or "")[:10]
        title = QLabel(f"Вышла версия {info['version']}"
                       + (f" · {published}" if published else ""), self._panel)
        title.setFont(theme.font(15, theme.QFont.Weight.DemiBold))
        self.layout.addWidget(title)

        text = QLabel("Обновить программу сейчас? Все настройки и резервные "
                      "копии сохранятся.", self._panel)
        text.setWordWrap(True)
        text.setStyleSheet("color: rgba(237, 233, 254, 0.75);")
        self.layout.addWidget(text)

        if info.get("notes"):
            notes = QPlainTextEdit(self._panel)
            notes.setPlainText(info["notes"])
            notes.setReadOnly(True)
            notes.setFixedHeight(150)
            notes.setStyleSheet(
                "QPlainTextEdit { background: rgba(10, 8, 24, 0.55);"
                " color: rgba(226, 214, 255, 0.92); border: 1px solid"
                " rgba(196,181,253,0.25); border-radius: 10px; padding: 8px;"
                " font-size: 11px; }")
            self.layout.addWidget(notes)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        later = QPushButton("Позже", self._panel)
        later.clicked.connect(self.reject)
        buttons.addWidget(later)
        update = QPushButton(f"Обновить до {info['version']}", self._panel)
        update.clicked.connect(self.accept)
        buttons.addWidget(update)
        self.layout.addLayout(buttons)


class DownloadDialog(_GlassDialog):
    """Загрузка обновления: гифка, прогресс и один крестик для отмены."""

    progress = Signal(int)
    completed = Signal(bool)

    def __init__(self, parent, url: str, target: Path):
        super().__init__(parent, "Обновление BlitzCustom")
        self.url = url
        self.target = target
        self.cancelled = False
        self.ok = False

        self.close_button.clicked.disconnect()
        self.close_button.clicked.connect(self._cancel)

        self.picture = QLabel(self._panel)
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setFixedHeight(230)
        gif = Path("assets/update.gif")
        if not gif.is_file():
            gif = utils.assets_dir() / "update.gif"
        if gif.is_file():
            self._movie = QMovie(str(gif))
            self._movie.jumpToFrame(0)
            frame = self._movie.currentPixmap().size()
            if frame.height() > 0:
                self._movie.setScaledSize(frame * (230 / frame.height()))
            self.picture.setMovie(self._movie)
            self._movie.start()
        self.layout.addWidget(self.picture)

        caption = QLabel("Программа обновляется, подожди, будь медленнее…",
                         self._panel)
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        caption.setFont(theme.font(11, theme.QFont.Weight.DemiBold))
        caption.setWordWrap(True)
        self.layout.addWidget(caption)

        self.bar = QProgressBar(self._panel)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.layout.addWidget(self.bar)

        self.status = QLabel("Подключаюсь к GitHub…", self._panel)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setStyleSheet("color: rgba(237, 233, 254, 0.65); font-size: 11px;")
        self.layout.addWidget(self.status)

        # сигналы из фонового потока приходят в GUI безопасно
        self._player = None
        music = utils.assets_dir() / "update.mp3"
        if music.is_file():
            try:
                from PySide6.QtCore import QUrl
                from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
                self._player = QMediaPlayer(self)
                audio = QAudioOutput(self)
                audio.setVolume(0.45)
                self._player.setAudioOutput(audio)
                self._player.setSource(QUrl.fromLocalFile(str(music)))
                self._player.setLoops(QMediaPlayer.Loops.Infinite)
            except Exception:
                self._player = None

        self.progress.connect(self._on_progress)
        self.completed.connect(self._on_completed)

    # ------------------------------------------------------------------
    def _cancel(self) -> None:
        self.cancelled = True
        self.reject()

    def _stop_playback(self) -> None:
        """Гасит музыку и гифку: иначе они живут после закрытия окна."""
        if self._player is not None:
            try:
                self._player.stop()
            except RuntimeError:
                pass
        movie = getattr(self, "_movie", None)
        if movie is not None:
            try:
                movie.stop()
            except RuntimeError:
                pass

    def _discard_partial(self) -> None:
        """Удаляет недокачанный установщик, чтобы не копить мусор в temp."""
        if self.ok:
            return
        try:
            if self.target.is_file():
                self.target.unlink()
        except OSError:
            pass

    def reject(self) -> None:
        self.cancelled = True
        self._stop_playback()
        self._discard_partial()
        super().reject()

    def accept(self) -> None:
        self._stop_playback()
        super().accept()

    def start(self) -> None:
        if self._player is not None:
            self._player.play()
        threading.Thread(target=self._download, daemon=True).start()

    def closeEvent(self, event) -> None:
        self.cancelled = True
        self._stop_playback()
        self._discard_partial()
        super().closeEvent(event)

    def _download(self) -> None:
        try:
            request = urllib.request.Request(
                self.url, headers={"User-Agent": "BlitzCustom"})
            with urllib.request.urlopen(request, timeout=120) as response:
                total = int(response.headers.get("Content-Length") or 0)
                done = 0
                with open(self.target, "wb") as handle:
                    while True:
                        if self.cancelled:
                            return
                        chunk = response.read(262144)
                        if not chunk:
                            break
                        handle.write(chunk)
                        done += len(chunk)
                        if total:
                            self.progress.emit(int(done * 100 / total))
            self.ok = True
            self.completed.emit(True)
        except Exception as exc:          # noqa: BLE001 - покажем ошибку
            self.error = str(exc)
            self.completed.emit(False)

    def _on_progress(self, percent: int) -> None:
        self.bar.setValue(percent)
        self.status.setText(f"Скачано {percent}%")

    def _on_completed(self, ok: bool) -> None:
        if ok:
            self.status.setText("Готово, запускаю установщик…")
            QTimer.singleShot(400, self.accept)
        else:
            self.status.setText(f"Ошибка загрузки: {getattr(self, 'error', '')}")
