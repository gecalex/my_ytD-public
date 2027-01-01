import sys
from typing import Any, Iterable, List, Tuple

from .. import __version__
from .sources import match_url

HELP_FLAGS = ("-h", "--help")
VERSION_FLAGS = ("--version",)

_USAGE_TEMPLATE = """\
my_ytD — менеджер загрузок YouTube, Rutube и VK Видео.

Использование:
  {program} [--hidden] [--settings] [URL ...]
  {program} --help
  {program} --version

Аргументы:
  URL...       ссылки YouTube, Rutube и VK Видео для добавления в очередь
  --hidden     запустить без окна (режим демона/автозапуска)
  --settings   открыть окно на странице настроек
  -h, --help   показать эту справку и выйти
  --version    показать версию и выйти
"""


def wants_help(args: List[str]) -> bool:
    """Есть ли в аргументах запрос справки (``-h``/``--help``)."""
    return any(arg in HELP_FLAGS for arg in args)


def wants_version(args: List[str]) -> bool:
    """Есть ли в аргументах запрос версии (``--version``)."""
    return any(arg in VERSION_FLAGS for arg in args)


def format_usage(program: str = "my_ytd") -> str:
    """Текст справки для ``--help`` (без запуска GUI)."""
    return _USAGE_TEMPLATE.format(program=program)


def format_version() -> str:
    """Строка ``my_ytd <версия>`` для ``--version``."""
    return f"my_ytd {__version__}"


def configure_stdio(streams: Iterable[Any] | None = None) -> None:
    """Перевести текстовые потоки на UTF-8 с заменой непечатаемых символов.

    На Windows вне UTF-8-режима (запуск из ярлыка/автозапуска, cmd, PowerShell)
    перенаправленный stdout/stderr пишется в ANSI-кодировке машины (cp1252 на
    en-US): ``my_ytd --help > help.txt`` падал с ``UnicodeEncodeError`` на
    кириллице, а сообщения лога теряли русский текст. Интерактивная консоль
    Windows и так UTF-8 (PEP 528), для неё правка безвредна. Потоки без
    ``reconfigure`` (pythonw, тестовые заглушки) пропускаются.
    """
    if streams is None:
        streams = (sys.stdout, sys.stderr)
    for stream in streams:
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            continue


def resolve_start_hidden(*, activated: bool, hidden: bool, was_hidden: bool) -> bool:
    """Нужно ли скрывать окно для очередного запуска.

    ``--hidden`` из systemd-юнита действует только на первый запуск. Иначе
    ручной запуск ``my_ytd`` при уже работающем демоне (``activated=True``,
    без ``--hidden``) молча ничего не открывал: флаг ``_start_hidden``
    оставался с автозапуска.
    """
    if hidden:
        return True
    if activated:
        return False
    return was_hidden


def parse_cli_args(args: List[str]) -> Tuple[bool, bool, List[str]]:
    """Split CLI arguments into (hidden, settings, urls).

    - ``--hidden``: start without showing the window (systemd daemon mode).
    - ``--settings``: show the window on the settings page.
    - Everything else that looks like a supported source URL is collected.
    """
    hidden = "--hidden" in args
    settings = "--settings" in args
    urls = []
    for arg in args:
        found = match_url(arg)
        if found is not None:
            urls.append(found[0])
    return hidden, settings, urls
