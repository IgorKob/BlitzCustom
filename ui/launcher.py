"""Запуск игры из приложения: заставка, трей и возврат окна."""
from __future__ import annotations

from pathlib import Path
import threading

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
        # звук заставки не должен тянуться поверх уже запущенной игры
        for player in (self._effect, self._player):
            if player is not None:
                try:
                    player.stop()
                except RuntimeError:
                    pass
        self.close()
        self.finished.emit()


class GameLauncher(QWidget):
    """Держит процесс игры, трей и возвращает окно после выхода."""

    closed = Signal()
    failed = Signal()
    # результат фоновой проверки «игра запущена»: приходит уже в поток GUI
    probed = Signal(bool)

    def __init__(self, window: QWidget):
        super().__init__(window)
        self.window = window
        self.process: QProcess | None = None
        self.tray: QSystemTrayIcon | None = None
        self._hidden = False
        self._started_at: float | None = None
        self._launcher_tried = False
        self._seen_game = False
        self._auto_ticks = 0
        self._auto_done = False
        self._poll_ticks = 0
        self._poll = QTimer(self)
        self._poll.setInterval(1200)
        self._poll.timeout.connect(self._check_running)
        # последний известный результат проверки и признак идущего опроса
        self.game_running = False
        self._probe_busy = False
        self._probe_dirty = False

    # -------------------------------------------------- проверка процессов
    def probe_async(self) -> bool:
        """Возвращает последнее известное состояние и запускает фоновый опрос.

        `tasklist` на слабой машине идёт 350-450 мс: в главном потоке это
        заметный рывок каждые несколько секунд (именно из-за него «пролагивала»
        змейка). Поэтому опрос всегда идёт в отдельном потоке.
        """
        if self._probe_busy:
            self._probe_dirty = True
        else:
            self._probe_busy = True
            threading.Thread(target=self._probe_worker, daemon=True).start()
        return self.game_running

    def _probe_worker(self) -> None:
        try:
            found = bool(self._running_processes())
        except Exception:      # noqa: BLE001 - опрос не должен ломать интерфейс
            found = False
        self.game_running = found
        self._probe_busy = False
        repeat = self._probe_dirty
        self._probe_dirty = False
        try:
            self.probed.emit(found)
        except RuntimeError:      # окно уже закрыли
            return
        if repeat:
            self.probe_async()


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
            # меню держим ссылкой: трей не становится его владельцем,
            # иначе меню по правому клику не открывается
            self._tray_menu = QMenu(self.window)
            self._tray_menu.addAction("Открыть BlitzCustom", self.restore_window)
            self._tray_menu.addSeparator()
            self._tray_menu.addAction("Выход", self._quit)
            self.tray.setContextMenu(self._tray_menu)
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

        # Заставка — только оформление: запуск не должен от неё зависеть.
        if splash_first:
            try:
                self.splash = SplashWindow(image, sound)
                self.splash.show_center()
            except Exception:
                import logging
                logging.getLogger("blitz").exception("Заставка не открылась")
        self._start_process(exe)
        return True

    def reset(self) -> None:
        """Сбрасывает состояние запуска, если предыдущая попытка зависла."""
        try:
            self._poll.stop()
        except Exception:
            pass
        if self.process is not None and self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1500)
        self.process = None
        self._seen_game = False
        self._poll_ticks = 0
        self._launcher_tried = False
        self._fallback_done = False

    def _start_process(self, exe: Path) -> None:
        import logging
        logging.getLogger("blitz").info("Запуск игры: %s", exe)
        self._fallback_done = False
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(exe.parent))
        self.process.finished.connect(self._on_finished)
        self.process.errorOccurred.connect(self._on_error)
        self._exe = exe
        self._seen_game = False
        self._poll_ticks = 0
        self.process.start(str(exe), [])
        # следим за процессом игры по имени: exe может перезапускать себя
        self._poll.start()
        self._auto_ticks = 0
        self._auto_done = False
        if getattr(self, "auto_play", False):
            QTimer.singleShot(1500, self._auto_play_tick)
        QTimer.singleShot(2500, self._check_started)

    # имена процессов, которые означают «игра или её лаунчер запущены»
    GAME_PROCESSES = ("tanksblitz.exe", "wotb.exe", "wotblitz.exe", "lgc_api.exe")

    def _running_processes(self) -> list[str]:
        """Список запущенных процессов игры и лаунчера."""
        import subprocess
        try:
            result = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return []
        found = []
        for line in (result.stdout or "").splitlines():
            name = line.split(",")[0].strip('" ').lower()
            if name in self.GAME_PROCESSES and name != "blitzcustom.exe":
                found.append(name)
        return found

    def _auto_play_tick(self) -> None:
        """Ждёт окно клиента и нажимает в нём «Играть»."""
        import logging
        log = logging.getLogger("blitz")
        if self._auto_done or not getattr(self, "auto_play", False):
            return
        self._auto_ticks += 1
        if self._auto_ticks > 60:          # минута ожидания
            log.info("Автонажатие «Играть»: окно клиента не найдено")
            return
        try:
            from .autoclick import click_play_button, find_client_window
            hwnd = find_client_window()
            if hwnd is not None:
                log.info("Автонажатие «Играть» в окне клиента")
                click_play_button(hwnd)
                self._auto_done = True
                return
        except Exception as exc:      # noqa: BLE001 - автоматизация не критична
            log.warning("Автонажатие не удалось: %s", exc)
            return
        QTimer.singleShot(1000, self._auto_play_tick)

    def _game_running(self) -> bool:
        """Проверяет, запущен ли процесс игры (по имени)."""
        return bool(self._running_processes())

    def _check_running(self) -> None:
        """Ждёт появления и завершения процесса игры (без блокировки окна)."""
        import logging
        log = logging.getLogger("blitz")
        self._poll_ticks += 1
        # опрос идёт в фоне: результат придёт сигналом probed
        self.probe_async()
        running = self.game_running
        if running and not self._seen_game:
            log.info("Найден процесс игры")
        if running:
            self._seen_game = True
            self._on_started()
            return
        if self._seen_game:
            log.info("Игра закрылась")
            self._poll.stop()
            self.closed.emit()
            self.restore_window()
            return
        if self._poll_ticks >= 20:          # около 24 секунд ожидания
            self._poll.stop()
            log.error("Игра не появилась в процессах за 24 секунды")
            if not self._launcher_tried:
                self._launcher_tried = True
                if self._try_official_entry():
                    return
                if self._try_launcher():
                    return
            self.restore_window()
            self.window.show_toast(
                "Игра не запустилась. Проверьте путь к exe или запустите Lesta Game Center.",
                "error")

    def _on_started(self) -> None:
        """Процесс игры реально запустился — уводим окно в трей."""
        if self._hidden:
            return
        self._hidden = True
        import time
        self._started_at = time.time()
        self.window.hide()

    def _check_started(self) -> None:
        """Страховка: если прямой запуск не сработал, пробуем через систему."""
        if self.process is None or self._fallback_done:
            return
        state = self.process.state()
        if state != QProcess.ProcessState.NotRunning:
            self._on_started()
            return
        # процесс не поднялся: пробуем через оболочку и только потом прячем окно
        self._shell_launch()
        QTimer.singleShot(1200, self._on_started)

    def _shell_launch(self) -> None:
        """Запуск exe средствами Windows (ShellExecute) — совместимее."""
        import logging
        import time
        self._started_at = time.time()
        self._fallback_done = True
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            exe = Path(self.process.program()) if self.process else None
            if exe is not None and exe.is_file():
                logging.getLogger("blitz").info("Повторный запуск через оболочку: %s", exe)
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(exe)))
        except Exception as exc:
            logging.getLogger("blitz").error("Оболочный запуск не удался: %s", exc)

    def _finish_if_no_game(self) -> None:
        if self._seen_game:
            return
        self._poll.stop()
        self.restore_window()

    def _try_official_entry(self) -> bool:
        """Запуск через официальную точку входа клиента: lgc_api.exe --open."""
        import logging
        if self.process is None:
            return False
        exe = Path(self.process.program()) if self.process.program() else None
        if exe is None:
            return False
        candidate = exe.parent / "lgc_api.exe"
        if not candidate.is_file():
            return False
        logging.getLogger("blitz").info("Пробую официальный запуск: %s --open", candidate)
        try:
            from PySide6.QtCore import QProcess as _QP
            self._official = _QP(self)
            self._official.setWorkingDirectory(str(candidate.parent))
            self._official.start(str(candidate), ["--open"])
            self.window.show_toast(
                "Прямой запуск не сработал — открываю клиент Lesta официально.", "info")
            return True
        except Exception:
            return False

    def _find_launcher(self) -> Path | None:
        """Ищет Lesta Game Center — он умеет запускать игру правильно."""
        import os
        names = ("LestaGameCenter.exe", "GameCenter.exe")
        roots = []
        for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA", "APPDATA"):
            base = os.environ.get(var)
            if not base:
                continue
            roots.append(Path(base) / "Lesta" / "GameCenter")
            roots.append(Path(base) / "Lesta" / "Game Center")
        for folder in roots:
            try:
                if not folder.is_dir():
                    continue
                for name in names:
                    candidate = folder / name
                    if candidate.is_file():
                        return candidate
                for entry in folder.rglob("*.exe"):
                    if entry.name.lower() in {n.lower() for n in names}:
                        return entry
            except OSError:
                continue
        return None

    def _try_launcher(self) -> bool:
        """Пробует запустить игру через лаунчер Lesta."""
        import logging
        launcher = self._find_launcher()
        if launcher is None:
            return False
        logging.getLogger("blitz").info("Запуск через лаунчер: %s", launcher)
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(launcher)))
            self.window.show_toast(
                "Игра не стартовала напрямую — открываю Lesta Game Center.", "info")
            return True
        except Exception:
            return False

    def _on_finished(self, code, status) -> None:
        import logging
        logging.getLogger("blitz").info("Процесс запуска завершился: код=%s, статус=%s",
                                        code, status)
        # окно вернём, только если сама игра так и не появилась
        if not self._seen_game:
            QTimer.singleShot(1500, self._finish_if_no_game)

    def _on_error(self, error) -> None:
        """Прямой запуск не удался — пробуем через оболочку Windows."""
        import logging
        message = ""
        if self.process is not None:
            message = self.process.errorString()
        logging.getLogger("blitz").error(
            "Ошибка запуска игры (%s): %s", error, message)
        if not self._fallback_done:
            self._shell_launch()
            return
        self.closed.emit()
        self.restore_window()
        try:
            text = "Не удалось запустить игру"
            if message:
                text += f": {message}"
            text += ". Проверьте путь к exe в настройках."
            self.window.show_toast(text, "error")
        except Exception:
            pass
