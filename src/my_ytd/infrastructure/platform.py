"""Платформенный слой: определение ОС и выбор системных помощников.

Модуль намеренно не импортирует ``gi``: выбор backend'а буфера обмена и
проверки ОС доступны из тестов и CLI без GTK. Linux — основной таргет;
Windows/macOS здесь только заготовки для следующих фаз.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Callable, Mapping

LINUX = "linux"
MACOS = "macos"
WINDOWS = "windows"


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
    (``xclip``/``xsel``/``pbpaste``/PowerShell); ``None`` из
    ``select_clipboard_backend`` — мониторинг недоступен.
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


def notifications_supported(platform: str | None = None) -> bool:
    """Есть ли у GApplication backend уведомлений.

    ``Gio.Notification`` ходит через D-Bus ``org.freedesktop.Notifications`` —
    это Linux. На других ОС отправка пропускается до нативных тостов (фазы 2–3).
    """
    return current_os(platform) == LINUX
