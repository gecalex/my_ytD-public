"""Один экземпляр приложения на Windows.

``GApplication`` держит single-instance через D-Bus (Linux). В GLib нет
Win32-реализации GApplication, поэтому на Windows порядок такой:

* первый экземпляр создаёт именованный мьютекс ``Local\\my_ytD-single-instance``
  и держит его до выхода;
* второй экземпляр видит существующий мьютекс, атомарно пишет аргументы
  командной строки JSON-файлом в inbox ``%APPDATA%\\my_ytd\\ipc`` и выходит;
* первый экземпляр раз в 250 мс забирает заявки из inbox и применяет их так же,
  как ``do_command_line`` (URL — в очередь, ``--settings`` — окно настроек).

Модуль не импортирует ``gi`` и не зависит от GTK: логика проверяется тестами на
любой ОС, а Win32-вызовы изолированы в ``_Win32MutexApi``.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import time

from . import platform_paths

logger = logging.getLogger(__name__)

# Именованный мьютекс в локальной сессии пользователя: второй запуск видит его
# и передаёт аргументы первому экземпляру. Префикс Local\ — только эта сессия.
MUTEX_NAME = "Local\\my_ytD-single-instance"

# Ошибка CreateMutexW «объект уже существует» (WinError.h).
ERROR_ALREADY_EXISTS = 183

# Как часто первый экземпляр забирает заявки из inbox.
INBOX_POLL_INTERVAL_MS = 250

# Подкаталог inbox внутри каталога конфигурации приложения.
INBOX_DIR_NAME = "ipc"


def default_inbox_dir() -> str:
    """Каталог заявок второго экземпляра рядом с config.toml."""
    return os.path.join(platform_paths.config_dir(), INBOX_DIR_NAME)


def write_request(
    args: list[str] | tuple[str, ...],
    *,
    inbox_dir: str | None = None,
    pid: int | None = None,
    now_ns: int | None = None,
) -> str | None:
    """Атомарно записать аргументы второго экземпляра в inbox.

    Возвращает путь к файлу заявки или ``None``, если записать не удалось
    (тогда вызывающий код решает, запускать ли второй экземпляр).
    """
    directory = default_inbox_dir() if inbox_dir is None else inbox_dir
    pid = os.getpid() if pid is None else pid
    stamp = time.time_ns() if now_ns is None else now_ns
    final = os.path.join(directory, f"{stamp:020d}-{pid}.json")
    temporary = f"{final}.tmp"
    payload = {"args": [str(arg) for arg in args]}
    try:
        os.makedirs(directory, exist_ok=True)
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
        os.replace(temporary, final)
    except OSError:
        logger.warning(
            "не удалось передать аргументы запущенному экземпляру: %s",
            directory,
            exc_info=True,
        )
        try:
            os.remove(temporary)
        except OSError:
            pass
        return None
    return final


def _remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        logger.debug("не удалось удалить файл заявки %s", path, exc_info=True)


def take_requests(inbox_dir: str | None = None) -> list[list[str]]:
    """Забрать и удалить заявки второго экземпляра (в порядке записи).

    Битые/неполные файлы пропускаются с предупреждением и удаляются, чтобы не
    блокировать очередь навсегда.
    """
    directory = default_inbox_dir() if inbox_dir is None else inbox_dir
    try:
        names = sorted(os.listdir(directory))
    except FileNotFoundError:
        return []
    except OSError:
        logger.warning(
            "не удалось прочитать очередь заявок: %s", directory, exc_info=True
        )
        return []

    requests: list[list[str]] = []
    for name in names:
        if not name.endswith(".json"):
            continue
        path = os.path.join(directory, name)
        try:
            with open(path, encoding="utf-8") as handle:
                payload = json.load(handle)
        except FileNotFoundError:
            # Заявку успел забрать другой такт опроса — не ошибка.
            continue
        except (OSError, ValueError):
            logger.warning("битая заявка второго экземпляра пропущена: %s", path)
            _remove_quietly(path)
            continue
        args = payload.get("args") if isinstance(payload, dict) else None
        if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
            logger.warning("заявка второго экземпляра без списка аргументов: %s", path)
            _remove_quietly(path)
            continue
        _remove_quietly(path)
        requests.append(args)
    return requests


def clear_requests(inbox_dir: str | None = None) -> None:
    """Убрать старые заявки при старте первого экземпляра.

    Заявки мог оставить упавший предыдущий процесс; применять их к новому
    запуску нельзя (например, неожиданно показать окно при ``--hidden``).
    """
    directory = default_inbox_dir() if inbox_dir is None else inbox_dir
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return
    for name in names:
        if name.endswith((".json", ".tmp")):
            _remove_quietly(os.path.join(directory, name))


class InstanceLock:
    """Именованный мьютекс, который держит первый экземпляр приложения."""

    __slots__ = ("_api", "_handle", "name")

    def __init__(self, api, handle, name: str = MUTEX_NAME):
        self._api = api
        self._handle = handle
        self.name = name

    @property
    def held(self) -> bool:
        return self._handle is not None

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            self._api.close(handle)
        except (OSError, ctypes.ArgumentError):
            logger.debug("не удалось закрыть мьютекс %r", self.name, exc_info=True)


class _Win32MutexApi:
    """Обёртка над ``CreateMutexW``/``CloseHandle`` (kernel32)."""

    __slots__ = ("_kernel32",)

    def __init__(self, kernel32, ctypes_module=ctypes):
        self._kernel32 = kernel32
        kernel32.CreateMutexW.argtypes = [
            ctypes_module.c_void_p,
            ctypes_module.c_int,
            ctypes_module.c_wchar_p,
        ]
        kernel32.CreateMutexW.restype = ctypes_module.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes_module.c_void_p]
        kernel32.CloseHandle.restype = ctypes_module.c_int

    def create(self, name: str) -> tuple[object, bool]:
        """Создать/открыть мьютекс: ``(handle, already_exists)``."""
        handle = self._kernel32.CreateMutexW(None, False, name)
        return handle, ctypes.get_last_error() == ERROR_ALREADY_EXISTS

    def close(self, handle) -> None:
        self._kernel32.CloseHandle(handle)


def _win32_mutex_api() -> _Win32MutexApi | None:
    """Win32-API мьютекса или ``None`` вне Windows/без ``ctypes.windll``."""
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    try:
        # use_last_error=True нужен, чтобы ctypes.get_last_error() вернул код
        # CreateMutexW, а не последнюю ошибку любого другого вызова.
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        return _Win32MutexApi(kernel32)
    except (AttributeError, OSError):
        logger.debug("Win32 mutex API unavailable", exc_info=True)
        return None


def acquire_or_forward(
    args: list[str] | tuple[str, ...],
    *,
    inbox_dir: str | None = None,
    api=None,
    name: str = MUTEX_NAME,
) -> tuple[str, InstanceLock | None]:
    """Решить судьбу запуска на Windows.

    Возвращает ``(status, lock)``:

    * ``"primary"`` — мы первый экземпляр (или передать аргументы не удалось,
      тогда ``lock is None`` и запускаемся без inbox);
    * ``"secondary"`` — аргументы переданы работающему экземпляру, нам пора
      выходить с кодом 0;
    * ``"disabled"`` — Win32-мьютекс недоступен, single-instance не работает.
    """
    if api is None:
        api = _win32_mutex_api()
    if api is None:
        return "disabled", None
    try:
        handle, already_exists = api.create(name)
    except (OSError, ctypes.ArgumentError):
        logger.warning("не удалось создать мьютекс одного экземпляра", exc_info=True)
        return "disabled", None
    if not handle:
        logger.warning("не удалось создать мьютекс одного экземпляра %r", name)
        return "disabled", None
    if already_exists:
        try:
            api.close(handle)
        except (OSError, ctypes.ArgumentError):
            logger.debug("не удалось закрыть хендл мьютекса", exc_info=True)
        if write_request(args, inbox_dir=inbox_dir) is not None:
            return "secondary", None
        # Заявку записать не удалось: молча выйти хуже, чем открыть второе
        # окно. Inbox в этом случае не трогаем (lock is None).
        logger.warning(
            "аргументы не переданы работающему экземпляру; запускаюсь отдельно"
        )
        return "primary", None
    return "primary", InstanceLock(api, handle, name=name)
