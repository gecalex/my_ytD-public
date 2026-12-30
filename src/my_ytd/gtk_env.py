"""Подготовка окружения GTK до его инициализации.

GTK 4.24 показывает выбор папки через xdg-desktop-portal (FileChooser).
В сессии niri портал FileChooser сломан: gnome-бэкенд делегирует вызов
Nautilus, которого нет в системе («Delegated FileChooser call failed:
The name is not activatable»), и окно выбора папки не появляется.
GDK_DEBUG=no-portals, выставленный до инициализации GTK, переводит
Gtk.FileDialog на встроенный диалог выбора папки.
"""

import os

NO_PORTALS = "no-portals"


def gdk_debug_without_portals(value: str | None) -> str:
    tokens = [token for token in (value or "").split(",") if token]
    if NO_PORTALS not in tokens:
        tokens.append(NO_PORTALS)
    return ",".join(tokens)


def disable_gdk_portals() -> None:
    os.environ["GDK_DEBUG"] = gdk_debug_without_portals(os.environ.get("GDK_DEBUG"))
