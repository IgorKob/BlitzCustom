"""Автонажатие кнопки «Играть» в клиенте Lesta.

Клиент Tanks Blitz — это Chromium-приложение (tanksblitz.exe). Отдельного
exe игры нет: бой запускает сам клиент после нажатия «Играть». Поэтому,
если пользователь включил автозапуск, мы находим окно клиента и нажимаем
кнопку программно через Win32.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.windll.user32

GAME_WINDOW_TITLES = ("tanks blitz", "lesta", "wargaming")


def _client_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    point = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(point))
    return point.x, point.y, rect.right, rect.bottom


def find_client_window(process_name: str = "tanksblitz.exe") -> int | None:
    """Ищет видимое окно клиента игры."""
    result: list[int] = []

    def callback(hwnd, _lparam):  # noqa: ANN001 - тип из Win32
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value.lower()
        if title and any(key in title for key in GAME_WINDOW_TITLES):
            left, top, width, height = _client_rect(hwnd)
            if width > 640 and height > 400:
                result.append(hwnd)
        return True

    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(enum_proc(callback), 0)
    return result[0] if result else None


def _grab_window(hwnd: int):
    """Снимок окна клиента."""
    from PySide6.QtCore import QBuffer, QByteArray
    from PySide6.QtGui import QGuiApplication

    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return None
    pixmap = screen.grabWindow(hwnd)
    return None if pixmap.isNull() else pixmap.toImage()


def _is_play_orange(rgb: int) -> bool:
    """Оранжевый цвет кнопки «Играть» в клиенте Lesta (QRgb)."""
    r = (rgb >> 16) & 0xFF
    g = (rgb >> 8) & 0xFF
    b = rgb & 0xFF
    return r > 175 and 70 < g < 190 and b < 110 and (r - b) > 95 and (r - g) > 45


def find_play_button(hwnd: int):
    """Ищет оранжевую кнопку «Играть» на снимке окна клиента.

    Возвращает экранные координаты центра кнопки или None.
    """
    image = _grab_window(hwnd)
    if image is None or image.width() < 320:
        return None
    width, height = image.width(), image.height()
    left, top, _w, _h = _client_rect(hwnd)

    # кнопка «Играть» всегда в нижней левой части окна
    x_from, y_from = 0, int(height * 0.55)
    x_to, y_to = int(width * 0.55), height

    # ищем плотный оранжевый блок, прореживая пиксели для скорости
    step = max(2, width // 700)
    best = None
    for y in range(y_from, y_to, step):
        run_start = None
        for x in range(x_from, x_to, step):
            orange = _is_play_orange(image.pixel(x, y))
            if orange and run_start is None:
                run_start = x
            elif not orange and run_start is not None:
                run_width = x - run_start
                if run_width >= width * 0.08:
                    if best is None or run_width > best[2]:
                        best = (run_start, y, run_width)
                run_start = None
        if run_start is not None:
            run_width = x_to - run_start
            if run_width >= width * 0.08 and (best is None or run_width > best[2]):
                best = (run_start, y, run_width)
    if best is None:
        return None
    start_x, row_y, run_width = best
    center_x = start_x + run_width // 2
    # уточняем высоту кнопки: идём вверх и вниз по найденному столбцу
    top_y, bottom_y = row_y, row_y
    probe_x = min(width - 1, start_x + max(2, run_width // 2))
    y = row_y
    while y > 0 and _is_play_orange(image.pixel(probe_x, y)):
        top_y = y
        y -= 2
    y = row_y
    while y < height - 1 and _is_play_orange(image.pixel(probe_x, y)):
        bottom_y = y
        y += 2
    center_y = (top_y + bottom_y) // 2
    return left + center_x, top + center_y


def click_play_button(hwnd: int) -> bool:
    """Нажимает «Играть» в левом нижнем углу окна клиента."""
    try:
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    left, top, width, height = _client_rect(hwnd)
    if width < 640 or height < 400:
        return False
    found = find_play_button(hwnd)
    if found is not None:
        x, y = found
    else:
        # кнопка не найдена по цвету — используем пропорцию окна
        x = left + int(width * 0.19)
        y = top + int(height * 0.94)
    user32.SetCursorPos(int(x), int(y))
    user32.mouse_event(0x0002, 0, 0, 0, 0)   # левая кнопка вниз
    user32.mouse_event(0x0004, 0, 0, 0, 0)   # левая кнопка вверх
    return True
