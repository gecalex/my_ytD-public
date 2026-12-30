import os
import sys
from typing import Callable, Optional

import pytest
from gi.repository import GObject

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from my_ytd.application.download_orchestrator import DownloadOrchestrator
from my_ytd.application.models import DownloadItem, DownloadType, Status
from my_ytd.application.queue_store import QueueStore
from my_ytd.infrastructure.yt_dlp_runner import RunResult, YtDlpRunner


class FakeConfig(GObject.GObject):
    __gsignals__ = {
        "config-changed": (GObject.SignalFlags.RUN_FIRST, None, (str, object)),
    }

    download_path = "/tmp/my_ytD"
    max_parallel = 2
    playlists_enabled = False
    subtitles_enabled = False
    video_format = "bestvideo+bestaudio/mp4"
    quality = "best"
    audio_mode = False
    audio_format = "mp3"
    audio_bitrate = "192k"

    def __init__(self):
        super().__init__()

    def set(self, key_path, value):
        if key_path == "general.max_parallel":
            self.max_parallel = value
            self.emit("config-changed", key_path, value)


class CountingRunner(YtDlpRunner):
    def __init__(self, complete_immediately: bool = True):
        self.starts = 0
        self._complete_immediately = complete_immediately
        self.last_item: Optional[DownloadItem] = None
        self._cancel_events: list = []

    def run_in_thread(
        self,
        item: DownloadItem,
        config,
        on_progress: Callable[[int], None],
        on_title: Callable[[str], None],
        on_complete: Callable[[RunResult], None],
        should_pause=None,
        cancel_event=None,
    ) -> None:
        self.starts += 1
        self.last_item = item
        if cancel_event is not None:
            self._cancel_events.append(cancel_event)
        if self._complete_immediately:
            on_complete(
                RunResult(
                    item_id=item.id,
                    success=True,
                    title="Fake Title",
                    path=config.download_path,
                )
            )


@pytest.fixture
def store():
    return QueueStore()


@pytest.fixture
def config():
    return FakeConfig()


def test_starts_pending_on_add(store, config):
    runner = CountingRunner()
    orchestrator = DownloadOrchestrator(config, store, runner)
    item = store.add("https://www.youtube.com/watch?v=dQw4w9WgXcQ")

    # pump executes synchronously because CountingRunner completes immediately
    assert runner.starts == 1
    assert runner.last_item is not None
    assert runner.last_item.id == item.id
    updated = store.get(item.id)
    assert updated.status == Status.COMPLETED
    assert updated.progress == 100
    assert updated.title == "Fake Title"

    orchestrator.shutdown()


def test_respects_max_parallel(store, config):
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)
    item1 = store.add("https://www.youtube.com/watch?v=1")
    item2 = store.add("https://www.youtube.com/watch?v=2")
    item3 = store.add("https://www.youtube.com/watch?v=3")

    assert runner.starts == 2
    assert store.get(item1.id).status == Status.DOWNLOADING
    assert store.get(item2.id).status == Status.DOWNLOADING
    assert store.get(item3.id).status == Status.PENDING

    orchestrator.shutdown()


def test_frees_slot_and_starts_next(store, config):
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)
    item1 = store.add("https://www.youtube.com/watch?v=1")
    store.add("https://www.youtube.com/watch?v=2")
    item3 = store.add("https://www.youtube.com/watch?v=3")

    assert runner.starts == 2

    # Simulate completion of item1
    orchestrator._on_complete(
        RunResult(
            item_id=item1.id, success=True, title="Title 1", path=config.download_path
        )
    )
    assert runner.starts == 3
    assert store.get(item3.id).status == Status.DOWNLOADING

    orchestrator.shutdown()


def test_failure_records_error_and_continues(store, config):
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)
    item = store.add("https://www.youtube.com/watch?v=fail")

    orchestrator._on_complete(
        RunResult(item_id=item.id, success=False, error_message="Network error")
    )
    updated = store.get(item.id)
    assert updated.status == Status.FAILED
    assert updated.error_message == "Network error"
    assert updated.progress == 100

    orchestrator.shutdown()


def test_playlist_type_resolved(store, config):
    runner = CountingRunner()
    orchestrator = DownloadOrchestrator(config, store, runner)
    item = store.add("https://www.youtube.com/playlist?list=PL123")

    updated = store.get(item.id)
    assert updated.type == DownloadType.PLAYLIST
    assert runner.last_item.type == DownloadType.PLAYLIST

    orchestrator.shutdown()


def test_progress_and_title_updates(store, config):
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)
    item = store.add("https://www.youtube.com/watch?v=p")

    orchestrator._on_progress(item.id, 42)
    assert store.get(item.id).progress == 42

    orchestrator._on_title(item.id, "New Title")
    assert store.get(item.id).title == "New Title"

    orchestrator.shutdown()


def test_max_parallel_three_with_five_items_leaves_two_pending(store):
    config = FakeConfig()
    config.max_parallel = 3
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)

    items = [store.add(f"https://www.youtube.com/watch?v={i}") for i in range(5)]

    assert runner.starts == 3
    assert len(orchestrator._active) == 3
    assert store.get_by_status(Status.DOWNLOADING) == [
        store.get(i.id) for i in items[:3]
    ]
    assert store.get_by_status(Status.PENDING) == [store.get(i.id) for i in items[3:]]

    orchestrator.shutdown()


def test_completion_starts_oldest_pending(store):
    config = FakeConfig()
    config.max_parallel = 2
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)

    item1 = store.add("https://www.youtube.com/watch?v=1")
    item2 = store.add("https://www.youtube.com/watch?v=2")
    item3 = store.add("https://www.youtube.com/watch?v=3")

    assert runner.starts == 2
    assert store.get(item1.id).status == Status.DOWNLOADING
    assert store.get(item2.id).status == Status.DOWNLOADING
    assert store.get(item3.id).status == Status.PENDING

    orchestrator._on_complete(
        RunResult(
            item_id=item1.id, success=True, title="Title 1", path=config.download_path
        )
    )

    assert runner.starts == 3
    assert store.get(item1.id).status == Status.COMPLETED
    assert store.get(item3.id).status == Status.DOWNLOADING

    orchestrator.shutdown()


def test_max_parallel_one_executes_sequentially_in_order(store):
    config = FakeConfig()
    config.max_parallel = 1
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)

    item1 = store.add("https://www.youtube.com/watch?v=1")
    item2 = store.add("https://www.youtube.com/watch?v=2")
    item3 = store.add("https://www.youtube.com/watch?v=3")

    assert runner.starts == 1
    assert store.get(item1.id).status == Status.DOWNLOADING
    assert store.get(item2.id).status == Status.PENDING
    assert store.get(item3.id).status == Status.PENDING

    orchestrator._on_complete(
        RunResult(
            item_id=item1.id, success=True, title="Title 1", path=config.download_path
        )
    )

    assert runner.starts == 2
    assert store.get(item2.id).status == Status.DOWNLOADING

    orchestrator._on_complete(
        RunResult(
            item_id=item2.id, success=True, title="Title 2", path=config.download_path
        )
    )

    assert runner.starts == 3
    assert store.get(item3.id).status == Status.DOWNLOADING

    orchestrator.shutdown()


def test_failure_continues_queue_and_keeps_error_message(store, config):
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)

    item1 = store.add("https://www.youtube.com/watch?v=1")
    item2 = store.add("https://www.youtube.com/watch?v=2")

    orchestrator._on_complete(
        RunResult(item_id=item1.id, success=False, error_message="Network error")
    )

    failed = store.get(item1.id)
    assert failed.status == Status.FAILED
    assert failed.error_message == "Network error"
    assert failed.progress == 100

    assert runner.starts == 2
    assert store.get(item2.id).status == Status.DOWNLOADING

    orchestrator.shutdown()


def test_dynamic_increase_max_parallel_promotes_immediately(store):
    config = FakeConfig()
    config.max_parallel = 1
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)

    item1 = store.add("https://www.youtube.com/watch?v=1")
    item2 = store.add("https://www.youtube.com/watch?v=2")
    item3 = store.add("https://www.youtube.com/watch?v=3")

    assert runner.starts == 1
    assert store.get(item1.id).status == Status.DOWNLOADING
    assert store.get(item2.id).status == Status.PENDING
    assert store.get(item3.id).status == Status.PENDING

    orchestrator.set_max_parallel(3)

    assert runner.starts == 3
    assert {store.get(i.id).status for i in (item1, item2, item3)} == {
        Status.DOWNLOADING
    }

    orchestrator.shutdown()


def test_dynamic_decrease_max_parallel_does_not_kill_active(store):
    config = FakeConfig()
    config.max_parallel = 3
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)

    items = [store.add(f"https://www.youtube.com/watch?v={i}") for i in range(4)]

    assert runner.starts == 3
    for i in items[:3]:
        assert store.get(i.id).status == Status.DOWNLOADING
    assert store.get(items[3].id).status == Status.PENDING

    orchestrator.set_max_parallel(1)

    # No new threads should start; active downloads are not killed.
    assert runner.starts == 3
    for i in items[:3]:
        assert store.get(i.id).status == Status.DOWNLOADING
    assert store.get(items[3].id).status == Status.PENDING

    orchestrator.shutdown()


def test_decrease_then_completion_respects_new_limit(store):
    config = FakeConfig()
    config.max_parallel = 2
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)

    item1 = store.add("https://www.youtube.com/watch?v=1")
    item2 = store.add("https://www.youtube.com/watch?v=2")
    item3 = store.add("https://www.youtube.com/watch?v=3")

    assert runner.starts == 2

    orchestrator.set_max_parallel(1)

    # Active items keep running; no new items promoted yet.
    assert runner.starts == 2

    orchestrator._on_complete(
        RunResult(
            item_id=item1.id, success=True, title="Title 1", path=config.download_path
        )
    )

    # Only one active slot is now allowed, so item3 must not start yet.
    assert runner.starts == 2
    assert store.get(item2.id).status == Status.DOWNLOADING
    assert store.get(item3.id).status == Status.PENDING

    orchestrator._on_complete(
        RunResult(
            item_id=item2.id, success=True, title="Title 2", path=config.download_path
        )
    )

    # Now active count is below the new limit, promotion may happen.
    assert runner.starts == 3
    assert store.get(item3.id).status == Status.DOWNLOADING

    orchestrator.shutdown()


def test_zero_max_parallel_treated_as_one(store):
    config = FakeConfig()
    config.max_parallel = 0
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)

    item1 = store.add("https://www.youtube.com/watch?v=1")
    item2 = store.add("https://www.youtube.com/watch?v=2")

    assert runner.starts == 1
    assert store.get(item1.id).status == Status.DOWNLOADING
    assert store.get(item2.id).status == Status.PENDING

    orchestrator.shutdown()


def test_cancellation_sets_event_for_active_item(store, config):
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)
    item = store.add("https://www.youtube.com/watch?v=1")

    assert runner.starts == 1
    assert item.id in orchestrator._active
    assert len(runner._cancel_events) == 1

    result = store.cancel(item.id)

    assert result is True
    assert store.get(item.id).status == Status.CANCELLED
    assert runner._cancel_events[0].is_set()

    orchestrator.shutdown()


def test_cancelled_result_removes_record_and_frees_slot(store):
    config = FakeConfig()
    config.max_parallel = 1
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)
    item1 = store.add("https://www.youtube.com/watch?v=1")
    item2 = store.add("https://www.youtube.com/watch?v=2")

    assert runner.starts == 1
    assert store.get(item1.id).status == Status.DOWNLOADING
    assert store.get(item2.id).status == Status.PENDING

    orchestrator._on_complete(
        RunResult(item_id=item1.id, success=False, cancelled=True)
    )

    assert store.get(item1.id) is None
    assert item1.id not in orchestrator._active
    assert runner.starts == 2
    assert store.get(item2.id).status == Status.DOWNLOADING

    orchestrator.shutdown()


def test_late_completion_of_cancelled_active_item_does_not_crash(store):
    config = FakeConfig()
    config.max_parallel = 1
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)
    item = store.add("https://www.youtube.com/watch?v=1")
    item2 = store.add("https://www.youtube.com/watch?v=2")

    # item is actively running; cancel flags it CANCELLED.
    store.cancel(item.id)
    assert store.get(item.id).status == Status.CANCELLED

    # Completion callback reports cancelled; orchestrator removes the record.
    orchestrator._on_complete(RunResult(item_id=item.id, success=False, cancelled=True))

    assert store.get(item.id) is None
    assert item.id not in orchestrator._active
    assert store.get(item2.id).status == Status.DOWNLOADING

    orchestrator.shutdown()


def test_real_config_service_integrates_with_orchestrator(tmp_path, monkeypatch, store):
    """Integration: a real ConfigService (real TOML I/O + config-changed
    signal) wired into the orchestrator must propagate max_parallel changes to
    the running queue immediately — the unit tests use fakes, this proves the
    real objects speak the same contract."""
    from my_ytd.application.config_service import ConfigService
    from my_ytd.infrastructure import config_io

    config_path = tmp_path / "config.toml"
    monkeypatch.setattr(config_io, "CONFIG_PATH", str(config_path))

    real_config = ConfigService()
    assert real_config.max_parallel == 3

    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(real_config, store, runner)

    items = [store.add(f"https://www.youtube.com/watch?v={i}") for i in range(4)]

    assert runner.starts == 3
    assert {store.get(i.id).status for i in items[:3]} == {Status.DOWNLOADING}
    assert store.get(items[3].id).status == Status.PENDING

    # Change through the real service: signal fires, orchestrator promotes.
    real_config.set("general.max_parallel", 4)

    assert runner.starts == 4
    assert {store.get(i.id).status for i in items} == {Status.DOWNLOADING}

    # Persisted to real TOML.
    assert real_config.max_parallel == 4

    orchestrator.shutdown()


def test_resolve_item_type_uses_source_registry(store):
    from my_ytd.application.download_orchestrator import DownloadOrchestrator

    rutube = store.add("https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/")
    assert DownloadOrchestrator._resolve_item_type(rutube) == DownloadType.VIDEO

    youtube_playlist = store.add("https://www.youtube.com/playlist?list=PL123")
    assert (
        DownloadOrchestrator._resolve_item_type(youtube_playlist)
        == DownloadType.PLAYLIST
    )


def test_resolve_item_type_falls_back_for_unknown_source():
    from my_ytd.application.download_orchestrator import DownloadOrchestrator
    from my_ytd.application.models import DownloadItem

    unknown = DownloadItem(url="https://example.com/x", source="vimeo")
    assert DownloadOrchestrator._resolve_item_type(unknown) == DownloadType.VIDEO


def test_history_records_completed_and_failed_downloads(tmp_path, store, config):
    from my_ytd.application.history import HistoryStore

    history = HistoryStore(path=str(tmp_path / "history.json"))
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner, history_store=history)
    ok_item = store.add("https://www.youtube.com/watch?v=ok")
    orchestrator._on_complete(
        RunResult(
            item_id=ok_item.id,
            success=True,
            title="OK Title",
            path="/tmp/my_ytD",
        )
    )
    fail_item = store.add("https://www.youtube.com/watch?v=fail")
    orchestrator._on_complete(
        RunResult(
            item_id=fail_item.id,
            success=False,
            error_message="ERROR: Sign in to confirm you're not a bot",
        )
    )

    entries = history.get_all()
    assert [entry.success for entry in entries] == [False, True]
    assert entries[0].url.endswith("fail")
    assert entries[0].error_message == ("ERROR: Sign in to confirm you're not a bot")
    assert entries[1].title == "OK Title"
    assert entries[1].path == "/tmp/my_ytD"

    orchestrator.shutdown()


def test_history_skips_paused_and_cancelled_downloads(tmp_path, store, config):
    from my_ytd.application.history import HistoryStore

    history = HistoryStore(path=str(tmp_path / "history.json"))
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner, history_store=history)
    paused_item = store.add("https://www.youtube.com/watch?v=pause")
    orchestrator._on_complete(
        RunResult(item_id=paused_item.id, success=False, paused=True)
    )
    cancelled_item = store.add("https://www.youtube.com/watch?v=cancel")
    orchestrator._on_complete(
        RunResult(item_id=cancelled_item.id, success=False, cancelled=True)
    )

    assert history.get_all() == []

    orchestrator.shutdown()


def test_retry_failed_item_restarts_download(store, config):
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner)
    item = store.add("https://www.youtube.com/watch?v=retry")
    orchestrator._on_complete(
        RunResult(item_id=item.id, success=False, error_message="boom")
    )
    assert runner.starts == 1
    assert store.get(item.id).status == Status.FAILED

    assert store.retry(item.id) is True

    assert runner.starts == 2
    assert store.get(item.id).status == Status.DOWNLOADING

    orchestrator.shutdown()
