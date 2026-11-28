"""Запуск игры из приложения: заставка, трей и возврат окна."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QProcess, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMenu,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

import utils
from . import theme


class SplashWindow(QWidget):
    """Заставка перед запуском игры: просто картинка по центру экрана."""

    finished = Signal()

    def __init__(self, image: Path | None = None, sound: Path | None = None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("background: transparent;")

        self._player = None
        self._effect = None
        if sound is not None and sound.is_file():
            try:
                from PySide6.QtCore import QUrl
                if sound.suffix.lower() == ".wav":
                    # WAV играет через QSoundEffect — этот путь проверен в сборке
                    from PySide6.QtMultimedia import QSoundEffect
                    self._effect = QSoundEffect(self)
                    self._effect.setSource(QUrl.fromLocalFile(str(sound)))
                    self._effect.setVolume(0.8)
                else:
                    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
                    self._player = QMediaPlayer(self)
                    audio = QAudioOutput(self)
                    audio.setVolume(0.8)
                    self._player.setAudioOutput(audio)
                    self._player.setSource(QUrl.fromLocalFile(str(sound)))
            except ImportError:
                self._player = None

        pixmap = QPixmap()
        candidates = [image] if image is not None else []
        candidates += [utils.assets_dir() / name
                       for name in ("splash.webp", "splash.png", "hero.webp")]
        for candidate in candidates:
            if candidate is not None and Path(candidate).is_file():
                loaded = QPixmap(str(candidate))
                if not loaded.isNull():
                    pixmap = loaded
                    break

        screen = QApplication.primaryScreen()
        limit = 900
        if screen is not None:
            limit = min(900, int(screen.availableGeometry().width() * 0.7))
        if not pixmap.isNull():
            pixmap = pixmap.scaled(QSize(limit, limit),
                                   Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
        self.setFixedSize(pixmap.size() if not pixmap.isNull() else QSize(600, 340))

        self.picture = QLabel(self)
        self.picture.setGeometry(self.rect())
        if not pixmap.isNull():
            self.picture.setPixmap(pixmap)

    def show_center(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.center().x() - self.width() // 2,
                      area.center().y() - self.height() // 2)
        self.show()
        self.raise_()
        if self._effect is not None:
            QTimer.singleShot(60, self._effect.play)
        elif self._player is not None:
            QTimer.singleShot(60, self._player.play)
        QTimer.singleShot(3330, self._finish)

    def _finish(self) -> None:
        self.close()
        self.finished.emit()


class GameLauncher(QWidget):
    """Держит процесс игры, трей и возвращает окно после выхода."""

    closed = Signal()
    failed = Signal()

    def __init__(self, window: QWidget):
        super().__init__(window)
        self.window = window
        self.process: QProcess | None = None
        self.tray: QSystemTrayIcon | None = None
        self._hidden = False

    # ------------------------------------------------------------ трей
    def ensure_tray(self) -> QSystemTrayIcon | None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        if self.tray is None:
            icon = QIcon(str(utils.assets_dir() / "icon.ico"))
            if icon.isNull():
                icon = self.window.windowIcon()
            self.tray = QSystemTrayIcon(icon, self)
            self.tray.setToolTip("BlitzCustom")
            menu = QMenu()
            menu.addAction("Открыть BlitzCustom", self.restore_window)
            menu.addSeparator()
            menu.addAction("Выход", self._quit)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(self._on_tray_click)
            self.tray.show()
        return self.tray

    def _on_tray_click(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.restore_window()

    def _quit(self) -> None:
        if self.tray is not None:
            self.tray.hide()
        self.window.close()
        QApplication.quit()

    def restore_window(self) -> None:
        self._hidden = False
        self.window.showMaximized()
        self.window.raise_()
        self.window.activateWindow()
        if self.tray is not None and (self.process is None
                                      or self.process.state() == QProcess.ProcessState.NotRunning):
            self.tray.hide()

    # ------------------------------------------------------------ запуск
    def launch(self, exe: Path, splash_first: bool = True,
               image: Path | None = None, sound: Path | None = None) -> bool:
        if self.process is not None and self.process.state() != QProcess.ProcessState.NotRunning:
            return False
        self.ensure_tray()

        if splash_first:
            self.splash = SplashWindow(image, sound)
            self.splash.finished.connect(lambda: self._start_process(exe))
            self.splash.show_center()
        else:
            self._start_process(exe)
        return True

    def _start_process(self, exe: Path) -> None:
        import logging
        logging.getLogger("blitz").info("Запуск игры: %s", exe)
        self._fallback_done = False
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(exe.parent))
        self.process.finished.connect(self._on_finished)
        self.process.errorOccurred.connect(self._on_error)
        self.process.start(str(exe), [])
        self._hidden = True
        self.window.hide()
        # если процесс не поднялся за пару секунд — запускаем через оболочку
        QTimer.singleShot(2500, self._check_started)

    def _check_started(self) -> None:
        """Страховка: если прямой запуск не сработал, пробуем через систему."""
        if self.process is None or self._fallback_done:
            return
        if self.process.state() == QProcess.ProcessState.NotRunning:
            self._shell_launch()

    def _shell_launch(self) -> None:
        """Запуск exe средствами Windows (ShellExecute) — совместимее."""
        self._fallback_done = True
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            exe = Path(self.process.program()) if self.process else None
            if exe is not None and exe.is_file():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(exe)))
        except Exception:
            pass

    def _on_finished(self, _code, _status) -> None:
        self.closed.emit()
        self.restore_window()

    def _on_error(self, _error) -> None:
        """Прямой запуск не удался — пробуем через оболочку Windows."""
        if not self._fallback_done:
            self._shell_launch()
            return
        self.closed.emit()
        self.restore_window()
        try:
            self.window.show_toast(
                "Не удалось запустить игру. Проверьте, что в папке игры есть tanksblitz.exe.",
                "error")
        except Exception:
            pass
