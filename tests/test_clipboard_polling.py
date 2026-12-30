import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")

from gi.repository import GLib

from my_ytd.application import clipboard_monitor as clipboard_module
from my_ytd.application.clipboard_monitor import ClipboardMonitor
from my_ytd.application.queue_store import QueueStore
from my_ytd.infrastructure.platform import ClipboardBackend

XCLIP = ClipboardBackend("poll", ("xclip", "-selection", "clipboard", "-o"))
RUTUBE_URL = "https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/"


class _FakeRun:
    """Подменяет subprocess.run: отдаёт заранее заданные ответы по очереди."""

    def __init__(self, outputs=None):
        self.calls: list[tuple[list[str], dict]] = []
        self._outputs = list(outputs or [])

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        item = self._outputs.pop(0) if self._outputs else _completed(b"")
        if isinstance(item, BaseException):
            raise item
        return item


def _completed(stdout: bytes, returncode: int = 0):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=b"")


def _monitor(backend=XCLIP):
    return ClipboardMonitor(QueueStore(), None, backend=backend)


def test_polling_uses_backend_command_and_timeout(monkeypatch):
    fake = _FakeRun([_completed(b"https://youtu.be/abc123\n")])
    monkeypatch.setattr(clipboard_module.subprocess, "run", fake)
    monitor = _monitor()

    assert monitor._poll() is True

    argv, kwargs = fake.calls[0]
    assert argv == ["xclip", "-selection", "clipboard", "-o"]
    assert kwargs["timeout"] == clipboard_module.POLL_TIMEOUT_SECONDS


def test_first_poll_is_baseline_and_does_not_enqueue(monkeypatch):
    fake = _FakeRun([_completed(b"https://youtu.be/abc123\n")])
    monkeypatch.setattr(clipboard_module.subprocess, "run", fake)
    monitor = _monitor()

    assert monitor._poll() is True

    assert monitor._queue_store.get_all() == []
    assert monitor._poll_primed is True
    assert monitor._last_poll_text == "https://youtu.be/abc123\n"


def test_new_copy_enqueues_once_and_duplicate_is_ignored(monkeypatch):
    fake = _FakeRun(
        [
            _completed(b""),
            _completed(b"https://youtu.be/abc123\n"),
            _completed(b"https://youtu.be/abc123\n"),
            _completed(b"https://youtu.be/abc123\n"),
            _completed(b"https://youtu.be/abc123\n"),
            _completed(RUTUBE_URL.encode() + b"\n"),
        ]
    )
    monkeypatch.setattr(clipboard_module.subprocess, "run", fake)
    monitor = _monitor()

    for _ in range(5):
        assert monitor._poll() is True
    assert [item.url for item in monitor._queue_store.get_all()] == [
        "https://youtu.be/abc123"
    ]

    assert monitor._poll() is True
    items = monitor._queue_store.get_all()
    assert [item.url for item in items] == ["https://youtu.be/abc123", RUTUBE_URL]
    assert items[1].source == "rutube"


def test_clear_clipboard_is_a_change_but_not_a_url(monkeypatch):
    fake = _FakeRun(
        [
            _completed(b"https://youtu.be/abc123\n"),
            _completed(b""),
            _completed(b""),
            _completed(b"https://youtu.be/abc123\n"),
        ]
    )
    monkeypatch.setattr(clipboard_module.subprocess, "run", fake)
    monitor = _monitor()

    for _ in range(4):
        monitor._poll()

    assert [item.url for item in monitor._queue_store.get_all()] == [
        "https://youtu.be/abc123"
    ]


def test_nonzero_exit_is_ignored_and_does_not_prime(monkeypatch):
    fake = _FakeRun(
        [
            _completed(b"", returncode=1),
            _completed(b"https://youtu.be/abc123\n"),
            _completed(b"https://youtu.be/abc123\n"),
            _completed(b"https://youtu.be/overlay\n"),
        ]
    )
    monkeypatch.setattr(clipboard_module.subprocess, "run", fake)
    monitor = _monitor()

    monitor._poll()  # пустой буфер: xclip вернул 1
    assert monitor._poll_primed is False
    monitor._poll()  # первый успешный ответ — baseline
    assert monitor._poll_primed is True
    for _ in range(2):
        monitor._poll()

    assert [item.url for item in monitor._queue_store.get_all()] == [
        "https://youtu.be/overlay"
    ]


def test_read_error_is_logged_and_ignored(monkeypatch, caplog):
    fake = _FakeRun([OSError("xclip missing")])
    monkeypatch.setattr(clipboard_module.subprocess, "run", fake)
    monitor = _monitor()

    with caplog.at_level("DEBUG"):
        assert monitor._poll() is True

    assert monitor._queue_store.get_all() == []
    assert "ошибка чтения xclip" in caplog.text


def test_multiline_clipboard_processes_each_line(monkeypatch):
    fake = _FakeRun(
        [
            _completed(b""),
            _completed(
                b"\xd1\x81\xd0\xbc\xd0\xbe\xd1\x82\xd1\x80\xd0\xb8\nhttps://youtu.be/abc123\n"
            ),
        ]
    )
    monkeypatch.setattr(clipboard_module.subprocess, "run", fake)
    monitor = _monitor()

    monitor._poll()
    monitor._poll()

    assert [item.url for item in monitor._queue_store.get_all()] == [
        "https://youtu.be/abc123"
    ]


def test_start_polling_sets_timer_and_stop_removes_it(monkeypatch):
    added = []
    removed = []

    def fake_timeout(interval, callback):
        added.append((interval, callback))
        return 42

    monkeypatch.setattr(clipboard_module.GLib, "timeout_add", fake_timeout)
    monkeypatch.setattr(
        clipboard_module.GLib, "source_remove", lambda source: removed.append(source)
    )
    monitor = _monitor()

    monitor.start()
    assert added[0][0] == clipboard_module.POLL_INTERVAL_MS
    assert monitor._poll_source == 42

    monitor.stop()
    assert removed == [42]
    assert monitor._poll_source == 0


def test_start_without_backend_logs_and_does_not_raise(caplog):
    monitor = ClipboardMonitor(QueueStore(), None, backend=None)

    with caplog.at_level("WARNING"):
        monitor.start()

    assert "Мониторинг буфера обмена недоступен" in caplog.text
    monitor.stop()


def test_unknown_backend_is_logged(caplog):
    monitor = _monitor(ClipboardBackend("telepathy"))

    with caplog.at_level("WARNING"):
        monitor.start()

    assert "Неизвестный backend" in caplog.text
    monitor.stop()


def test_default_backend_stays_wayland_for_direct_construction():
    monitor = ClipboardMonitor(QueueStore())

    assert monitor._backend == ClipboardBackend("wayland")


def test_source_disabled_by_config_is_not_enqueued(monkeypatch):
    class _Config:
        def source_enabled(self, source_id):
            return source_id != "youtube"

    fake = _FakeRun([_completed(b""), _completed(b"https://youtu.be/abc123\n")])
    monkeypatch.setattr(clipboard_module.subprocess, "run", fake)
    monitor = ClipboardMonitor(QueueStore(), _Config(), backend=XCLIP)

    monitor._poll()
    monitor._poll()

    assert monitor._queue_store.get_all() == []


def test_stop_is_idempotent_without_timers():
    monitor = _monitor()

    monitor.stop()
    monitor.stop()

    assert monitor._poll_source == 0
    assert monitor._restart_source == 0
    assert monitor._poll_primed is False
    assert monitor._last_poll_text is None


def test_poll_returns_remove_for_non_poll_backend(monkeypatch):
    monitor = _monitor(ClipboardBackend("wayland"))

    assert monitor._poll() == GLib.SOURCE_REMOVE
