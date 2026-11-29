"""Оформленное окно установки и удаления BlitzCustom.

Файл `BlitzCustom-Setup-<версия>.exe` — это сама программа: по имени файла
(или ключу `--install`) она открывает это окно вместо обычного интерфейса.
Окно повторяет оформление приложения: стеклянные кнопки с анимацией нажатия,
фоны на каждый шаг, звуковое сопровождение и плавные переходы.
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QPoint, QPropertyAnimation, QRectF,
                            QSize, Qt, QTimer, Property, Signal, QObject)
from PySide6.QtGui import (QColor, QFont, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPixmap)
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QHBoxLayout,
                               QLabel, QLineEdit, QVBoxLayout, QWidget)

import installer_core
import utils
from . import sounds, theme
from .widgets import AccentButton, GhostButton, paint_liquid_glass

STAGES = {
    "welcome": "setup_welcome.webp",
    "install": "setup_progress.webp",
    "finish": "setup_finish.webp",
    "uninstall": "setup_progress.webp",
}


class _Worker(QObject):
    """Фоновая установка: сообщает прогресс, не замораживая анимации."""

    progress = Signal(int, str)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, func, parent=None):
        super().__init__(parent)
        self._func = func

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            result = self._func(self.progress.emit)
        except installer_core.InstallError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:      # noqa: BLE001 - показываем текст в окне
            utils.LOG.exception("Ошибка установки")
            self.failed.emit(f"Неизвестная ошибка: {exc}")
        else:
            self.done.emit(result or {})


class GlassProgress(QWidget):
    """Полоса прогресса в стиле приложения: градиент, блик, бегущая волна."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._value = 0.0
        self._phase = 0.0
        self.setFixedHeight(14)
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)

    def set_value(self, percent: int) -> None:
        target = max(0.0, min(1.0, percent / 100))
        animation = QPropertyAnimation(self, b"value", self)
        animation.setDuration(280)
        animation.setStartValue(self._value)
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)

    def start_wave(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop_wave(self) -> None:
        self._timer.stop()

    def _get_value(self) -> float:
        return self._value

    def _set_value(self, value: float) -> None:
        self._value = value
        self.update()

    value = Property(float, _get_value, _set_value)

    def _tick(self) -> None:
        self._phase = (self._phase + 0.03) % 1.0
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        track = QPainterPath()
        track.addRoundedRect(rect, 7, 7)
        painter.fillPath(track, QColor(255, 255, 255, 26))

        width = rect.width() * self._value
        if width > 2:
            fill = QRectF(rect.left(), rect.top(), width, rect.height())
            path = QPainterPath()
            path.addRoundedRect(fill, 7, 7)
            gradient = QLinearGradient(rect.topLeft(), rect.topRight())
            gradient.setColorAt(0.0, theme.ACCENT)
            gradient.setColorAt(0.6, theme.ACCENT_LIGHT)
            gradient.setColorAt(1.0, theme.BLUE)
            painter.fillPath(path, gradient)
            # блик, бегущий по полосе
            shine = fill.width() * 0.28
            x = fill.left() + (fill.width() + shine) * self._phase - shine
            glow = QLinearGradient(x, 0, x + shine, 0)
            glow.setColorAt(0.0, QColor(255, 255, 255, 0))
            glow.setColorAt(0.5, QColor(255, 255, 255, 110))
            glow.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillPath(path, glow)
        painter.end()


class GlassCard(QWidget):
    """Стеклянная панель в стиле приложения: блик, кромка, подсветка."""

    def __init__(self, parent=None, radius: int = 22):
        super().__init__(parent)
        self._radius = radius
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        paint_liquid_glass(painter, rect, self._radius, tint=theme.ACCENT,
                           strength=0.30, hover=0.0, pressed=0.0)
        painter.end()


class SetupWindow(QWidget):
    """Окно установки: фон на каждый шаг, стеклянная панель и кнопки."""

    def __init__(self, mode: str = "install", *, version: str = "",
                 target: Path | None = None):
        super().__init__(None)
        self.mode = mode
        self.version = version or getattr(utils, "APP_VERSION", "")
        self.target = Path(target) if target else installer_core.default_dir()
        self.stage = "welcome" if mode == "install" else "uninstall"
        self._busy = False
        self._killed: list[int] = []
        self._shortcuts: list[str] = []
        self._backgrounds: dict[str, QPixmap] = {}
        self._bg_key = ""
        self._fade = 1.0
        self._close_armed = True

        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("Установка BlitzCustom" if mode == "install"
                            else "Удаление BlitzCustom")
        icon = utils.assets_dir() / "icon.ico"
        if icon.is_file():
            self.setWindowIcon(QIcon(str(icon)))
        self.setFixedSize(self._preferred_size())

        self._fade_anim = QPropertyAnimation(self, b"fade", self)
        self._fade_anim.setDuration(420)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._build()
        self._load_backgrounds()
        self._apply_stage(self.stage, animate=False)
        # копии закрываем после появления окна, чтобы оно успело отрисоваться
        QTimer.singleShot(0, self._scan_running)

    # ------------------------------------------------------------------ вид
    def _preferred_size(self) -> QSize:
        screen = QApplication.primaryScreen()
        if screen is None:
            return QSize(1120, 700)
        area = screen.availableGeometry()
        width = min(1160, int(area.width() * 0.92))
        height = min(720, int(area.height() * 0.92))
        return QSize(max(900, width), max(560, height))

    def _build(self) -> None:
        # верхняя строка: логотип, версия и крестик
        self.close_button = GhostButton("Закрыть", self, icon="close", height=34)
        self.close_button.clicked.connect(self._on_close_clicked)
        self.close_button.setFixedWidth(126)

        root = QVBoxLayout(self)
        root.setContentsMargins(38, 30, 38, 30)
        root.setSpacing(0)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.logo = QLabel("BlitzCustom", self)
        self.logo.setFont(theme.display_font(34))
        self.logo.setStyleSheet(f"color: {theme.C_TEXT};")
        top.addWidget(self.logo)
        self.version_chip = QLabel(f"v{self.version}", self)
        self.version_chip.setFont(theme.font(9, QFont.Weight.DemiBold))
        self.version_chip.setStyleSheet(
            f"color: {theme.C_ACCENT_LIGHT}; background: rgba(139, 92, 246, 0.22);"
            " border-radius: 9px; padding: 4px 10px;")
        top.addWidget(self.version_chip, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addStretch(1)
        top.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(top)
        root.addStretch(1)

        # нижняя стеклянная панель с содержимым шага
        self.panel = GlassCard(self)
        panel_layout = QVBoxLayout(self.panel)
        panel_layout.setContentsMargins(30, 24, 30, 24)
        panel_layout.setSpacing(12)

        self.title = QLabel("", self.panel)
        self.title.setFont(theme.font(15, QFont.Weight.DemiBold))
        self.title.setStyleSheet(f"color: {theme.C_TEXT};")
        panel_layout.addWidget(self.title)

        self.subtitle = QLabel("", self.panel)
        self.subtitle.setFont(theme.font(9))
        self.subtitle.setStyleSheet(f"color: {theme.C_TEXT_DIM};")
        self.subtitle.setWordWrap(True)
        panel_layout.addWidget(self.subtitle)

        self.status = QLabel("", self.panel)
        self.status.setFont(theme.font(8))
        self.status.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
        self.status.setWordWrap(True)
        panel_layout.addWidget(self.status)

        self.bar = GlassProgress(self.panel)
        self.bar.setVisible(False)
        panel_layout.addWidget(self.bar)

        # поле пути установки
        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        self.path_edit = QLineEdit(str(self.target), self.panel)
        self.path_edit.setReadOnly(True)
        self.path_edit.setFixedHeight(38)
        path_row.addWidget(self.path_edit, 1)
        self.browse_button = GhostButton("Изменить", self.panel, icon="folder", height=38)
        self.browse_button.clicked.connect(self._browse)
        path_row.addWidget(self.browse_button)
        self.path_row_widget = QWidget(self.panel)
        self.path_row_widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.path_row_widget.setLayout(path_row)
        panel_layout.addWidget(self.path_row_widget)

        self.desktop_check = QCheckBox("Создать ярлык на рабочем столе", self.panel)
        self.desktop_check.setChecked(True)
        panel_layout.addWidget(self.desktop_check)
        self.start_menu_check = QCheckBox("Добавить в меню «Пуск»", self.panel)
        self.start_menu_check.setChecked(True)
        panel_layout.addWidget(self.start_menu_check)

        self.launch_check = QCheckBox("Запустить BlitzCustom", self.panel)
        self.launch_check.setChecked(True)
        self.launch_check.setVisible(False)
        panel_layout.addWidget(self.launch_check)

        self.data_check = QCheckBox("Удалить настройки, резервные копии и свои "
                                    "изображения", self.panel)
        self.data_check.setChecked(False)
        self.data_check.setVisible(False)
        panel_layout.addWidget(self.data_check)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addStretch(1)
        self.secondary_button = GhostButton("Отмена", self.panel, icon="close", height=44)
        self.secondary_button.clicked.connect(self._on_secondary)
        buttons.addWidget(self.secondary_button)
        self.primary_button = AccentButton("Установить", self.panel, icon="download",
                                           height=44)
        self.primary_button.setMinimumWidth(190)
        self.primary_button.clicked.connect(self._on_primary)
        buttons.addWidget(self.primary_button)
        panel_layout.addLayout(buttons)

        root.addWidget(self.panel)

        for button in (self.primary_button, self.secondary_button,
                       self.browse_button, self.close_button):
            button.installEventFilter(self)

    # ------------------------------------------------------------ фоны/шаги
    def _load_backgrounds(self) -> None:
        folder = utils.assets_dir() / "setup"
        for name, file in STAGES.items():
            path = folder / file
            if path.is_file():
                pixmap = QPixmap(str(path))
                if not pixmap.isNull():
                    self._backgrounds[name] = pixmap

    def _apply_stage(self, stage: str, *, animate: bool = True) -> None:
        self.stage = stage
        if stage in self._backgrounds and self._bg_key != stage:
            self._bg_key = stage
            if animate:
                self._fade_anim.stop()
                self._fade_anim.setStartValue(0.0)
                self._fade_anim.setEndValue(1.0)
                self._fade_anim.start()
            self.update()

        install = self.mode == "install"
        if stage == "welcome":
            self.title.setText("Установка BlitzCustom")
            self.subtitle.setText(
                "Программа заменит загрузочные экраны, фоны ангара и графику "
                "интерфейса Tanks Blitz. Все изменения обратимы: оригиналы "
                "сохраняются в резервных копиях.")
            self.status.setText("Проверьте папку установки и нажмите «Установить».")
            self.path_row_widget.setVisible(True)
            self.desktop_check.setVisible(True)
            self.start_menu_check.setVisible(True)
            self.launch_check.setVisible(False)
            self.data_check.setVisible(False)
            self.bar.setVisible(False)
            self.primary_button.set_state(AccentButton.STATE_IDLE)
            self.primary_button.setText("Установить")
            self.primary_button.icon_kind = "download"
            self.primary_button.setEnabled(True)
            self.browse_button.setVisible(True)
            self.secondary_button.setText("Отмена")
        elif stage == "install":
            self.title.setText("Устанавливаю BlitzCustom")
            self.subtitle.setText("Копирую программу и инструменты, создаю ярлыки "
                                  "и запись в «Установка и удаление программ».")
            self.path_row_widget.setVisible(False)
            self.desktop_check.setVisible(False)
            self.start_menu_check.setVisible(False)
            self.launch_check.setVisible(False)
            self.data_check.setVisible(False)
            self.bar.setVisible(True)
            self.bar.set_value(0)
            self.bar.start_wave()
            self.browse_button.setVisible(False)
            self.primary_button.setEnabled(False)
            self.secondary_button.setEnabled(False)
        elif stage == "finish":
            killed = (" Запущенные копии закрыты." if self._killed else "")
            self.title.setText("Готово — BlitzCustom установлен")
            self.subtitle.setText(
                f"Версия {self.version} установлена в {self.target}." + killed)
            if self._shortcuts:
                hint = ("Ярлык на рабочем столе и в меню «Пуск» готовы. "
                        "Обновления можно проверять на вкладке «Обновления».")
            else:
                hint = ("Ярлыки создать не удалось — запускайте BlitzCustom.exe "
                        "из папки установки. Обновления есть на вкладке «Обновления».")
            self.status.setText(hint)
            self.bar.set_value(100)
            self.bar.stop_wave()
            self.bar.setVisible(False)
            self.path_row_widget.setVisible(False)
            self.desktop_check.setVisible(False)
            self.start_menu_check.setVisible(False)
            self.launch_check.setVisible(True)
            self.data_check.setVisible(False)
            self.primary_button.set_state(AccentButton.STATE_SUCCESS)
            self.primary_button.setText("Завершить")
            self.primary_button.icon_kind = "check"
            self.primary_button.setEnabled(True)
            self.browse_button.setVisible(False)
            self.secondary_button.setEnabled(True)
            self.secondary_button.setText("Открыть папку")
        elif stage == "uninstall":
            self.title.setText("Удаление BlitzCustom")
            self.subtitle.setText(
                f"Программа будет удалена из {self.target}. Ярлыки и запись в "
                "«Установка и удаление программ» тоже исчезнут.")
            self.status.setText("Настройки и резервные копии сохранятся, если не "
                               "отметить пункт ниже.")
            self.path_row_widget.setVisible(False)
            self.desktop_check.setVisible(False)
            self.start_menu_check.setVisible(False)
            self.launch_check.setVisible(False)
            self.data_check.setVisible(True)
            self.bar.setVisible(False)
            self.primary_button.set_state(AccentButton.STATE_ERROR)
            self.primary_button.setText("Удалить")
            self.primary_button.icon_kind = "trash"
            self.primary_button.setEnabled(True)
            self.browse_button.setVisible(False)
            self.secondary_button.setText("Отмена")
            self.secondary_button.setEnabled(True)
        if not install and stage == "uninstall":
            self.version_chip.setText("удаление")

    # ------------------------------------------------------------- отрисовка
    def _get_fade(self) -> float:
        return self._fade

    def _set_fade(self, value: float) -> None:
        self._fade = value
        self.update()

    fade = Property(float, _get_fade, _set_fade)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        rect = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(rect, 26, 26)
        painter.setClipPath(path)

        painter.fillPath(path, theme.BG_MID)
        stage_key = self.stage if self.stage in self._backgrounds else "welcome"
        pixmap = self._backgrounds.get(stage_key)
        if pixmap is not None and not pixmap.isNull():
            scaled = pixmap.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                   Qt.TransformationMode.SmoothTransformation)
            x = (self.width() - scaled.width()) / 2
            y = (self.height() - scaled.height()) / 2
            painter.setOpacity(max(0.0, min(1.0, self._fade)))
            painter.drawPixmap(int(x), int(y), scaled)
            painter.setOpacity(1.0)

        # затемнение сверху и снизу: заголовок и панель должны читаться
        shade = QLinearGradient(0, 0, 0, rect.height())
        shade.setColorAt(0.0, QColor(6, 4, 14, 195))
        shade.setColorAt(0.35, QColor(6, 4, 14, 55))
        shade.setColorAt(0.60, QColor(6, 4, 14, 130))
        shade.setColorAt(1.0, QColor(6, 4, 14, 230))
        painter.fillPath(path, shade)

        painter.setClipping(False)
        painter.setPen(QColor(196, 181, 253, 90))
        painter.drawPath(path)
        painter.end()

    def eventFilter(self, watched, event) -> bool:
        from PySide6.QtCore import QEvent
        if event.type() == QEvent.Type.Enter and watched.isEnabled():
            sounds.play("nav")
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)

    # ------------------------------------------------------------- действия
    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Куда установить BlitzCustom", str(self.target))
        if folder:
            self.target = Path(folder)
            self.path_edit.setText(str(self.target))
            sounds.play("pick")

    def _on_primary(self) -> None:
        sounds.play("click")
        if self.mode == "install":
            if self.stage == "welcome":
                self._start_install()
            elif self.stage == "finish":
                self._finish()
        else:
            if self.stage == "uninstall":
                self._start_uninstall()

    def _on_secondary(self) -> None:
        sounds.play("back")
        if self.stage == "finish":
            self._open_folder()
            return
        if self.mode == "install" and self.stage == "install":
            return
        self.close()

    def _on_close_clicked(self) -> None:
        if self.stage == "install" and self._busy:
            # установку не бросаем на середине: закрывать можно только крестиком
            # после подтверждения
            from PySide6.QtWidgets import QMessageBox
            answer = QMessageBox.question(
                self, "Установка идёт",
                "Дождитесь окончания установки — это займёт несколько секунд.",
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Ok:
                return
        sounds.play("back")
        self.close()

    def _start_install(self) -> None:
        self._busy = True
        sounds.play("apply")
        self._apply_stage("install")
        target = self.target
        desktop = self.desktop_check.isChecked()
        start_menu = self.start_menu_check.isChecked()
        version = self.version

        def job(report) -> dict:
            report(4, "Проверяю папку установки")
            return installer_core.install(
                target, version=version, desktop_icon=desktop,
                start_menu=start_menu, progress=report)

        self._worker = _Worker(job, self)
        self._worker.progress.connect(self._on_progress)
        self._worker.done.connect(self._on_install_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _start_uninstall(self) -> None:
        self._busy = True
        self.bar.setVisible(True)
        self.bar.set_value(0)
        self.bar.start_wave()
        self.primary_button.setEnabled(False)
        self.secondary_button.setEnabled(False)
        remove_data = self.data_check.isChecked()
        folder = self.target

        def job(report) -> dict:
            return installer_core.uninstall(folder=folder, remove_data=remove_data,
                                            progress=report)

        self._worker = _Worker(job, self)
        self._worker.progress.connect(self._on_progress)
        self._worker.done.connect(self._on_uninstall_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_progress(self, percent: int, text: str) -> None:
        self.bar.set_value(percent)
        self.status.setText(text)

    def _on_install_done(self, result: dict) -> None:
        self._busy = False
        self._killed = list(result.get("killed") or [])
        self._shortcuts = list(result.get("shortcuts") or [])
        self._apply_stage("finish")
        sounds.play("success")

    def _on_uninstall_done(self, result: dict) -> None:
        self._busy = False
        self.bar.set_value(100)
        self.bar.stop_wave()
        self.title.setText("BlitzCustom удалён")
        self.subtitle.setText(
            "Файлы программы удалены. "
            + ("Пользовательские данные тоже удалены."
               if result.get("removed_data") else
               "Настройки и резервные копии остались в папке данных."))
        self.status.setText(f"Папка: {result.get('folder', '')}")
        self.primary_button.setVisible(False)
        self.secondary_button.setText("Закрыть")
        self.secondary_button.setEnabled(True)
        self.data_check.setVisible(False)
        sounds.play("success")

    def _on_failed(self, message: str) -> None:
        self._busy = False
        self.bar.stop_wave()
        self.bar.setVisible(False)
        self.title.setText("Не получилось")
        self.subtitle.setText(message)
        self.status.setText(
            "Закройте игру и приложение, затем попробуйте снова. Если не помогает — "
            "выберите другую папку установки.")
        self.primary_button.set_state(AccentButton.STATE_IDLE)
        self.primary_button.setText("Установить" if self.mode == "install" else "Удалить")
        self.primary_button.setEnabled(True)
        self.secondary_button.setEnabled(True)
        self.path_row_widget.setVisible(self.mode == "install")
        self.desktop_check.setVisible(self.mode == "install")
        self.start_menu_check.setVisible(self.mode == "install")
        self.browse_button.setVisible(self.mode == "install")
        self.stage = "welcome" if self.mode == "install" else "uninstall"
        self._bg_key = ""
        self._apply_stage(self.stage)
        sounds.play("error")

    def _open_folder(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.target)))

    def _launch_app(self) -> None:
        exe = self.target / installer_core.EXE_NAME
        if not exe.is_file():
            return
        try:
            from PySide6.QtCore import QProcess
            if installer_core.running_processes():
                installer_core.kill_running(timeout=3.0)
            QProcess.startDetached(str(exe), [], str(self.target))
        except Exception:      # noqa: BLE001 - запуск не должен мешать закрытию
            utils.LOG.exception("Не удалось запустить установленную программу")

    def _finish(self) -> None:
        if self.launch_check.isChecked():
            self._launch_app()
        self.close()

    def _scan_running(self) -> None:
        """Закрывает уже запущенные копии, показывая это пользователю."""
        if self.mode == "uninstall":
            return
        try:
            self._killed = installer_core.kill_running(timeout=4.0)
        except Exception:      # noqa: BLE001
            self._killed = []
        if self._killed:
            self.status.setText("Запущенную копию BlitzCustom пришлось закрыть, "
                                "чтобы файлы можно было заменить.")

    # ------------------------------------------------------------- перетаскивание
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton and hasattr(self, "_drag_from"):
            self.move(event.globalPosition().toPoint() - self._drag_from)
            event.accept()


# --------------------------------------------------------------------------
# запуск
# --------------------------------------------------------------------------
def _prepare_app() -> QApplication:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("BlitzCustom Setup")
    theme.load_fonts()
    app.setStyleSheet(theme.app_stylesheet())
    app.setFont(theme.font(9))
    sounds.configure(True)
    return app


def run_setup(mode: str = "install", *, target: Path | None = None,
              version: str = "", silent: bool = False) -> int:
    """Точка входа окна установки/удаления. silent — без интерфейса."""
    if silent:
        return _run_silent(mode, target, version)

    app = _prepare_app()
    window = SetupWindow(mode, version=version, target=target)
    screen = QApplication.primaryScreen()
    if screen is not None:
        area = screen.availableGeometry()
        window.move(area.center().x() - window.width() // 2,
                    area.center().y() - window.height() // 2)
    window.show()
    window.raise_()
    window.activateWindow()
    return app.exec()


def _run_silent(mode: str, target: Path | None, version: str) -> int:
    try:
        if mode == "install":
            installer_core.install(target or installer_core.default_dir(),
                                   version=version or utils.APP_VERSION)
        else:
            installer_core.uninstall(folder=target)
    except Exception as exc:      # noqa: BLE001 - код возврата для скриптов
        print(f"Ошибка: {exc}")
        return 1
    return 0
