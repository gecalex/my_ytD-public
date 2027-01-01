"""Каталоги приложения для разных ОС.

Linux (и прочие POSIX) — XDG: ``$XDG_CONFIG_HOME/my_ytd`` или
``~/.config/my_ytd``, как приложение и хранило конфиг с историей. Windows —
``%APPDATA%\\my_ytd`` (или ``%USERPROFILE%\\AppData\\Roaming\\my_ytd``);
macOS — ``~/Library/Application Support/my_ytd`` (заготовка следующей фазы).
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from .platform import MACOS, WINDOWS, current_os

APP_DIR_NAME = "my_ytd"
# Значение по умолчанию для [general].download_path (как было в config_io).
DEFAULT_DOWNLOAD_PATH = "~/Downloads/my_ytD/"


def _home(env: Mapping[str, str], kind: str) -> str:
    if kind == WINDOWS:
        value = env.get("USERPROFILE") or env.get("HOME")
    else:
        value = env.get("HOME")
    if value:
        return value
    return os.path.expanduser("~")


def config_dir(
    *,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Каталог конфига и истории приложения."""
    env = os.environ if environ is None else environ
    kind = current_os(platform)
    if kind == WINDOWS:
        base = env.get("APPDATA") or os.path.join(
            _home(env, kind), "AppData", "Roaming"
        )
    elif kind == MACOS:
        base = os.path.join(_home(env, kind), "Library", "Application Support")
    else:
        # XDG Base Directory: только абсолютный XDG_CONFIG_HOME, иначе ~/.config.
        xdg = env.get("XDG_CONFIG_HOME", "")
        base = xdg if os.path.isabs(xdg) else os.path.join(_home(env, kind), ".config")
    return os.path.join(base, APP_DIR_NAME)


def config_path(
    *,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    return os.path.join(config_dir(platform=platform, environ=environ), "config.toml")


def history_path(
    *,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    return os.path.join(config_dir(platform=platform, environ=environ), "history.json")


def log_path(
    *,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Файл-лог приложения (диагностика запуска без консоли)."""
    return os.path.join(config_dir(platform=platform, environ=environ), "my_ytd.log")


def default_download_path() -> str:
    """Путь загрузок по умолчанию (пока одинаковый на всех ОС)."""
    return DEFAULT_DOWNLOAD_PATH


__all__ = [
    "APP_DIR_NAME",
    "DEFAULT_DOWNLOAD_PATH",
    "config_dir",
    "config_path",
    "default_download_path",
    "history_path",
    "log_path",
]
