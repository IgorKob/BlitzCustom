"""Страница «О программе»: версия, список изменений, совместимость."""
from __future__ import annotations

from PySide6.QtGui import QFont
import json
import threading
import time
import urllib.request

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

import utils
from .. import theme
from ..widgets import GlassPanel
from .base import Page

CHANGELOG = [
    ("0.7i", [
        "Новый установщик с оформлением приложения: свои фоны на каждом шаге, "
        "стеклянные кнопки с анимацией нажатия и звуки.",
        "Установщик закрывает запущенные копии программы — больше нет ошибки "
        "«программа уже запущена» и занятого файла.",
        "Удаление из «Установка и удаление программ» открывает такое же окно "
        "с выбором: сохранить настройки и резервные копии или удалить их.",
        "Проверка запущенной игры больше не выполняется в потоке интерфейса: "
        "окно и мини-игры не подвисают на полсекунды каждые несколько секунд.",
        "Змейка: убран рост стоимости кадра и поиска яблока — игра не начинает "
        "подтормаживать через несколько минут.",
    ]),
    ("0.7", [
        "Мини-игры «Сапёр 9×9» и «Змейка»: препятствия, скорость, стены, пауза "
        "и рекорды — прямо в приложении.",
        "Новая вкладка «Обновления»: проверка версии, список изменений и установка "
        "нового выпуска в один клик.",
        "Выбор размера плиток (50–200 %) и сетка карточек, которая подстраивается "
        "под ширину окна.",
        "Проверка запуска игры, путь к exe и автозапуск боя в клиенте Lesta.",
        "Живые миниатюры ресурсов с кэшем: списки из тысяч изображений "
        "прокручиваются без рывков.",
    ]),
    ("0.4", [
        "Новый интерфейс Liquid Glass на PySide6: боковая навигация, стеклянные "
        "панели, градиентный заголовок, плавные переходы.",
        "Разделы «Гараж» и «Элементы интерфейса»: индексация реальных ресурсов игры "
        "(DVPL type0), поиск и фильтры по 4000+ изображениям.",
        "Применение изменений без модальных окон: состояние отображается прямо "
        "в панели действий.",
        "Настройка анимаций: полные, уменьшенные или отключённые.",
        "Поиск и фильтрация карт, предпросмотр и сброс назначения.",
        "Окно открывается развёрнутым и запоминает своё состояние.",
    ]),
    ("0.3", [
        "Каталог из 33 карт, автоматический поиск игры, сканирование ресурсов.",
        "Замена загрузочных экранов с резервными копиями и откатом.",
        "Предпросмотр и сброс назначенных изображений.",
    ]),
]

RELEASES_CACHE_TTL = 6 * 3600      # сутки GitHub API без ключа — 60 запросов


def _cache_path():
    return utils.user_data_dir() / "releases_cache.json"

COMPATIBILITY = [
    "Windows 10 и Windows 11, x64",
    "Tanks Blitz (Lesta), классический режим 7×7",
    "Форматы изображений: PNG, JPG/JPEG, WEBP, BMP",
    "Ресурсы игры: контейнер DVPL с WebP внутри",
]


def _clean_notes(body: str) -> list[str]:
    """Превращает markdown релиза в короткие строки списка."""
    lines: list[str] = []
    for raw in (body or "").splitlines():
        text = raw.strip()
        if not text or text.startswith("#") or text.startswith(">"):
            continue
        if text.startswith(("- ", "* ")) or (text[:2].rstrip(".").isdigit() is False
                                             and text[:1].isdigit() and ". " in text[:4]):
            cleaned = text.lstrip("-*0123456789. ").strip()
            if cleaned and len(cleaned) > 3:
                lines.append(cleaned)
        if len(lines) >= 12:
            break
    return lines or [text for text in (body or "").splitlines()[:3] if text.strip()]


class AboutPage(Page):
    releases_ready = Signal(list)
    releases_failed = Signal()
    def __init__(self, controller, window):
        super().__init__(controller, window, title="О программе",
                         subtitle="Версия, изменения и совместимость")
        self._build()

    def _load_releases(self) -> None:
        """Тянет список релизов с GitHub и заполняет блок изменений.

        Сначала смотрим локальный кэш: без токена GitHub отдаёт всего 60
        запросов в час, а страница открывается при каждом запуске.
        """
        cached = self._read_cache()
        if cached:
            self._fill_releases(cached)
            return
        threading.Thread(target=self._fetch_releases, daemon=True).start()

    def _read_cache(self) -> list | None:
        path = _cache_path()
        try:
            if not path.is_file():
                return None
            if time.time() - path.stat().st_mtime > RELEASES_CACHE_TTL:
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, list) else None

    def _write_cache(self, releases: list) -> None:
        try:
            _cache_path().write_text(json.dumps(releases, ensure_ascii=False),
                                     encoding="utf-8")
        except OSError:
            pass

    def _fetch_releases(self) -> None:
        url = ("https://api.github.com/repos/IgorKob/BlitzCustom/releases"
               "?per_page=6")
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": "BlitzCustom",
                              "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(request, timeout=12) as response:
                releases = json.loads(response.read().decode("utf-8"))
        except Exception:
            self.releases_failed.emit()
            return
        if isinstance(releases, list):
            self._write_cache(releases)
        self.releases_ready.emit(releases)

    def _fill_releases(self, releases: list) -> None:
        if getattr(self, "_filled", False):
            return
        if not releases:
            self._status.setText("Релизы не найдены")
            return
        self._filled = True
        self._fallback_box.hide()
        layout = self._changelog_layout
        for release in releases[:5]:
            tag = str(release.get("tag_name") or "").lstrip("vV")
            date = str(release.get("published_at") or "")[:10]
            name = str(release.get("name") or "")
            caption = QLabel(f"Версия {tag}" + (f" · {date}" if date else ""))
            caption.setFont(theme.font(9, QFont.Weight.DemiBold))
            caption.setStyleSheet(f"color: {theme.C_ACCENT_LIGHT};")
            layout.addWidget(caption)
            if name and tag not in name:
                subtitle = QLabel(name)
                subtitle.setFont(theme.font(8))
                subtitle.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
                subtitle.setWordWrap(True)
                layout.addWidget(subtitle)
            for item in _clean_notes(str(release.get("body") or ""))[:8]:
                line = QLabel(f"•  {item}")
                line.setFont(theme.font(9))
                line.setStyleSheet(f"color: {theme.C_TEXT_DIM};")
                line.setWordWrap(True)
                layout.addWidget(line)
        self._status.setText("Изменения подтянуты с GitHub")

    def _build(self) -> None:
        info = GlassPanel(self, radius=theme.RADIUS_PANEL)
        column = QVBoxLayout(info)
        column.setContentsMargins(24, 20, 24, 20)
        column.setSpacing(6)

        name = QLabel("BlitzCustom")
        name.setFont(theme.font(18, QFont.Weight.Bold))
        name.setStyleSheet(f"color: {theme.C_TEXT};")
        column.addWidget(name)

        version = QLabel(f"Версия {self.window.app_version}")
        version.setFont(theme.font(10))
        version.setStyleSheet(f"color: {theme.C_TEXT_DIM};")
        column.addWidget(version)

        description = QLabel(
            "Приложение для замены загрузочных экранов, фонов ангара и графики "
            "интерфейса Tanks Blitz на собственные. Все изменения обратимы, "
            "оригиналы сохраняются в резервных копиях.")
        description.setFont(theme.font(9))
        description.setStyleSheet(f"color: {theme.C_TEXT_DIM};")
        description.setWordWrap(True)
        column.addWidget(description)
        self.add(info)

        changelog = GlassPanel(self, radius=theme.RADIUS_PANEL)
        self._changelog_layout = QVBoxLayout(changelog)
        column = self._changelog_layout
        column.setContentsMargins(24, 18, 24, 18)
        column.setSpacing(8)

        title = QLabel("Список изменений")
        title.setFont(theme.font(11, QFont.Weight.DemiBold))
        title.setStyleSheet(f"color: {theme.C_TEXT};")
        column.addWidget(title)
        self._changelog_title = title

        self._status = QLabel("Загружаю изменения с GitHub…")
        self._status.setFont(theme.font(8))
        self._status.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
        column.addWidget(self._status)
        self._fallback_widgets: list[QLabel] = []
        self._fallback_box = QWidget(self)
        self._fallback_box.setStyleSheet("background: transparent;")
        fallback_layout = QVBoxLayout(self._fallback_box)
        fallback_layout.setContentsMargins(0, 0, 0, 0)
        fallback_layout.setSpacing(8)
        column.addWidget(self._fallback_box)

        for version, items in CHANGELOG:
            caption = QLabel(f"Версия {version}")
            caption.setFont(theme.font(9, QFont.Weight.DemiBold))
            caption.setStyleSheet(f"color: {theme.C_ACCENT_LIGHT};")
            fallback_layout.addWidget(caption)
            for item in items:
                line = QLabel(f"•  {item}")
                line.setFont(theme.font(9))
                line.setStyleSheet(f"color: {theme.C_TEXT_DIM};")
                line.setWordWrap(True)
                fallback_layout.addWidget(line)
                self._fallback_widgets.append(line)
        self.add(changelog)
        self.releases_ready.connect(self._fill_releases)
        self.releases_failed.connect(
            lambda: self._status.setText(
                "Нет связи с GitHub — показаны встроенные изменения"))
        self._load_releases()

        compatible = GlassPanel(self, radius=theme.RADIUS_PANEL)
        column = QVBoxLayout(compatible)
        column.setContentsMargins(24, 18, 24, 18)
        column.setSpacing(6)

        title = QLabel("Совместимость")
        title.setFont(theme.font(11, QFont.Weight.DemiBold))
        title.setStyleSheet(f"color: {theme.C_TEXT};")
        column.addWidget(title)

        for item in COMPATIBILITY:
            line = QLabel(f"•  {item}")
            line.setFont(theme.font(9))
            line.setStyleSheet(f"color: {theme.C_TEXT_DIM};")
            column.addWidget(line)

        note = QLabel(
            "Декоративная иллюстрация персонажей не входит в поставку: положите "
            "свой файл assets/hero.png рядом с программой, и он появится в верхней "
            "области окна.")
        note.setFont(theme.font(8))
        note.setStyleSheet(f"color: {theme.C_TEXT_MUTED};")
        note.setWordWrap(True)
        column.addWidget(note)
        self.add(compatible)
