"""Страница «Настройки»: путь к игре, обработка изображений, анимации."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QSlider,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..animations import MODE_FULL, MODE_OFF, MODE_REDUCED, MOTION
from ..widgets import GhostButton, GlassPanel
from .base import Page

ANIMATION_MODES = [
    (MODE_FULL, "Полные"),
    (MODE_REDUCED, "Уменьшенные"),
    (MODE_OFF, "Отключены"),
]
CROP_MODES = [("cover", "Заполнить с обрезкой"), ("contain", "Вписать целиком"),
              ("stretch", "Растянуть")]
QUALITY = [("85", "85 — меньше размер"), ("90", "90 — баланс"), ("95", "95 — лучше качество")]


class _Section(GlassPanel):
    def __init__(self, page: "SettingsPage", title: str, hint: str = ""):
        super().__init__(page, radius=theme.RADIUS_PANEL)
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(22, 16, 22, 18)
        self.column.setSpacing(10)

        caption = QLabel(title)
        caption.setFont(theme.font(11, QFont.Weight.DemiBold))
        caption.setStyleSheet(f"color: {theme.C_TEXT};")
        self.column.addWidget(caption)

        if hint:
            sub = QLabel(hint)
            sub.setFont(theme.font(8))
            sub.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
            sub.setWordWrap(True)
            self.column.addWidget(sub)

    def row(self, label: str, widget: QWidget) -> None:
        line = QWidget()
        line.setStyleSheet("background: transparent;")
        layout = QHBoxLayout(line)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        caption = QLabel(label)
        caption.setFont(theme.font(9))
        caption.setStyleSheet(f"color: {theme.C_TEXT_DIM};")
        caption.setMinimumWidth(190)
        layout.addWidget(caption)
        layout.addWidget(widget, 1)
        self.column.addWidget(line)


class SettingsPage(Page):
    def __init__(self, controller, window):
        super().__init__(controller, window, title="Настройки",
                         subtitle="Путь к игре, обработка изображений и поведение интерфейса")
        self._build()
        controller.scan_finished.connect(self.refresh)

    def _build(self) -> None:
        # кнопка применения настроек: активна, только если что-то меняли
        apply_row = QWidget()
        apply_row.setStyleSheet("background: transparent;")
        apply_layout = QHBoxLayout(apply_row)
        apply_layout.setContentsMargins(0, 0, 0, 0)
        apply_layout.addStretch(1)
        self.apply_button = GhostButton("Применить изменения", apply_row,
                                        icon="check", height=38)
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self._apply_settings)
        apply_layout.addWidget(self.apply_button)
        self.add(apply_row, animate=False)
        self._dirty = False

        # --- игра ---
        game_section = _Section(self, "Игра", "Папка, где находится tanksblitz.exe")
        self.path_edit = QLineEdit(self)
        self.path_edit.setReadOnly(True)
        self.path_edit.setFixedHeight(36)
        game_section.row("Путь к установленной игре", self.path_edit)

        buttons = QWidget()
        buttons.setStyleSheet("background: transparent;")
        row = QHBoxLayout(buttons)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.browse = GhostButton("Указать папку", buttons, icon="folder", height=36)
        self.browse.clicked.connect(self._browse)
        row.addWidget(self.browse)
        self.redetect = GhostButton("Найти автоматически", buttons, icon="search", height=36)
        self.redetect.clicked.connect(self._redetect)
        row.addWidget(self.redetect)
        self.rescan = GhostButton("Сканировать ресурсы", buttons, icon="refresh", height=36)
        self.rescan.clicked.connect(self.controller.rescan)
        row.addWidget(self.rescan)
        row.addStretch(1)
        game_section.row("Действия", buttons)

        # путь именно к exe игры — для гарантированного запуска
        self.exe_edit = QLineEdit(self)
        self.exe_edit.setReadOnly(True)
        self.exe_edit.setFixedHeight(36)
        self.exe_edit.setPlaceholderText("например, C:\\Games\\Tanks_Blitz\\tanksblitz.exe")
        game_section.row("Путь к exe игры", self.exe_edit)

        exe_buttons = QWidget()
        exe_buttons.setStyleSheet("background: transparent;")
        exe_row = QHBoxLayout(exe_buttons)
        exe_row.setContentsMargins(0, 0, 0, 0)
        exe_row.setSpacing(8)
        self.exe_browse = GhostButton("Указать exe", exe_buttons, icon="folder", height=36)
        self.exe_browse.clicked.connect(self._browse_exe)
        exe_row.addWidget(self.exe_browse)
        self.exe_find = GhostButton("Найти автоматически", exe_buttons,
                                    icon="search", height=36)
        self.exe_find.clicked.connect(self._find_exe)
        exe_row.addWidget(self.exe_find)
        self.check_button = GhostButton("Проверить запуск", exe_buttons,
                                        icon="play", height=36)
        self.check_button.clicked.connect(self._check_launch)
        exe_row.addWidget(self.check_button)
        exe_row.addStretch(1)
        game_section.row("Запуск игры", exe_buttons)

        self.check_result = QLabel("")
        self.check_result.setFont(theme.font(8))
        self.check_result.setWordWrap(True)
        self.check_result.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
        game_section.row("Результат проверки", self.check_result)

        self.auto_play_check = QCheckBox(
            "Нажимать «Играть» в клиенте Lesta автоматически (экспериментально)", self)
        self.auto_play_check.setFont(theme.font(9))
        self.auto_play_check.setToolTip(
            "Клиент Tanks Blitz не имеет отдельного exe игры: бой запускает он сам. "
            "Опция находит окно клиента и нажимает кнопку за вас.")
        self.auto_play_check.stateChanged.connect(self._save_auto_play)
        game_section.row("Автозапуск боя", self.auto_play_check)
        self.add(game_section)

        # --- отображение ---
        display = _Section(self, "Отображение списков",
                           "Как показывать карточки ресурсов")
        self.list_mode_box = QComboBox(self)
        self.list_mode_box.setFixedHeight(36)
        self.list_mode_box.setMaximumWidth(380)
        self.list_mode_box.addItem("Бесконечный скролл", "infinite")
        self.list_mode_box.addItem("Порциями с кнопкой «Показать ещё»", "paged")
        self.list_mode_box.currentIndexChanged.connect(self._mark_dirty)
        display.row("Режим списка", self.list_mode_box)

        self.tile_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.tile_slider.setRange(80, 150)
        self.tile_slider.setValue(100)
        self.tile_slider.valueChanged.connect(self._mark_dirty)
        self.tile_hint = QLabel("100 %")
        self.tile_hint.setFont(theme.font(8))
        self.tile_hint.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
        display.row("Размер плиток", self.tile_slider)
        display.row("Масштаб", self.tile_hint)

        self.check_updates_button = GhostButton("Проверить обновления", self,
                                                icon="refresh", height=36)
        self.check_updates_button.clicked.connect(self._check_updates_now)
        display.row("Обновления", self.check_updates_button)
        self.add(display)

        # --- обработка ---
        processing = _Section(self, "Обработка изображений",
                              "Как подгонять ваше изображение под размер игрового файла")
        self.crop_box = QComboBox(self)
        self.crop_box.setFixedHeight(36)
        self.crop_box.setMaximumWidth(380)
        for key, label in CROP_MODES:
            self.crop_box.addItem(label, key)
        self.crop_box.currentIndexChanged.connect(self._mark_dirty)
        processing.row("Режим подгонки", self.crop_box)

        self.quality_box = QComboBox(self)
        self.quality_box.setFixedHeight(36)
        self.quality_box.setMaximumWidth(380)
        for key, label in QUALITY:
            self.quality_box.addItem(label, key)
        self.quality_box.currentIndexChanged.connect(self._mark_dirty)
        processing.row("Качество WebP", self.quality_box)

        self.backup_check = QCheckBox("Создавать резервную копию перед первой заменой", self)
        self.backup_check.setFont(theme.font(9))
        self.backup_check.stateChanged.connect(self._save_processing)
        processing.row("Резервные копии", self.backup_check)
        self.add(processing)

        # --- интерфейс ---
        interface = _Section(self, "Интерфейс и анимации",
                             "Отключение анимаций помогает на слабых машинах")
        self.anim_box = QComboBox(self)
        self.anim_box.setFixedHeight(36)
        self.anim_box.setMaximumWidth(380)
        for key, label in ANIMATION_MODES:
            self.anim_box.addItem(label, key)
        self.anim_box.currentIndexChanged.connect(self._save_animation)
        interface.row("Анимации", self.anim_box)

        self.sounds_check = QCheckBox("Звуки интерфейса", self)
        self.sounds_check.setFont(theme.font(9))
        self.sounds_check.stateChanged.connect(self._save_sounds)
        interface.row("Звуки", self.sounds_check)
        self.add(interface)

        # --- экспериментальное ---
        experimental = _Section(self, "Экспериментальное",
                                "Функции, которые могут работать нестабильно")
        self.experimental_check = QCheckBox(
            "Замена отдельных звуков своим файлом (экспериментально)", self)
        self.experimental_check.setFont(theme.font(9))
        self.experimental_check.stateChanged.connect(self._save_experimental)
        experimental.row("Свои звуки", self.experimental_check)

        hint = QLabel("Для надёжной работы требуется Wwise: без него игра может "
                      "не воспроизвести заменённый звук. Надёжные способы — "
                      "«Подменить банк» и «Установить мод-пак».")
        hint.setFont(theme.font(8))
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {theme.C_TEXT_MUTED}; margin: 4px 2px 0;")
        experimental.column.addWidget(hint)
        self.add(experimental)

        # --- запуск игры ---
        launch = _Section(self, "Запуск игры",
                          "Картинка и звук, которые показываются при нажатии «Играть»")
        self.splash_image_button = GhostButton(
            self._asset_label("splash_image", "Стандартная картинка"),
            self, icon="image", height=34)
        self.splash_image_button.clicked.connect(
            lambda: self._pick_asset("splash_image", self.splash_image_button,
                                     "Изображение (*.png *.jpg *.jpeg *.webp *.bmp)"))
        launch.row("Картинка заставки", self.splash_image_button)

        self.splash_sound_button = GhostButton(
            self._asset_label("splash_sound", "Стандартный звук"),
            self, icon="play", height=34)
        self.splash_sound_button.clicked.connect(
            lambda: self._pick_asset("splash_sound", self.splash_sound_button,
                                     "Звук (*.mp3 *.wav *.ogg *.flac *.m4a)"))
        launch.row("Звук запуска", self.splash_sound_button)
        self.add(launch)

        # --- данные ---
        data = _Section(self, "Пользовательские данные",
                        "Настройки, изображения и резервные копии хранятся отдельно от EXE")
        data_buttons = QWidget()
        data_buttons.setStyleSheet("background: transparent;")
        data_row = QHBoxLayout(data_buttons)
        data_row.setContentsMargins(0, 0, 0, 0)
        data_row.setSpacing(8)
        open_data = GhostButton("Открыть папку данных", data_buttons, icon="folder", height=36)
        open_data.clicked.connect(self._open_data_dir)
        data_row.addWidget(open_data)
        open_logs = GhostButton("Открыть журнал операций", data_buttons, icon="clock", height=36)
        open_logs.clicked.connect(self._open_logs)
        data_row.addWidget(open_logs)
        data_row.addStretch(1)
        data.row("Папки", data_buttons)
        self.add(data)

        self.hint = QLabel("")
        self.hint.setFont(theme.font(8))
        self.hint.setStyleSheet(f"color: {theme.C_TEXT_MUTED}; margin-left: 6px;")
        self.add(self.hint, animate=False)

    # ------------------------------------------------------------------
    def refresh(self) -> None:
        settings = self.controller.settings
        root = settings.get("game_root") or ""
        if not root and self.controller.game and self.controller.game.root:
            root = str(self.controller.game.root)
        self.path_edit.setText(root or "игра не найдена")

        version = settings.get("game_version") or ""
        found = self.controller.scan.found
        total = self.controller.scan.total
        parts = []
        if version:
            parts.append(f"версия игры: {version}")
        if found:
            parts.append(f"ресурсы: {found}/{total}")
        if self.controller.scan.error:
            parts.append(self.controller.scan.error)
        self.hint.setText(" · ".join(parts) if parts else "")

        self._load_processing()
        self._load_animation()

    def _load_processing(self) -> None:
        settings = self.controller.settings
        for box, key, default in (
            (self.crop_box, "crop_mode", "cover"),
            (self.quality_box, "quality", 90),
        ):
            value = settings.get(key, default)
            index = box.findData(str(value))
            box.blockSignals(True)
            box.setCurrentIndex(max(index, 0))
            box.blockSignals(False)
        self.backup_check.blockSignals(True)
        self.backup_check.setChecked(bool(settings.get("backup_enabled", True)))
        self.sounds_check.setChecked(bool(settings.get("sounds", True)))
        exe_path = settings.get("game_exe") or ""
        if not exe_path:
            try:
                from pathlib import Path
                from game_detector import find_game_exe
                root = settings.get("game_root") or ""
                if root:
                    found = find_game_exe(Path(root))
                    exe_path = str(found) if found else ""
            except Exception:
                exe_path = ""
        self.exe_edit.setText(exe_path)
        self.auto_play_check.setChecked(bool(settings.get("auto_play", False)))
        mode = str(settings.get("list_mode", "infinite"))
        for index in range(self.list_mode_box.count()):
            if self.list_mode_box.itemData(index) == mode:
                self.list_mode_box.setCurrentIndex(index)
                break
        try:
            self.tile_slider.setValue(int(float(settings.get("tile_size", 1.0)) * 100))
        except (TypeError, ValueError):
            self.tile_slider.setValue(100)
        self.tile_hint.setText(f"{self.tile_slider.value()} %")
        self.experimental_check.setChecked(
            bool(settings.get("sound_experimental", False)))
        self.backup_check.blockSignals(False)

    def _load_animation(self) -> None:
        mode = self.controller.settings.get("animations", MODE_FULL)
        index = self.anim_box.findData(mode)
        self.anim_box.blockSignals(True)
        self.anim_box.setCurrentIndex(max(index, 0))
        self.anim_box.blockSignals(False)

    def _save_processing(self) -> None:
        settings = self.controller.settings
        settings.set("crop_mode", self.crop_box.currentData())
        try:
            settings.set("quality", int(self.quality_box.currentData()))
        except (TypeError, ValueError):
            settings.set("quality", 90)
        settings.set("backup_enabled", self.backup_check.isChecked())
        settings.save()

    def _asset_label(self, key: str, default: str) -> str:
        raw = self.controller.settings.get(key) or ""
        if raw:
            from pathlib import Path
            path = Path(raw)
            if path.is_file():
                return path.name
        return default

    def _check_launch(self) -> None:
        """Пробует запустить exe и показывает результат прямо в настройках."""
        from pathlib import Path

        from PySide6.QtCore import QProcess

        raw = (self.exe_edit.text() or "").strip()
        if not raw or not Path(raw).is_file():
            self.check_result.setText("Путь к exe не указан или файл не найден")
            return
        self.check_result.setText("Запускаю…")
        self._check_process = QProcess(self)
        self._check_process.setWorkingDirectory(str(Path(raw).parent))
        self._check_process.errorOccurred.connect(
            lambda _e: self.check_result.setText(
                f"Ошибка запуска: {self._check_process.errorString()}"))
        self._check_process.started.connect(
            lambda: self.check_result.setText("Запуск прошёл успешно"))
        self._check_process.start(raw, [])

    def _mark_dirty(self, *_args) -> None:
        self._dirty = True
        if hasattr(self, "apply_button"):
            self.apply_button.setEnabled(True)

    def _apply_settings(self) -> None:
        """Сохраняет настройки и сбрасывает признак изменений."""
        for name in ("_save_processing", "_save_sounds", "_save_animation",
                     "_save_display", "_save_experimental", "_save_auto_play"):
            handler = getattr(self, name, None)
            if callable(handler):
                try:
                    handler()
                except Exception:      # noqa: BLE001 - одна настройка не должна мешать
                    pass
        self.controller.settings.save()
        self._dirty = False
        self.apply_button.setEnabled(False)
        self.controller.display_changed.emit()
        self.window.show_toast("Настройки применены", "ok")

    def _save_display(self) -> None:
        mode = self.list_mode_box.currentData() or "infinite"
        self.controller.settings.set("list_mode", mode)
        self.controller.settings.set("tile_size", self.tile_slider.value() / 100)
        self.controller.settings.save()
        self.tile_hint.setText(f"{self.tile_slider.value()} %")

    def _check_updates_now(self) -> None:
        checker = getattr(self.window, "_check_updates", None)
        if callable(checker):
            checker(force=True)

    def _save_auto_play(self) -> None:
        self.controller.settings.set("auto_play", self.auto_play_check.isChecked())
        self.controller.settings.save()

    def _browse_exe(self) -> None:
        """Выбор exe игры через проводник."""
        from PySide6.QtWidgets import QFileDialog
        start = self.controller.settings.get("game_root") or ""
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите tanksblitz.exe", start, "Исполняемый файл (*.exe)")
        if not path:
            return
        self.controller.settings.set("game_exe", path)
        self.controller.settings.save()
        self.exe_edit.setText(path)

    def _find_exe(self) -> None:
        """Ищет exe в папке игры."""
        from pathlib import Path
        from game_detector import find_game_exe
        root = self.controller.settings.get("game_root") or ""
        if not root:
            self.controller.settings.save()
            self.exe_edit.setText("сначала укажите папку игры")
            return
        found = find_game_exe(Path(root))
        if found is None:
            self.exe_edit.setText("tanksblitz.exe не найден в папке игры")
            return
        self.controller.settings.set("game_exe", str(found))
        self.controller.settings.save()
        self.exe_edit.setText(str(found))

    def _pick_asset(self, key: str, button, file_filter: str) -> None:
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "Выберите файл", "", file_filter)
        if not path:
            return
        from pathlib import Path
        stored = path
        if key == "splash_sound":
            # приводим звук к WAV: этот формат гарантированно играет в сборке
            try:
                import subprocess
                import imageio_ffmpeg
                target = (self.controller.settings.custom_images_dir()
                          / "launch_sound.wav")
                target.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel",
                                "error", "-i", path, "-ar", "44100", "-ac", "2",
                                "-c:a", "pcm_s16le", str(target)],
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if target.is_file():
                    stored = str(target)
            except Exception:
                stored = path
        self.controller.settings.set(key, stored)
        self.controller.settings.save()
        button.setText(Path(stored).name)

    def _save_experimental(self) -> None:
        self.controller.settings.set("sound_experimental",
                                     self.experimental_check.isChecked())
        self.controller.settings.save()

    def _save_sounds(self) -> None:
        enabled = self.sounds_check.isChecked()
        self.controller.settings.set("sounds", enabled)
        self.controller.settings.save()
        from ..sounds import configure as configure_sounds, play
        configure_sounds(enabled)
        if enabled:
            play("toggle")

    def _save_animation(self) -> None:
        mode = self.anim_box.currentData() or MODE_FULL
        MOTION.set_mode(mode)
        self.controller.settings.set("animations", mode)
        self.controller.settings.save()
        self.window.show_toast(f"Анимации: {self.anim_box.currentText().lower()}", "info")

    def _browse(self) -> None:
        from game_detector import validate_game_root

        folder = QFileDialog.getExistingDirectory(self, "Папка с Tanks Blitz")
        if not folder:
            return
        info = validate_game_root(folder)
        if info is None:
            self.window.show_toast("В этой папке нет tanksblitz.exe.", "error")
            return
        self.controller.settings.set("game_root", str(info.root))
        self.controller.settings.save()
        self.window.show_toast("Путь к игре сохранён", "success")
        self.controller.detect()

    def _redetect(self) -> None:
        self.controller.settings.set("game_root", "")
        self.controller.settings.save()
        self.window.statusbar.set_status("Поиск игры…", "busy")
        self.controller.detect()

    def _open_data_dir(self) -> None:
        from utils import user_data_dir

        self._open(user_data_dir())

    def _open_logs(self) -> None:
        logs = self.controller.settings.logs_dir()
        self._open(logs)

    def _open(self, path: Path) -> None:
        try:
            os.startfile(str(path))  # noqa: S606 - открытие проводника по запросу
        except OSError as exc:
            self.window.show_toast(f"Не удалось открыть папку: {exc}", "error")

    def on_show(self) -> None:
        self.refresh()
        super().on_show()
