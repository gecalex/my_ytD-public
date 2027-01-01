"""Файл-лог приложения: диагностика при запуске без консоли.

Windows-твин ``my_ytd-gui.exe`` и автозапуск идут через ``pythonw``: stderr
потерян, и WARNING/ERROR (включая «битую заявку второго экземпляра») никуда не
видны. Поэтому логгеры ``my_ytd.*`` дополнительно пишутся в файл в каталоге
конфига: ``%APPDATA%\\my_ytd\\my_ytd.log`` на Windows,
``~/.config/my_ytd/my_ytd.log`` на Linux. Консольный вывод остаётся прежним.
Если файл открыть не удалось, приложение работает без файл-лога.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from logging.handlers import RotatingFileHandler

from . import platform_paths

LOG_FILE_NAME = "my_ytd.log"
MAX_BYTES = 512 * 1024
BACKUP_COUNT = 2
CONSOLE_FORMAT = "%(name)s: %(message)s"
FILE_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_FILE_HANDLER_MARK = "_my_ytd_file_handler"


def _remove_stale_handlers(target_logger: logging.Logger) -> None:
    """Убрать прошлый файловый обработчик (повторный вызов из тестов/перезапуск)."""
    for handler in list(target_logger.handlers):
        if getattr(handler, _FILE_HANDLER_MARK, False):
            target_logger.removeHandler(handler)
            try:
                handler.close()
            except OSError:  # старый файл не должен ронять запуск
                pass


def configure_logging(
    log_file: str | None = None,
    *,
    level: int = logging.INFO,
    max_bytes: int = MAX_BYTES,
    backup_count: int = BACKUP_COUNT,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> logging.Handler | None:
    """Настроить консоль и RotatingFileHandler для ``my_ytd.*``.

    Возвращает установленный файловый обработчик или ``None``, если каталог
    или файл лога недоступны для записи (запуск при этом не падает).
    Уровень логгера ``my_ytd`` не трогается: им управляют как раньше (root и
    ``logging.basicConfig``/caplog), чтобы не ломать отладочные прогоны.
    """
    logging.basicConfig(level=level, format=CONSOLE_FORMAT)
    target_logger = logging.getLogger("my_ytd")
    _remove_stale_handlers(target_logger)
    path = (
        platform_paths.log_path(platform=platform, environ=environ)
        if log_file is None
        else log_file
    )
    try:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        handler = RotatingFileHandler(
            path,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
    except OSError as exc:
        logging.getLogger(__name__).warning("файл-лог недоступен (%s): %s", path, exc)
        return None
    handler.setLevel(level)
    handler.setFormatter(logging.Formatter(FILE_FORMAT))
    setattr(handler, _FILE_HANDLER_MARK, True)
    target_logger.addHandler(handler)
    return handler


__all__ = [
    "BACKUP_COUNT",
    "CONSOLE_FORMAT",
    "FILE_FORMAT",
    "LOG_FILE_NAME",
    "MAX_BYTES",
    "configure_logging",
]
