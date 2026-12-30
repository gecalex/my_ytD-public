from typing import List, Tuple

from .sources import match_url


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
