"""Запуск интерфейса v0.4 на PySide6."""
from __future__ import annotations

import sys


def run() -> int:
    from PySide6.QtCore import Qt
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

    # окно собирается невидимо, чтобы пользователь не видел «строительство»
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    window.showMaximized()
    app.processEvents()
    boot.set_progress(45, "Поиск игры")

    from .window import NAV_ITEMS

    total = max(1, len(NAV_ITEMS))
    for index, (key, _title, _icon) in enumerate(NAV_ITEMS):
        page = window.pages.get(key)
        if page is None:
            continue
        try:
            window.stack.setCurrentWidget(page)
            app.processEvents()
            # прогреваем отрисовку: после запуска страницы открываются из кэша
            pixmap = QPixmap(page.size())
            pixmap.fill(Qt.GlobalColor.transparent)
            page.render(pixmap)
        except Exception:      # noqa: BLE001 - одна страница не должна ломать запуск
            LOG.exception("Не удалось прогреть страницу %s", key)
        boot.set_progress(45 + int(50 * (index + 1) / total),
                          "Подготовка интерфейса")

    window.stack.setCurrentWidget(window.pages["home"])
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, False)
    boot.set_progress(100, "Готово")
    # пока заставка гаснет, окно уже показано — приложение не должно закрыться
    app.setQuitOnLastWindowClosed(False)
    window.showMaximized()
    boot.finish()
    app.setQuitOnLastWindowClosed(True)
    return app.exec()
