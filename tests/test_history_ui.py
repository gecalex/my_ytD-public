import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import GLib, Gtk

from my_ytd.application.history import HistoryStore
from my_ytd.application.models import DownloadItem, Status
from my_ytd.application.queue_store import QueueStore
from my_ytd.ui.history_tab import HistoryTab


def _drain_main_loop():
    ctx = GLib.MainContext.default()
    while ctx.pending():
        ctx.iteration(False)


def _labels_in_widget(widget):
    labels = []
    if hasattr(widget, "get_label"):
        labels.append(widget.get_label())
    if isinstance(widget, Gtk.Box):
        child = widget.get_first_child()
        while child is not None:
            labels.extend(_labels_in_widget(child))
            child = child.get_next_sibling()
    return labels


def _collect_row_labels(list_box):
    labels = []
    row = list_box.get_row_at_index(0)
    index = 0
    while row is not None:
        child = row.get_child()
        if child is not None:
            labels.extend(_labels_in_widget(child))
        index += 1
        row = list_box.get_row_at_index(index)
    return labels


def test_empty_history_shows_empty_label(tmp_path):
    store = HistoryStore(path=str(tmp_path / "history.json"))
    tab = HistoryTab(store)
    _drain_main_loop()

    assert tab._empty_label.get_visible()
    assert tab._clear_button.get_sensitive() is False


def test_history_rows_show_title_status_and_error_hint(tmp_path):
    store = HistoryStore(path=str(tmp_path / "history.json"))
    store.record(
        DownloadItem(url="https://youtu.be/a", title="Успех"),
        success=True,
        path="/tmp",
    )
    store.record(
        DownloadItem(url="https://youtu.be/b", title="Провал"),
        success=False,
        error_message=(
            "YouTube просит подтвердить, что ты не бот — проверь VPN.\n"
            "ERROR: [youtube] Sign in to confirm you're not a bot"
        ),
    )
    tab = HistoryTab(store)
    _drain_main_loop()

    labels = _collect_row_labels(tab._list_box)
    assert "Успех" in labels
    assert "Готово" in labels
    assert "Провал" in labels
    assert any(label.startswith("Ошибка: YouTube просит") for label in labels)
    assert not tab._empty_label.get_visible()
    assert tab._clear_button.get_sensitive() is True


def test_clear_button_empties_history(tmp_path):
    store = HistoryStore(path=str(tmp_path / "history.json"))
    store.record(DownloadItem(url="https://youtu.be/a", title="Видео"), success=True)
    tab = HistoryTab(store)
    _drain_main_loop()

    tab._clear_button.emit("clicked")
    _drain_main_loop()

    assert store.get_all() == []
    assert tab._empty_label.get_visible()


def test_history_tab_updates_on_new_record(tmp_path):
    store = HistoryStore(path=str(tmp_path / "history.json"))
    tab = HistoryTab(store)
    _drain_main_loop()
    assert tab._empty_label.get_visible()

    store.record(DownloadItem(url="https://youtu.be/a", title="Новое"), success=True)
    _drain_main_loop()

    labels = _collect_row_labels(tab._list_box)
    assert "Новое" in labels
    assert not tab._empty_label.get_visible()


def _find_button_by_label(row, label):
    child = row.get_child()
    if child is None:
        return None
    return _find_button_label_in_widget(child, label)


def _find_button_label_in_widget(widget, label):
    if isinstance(widget, Gtk.Button) and widget.get_label() == label:
        return widget
    if isinstance(widget, Gtk.Box):
        child = widget.get_first_child()
        while child is not None:
            found = _find_button_label_in_widget(child, label)
            if found is not None:
                return found
            child = child.get_next_sibling()
    return None


def test_history_retry_adds_item_to_queue(tmp_path):
    store = HistoryStore(path=str(tmp_path / "history.json"))
    queue = QueueStore()
    store.record(
        DownloadItem(url="https://youtu.be/a", title="Видео", audio_only=True),
        success=False,
        error_message="boom",
    )
    tab = HistoryTab(store, queue)
    _drain_main_loop()

    row = tab._list_box.get_row_at_index(0)
    button = _find_button_by_label(row, "Повторить")
    assert button is not None
    button.emit("clicked")
    _drain_main_loop()

    items = queue.get_all()
    assert len(items) == 1
    assert items[0].url == "https://youtu.be/a"
    assert items[0].title == "Видео"
    assert items[0].audio_only is True
    assert items[0].status == Status.PENDING


def test_history_retry_skips_url_already_in_work(tmp_path):
    store = HistoryStore(path=str(tmp_path / "history.json"))
    queue = QueueStore()
    store.record(
        DownloadItem(url="https://youtu.be/b", title="Видео"),
        success=False,
        error_message="boom",
    )
    queue.add("https://youtu.be/b")
    tab = HistoryTab(store, queue)
    _drain_main_loop()

    row = tab._list_box.get_row_at_index(0)
    _find_button_by_label(row, "Повторить").emit("clicked")
    _drain_main_loop()

    assert len(queue.get_all()) == 1


def test_history_delete_removes_single_entry(tmp_path):
    store = HistoryStore(path=str(tmp_path / "history.json"))
    store.record(DownloadItem(url="https://youtu.be/a", title="Первое"), success=True)
    store.record(DownloadItem(url="https://youtu.be/b", title="Второе"), success=True)
    tab = HistoryTab(store)
    _drain_main_loop()

    row = tab._list_box.get_row_at_index(0)  # «Второе» — сверху
    _find_button_by_label(row, "Удалить").emit("clicked")
    _drain_main_loop()

    assert [entry.title for entry in store.get_all()] == ["Первое"]
    labels = _collect_row_labels(tab._list_box)
    assert "Первое" in labels
    assert "Второе" not in labels


def test_history_open_folder_button_calls_opener(tmp_path):
    store = HistoryStore(path=str(tmp_path / "history.json"))
    opened: list[str] = []
    store.record(
        DownloadItem(url="https://youtu.be/a", title="Видео"),
        success=True,
        path="/downloads/my_ytD",
    )
    tab = HistoryTab(store, open_folder=opened.append)
    _drain_main_loop()

    row = tab._list_box.get_row_at_index(0)
    button = _find_button_by_label(row, "Открыть папку")
    assert button is not None
    button.emit("clicked")

    assert opened == ["/downloads/my_ytD"]


def test_history_failed_entry_without_path_has_no_open_button(tmp_path):
    store = HistoryStore(path=str(tmp_path / "history.json"))
    store.record(
        DownloadItem(url="https://youtu.be/a", title="Видео"),
        success=False,
        error_message="boom",
    )
    tab = HistoryTab(store)
    _drain_main_loop()

    row = tab._list_box.get_row_at_index(0)
    assert _find_button_by_label(row, "Открыть папку") is None
