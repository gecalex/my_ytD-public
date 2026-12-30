"""Выбор режима для ссылки из буфера: скачать / только аудио / пропустить."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from my_ytd.application.choice import (
    CHOICE_AUDIO,
    CHOICE_SKIP,
    CHOICE_VIDEO,
    apply_choice,
    decode_action_target,
    encode_action_target,
)
from my_ytd.application.clipboard_monitor import ClipboardMonitor
from my_ytd.application.models import DownloadItem, Status
from my_ytd.application.queue_store import QueueStore
from my_ytd.infrastructure.yt_dlp_runner import RunResult, YtDlpRunner

URL = "https://youtu.be/dQw4w9WgXcQ"


class FakeConfigService:
    def __init__(self, auto_download: bool):
        self.clipboard_auto_download = auto_download


def _awaiting(store: QueueStore, url: str = URL) -> DownloadItem:
    return store.add(url, source="youtube", status=Status.AWAITING_CHOICE)


def test_choice_video_moves_to_pending_without_audio():
    store = QueueStore()
    item = _awaiting(store)

    assert apply_choice(store, item.id, CHOICE_VIDEO) is True

    updated = store.get(item.id)
    assert updated.status == Status.PENDING
    assert updated.audio_only is False


def test_choice_audio_moves_to_pending_with_audio_only():
    store = QueueStore()
    item = _awaiting(store)

    assert apply_choice(store, item.id, CHOICE_AUDIO) is True

    updated = store.get(item.id)
    assert updated.status == Status.PENDING
    assert updated.audio_only is True


def test_choice_skip_removes_item():
    store = QueueStore()
    item = _awaiting(store)

    assert apply_choice(store, item.id, CHOICE_SKIP) is True
    assert store.get(item.id) is None


def test_choice_on_item_not_awaiting_is_noop():
    store = QueueStore()
    item = store.add(URL, source="youtube", status=Status.PENDING)

    assert apply_choice(store, item.id, CHOICE_AUDIO) is False
    assert store.get(item.id).status == Status.PENDING
    assert store.get(item.id).audio_only is False


def test_choice_unknown_value_raises():
    store = QueueStore()
    item = _awaiting(store)

    with pytest.raises(ValueError):
        apply_choice(store, item.id, "mp4-4k")


def test_choice_after_video_can_be_asked_again_for_audio():
    """Скачал видео, потом хочу аудио по той же ссылке: новый элемент, снова выбор."""
    store = QueueStore()
    first = _awaiting(store)
    apply_choice(store, first.id, CHOICE_VIDEO)
    store.update(first.id, status=Status.COMPLETED)

    second = _awaiting(store)

    assert second.id != first.id
    assert store.find_awaiting(URL).id == second.id


def test_find_awaiting_ignores_resolved_items():
    store = QueueStore()
    item = _awaiting(store)
    apply_choice(store, item.id, CHOICE_SKIP)

    assert store.find_awaiting(URL) is None


def test_cancel_awaiting_item_removes_it():
    store = QueueStore()
    item = _awaiting(store)

    assert store.cancel(item.id) is True
    assert store.get(item.id) is None


def test_action_target_round_trip():
    target = encode_action_target(CHOICE_AUDIO, "abc-123")

    assert decode_action_target(target) == (CHOICE_AUDIO, "abc-123")
    assert decode_action_target("bogus|abc") is None
    assert decode_action_target("audio|") is None
    assert decode_action_target("audio") is None


def test_monitor_asks_by_default(monkeypatch):
    store = QueueStore()
    monitor = ClipboardMonitor(store, FakeConfigService(auto_download=False))

    monitor._on_url_found(URL, "youtube")

    items = store.get_all()
    assert len(items) == 1
    assert items[0].status == Status.AWAITING_CHOICE


def test_monitor_does_not_duplicate_awaiting_url():
    store = QueueStore()
    monitor = ClipboardMonitor(store, FakeConfigService(auto_download=False))

    monitor._on_url_found(URL, "youtube")
    monitor._on_url_found(URL, "youtube")

    assert len(store.get_all()) == 1


def test_monitor_auto_download_starts_immediately():
    store = QueueStore()
    monitor = ClipboardMonitor(store, FakeConfigService(auto_download=True))

    monitor._on_url_found(URL, "youtube")

    assert store.get_all()[0].status == Status.PENDING


def test_monitor_without_config_asks():
    store = QueueStore()
    monitor = ClipboardMonitor(store)

    monitor._on_url_found(URL, "youtube")

    assert store.get_all()[0].status == Status.AWAITING_CHOICE


class _AudioConfig:
    download_path = "/tmp/my_ytD"
    max_parallel = 1
    playlists_enabled = False
    subtitles_enabled = False
    video_format = "bestvideo+bestaudio/mp4"
    quality = "best"
    audio_mode = False
    audio_format = "mp3"
    audio_bitrate = "192k"
    proxy = ""


def test_audio_only_item_gets_audio_args_without_global_audio_mode(monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    item = DownloadItem(url=URL, source="youtube", audio_only=True)

    args = YtDlpRunner.build_args(item, _AudioConfig())

    assert "-x" in args
    assert args[args.index("--audio-format") + 1] == "mp3"


def test_video_item_keeps_video_args_when_audio_mode_off(monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    item = DownloadItem(url=URL, source="youtube", audio_only=False)

    args = YtDlpRunner.build_args(item, _AudioConfig())

    assert "-x" not in args


class _CompletingRunner:
    def __init__(self):
        self.starts = 0

    def run_in_thread(self, item, config, on_complete, **_kwargs):
        self.starts += 1
        on_complete(RunResult(item_id=item.id, success=True))


class _OneSlotConfig:
    max_parallel = 1
    download_path = "/tmp/my_ytD"
    audio_mode = False

    def connect(self, _signal, _handler):
        return 1

    def disconnect(self, _handler_id):
        pass


def test_choice_starts_download_without_other_events():
    """Выбор режима переводит элемент в PENDING и сразу запускает загрузку."""
    from my_ytd.application.download_orchestrator import DownloadOrchestrator

    store = QueueStore()
    runner = _CompletingRunner()
    orchestrator = DownloadOrchestrator(_OneSlotConfig(), store, runner)
    item = _awaiting(store)

    assert runner.starts == 0
    apply_choice(store, item.id, CHOICE_AUDIO)

    assert runner.starts == 1
    orchestrator.shutdown()
