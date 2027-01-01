from typing import List, Tuple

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
