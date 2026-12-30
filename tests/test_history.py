import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from my_ytd.application.history import HistoryEntry, HistoryStore
from my_ytd.application.models import DownloadItem


def _item(**kwargs):
    values = {"url": "https://youtu.be/x", "title": "Видео"}
    values.update(kwargs)
    return DownloadItem(**values)


def test_record_prepends_and_persists(tmp_path):
    path = tmp_path / "history.json"
    store = HistoryStore(path=str(path))

    store.record(_item(title="Первое"), success=True, path="/tmp/dl")
    store.record(_item(title="Второе"), success=False, error_message="boom")

    entries = store.get_all()
    assert [entry.title for entry in entries] == ["Второе", "Первое"]
    assert entries[0].success is False
    assert entries[0].error_message == "boom"
    assert entries[1].success is True
    assert entries[1].path == "/tmp/dl"

    reloaded = HistoryStore(path=str(path))
    assert [entry.title for entry in reloaded.get_all()] == ["Второе", "Первое"]
    assert reloaded.get_all()[0].error_message == "boom"


def test_history_caps_at_limit_and_keeps_newest(tmp_path):
    store = HistoryStore(path=str(tmp_path / "history.json"), limit=2)
    for index in range(4):
        store.record(_item(title=f"Видео {index}"), success=True)

    entries = store.get_all()
    assert [entry.title for entry in entries] == ["Видео 3", "Видео 2"]


def test_history_tolerates_corrupted_and_malformed_file(tmp_path):
    path = tmp_path / "history.json"
    path.write_text("{not json", encoding="utf-8")
    assert HistoryStore(path=str(path)).get_all() == []

    path.write_text(
        '[{"id": "a", "url": "https://youtu.be/a", "title": "ok"}, {"title": "no id"}]',
        encoding="utf-8",
    )
    entries = HistoryStore(path=str(path)).get_all()
    assert [entry.id for entry in entries] == ["a"]


def test_history_clear_emits_changed_and_persists(tmp_path):
    path = tmp_path / "history.json"
    store = HistoryStore(path=str(path))
    store.record(_item(), success=True)

    events: list[bool] = []
    store.connect("changed", lambda _store: events.append(True))
    store.clear()

    assert store.get_all() == []
    assert events == [True]
    assert HistoryStore(path=str(path)).get_all() == []


def test_history_entry_round_trip():
    entry = HistoryEntry(
        id="i",
        url="https://rutube.ru/video/abc/",
        title="R",
        source="rutube",
        audio_only=True,
        success=False,
        error_message="line1\nline2",
        path="/tmp",
        finished_at="2026-12-23T01:00:00+00:00",
    )
    assert HistoryEntry.from_dict(entry.to_dict()) == entry


def test_history_remove_entry_persists(tmp_path):
    path = tmp_path / "history.json"
    store = HistoryStore(path=str(path))
    first = store.record(_item(title="Первое"), success=True)
    second = store.record(_item(title="Второе"), success=True)

    events: list[bool] = []
    store.connect("changed", lambda _store: events.append(True))
    assert store.remove(first.id) is True
    assert store.remove(first.id) is False
    assert [entry.id for entry in store.get_all()] == [second.id]
    assert events == [True]
    reloaded = HistoryStore(path=str(path))
    assert [entry.id for entry in reloaded.get_all()] == [second.id]


def test_history_records_of_same_item_have_unique_ids(tmp_path):
    """Повтор одного элемента очереди не должен давать две записи с одним id."""
    store = HistoryStore(path=str(tmp_path / "history.json"))
    item = _item(title="Одна загрузка")
    failed = store.record(item, success=False, error_message="boom")
    success = store.record(item, success=True, path="/tmp/dl")

    assert failed.id != success.id
    assert store.remove(failed.id) is True
    remaining = store.get_all()
    assert [entry.id for entry in remaining] == [success.id]
    assert remaining[0].success is True
