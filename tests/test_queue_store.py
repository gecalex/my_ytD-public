import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import dataclasses

from my_ytd.application.models import DownloadType, Status
from my_ytd.application.queue_store import QueueStore


@pytest.fixture
def store():
    return QueueStore()


def test_add_emits_signal_and_returns_pending_item(store):
    added_ids = []
    store.connect("item-added", lambda _s, iid: added_ids.append(iid))

    item = store.add("https://www.youtube.com/watch?v=dQw4w9WgXcQ", title="Video")

    assert item.url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert item.title == "Video"
    assert item.status == Status.PENDING
    assert item.type == DownloadType.VIDEO
    assert len(added_ids) == 1
    assert added_ids[0] == item.id


def test_add_requires_url(store):
    with pytest.raises(ValueError):
        store.add("")


def test_update_replaces_item_and_emits_signal(store):
    updated_ids = []
    store.connect("item-updated", lambda _s, iid: updated_ids.append(iid))

    item = store.add("https://example.com")
    store.update(item.id, status=Status.DOWNLOADING, progress=42)

    updated = store.get(item.id)
    assert updated.status == Status.DOWNLOADING
    assert updated.progress == 42
    assert updated.id == item.id
    assert updated.url == item.url
    assert updated.title == item.title
    assert len(updated_ids) == 1
    assert updated_ids[0] == item.id


def test_update_unknown_item_raises(store):
    with pytest.raises(KeyError):
        store.update("not-an-id", status=Status.COMPLETED)


def test_update_unknown_field_raises(store):
    item = store.add("https://example.com")
    with pytest.raises(ValueError):
        store.update(item.id, unknown_field="x")


def test_update_no_op_does_not_emit(store):
    emitted = []
    store.connect("item-updated", lambda _s, iid: emitted.append(iid))

    item = store.add("https://example.com")
    store.update(item.id)

    assert not emitted
    assert store.get(item.id) == item


def test_items_are_externally_immutable(store):
    item = store.add("https://example.com")
    with pytest.raises(dataclasses.FrozenInstanceError):
        item.status = Status.COMPLETED


def test_remove_returns_item_and_emits_signal(store):
    removed_ids = []
    store.connect("item-removed", lambda _s, iid: removed_ids.append(iid))

    item = store.add("https://example.com")
    removed = store.remove(item.id)

    assert removed == item
    assert store.get(item.id) is None
    assert len(removed_ids) == 1
    assert removed_ids[0] == item.id


def test_remove_missing_returns_none(store):
    assert store.remove("missing") is None


def test_get_by_status(store):
    item1 = store.add("https://example.com/1")
    item2 = store.add("https://example.com/2")
    item3 = store.add("https://example.com/3")

    store.update(item1.id, status=Status.DOWNLOADING)
    store.update(item2.id, status=Status.DOWNLOADING)

    downloading = store.get_by_status(Status.DOWNLOADING)
    assert len(downloading) == 2
    assert store.get(item1.id) in downloading
    assert store.get(item2.id) in downloading

    assert store.get_by_status(Status.PENDING) == [store.get(item3.id)]
    assert store.get_by_status(Status.COMPLETED) == []


def test_get_all_returns_snapshot(store):
    item1 = store.add("https://example.com/1")
    item2 = store.add("https://example.com/2")

    all_items = store.get_all()
    assert len(all_items) == 2
    assert item1 in all_items
    assert item2 in all_items

    # Snapshot is independent of the store.
    store.remove(item1.id)
    assert len(all_items) == 2


def test_fifo_ordering_by_created_at(store):
    item1 = store.add("https://example.com/1")
    item2 = store.add("https://example.com/2")
    item3 = store.add("https://example.com/3")

    pending = store.get_by_status(Status.PENDING)
    assert [i.id for i in pending] == [item1.id, item2.id, item3.id]


def test_cancel_pending_removes_item(store):
    removed_ids = []
    store.connect("item-removed", lambda _s, iid: removed_ids.append(iid))

    item = store.add("https://example.com")
    result = store.cancel(item.id)

    assert result is True
    assert store.get(item.id) is None
    assert store.get_by_status(Status.CANCELLED) == []
    assert removed_ids == [item.id]


def test_cancel_downloading_flags_cancellation(store):
    updated = []
    store.connect("item-updated", lambda _s, iid: updated.append(iid))

    item = store.add("https://example.com")
    store.update(item.id, status=Status.DOWNLOADING)

    result = store.cancel(item.id)

    assert result is True
    assert store.get(item.id).status == Status.CANCELLED
    assert updated == [item.id, item.id]


def test_cancel_completed_item_is_noop(store):
    item = store.add("https://example.com")
    store.update(item.id, status=Status.COMPLETED)

    assert store.cancel(item.id) is False
    assert store.get(item.id).status == Status.COMPLETED


def test_cancel_unknown_item_is_noop(store):
    assert store.cancel("not-an-id") is False


def test_cancel_failed_item_is_noop(store):
    item = store.add("https://example.com")
    store.update(item.id, status=Status.FAILED)

    assert store.cancel(item.id) is False
    assert store.get(item.id).status == Status.FAILED


def test_cancel_cancelled_item_is_noop(store):
    item = store.add("https://example.com")
    store.update(item.id, status=Status.CANCELLED)

    assert store.cancel(item.id) is False
    assert store.get(item.id).status == Status.CANCELLED


def test_cancel_paused_item_removes_item(store):
    removed_ids = []
    store.connect("item-removed", lambda _s, iid: removed_ids.append(iid))

    item = store.add("https://example.com")
    store.update(item.id, status=Status.PAUSED)
    result = store.cancel(item.id)

    assert result is True
    assert store.get(item.id) is None
    assert removed_ids == [item.id]


def test_item_defaults_to_youtube_source(store):
    item = store.add("https://youtu.be/abc")
    assert item.source == "youtube"


def test_rutube_url_infers_source(store):
    item = store.add("https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/")
    assert item.source == "rutube"


def test_vk_url_infers_source(store):
    item = store.add("https://vkvideo.ru/video-18403220_456239696")
    assert item.source == "vk"


def test_explicit_source_is_kept(store):
    item = store.add("https://example.com/video", source="rutube")
    assert item.source == "rutube"


def test_unknown_explicit_source_is_rejected(store):
    with pytest.raises(ValueError):
        store.add("https://example.com/video", source="vimeo")


def test_retry_failed_item_requeues_and_clears_error(store):
    store.connect("item-added", lambda _s, iid: None)
    item = store.add("https://example.com/fail")
    store.update(
        item.id,
        status=Status.FAILED,
        error_message="boom",
        progress=100,
        title="Kept Title",
    )

    assert store.retry(item.id) is True
    updated = store.get(item.id)
    assert updated.status == Status.PENDING
    assert updated.error_message is None
    assert updated.progress == 0
    assert updated.title == "Kept Title"


def test_retry_cancelled_item_requeues(store):
    item = store.add("https://example.com/cancel")
    store.update(item.id, status=Status.CANCELLED)

    assert store.retry(item.id) is True
    assert store.get(item.id).status == Status.PENDING


def test_retry_only_for_failed_or_cancelled(store):
    item = store.add("https://example.com/done")
    store.update(item.id, status=Status.COMPLETED)

    assert store.retry(item.id) is False
    assert store.get(item.id).status == Status.COMPLETED
    assert store.retry("missing") is False
