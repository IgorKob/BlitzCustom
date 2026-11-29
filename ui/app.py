"""Запуск интерфейса v0.4 на PySide6."""
from __future__ import annotations

import sys


def run() -> int:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QApplication

    from utils import APP_NAME, APP_VERSION, LOG, setup_logging

    from .animations import MOTION
    from .controller import AppController
    from .theme import app_stylesheet, font
    from .window import MainWindow

    setup_logging()

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeMenuBar, True)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setStyleSheet(app_stylesheet())
    app.setFont(font(9))

    from .boot import BootScreen

    boot = BootScreen()
    boot.show_centered()
    boot.set_progress(6, "Чтение настроек")

    controller = AppController()
    from .sounds import configure as configure_sounds
    configure_sounds(bool(controller.settings.get("sounds", True)))
    MOTION.set_mode(controller.settings.get("animations", "full"))
    boot.set_progress(22, "Подготовка звуков")

    # Штатная рамка Windows по умолчанию: безрамочный режим ломал кнопки.
    window = MainWindow(controller, APP_VERSION,
                        classic="--frameless" not in sys.argv)

    # Окно показываем сразу — его закрывает полноэкранная заставка.
    # Так нативное окно гарантированно существует и не «теряется».
    window.showMaximized()
    app.processEvents()
    boot.set_progress(45, "Поиск игры")

    from .window import NAV_ITEMS

    # Сначала прогреваем только первые по важности страницы: полный прогрев
    # всех занимает секунды, а запуск не должен ждать.
    warm_order = ["home", "maps", "sounds", "settings"]
    warm_order += [key for key, _t, _i in NAV_ITEMS if key not in warm_order]

    def warm(page_key: str, switch: bool = True) -> bool:
        page = window.pages.get(page_key)
        if page is None:
            return False
        try:
            if switch:
                window.stack.setCurrentWidget(page)
            app.processEvents()
            pixmap = QPixmap(page.size())
            pixmap.fill(Qt.GlobalColor.transparent)
            page.render(pixmap)
            return True
        except Exception:      # noqa: BLE001 - одна страница не должна ломать запуск
            LOG.exception("Не удалось прогреть страницу %s", page_key)
            return False

    first_batch = warm_order[:1]
    for index, page_key in enumerate(first_batch):
        warm(page_key)
        boot.set_progress(45 + int(45 * (index + 1) / len(first_batch)),
                          "Подготовка интерфейса")

    window.stack.setCurrentWidget(window.pages["home"])
    boot.set_progress(100, "Готово")

    # остальные страницы догреваем уже после запуска, по одной в простое
    rest = warm_order[1:]

    def warm_next() -> None:
        if not rest:
            return
        # без переключения: пользователь продолжает видеть текущую страницу
        warm(rest.pop(0), switch=False)
        QTimer.singleShot(150, warm_next)

    QTimer.singleShot(700, warm_next)
    # заставка уходит, под ней уже готовое окно
    window.raise_()
    window.activateWindow()
    boot.finish()
    return app.exec()
