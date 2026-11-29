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


def click_play_button(hwnd: int) -> bool:
    """Нажимает «Играть» в левом нижнем углу окна клиента."""
    try:
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    left, top, width, height = _client_rect(hwnd)
    if width < 640 or height < 400:
        return False
    # кнопка «Играть» — оранжевая плашка слева внизу
    x = left + int(width * 0.19)
    y = top + int(height * 0.94)
    user32.SetCursorPos(int(x), int(y))
    user32.mouse_event(0x0002, 0, 0, 0, 0)   # левая кнопка вниз
    user32.mouse_event(0x0004, 0, 0, 0, 0)   # левая кнопка вверх
    return True
