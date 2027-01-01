"""Платформенный слой: определение ОС и выбор системных помощников.

Модуль намеренно не импортирует ``gi``: выбор backend'а буфера обмена,
чтение Win32-буфера и проверки ОС доступны из тестов и CLI без GTK.
Linux — основной таргет; Windows читает буфер через Win32 API (ctypes) и
показывает уведомления через встроенный Windows-бэкенд GLib; macOS — заготовка
следующей фазы (``pbpaste`` и пути уже есть).
"""

from __future__ import annotations

import ctypes
import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping

logger = logging.getLogger(__name__)

LINUX = "linux"
MACOS = "macos"
WINDOWS = "windows"

# Формат буфера обмена Windows для Unicode-текста (WinUser.h).
CF_UNICODETEXT = 13

# Флаг Win32 `CREATE_NO_WINDOW` (значение стабильно с Windows 2000; в
# `subprocess` появляется только на Windows). Нужен дочерним консольным
# процессам (yt-dlp, curl, PowerShell), когда у самого приложения консоли нет —
# из GUI-твина `my_ytd-gui.exe` (pythonw) или автозапуска: иначе каждый такой
# процесс получает своё чёрное окно.
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def no_window_kwargs(platform: str | None = None) -> dict[str, int]:
    """kwargs для ``subprocess``, скрывающие консольное окно на Windows.

    На Linux/macOS консольных окон у дочерних процессов не бывает, там
    возвращается пустой словарь (``creationflags`` там вообще запрещён).
    """
    if current_os(platform) != WINDOWS:
        return {}
    return {"creationflags": CREATE_NO_WINDOW}


def current_os(platform: str | None = None) -> str:
    """Вернуть ``linux`` | ``macos`` | ``windows`` для ``sys.platform``.

    Остальные POSIX-системы (BSD и т. п.) идут по Linux-ветке: там работают
    XDG-каталоги и xdg-open.
    """
    value = sys.platform if platform is None else platform
    if value == "win32":
        return WINDOWS
    if value == "darwin":
        return MACOS
    return LINUX


class ClipboardBackend:
    """Как приложение следит за буфером обмена.

    ``kind == "wayland"`` — long-lived поток ``wl-paste --watch`` (его ведёт
    ``ClipboardMonitor``); ``kind == "poll"`` — периодический запуск ``command``
    (``xclip``/``xsel``/``pbpaste``/PowerShell); ``kind == "win32"`` — периодическое
    чтение через Win32 API (ctypes); ``None`` из ``select_clipboard_backend`` —
    мониторинг недоступен.
    """

    __slots__ = ("command", "kind")

    def __init__(self, kind: str, command: tuple[str, ...] = ()):
        self.kind = kind
        self.command = tuple(command)

    def __repr__(self) -> str:
        return f"ClipboardBackend(kind={self.kind!r}, command={self.command!r})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ClipboardBackend):
            return NotImplemented
        return self.kind == other.kind and self.command == other.command

    def __hash__(self) -> int:
        return hash((self.kind, self.command))


def select_clipboard_backend(
    *,
    environ: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] | None = None,
    platform: str | None = None,
) -> ClipboardBackend | None:
    """Выбрать способ чтения буфера обмена для текущей сессии.

    Linux: Wayland (``WAYLAND_DISPLAY``/``XDG_SESSION_TYPE=wayland`` + ``wl-paste``)
    как раньше; иначе X11 через ``xclip`` или ``xsel``. Если доступен только
    XWayland-инструмент — сработает X11-опрос. Без подходящего окружения
    возвращается ``None``: приложение работает, но без мониторинга буфера.
    """
    env = os.environ if environ is None else environ
    finder = shutil.which if which is None else which
    kind = current_os(platform)

    if kind == WINDOWS:
        if _win32_clipboard_available():
            return ClipboardBackend("win32")
        # Запасной путь, если Win32-API недоступен (усечённый Python без ctypes.windll).
        for shell in ("powershell", "pwsh"):
            if finder(shell):
                return ClipboardBackend(
                    "poll",
                    (shell, "-NoProfile", "-Command", "Get-Clipboard -Raw"),
                )
        return None

    if kind == MACOS:
        if finder("pbpaste"):
            return ClipboardBackend("poll", ("pbpaste",))
        return None

    wayland = (
        bool(env.get("WAYLAND_DISPLAY")) or env.get("XDG_SESSION_TYPE") == "wayland"
    )
    if wayland and finder("wl-paste"):
        return ClipboardBackend("wayland")

    x11 = bool(env.get("DISPLAY")) or env.get("XDG_SESSION_TYPE") == "x11"
    if x11:
        if finder("xclip"):
            return ClipboardBackend("poll", ("xclip", "-selection", "clipboard", "-o"))
        if finder("xsel"):
            return ClipboardBackend("poll", ("xsel", "--clipboard", "--output"))
    return None


def _win32_clipboard_available() -> bool:
    """Доступен ли Win32 API буфера обмена через ``ctypes.windll``."""
    return getattr(ctypes, "windll", None) is not None


class _Win32ClipboardApi:
    """Тонкая обёртка над Win32 API буфера обмена (ctypes).

    ``OpenClipboard``/``GetClipboardData``/``CloseClipboard`` живут в user32,
    ``GlobalLock``/``GlobalUnlock`` — в kernel32. Прототипы задаются явно:
    без ``restype = c_void_p`` ctypes обрезает 64-битные хендлы до int.
    """

    __slots__ = ("_user32", "_kernel32")

    def __init__(self, user32, kernel32, ctypes_module=ctypes):
        self._user32 = user32
        self._kernel32 = kernel32
        user32.OpenClipboard.argtypes = [ctypes_module.c_void_p]
        user32.OpenClipboard.restype = ctypes_module.c_int
        user32.GetClipboardData.argtypes = [ctypes_module.c_uint]
        user32.GetClipboardData.restype = ctypes_module.c_void_p
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = ctypes_module.c_int
        kernel32.GlobalLock.argtypes = [ctypes_module.c_void_p]
        kernel32.GlobalLock.restype = ctypes_module.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes_module.c_void_p]
        kernel32.GlobalUnlock.restype = ctypes_module.c_int

    def open_clipboard(self) -> bool:
        return bool(self._user32.OpenClipboard(None))

    def get_clipboard_data(self, fmt: int):
        return self._user32.GetClipboardData(fmt)

    def global_lock(self, handle):
        return self._kernel32.GlobalLock(handle)

    def global_unlock(self, handle) -> None:
        self._kernel32.GlobalUnlock(handle)

    def close_clipboard(self) -> None:
        self._user32.CloseClipboard()

    def wstring_at(self, pointer) -> str:
        return ctypes.wstring_at(pointer)


def _win32_clipboard_api() -> _Win32ClipboardApi | None:
    """Собрать Win32-обёртку или вернуть ``None`` вне Windows/без ctypes.windll."""
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    try:
        return _Win32ClipboardApi(windll.user32, windll.kernel32)
    except (AttributeError, OSError):
        logger.debug("Win32 clipboard API unavailable", exc_info=True)
        return None


def read_windows_clipboard(api: _Win32ClipboardApi | None = None) -> str | None:
    """Прочитать Unicode-текст из буфера обмена Windows через Win32 API.

    Возвращает ``None``, если буфер пуст, содержит не текст, открыть его не
    удалось или Win32 API недоступен. Открытый буфер и захваченная память
    освобождаются в ``finally`` при любом исходе.
    """
    if api is None:
        api = _win32_clipboard_api()
    if api is None:
        return None
    opened = False
    locked = None
    try:
        if not api.open_clipboard():
            return None
        opened = True
        handle = api.get_clipboard_data(CF_UNICODETEXT)
        if not handle:
            return None
        pointer = api.global_lock(handle)
        if not pointer:
            return None
        # GlobalUnlock принимает HGLOBAL, а не указатель из GlobalLock.
        locked = handle
        return api.wstring_at(pointer)
    except (OSError, ValueError, ctypes.ArgumentError):
        logger.debug("Win32 clipboard read failed", exc_info=True)
        return None
    finally:
        if locked is not None:
            try:
                api.global_unlock(locked)
            except (OSError, ValueError, ctypes.ArgumentError):
                logger.debug("Win32 clipboard unlock failed", exc_info=True)
        if opened:
            try:
                api.close_clipboard()
            except (OSError, ValueError, ctypes.ArgumentError):
                logger.debug("Win32 clipboard close failed", exc_info=True)


def notifications_supported(platform: str | None = None) -> bool:
    """Есть ли у GApplication backend уведомлений.

    Linux — D-Bus ``org.freedesktop.Notifications``; Windows — встроенный
    Win32-бэкенд GLib (``GNotification`` → тост в области уведомлений; кнопки
    действий он не поддерживает). macOS — следующая фаза, отправка пропускается.
    """
    return current_os(platform) in (LINUX, WINDOWS)
