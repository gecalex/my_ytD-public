import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import GLib, Gtk

from my_ytd.application.models import Status
from my_ytd.application.queue_store import QueueStore
from my_ytd.ui.queue_tab import QueueTab


def _drain_main_loop(timeout_ms: int = 50):
    ctx = GLib.MainContext.default()
    while ctx.pending():
        ctx.iteration(False)


@pytest.fixture
def store():
    return QueueStore()


def _collect_row_labels(list_box):
    labels = []
    row = list_box.get_row_at_index(0)
    idx = 0
    while row is not None:
        child = row.get_child()
        if child is not None:
            labels.extend(_labels_in_widget(child))
        idx += 1
        row = list_box.get_row_at_index(idx)
    return labels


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


def _find_button_in_row(row):
    child = row.get_child()
    if child is None:
        return None
    if isinstance(child, Gtk.Button):
        return child
    found = _find_button_in_widget(child)
    if found is not None:
        return found
    if isinstance(child, Gtk.Box):
        widget = child.get_first_child()
        while widget is not None:
            if isinstance(widget, Gtk.Button):
                return widget
            found = _find_button_in_widget(widget)
            if found is not None:
                return found
            widget = widget.get_next_sibling()
    return None


def _find_button_in_widget(widget):
    if isinstance(widget, Gtk.Button):
        return widget
    if isinstance(widget, Gtk.Box):
        child = widget.get_first_child()
        while child is not None:
            found = _find_button_in_widget(child)
            if found is not None:
                return found
            child = child.get_next_sibling()
    return None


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


def test_empty_queue_shows_empty_label(store):
    tab = QueueTab(store)
    _drain_main_loop()
    assert tab._empty_label.get_visible()


def test_active_item_renders_with_progress(store):
    item = store.add("https://example.com/active", title="Active Video")
    store.update(item.id, status=Status.DOWNLOADING, progress=42)
    tab = QueueTab(store)
    _drain_main_loop()

    labels = _collect_row_labels(tab._active_section._list_box)
    assert any("Active Video" in label for label in labels)


def test_pending_item_renders_in_pending_section(store):
    store.add("https://example.com/pending", title="Pending Video")
    tab = QueueTab(store)
    _drain_main_loop()

    labels = _collect_row_labels(tab._pending_section._list_box)
    assert any("Pending Video" in label for label in labels)


def test_pending_item_with_waiting_reason_renders_reason(store):
    item = store.add("https://example.com/pending", title="Pending Video")
    store.update(item.id, error_message="Ждёт сеть")
    tab = QueueTab(store)
    _drain_main_loop()

    labels = _collect_row_labels(tab._pending_section._list_box)
    assert any("Ждёт сеть" in label for label in labels)


def test_completed_item_renders_with_done_status(store):
    item = store.add("https://example.com/done", title="Done Video")
    store.update(item.id, status=Status.COMPLETED)
    tab = QueueTab(store)
    _drain_main_loop()

    labels = _collect_row_labels(tab._completed_section._list_box)
    assert any("Done Video" in label for label in labels)
    assert any("Готово" in label for label in labels)


def test_failed_item_renders_with_error_status(store):
    item = store.add("https://example.com/fail", title="Fail Video")
    store.update(item.id, status=Status.FAILED, error_message="boom")
    tab = QueueTab(store)
    _drain_main_loop()

    labels = _collect_row_labels(tab._completed_section._list_box)
    assert any("Fail Video" in label for label in labels)
    assert any("Ошибка: boom" in label for label in labels)


def test_cancel_button_calls_store_cancel(store):
    item = store.add("https://example.com/cancel", title="Cancel Video")
    tab = QueueTab(store)
    _drain_main_loop()

    row = tab._rows.get(item.id)
    assert row is not None
    button = _find_button_in_row(row)
    assert button is not None
    button.emit("clicked")
    _drain_main_loop()

    assert store.get(item.id) is None


def test_item_added_after_initial_refresh(store):
    tab = QueueTab(store)
    _drain_main_loop()
    assert tab._empty_label.get_visible()

    store.add("https://example.com/late", title="Late Video")
    _drain_main_loop()
    assert not tab._empty_label.get_visible()


def test_progress_update_updates_existing_row(store):
    item = store.add("https://example.com/progress", title="Progress Video")
    store.update(item.id, status=Status.DOWNLOADING, progress=10)
    tab = QueueTab(store)
    _drain_main_loop()

    store.update(item.id, progress=77)
    _drain_main_loop()

    labels = _collect_row_labels(tab._active_section._list_box)
    assert any("77%" in label for label in labels)


def test_active_cancel_button_flags_item_and_removes_row(store):
    item = store.add("https://example.com/active-cancel", title="Active Cancel Video")
    store.update(item.id, status=Status.DOWNLOADING, progress=42)
    tab = QueueTab(store)
    _drain_main_loop()

    row = tab._rows.get(item.id)
    assert row is not None
    button = _find_button_in_row(row)
    assert button is not None

    button.emit("clicked")
    _drain_main_loop()

    assert store.get(item.id).status == Status.CANCELLED
    # The row is not removed until the orchestrator removes the record.
    assert tab._rows.get(item.id) is not None


def test_cancelled_record_removal_deletes_row(store):
    item = store.add("https://example.com/removed", title="Removed Video")
    store.add("https://example.com/other", title="Other Video")
    store.update(item.id, status=Status.CANCELLED)
    tab = QueueTab(store)
    _drain_main_loop()

    store.remove(item.id)
    _drain_main_loop()

    assert tab._rows.get(item.id) is None
    assert not tab._empty_label.get_visible()


def test_completed_item_has_no_cancel_button(store):
    item = store.add("https://example.com/completed", title="Completed Video")
    store.update(item.id, status=Status.COMPLETED)
    tab = QueueTab(store)
    _drain_main_loop()

    row = tab._rows.get(item.id)
    assert row is not None
    assert _find_button_by_label(row, "Отмена") is None


def test_completed_row_opens_download_folder(store):
    opened: list[str] = []
    item = store.add("https://example.com/completed", title="Completed Video")
    store.update(item.id, status=Status.COMPLETED, path="/downloads/my_ytD")
    tab = QueueTab(store, open_folder=opened.append)
    _drain_main_loop()

    row = tab._rows.get(item.id)
    button = _find_button_by_label(row, "Открыть папку")
    assert button is not None
    button.emit("clicked")

    assert opened == ["/downloads/my_ytD"]


def test_failed_row_has_retry_button_and_requeues(store):
    item = store.add("https://example.com/fail", title="Failed Video")
    store.update(item.id, status=Status.FAILED, error_message="boom")
    tab = QueueTab(store)
    _drain_main_loop()

    row = tab._rows.get(item.id)
    button = _find_button_by_label(row, "Повторить")
    assert button is not None
    button.emit("clicked")
    _drain_main_loop()

    updated = store.get(item.id)
    assert updated.status == Status.PENDING
    assert updated.error_message is None
    assert updated.progress == 0


def test_completed_row_has_no_retry_button(store):
    item = store.add("https://example.com/done", title="Done Video")
    store.update(item.id, status=Status.COMPLETED)
    tab = QueueTab(store)
    _drain_main_loop()

    row = tab._rows.get(item.id)
    assert _find_button_by_label(row, "Повторить") is None


def test_clear_completed_button_removes_finished_items(store):
    done = store.add("https://example.com/done", title="Done Video")
    store.update(done.id, status=Status.COMPLETED)
    failed = store.add("https://example.com/fail", title="Fail Video")
    store.update(failed.id, status=Status.FAILED, error_message="boom")
    pending = store.add("https://example.com/pending", title="Pending Video")
    tab = QueueTab(store)
    _drain_main_loop()

    tab._clear_completed_button.emit("clicked")
    _drain_main_loop()

    assert store.get(done.id) is None
    assert store.get(failed.id) is None
    assert store.get(pending.id) is not None


def test_pending_items_show_positions_and_keep_waiting_reason(store):
    first = store.add("https://example.com/first", title="First")
    second = store.add("https://example.com/second", title="Second")
    store.update(first.id, created_at="2026-12-23T00:00:01+00:00")
    store.update(second.id, created_at="2026-12-23T00:00:02+00:00")
    tab = QueueTab(store)
    _drain_main_loop()

    labels = _collect_row_labels(tab._pending_section._list_box)
    assert "#1" in labels
    assert "#2" in labels

    store.update(second.id, error_message="Ждёт сеть")
    _drain_main_loop()
    labels = _collect_row_labels(tab._pending_section._list_box)
    assert "#2" in labels
    assert "Ждёт сеть" in labels

    store.cancel(first.id)
    _drain_main_loop()
    labels = _collect_row_labels(tab._pending_section._list_box)
    assert "#1" in labels
    assert "#2" not in labels
    assert "Ждёт сеть" in labels
