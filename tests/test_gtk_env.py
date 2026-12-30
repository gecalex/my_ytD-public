import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from my_ytd.gtk_env import disable_gdk_portals, gdk_debug_without_portals


def test_gdk_debug_without_portals_appends_flag():
    assert gdk_debug_without_portals(None) == "no-portals"
    assert gdk_debug_without_portals("") == "no-portals"
    assert gdk_debug_without_portals("gl-debug") == "gl-debug,no-portals"


def test_gdk_debug_without_portals_is_idempotent():
    assert gdk_debug_without_portals("no-portals") == "no-portals"
    assert gdk_debug_without_portals("gl-debug,no-portals") == "gl-debug,no-portals"


def test_disable_gdk_portals_sets_env(monkeypatch):
    monkeypatch.setenv("GDK_DEBUG", "gl-debug")
    disable_gdk_portals()
    assert os.environ["GDK_DEBUG"] == "gl-debug,no-portals"

    monkeypatch.delenv("GDK_DEBUG")
    disable_gdk_portals()
    assert os.environ["GDK_DEBUG"] == "no-portals"


def test_main_disables_gdk_portals_before_gtk_import():
    source = (Path(__file__).parent.parent / "src" / "my_ytd" / "main.py").read_text(
        encoding="utf-8"
    )
    assert source.index("disable_gdk_portals()") < source.index("import gi")
    assert source.index("from .gtk_env import disable_gdk_portals") < source.index(
        "import gi"
    )
