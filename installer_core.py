"""Установка, обновление и удаление BlitzCustom без внешнего установщика.

Приложение само умеет ставиться: файл `BlitzCustom-Setup-<версия>.exe` — это та
же программа, которая по имени файла (или по ключу `--install`) открывает
оформленное окно установки, копирует себя в папку пользователя, распаковывает
инструменты, создаёт ярлыки и запись в «Установка и удаление программ».

Здесь только логика без Qt: её можно вызывать из тестов и из окна установки.
"""
from __future__ import annotations

import base64
import ctypes
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

EXE_NAME = "BlitzCustom.exe"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\BlitzCustom"
APP_KEY = "BlitzCustom"
PUBLISHER = "BlitzCustom"
GITHUB = "https://github.com/IgorKob/BlitzCustom"


# --------------------------------------------------------------------------
# пути
# --------------------------------------------------------------------------
def default_dir() -> Path:
    """Папка установки по умолчанию: LocalAppData, права на запись есть всегда."""
    local = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(local) / "Programs" / APP_KEY


def self_exe() -> Path:
    """Текущий exe — он же источник файлов для установки."""
    return Path(sys.executable).resolve()


def bundled_tools() -> Path | None:
    """Инструменты внутри onefile-сборки (папка распаковки)."""
    for base in (getattr(sys, "_MEIPASS", None), self_exe().parent):
        if not base:
            continue
        folder = Path(base) / "tools"
        if folder.is_dir():
            return folder
    return None


# --------------------------------------------------------------------------
# процессы
# --------------------------------------------------------------------------
def running_processes() -> list[int]:
    """PID всех запущенных копий BlitzCustom (кроме текущего процесса)."""
    if sys.platform != "win32":
        return []
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {EXE_NAME}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return []
    own = os.getpid()
    pids: list[int] = []
    for line in (result.stdout or "").splitlines():
        parts = [part.strip('" ') for part in line.split(",")]
        if len(parts) >= 2 and parts[0].lower() == EXE_NAME.lower():
            try:
                pid = int(parts[1])
            except ValueError:
                continue
            if pid != own:
                pids.append(pid)
    return pids


def kill_running(timeout: float = 6.0) -> list[int]:
    """Закрывает запущенные копии программы, возвращает их PID.

    Без этого установка падает с «файл занят другим процессом», а кнопка
    «Запустить» после установки выдаёт ошибку «программа уже запущена».
    """
    pids = running_processes()
    if not pids:
        return []
    for pid in pids:
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            pass
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not running_processes():
            return pids
        time.sleep(0.25)
    return pids


# --------------------------------------------------------------------------
# ярлыки (COM IShellLink через ctypes: без внешних процессов и без кодировок)
# --------------------------------------------------------------------------
class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


def _guid(text: str) -> _GUID:
    head, tail = text.strip("{}").split("-", 4)[0:2], text.strip("{}")[9:]
    parts = text.strip("{}").split("-")
    value = _GUID()
    value.Data1 = int(parts[0], 16)
    value.Data2 = int(parts[1], 16)
    value.Data3 = int(parts[2], 16)
    data4 = bytes.fromhex(parts[3] + parts[4])
    for index, byte in enumerate(data4):
        value.Data4[index] = byte
    return value


CLSID_SHELL_LINK = "{00021401-0000-0000-C000-000000000046}"
IID_SHELL_LINK = "{000214F9-0000-0000-C000-000000000046}"
IID_PERSIST_FILE = "{0000010B-0000-0000-C000-000000000046}"


def _com_method(pointer, index: int, restype, *argtypes):
    """Адрес метода интерфейса по индексу в vtable."""
    vtable = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_void_p))[0]
    table = ctypes.cast(vtable, ctypes.POINTER(ctypes.c_void_p))
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return proto(table[index])


def _shell_link(exe: Path, target: Path) -> bool:
    """Создаёт .lnk через COM. Возвращает False, если не получилось."""
    try:
        import ctypes.wintypes as wintypes

        ole32 = ctypes.windll.ole32
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        ole32.CoInitializeEx(None, 0x2)      # STA
        ole32.CoCreateInstance.restype = ctypes.c_long
        ole32.CoCreateInstance.argtypes = [ctypes.POINTER(_GUID), ctypes.c_void_p,
                                           ctypes.c_ulong, ctypes.POINTER(_GUID),
                                           ctypes.POINTER(ctypes.c_void_p)]
        link = ctypes.c_void_p()
        clsid = _guid(CLSID_SHELL_LINK)
        iid = _guid(IID_SHELL_LINK)
        hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 1,
                                    ctypes.byref(iid), ctypes.byref(link))
        if hr != 0 or not link:
            return False
        try:
            set_path = _com_method(link, 20, ctypes.c_long, ctypes.c_wchar_p)
            set_work = _com_method(link, 9, ctypes.c_long, ctypes.c_wchar_p)
            set_icon = _com_method(link, 17, ctypes.c_long, ctypes.c_wchar_p,
                                   ctypes.c_int)
            set_desc = _com_method(link, 7, ctypes.c_long, ctypes.c_wchar_p)
            query = _com_method(link, 0, ctypes.c_long, ctypes.POINTER(_GUID),
                                ctypes.POINTER(ctypes.c_void_p))
            if set_path(link, str(exe)) != 0:
                return False
            set_work(link, str(exe.parent))
            set_icon(link, str(exe), 0)
            set_desc(link, APP_KEY)
            persist = ctypes.c_void_p()
            iid_pf = _guid(IID_PERSIST_FILE)
            if query(link, ctypes.byref(iid_pf), ctypes.byref(persist)) != 0 or not persist:
                return False
            try:
                save = _com_method(persist, 6, ctypes.c_long, ctypes.c_wchar_p,
                                   ctypes.c_int)
                return save(persist, str(target), 1) == 0 and target.is_file()
            finally:
                release = _com_method(persist, 2, ctypes.c_ulong)
                release(persist)
        finally:
            release = _com_method(link, 2, ctypes.c_ulong)
            release(link)
    except Exception:      # noqa: BLE001 - ярлык не должен ломать установку
        return False


def _powershell_shortcut(exe: Path, target: Path) -> bool:
    """Запасной путь: WScript.Shell из PowerShell, если COM не сработал."""
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
        "$s.TargetPath = '%s';"
        "$s.WorkingDirectory = '%s';"
        "$s.IconLocation = '%s,0';"
        "$s.Description = '%s';"
        "$s.Save()" % (target, exe, exe.parent, exe, APP_KEY))
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=40,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and target.is_file()


def _shortcut_paths(desktop: bool, start_menu: bool) -> list[Path]:
    targets: list[Path] = []
    appdata = os.environ.get("APPDATA") or ""
    profile = os.environ.get("USERPROFILE") or str(Path.home())
    if start_menu and appdata:
        targets.append(Path(appdata) / "Microsoft" / "Windows" / "Start Menu"
                       / "Programs" / f"{APP_KEY}.lnk")
    if desktop:
        targets.append(Path(profile) / "Desktop" / f"{APP_KEY}.lnk")
    return targets


def _make_shortcuts(exe: Path, *, desktop: bool, start_menu: bool) -> list[Path]:
    made: list[Path] = []
    for target in _shortcut_paths(desktop, start_menu):
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
        if _shell_link(exe, target) or _powershell_shortcut(exe, target):
            made.append(target)
    return made


def _remove_shortcuts() -> None:
    for path in _shortcut_paths(True, True):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


# --------------------------------------------------------------------------
# запись в «Установка и удаление программ»
# --------------------------------------------------------------------------
def _register_install(target: Path, version: str) -> None:
    import winreg

    exe = target / EXE_NAME
    size_kb = 0
    try:
        size_kb = int(sum(item.stat().st_size for item in target.rglob("*")
                          if item.is_file()) / 1024)
    except OSError:
        pass
    values = {
        "DisplayName": APP_KEY,
        "DisplayVersion": version,
        "DisplayIcon": str(exe),
        "InstallLocation": str(target),
        "Publisher": PUBLISHER,
        "URLInfoAbout": GITHUB,
        "UninstallString": f'"{exe}" --uninstall',
        "QuietUninstallString": f'"{exe}" --uninstall --silent',
        "NoModify": 1,
        "NoRepair": 1,
    }
    if size_kb:
        values["EstimatedSize"] = size_kb
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0,
                            winreg.KEY_WRITE) as key:
        for name, value in values.items():
            if isinstance(value, int):
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
            else:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))


def _unregister_install() -> None:
    import winreg

    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except OSError:
        pass


def _drop_stale_entries(target: Path) -> None:
    """Убирает запись и файлы старого установщика Inno Setup, если они есть."""
    import winreg

    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, r"Software\Microsoft\Windows\CurrentVersion"
                                      r"\Uninstall") as parent:
                count = winreg.QueryInfoKey(parent)[0]
                names = [winreg.EnumKey(parent, index) for index in range(count)]
        except OSError:
            continue
        for name in names:
            if not name.startswith("BlitzCustom"):
                continue
            path = (r"Software\Microsoft\Windows\CurrentVersion\Uninstall" + "\\" + name)
            try:
                with winreg.OpenKey(root, path) as key:
                    display = str(winreg.QueryValueEx(key, "DisplayName")[0])
                    uninstall = str(winreg.QueryValueEx(key, "UninstallString")[0])
            except OSError:
                continue
            if display != APP_KEY or "unins" not in uninstall.lower():
                continue
            try:
                winreg.DeleteKey(root, path)
            except OSError:
                pass
    for stale in ("unins000.exe", "unins000.dat", "unins000.msg"):
        try:
            (target / stale).unlink(missing_ok=True)
        except OSError:
            pass


# --------------------------------------------------------------------------
# установка
# --------------------------------------------------------------------------
class InstallError(RuntimeError):
    """Понятная пользователю ошибка установки."""


def _copy_payload(target: Path, progress) -> None:
    source = self_exe()
    destination = target / EXE_NAME
    if not source.is_file():
        raise InstallError("Не удалось найти файл программы для установки.")
    if destination.is_file() and source.samefile(destination):
        # запущено из самой папки установки: копировать нечего
        progress(30, "Файлы уже на месте")
        return
    try:
        target.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    except PermissionError as exc:
        raise InstallError(
            "Файл BlitzCustom.exe занят другой программой. "
            "Закройте игру и приложение и повторите установку.") from exc
    except OSError as exc:
        raise InstallError(f"Не удалось скопировать программу: {exc}") from exc
    progress(30, "Программа скопирована")


def _copy_tools(target: Path, progress) -> None:
    source = bundled_tools()
    folder = target / "tools"
    if source is None:
        return
    try:
        shutil.copytree(source, folder, dirs_exist_ok=True)
    except OSError as exc:
        # инструменты есть и внутри exe — установку из-за них не срываем
        progress(60, f"Инструменты не скопированы: {exc}")
        return
    progress(60, "Инструменты на месте")


def install(target: Path, *, version: str, desktop_icon: bool = True,
            start_menu: bool = True, progress=None) -> dict:
    """Ставит программу в `target`. Возвращает сводку для окна установки."""
    def report(percent: int, text: str) -> None:
        if progress is not None:
            progress(percent, text)

    target = Path(target).expanduser().resolve()
    if not getattr(sys, "frozen", False) and os.environ.get("BLC_TEST_INSTALL") != "1":
        raise InstallError(
            "Установка запускается из собранного файла BlitzCustom-Setup.exe, "
            "а не из исходников.")
    if target == self_exe().parent:
        raise InstallError("Программа уже запущена из этой папки — выберите другую "
                           "или закройте её.")
    if target.exists() and not target.is_dir():
        raise InstallError(f"По пути {target} лежит файл, а не папка.")
    report(8, "Закрываю запущенные копии…")
    killed = kill_running()

    report(16, "Готовлю папку установки")
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise InstallError(f"Нет прав на запись в {target}: {exc}") from exc
    _drop_stale_entries(target)

    _copy_payload(target, report)
    _copy_tools(target, report)

    report(72, "Создаю ярлыки")
    shortcuts = _make_shortcuts(target / EXE_NAME, desktop=desktop_icon,
                                start_menu=start_menu)
    if not shortcuts:
        import logging
        logging.getLogger("blitz").warning("Ярлыки создать не удалось")

    report(88, "Регистрирую в системе")
    registered = True
    try:
        _register_install(target, version)
    except OSError as exc:
        # без записи в реестре программа всё равно работает
        import logging
        logging.getLogger("blitz").warning("Запись в системе не создана: %s", exc)
        registered = False

    report(100, "Готово")
    return {"target": str(target), "killed": killed,
            "shortcuts": [str(path) for path in shortcuts],
            "registered": registered}


# --------------------------------------------------------------------------
# удаление
# --------------------------------------------------------------------------
def _schedule_self_delete(folder: Path) -> bool:
    """Удаляет папку после выхода программы: сам себя exe не сотрёт.

    Сначала пробуем cmd-скрипт (TEMP, потом папка рядом), а если система не
    разрешает его запустить — помечаем exe на удаление при перезагрузке.
    """
    command = (
        "@echo off\r\n"
        "timeout /t 3 /nobreak >nul\r\n"
        f'rmdir /S /Q "{folder}"\r\n'
        'del "%~f0" >nul 2>&1\r\n')
    places = [Path(os.environ.get("TEMP") or ""), folder.parent,
              Path(os.environ.get("LOCALAPPDATA") or str(folder.parent))]
    for place in places:
        if not str(place):
            continue
        script = place / "blitz_uninstall.cmd"
        try:
            script.write_text(command, encoding="cp866", errors="ignore")
            subprocess.Popen(["cmd", "/c", str(script)],
                             creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                             | getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return True
        except OSError:
            continue
    return _mark_delete_on_reboot(folder)


def _mark_delete_on_reboot(folder: Path) -> bool:
    """Резервный путь: помечаем exe на удаление при следующей перезагрузке."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        MOVEFILE_DELAY_UNTIL_REBOOT = 0x4
        kernel32 = ctypes.windll.kernel32
        kernel32.MoveFileExW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p,
                                         ctypes.c_ulong]
        ok = kernel32.MoveFileExW(str(self_exe()), None, MOVEFILE_DELAY_UNTIL_REBOOT)
        if not ok:
            return False
        # папку тоже уберём при перезагрузке (пустой каталог)
        kernel32.MoveFileExW(str(folder), None, MOVEFILE_DELAY_UNTIL_REBOOT)
        return True
    except Exception:      # noqa: BLE001 - удаление не должно падать
        return False


def uninstall(*, folder: Path | None = None, remove_data: bool = False,
              progress=None) -> dict:
    """Удаляет программу: ярлыки, запись в системе и файлы."""
    def report(percent: int, text: str) -> None:
        if progress is not None:
            progress(percent, text)

    folder = Path(folder or self_exe().parent).resolve()
    report(10, "Закрываю запущенные копии…")
    kill_running()
    report(40, "Удаляю ярлыки и запись в системе")
    _remove_shortcuts()
    _unregister_install()
    _drop_stale_entries(folder)
    if remove_data:
        report(60, "Удаляю пользовательские данные")
        local = os.environ.get("LOCALAPPDATA") or str(Path.home())
        for path in (Path(local) / APP_KEY, Path(local) / "BlitzLoadingChanger"):
            shutil.rmtree(path, ignore_errors=True)
    report(80, "Удаляю файлы программы")
    going_away = self_exe().parent == folder
    if going_away:
        # всё, кроме запущенного exe, убираем сразу: папка не должна остаться
        # с инструментами, если система не даст доудалить её скриптом
        for item in folder.iterdir():
            if item.resolve() == self_exe():
                continue
            try:
                if item.is_dir():
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    item.unlink(missing_ok=True)
            except OSError:
                pass
        _schedule_self_delete(folder)
    else:
        shutil.rmtree(folder, ignore_errors=True)
    report(100, "Готово")
    return {"folder": str(folder), "removed_data": remove_data}
