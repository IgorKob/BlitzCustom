"""Страница «Звуки»: пакеты игры, прослушивание и замена отдельных звуков."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGridLayout,
    QSlider,
    QSizePolicy,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

import sounds_game
from .. import theme
from ..widgets import GhostButton, GlassPanel, IconButton, Toast
from .base import Page, header


class SoundRow(GlassPanel):
    """Одна строка списка звуков: подпись, длительность, прослушать, заменить."""

    def __init__(self, page: "SoundsPage", pack_path: Path, index: int,
                 size: int, sound_id: int, parent=None):
        super().__init__(parent, radius=theme.RADIUS_CARD, hoverable=True)
        self.page = page
        self.pack_path = pack_path
        self.index = index
        self._blob = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(theme.SPACE_MD, theme.SPACE_SM, theme.SPACE_MD, theme.SPACE_SM)
        layout.setSpacing(theme.SPACE_SM)
        self.setMinimumHeight(54)

        title = QLabel(f"звук {sound_id}")
        title.setFont(theme.body_strong_font())
        layout.addWidget(title)

        self.duration = QLabel("—")
        self.duration.setFont(theme.caption_font())
        self.duration.setStyleSheet(f"color: {theme.C_TEXT_DIM};")
        self.duration.setMinimumWidth(60)
        layout.addWidget(self.duration)

        self.size_label = QLabel(f"{size / 1024:.0f} КБ")
        self.size_label.setFont(theme.caption_font())
        self.size_label.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
        self.size_label.setMinimumWidth(70)
        layout.addWidget(self.size_label)

        layout.addStretch(1)

        self.play_button = IconButton("play", self, size=32, tooltip="Прослушать")
        self.play_button.clicked.connect(self._play)
        layout.addWidget(self.play_button)

        self.replace_button = GhostButton("Заменить", self, icon="image", height=32)
        self.replace_button.clicked.connect(self._replace)
        # поштучная замена — экспериментальная функция, включается в настройках
        self.replace_button.setVisible(
            bool(page.controller.settings.get("sound_experimental", False)))
        layout.addWidget(self.replace_button)

    # ------------------------------------------------------------------
    def load_blob(self) -> bytes | None:
        if self._blob is None:
            try:
                pack, _meta = sounds_game.open_pack(self.pack_path)
                self._blob = pack.blob(self.index)
            except Exception:
                return None
        return self._blob

    def _play(self) -> None:
        blob = self.load_blob()
        if blob is None:
            self.page.notify("Не удалось прочитать звук из пакета.", "error")
            return
        self.page.play_blob(blob, self)

    def _replace(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите звук", "",
            "Аудио (*.mp3 *.wav *.ogg *.flac *.m4a *.aac *.wma);;Все файлы (*.*)")
        if not path:
            return
        try:
            result = sounds_game.replace_sound(self.pack_path, self.index, Path(path))
        except Exception as exc:
            self.page.notify(f"Не удалось заменить звук: {exc}", "error")
            return
        # сбрасываем кэш строки: иначе прослушивание играет старый звук
        self._blob = None
        if self.page._playing_row is self:
            self.page.stop_playback()
            self.page._sync_player_bar()
        self.size_label.setText(f"{result['new_size'] / 1024:.0f} КБ")
        self.duration.setText("—")
        self.page.notify(f"Звук {result['sound_id']} заменён "
                         f"({result['old_size'] // 1024} → {result['new_size'] // 1024} КБ). "
                         "Перезапустите игру, чтобы услышать.", "ok")


class PackCard(GlassPanel):
    """Карточка пакета звуков."""

    def __init__(self, page: "SoundsPage", info: sounds_game.PackInfo, parent=None):
        super().__init__(parent, radius=theme.RADIUS_CARD, hoverable=True)
        self.page = page
        self.info = info

        layout = QVBoxLayout(self)
        layout.setContentsMargins(theme.SPACE_LG, theme.SPACE_MD, theme.SPACE_LG, theme.SPACE_MD)
        layout.setSpacing(theme.SPACE_XS)

        name = QLabel(info.title)
        name.setFont(theme.body_strong_font())
        name.setWordWrap(True)
        layout.addWidget(name)

        meta = QLabel(f"{info.size / 1024:.0f} КБ · {info.kind}")
        meta.setFont(theme.caption_font())
        meta.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
        layout.addWidget(meta)

        layout.addStretch(1)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
                event.position().toPoint()):
            self.page.open_pack(self.info)
        super().mouseReleaseEvent(event)


class SoundsPage(Page):
    """Пакеты звуков игры с разбивкой по категориям."""

    def __init__(self, controller, window, *, title: str = "Звуки", subtitle: str = ""):
        super().__init__(controller, window, title=title, subtitle=subtitle)
        # списку звуков нужна вся высота, в отличие от страниц с карточками
        self.content.setSizePolicy(QSizePolicy.Policy.Expanding,
                                   QSizePolicy.Policy.Expanding)
        self._cards: list[PackCard] = []
        self._rows: list[SoundRow] = []
        self._packs: list[sounds_game.PackInfo] = []
        self._category = "Интерфейс"
        self._current_pack: sounds_game.PackInfo | None = None
        self._playing_row: SoundRow | None = None
        self._player = None
        self._audio = None
        self._build()
        self.load()

    # ------------------------------------------------------------------
    def _build(self) -> None:
        self.chips = QHBoxLayout()
        self.chips.setSpacing(theme.SPACE_SM)
        self.chip_buttons: dict[str, QPushButton] = {}
        for title, _prefixes in sounds_game.CATEGORIES:
            button = QPushButton(title, self)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFont(theme.label_font())
            button.setFixedHeight(34)
            button.clicked.connect(lambda _checked=False, name=title: self.select_category(name))
            self.chips.addWidget(button)
            self.chip_buttons[title] = button
        self.mod_button = GhostButton("Установить мод-пак", self, icon="image", height=34)
        self.mod_button.clicked.connect(self.install_mod)
        self.chips.addWidget(self.mod_button)

        self.swap_button = GhostButton("Подменить банк", self, icon="back", height=34)
        self.swap_button.clicked.connect(self.swap_bank)
        self.chips.addWidget(self.swap_button)
        self.chips.addStretch(1)
        self.add_layout(self.chips)

        self.grid_host = QWidget(self)
        self.grid = QGridLayout(self.grid_host)
        self.grid.setSpacing(theme.SPACE_SM)
        self.grid.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.grid_host)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.packs_scroll = scroll
        self.body.addWidget(scroll, 1)

        self.detail = QWidget(self)
        detail_layout = QVBoxLayout(self.detail)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(theme.SPACE_SM)

        top = QHBoxLayout()
        self.back_button = GhostButton("Назад", self, icon="back", height=34)
        self.back_button.clicked.connect(self.close_pack)
        top.addWidget(self.back_button)
        self.detail_title = QLabel("")
        self.detail_title.setFont(theme.section_font())
        top.addWidget(self.detail_title)
        top.addStretch(1)
        self.player_button = IconButton("play", self, size=34, tooltip="Пауза")
        self.player_button.clicked.connect(self.toggle_playback)
        top.addWidget(self.player_button)
        self.player_label = QLabel("ничего не играет")
        self.player_label.setFont(theme.caption_font())
        self.player_label.setStyleSheet(f"color: {theme.C_TEXT_DIM};")
        top.addWidget(self.player_label)
        self.stop_button = GhostButton("Стоп", self, icon="close", height=32)
        self.stop_button.clicked.connect(self.stop_playback_click)
        top.addWidget(self.stop_button)

        volume_label = QLabel("Громкость")
        volume_label.setFont(theme.caption_font())
        volume_label.setStyleSheet(f"color: {theme.C_TEXT_DIM};")
        top.addWidget(volume_label)
        self.volume = QSlider(Qt.Orientation.Horizontal, self)
        self.volume.setRange(0, 100)
        self.volume.setFixedWidth(130)
        self.volume.setValue(int(self.controller.settings.get("sound_volume", 80)))
        self.volume.valueChanged.connect(self._save_volume)
        top.addWidget(self.volume)

        detail_layout.addLayout(top)

        self.rows_host = QWidget(self)
        self.rows_layout = QVBoxLayout(self.rows_host)
        self.rows_layout.setSpacing(theme.SPACE_XS)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        rows_scroll = QScrollArea(self)
        rows_scroll.setWidgetResizable(True)
        rows_scroll.setWidget(self.rows_host)
        rows_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rows_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        rows_scroll.setMinimumHeight(240)
        detail_layout.addWidget(rows_scroll, 1)

        self.body.addWidget(self.detail, 1)
        self.detail.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.detail.setVisible(False)

    # ------------------------------------------------------------------
    def _data_dir(self) -> Path | None:
        game = self.controller.game
        if game is not None and game.found:
            return Path(game.data_dir)
        root = self.controller.settings.get("game_root")
        data = Path(root) / "Data" if root else None
        return data if data and data.is_dir() else None

    def load(self) -> None:
        data = self._data_dir()
        self._packs = sounds_game.list_packs(data) if data else []
        if not self._packs:
            self.show_notice("Игра не найдена или звуки не проиндексированы — "
                             "укажите папку игры в настройках.")
            return
        categories = {info.category for info in self._packs}
        if self._category not in categories:
            self._category = sorted(categories)[0]
        self.select_category(self._category)

    def show_notice(self, text: str) -> None:
        self.clear_grid()
        label = QLabel(text)
        label.setFont(theme.body_font())
        label.setStyleSheet(f"color: {theme.C_TEXT_DIM};")
        self.grid.addWidget(label)

    def clear_grid(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._cards.clear()

    def clear_rows(self) -> None:
        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._rows.clear()

    def select_category(self, name: str) -> None:
        self._category = name
        for title, button in self.chip_buttons.items():
            button.setChecked(title == name)
        self.clear_grid()
        packs = [info for info in self._packs if info.category == name]
        columns = 3
        for index, info in enumerate(packs):
            card = PackCard(self, info)
            self.grid.addWidget(card, index // columns, index % columns)
            self._cards.append(card)
        for column in range(columns):
            self.grid.setColumnStretch(column, 1)
        if not packs:
            self.show_notice("В этой категории пакетов не нашлось.")
        else:
            self.grid.setRowStretch(len(packs) // columns + 1, 1)

    def open_pack(self, info: sounds_game.PackInfo) -> None:
        self._current_pack = info
        self.clear_rows()
        self.detail_title.setText(info.title)
        try:
            pack, _meta = sounds_game.open_pack(info.path)
        except Exception as exc:
            self.notify(f"Не удалось прочитать пакет: {exc}", "error")
            return
        for index, entry in enumerate(pack.entries):
            row = SoundRow(self, info.path, index, entry.size, entry.sound_id)
            self.rows_layout.addWidget(row)
            self._rows.append(row)
        self.rows_layout.addStretch(1)
        self.packs_scroll.setVisible(False)
        self.detail.setVisible(True)

    def close_pack(self) -> None:
        self.stop_playback()
        self._current_pack = None
        self.clear_rows()
        self.detail.setVisible(False)
        self.packs_scroll.setVisible(True)

    # ------------------------------------------------------------------
    def play_blob(self, blob: bytes, row: SoundRow) -> None:
        """▶/⏸: повторное нажатие ставит на паузу, другое — переключает звук."""
        wav = sounds_game.preview_wav(blob)
        if wav is None:
            self.notify("Не удалось декодировать звук.", "error")
            return
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        except ImportError:
            self.notify("Воспроизведение недоступно: нет QtMultimedia.", "error")
            return
        if self._player is None:
            self._player = QMediaPlayer(self)
            self._audio = QAudioOutput(self)
            self._audio.setVolume(int(self.controller.settings.get("sound_volume", 80)) / 100)
            self._player.setAudioOutput(self._audio)
            self._player.playbackStateChanged.connect(self._on_playback_state)

        # повторное нажатие на тот же звук — пауза или продолжение
        if self._playing_row is row and self._player.source().toLocalFile() == str(wav):
            if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self._player.pause()
            else:
                self._player.play()
            self._sync_button(row)
            return

        self._player.stop()
        self._player.setSource(QUrl.fromLocalFile(str(wav)))
        self._player.play()
        self._playing_row = row
        self._sync_button(row)
        self._sync_player_bar()
        duration = sounds_game.blob_duration(blob)
        if duration:
            row.duration.setText(f"{duration:.2f} с")

    def _sync_button(self, row: SoundRow) -> None:
        """Показывает ▶ или ⏸ в зависимости от состояния плеера."""
        from PySide6.QtMultimedia import QMediaPlayer
        playing = (self._player is not None and row is self._playing_row
                   and self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState)
        row.play_button.kind = "pause" if playing else "play"
        row.play_button.update()

    def _on_playback_state(self, state) -> None:
        from PySide6.QtMultimedia import QMediaPlayer
        if state == QMediaPlayer.PlaybackState.StoppedState and self._playing_row is not None:
            self._sync_button(self._playing_row)
            self._playing_row = None
        self._sync_player_bar()

    def toggle_playback(self) -> None:
        """Пауза или продолжение текущего звука из панели."""
        from PySide6.QtMultimedia import QMediaPlayer
        if self._player is None or self._playing_row is None:
            return
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
        else:
            self._player.play()
        self._sync_player_bar()

    def stop_playback_click(self) -> None:
        self.stop_playback()
        self._sync_player_bar()

    def stop_playback(self) -> None:
        if self._player is not None:
            self._player.stop()
        if self._playing_row is not None:
            self._playing_row.play_button.kind = "play"
            self._playing_row.play_button.update()
        self._playing_row = None

    def install_mod(self) -> None:
        """Установка готового звукового мода (архив с папкой WwiseSound)."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите мод-пак", "", "Архив мода (*.zip);;Все файлы (*.*)")
        if not path:
            return
        data = self._data_dir()
        if data is None:
            self.notify("Сначала укажите папку игры в настройках.", "error")
            return
        try:
            replaced = sounds_game.install_mod_pack(Path(path), data)
        except Exception as exc:
            self.notify(f"Не удалось установить мод: {exc}", "error")
            return
        if not replaced:
            self.notify("В архиве не нашлось файлов WwiseSound.", "error")
            return
        self.notify(f"Установлено файлов: {len(replaced)}. Перезапустите игру.", "ok")

    def swap_bank(self) -> None:
        """Подмена банка копией другого — приём, которым работают моды."""
        data = self._data_dir()
        if data is None:
            self.notify("Сначала укажите папку игры в настройках.", "error")
            return
        folder = data / "WwiseSound"
        source, _ = QFileDialog.getOpenFileName(
            self, "Какой банк взять", str(folder), "Звук игры (*.bnk.dvpl *.pck.dvpl)")
        if not source:
            return
        target, _ = QFileDialog.getOpenFileName(
            self, "На место какого файла поставить", str(folder),
            "Звук игры (*.bnk.dvpl *.pck.dvpl)")
        if not target:
            return
        try:
            result = sounds_game.swap_bank(Path(source), Path(target))
        except Exception as exc:
            self.notify(f"Не удалось подменить: {exc}", "error")
            return
        self.notify(f"Готово: {result['source']} → {result['target']}. "
                    "Перезапустите игру.", "ok")

    def _save_sound_option(self, key: str, value) -> None:
        self.controller.settings.set(key, value)
        self.controller.settings.save()



    def _save_volume(self, value: int) -> None:
        """Громкость прослушивания: 0–100, сохраняется в настройках."""
        if self._audio is not None:
            self._audio.setVolume(value / 100)
        self.controller.settings.set("sound_volume", int(value))
        self.controller.settings.save()

    def _sync_player_bar(self) -> None:
        """Обновляет кнопку паузы и подпись в панели воспроизведения."""
        from PySide6.QtMultimedia import QMediaPlayer
        playing = False
        if self._player is not None and self._playing_row is not None:
            playing = self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        self.player_button.kind = "pause" if playing else "play"
        self.player_button.update()
        if self._playing_row is not None:
            self.player_label.setText(f"играет: звук {self._playing_row.index}")
        else:
            self.player_label.setText("ничего не играет")

    def notify(self, text: str, kind: str) -> None:
        self.window.show_toast(text, kind)

    def refresh(self) -> None:
        # список пакетов зависит от папки игры: после её смены кэш недействителен
        signature = str(self._data_dir() or "")
        if signature != getattr(self, "_packs_signature", None):
            self._packs_signature = signature
            self._packs = []
            self.load()
            return
        if not self._packs:
            self.load()

    def on_show(self) -> None:
        # при открытии вкладки всегда сверяемся с текущей установкой игры
        self.refresh()
        super().on_show()

    def hideEvent(self, event) -> None:
        # звук не должен играть поверх других вкладок
        self.stop_playback()
        super().hideEvent(event)

    def on_hide(self) -> None:
        self.stop_playback()
