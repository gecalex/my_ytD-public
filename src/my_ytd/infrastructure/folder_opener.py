import logging
import os
import shlex
import shutil
import subprocess
import threading

logger = logging.getLogger(__name__)


def build_open_folder_argv(
    path: str,
    command: str = "",
    *,
    yazi: str | None = None,
    kitty: str | None = None,
    xdg_open: str | None = None,
) -> list[str] | None:
    """Собрать argv для открытия папки.

    Пустая команда — авто: yazi в новом окне kitty (если оба найдены), иначе
    xdg-open. Явная команда: `{path}` подставляется в аргументы; если плейсхолдера
    нет, папка дописывается последним аргументом. None — открывать нечем.
    """
    target = os.path.expanduser(path)
    if command.strip():
        args = shlex.split(command)
        replaced = False
        result: list[str] = []
        for arg in args:
            if "{path}" in arg:
                result.append(arg.replace("{path}", target))
                replaced = True
            else:
                result.append(arg)
        if not replaced:
            result.append(target)
        return result

    yazi_bin = yazi if yazi is not None else shutil.which("yazi")
    kitty_bin = kitty if kitty is not None else shutil.which("kitty")
    if yazi_bin and kitty_bin:
        return [kitty_bin, "--directory", target, yazi_bin]
    xdg_bin = xdg_open if xdg_open is not None else shutil.which("xdg-open")
    if xdg_bin:
        return [xdg_bin, target]
    return None


def open_folder(path: str, command: str = "") -> bool:
    """Открыть папку в yazi/kitty (или настроенной команде), не блокируя UI."""
    target = os.path.expanduser(path)
    if not os.path.isdir(target):
        logger.warning("open-folder: папка не найдена: %s", target)
        return False
    try:
        argv = build_open_folder_argv(target, command)
    except ValueError as exc:
        # Незакрытая кавычка в general.open_folder_command не должна ронять
        # обработчик клика исключением.
        logger.warning("open-folder: некорректная команда %r: %s", command, exc)
        return False
    if argv is None:
        logger.warning(
            "open-folder: открывать нечем — нужны yazi+kitty, xdg-open "
            "или general.open_folder_command"
        )
        return False
    try:
        process = subprocess.Popen(
            argv,
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        logger.warning("open-folder: не удалось запустить %s: %s", argv[0], exc)
        return False
    # Ждём завершения в фоне, чтобы не копить зомби-процессы.
    threading.Thread(target=process.wait, daemon=True).start()
    return True
