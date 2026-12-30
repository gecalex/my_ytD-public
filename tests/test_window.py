import os
import sys
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw

from my_ytd.application.config_service import ConfigService
from my_ytd.application.history import HistoryStore
from my_ytd.application.queue_store import QueueStore
from my_ytd.infrastructure import config_io
from my_ytd.window import MyYtdWindow


def test_window_shutdown_disconnects_tabs_from_stores(tmp_path, monkeypatch):
    monkeypatch.setattr(config_io, "CONFIG_PATH", str(tmp_path / "config.toml"))
    app = Adw.Application(application_id=f"com.my_ytd.test.{uuid.uuid4().hex[:8]}")
    store = QueueStore()
    history = HistoryStore(path=str(tmp_path / "history.json"))
    window = MyYtdWindow(
        application=app,
        config_service=ConfigService(),
        queue_store=store,
        history_store=history,
    )

    assert window._queue_tab._item_added_handler
    assert window._history_tab._changed_handler

    window.shutdown()

    assert window._queue_tab._item_added_handler == 0
    assert window._history_tab._changed_handler == 0
    # Stores продолжают жить для демона; отключённые вкладки не мешают.
    item = store.add("https://example.com/after-close", title="After close")
    assert store.get(item.id) is not None
