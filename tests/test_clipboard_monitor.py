import gi
import pytest

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

from my_ytd.application.clipboard_monitor import (
    MAX_RESTART_DELAY_SECONDS,
    RESTART_DELAY_SECONDS,
    ClipboardMonitor,
    extract_source_url,
    extract_youtube_url,
)
from my_ytd.application.queue_store import QueueStore


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        ),
        ("https://youtu.be/dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ"),
        ("http://youtube.com/watch?v=abc123", "http://youtube.com/watch?v=abc123"),
        ("http://youtu.be/abc123", "http://youtu.be/abc123"),
        ("https://example.com/video", None),
        ("some random text", None),
        ("", None),
        (
            "check this out https://youtu.be/dQw4w9WgXcQ",
            "https://youtu.be/dQw4w9WgXcQ",
        ),
        (
            "check this out https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        ),
        (
            "https://www.youtube.com/watch?v=first https://youtu.be/second",
            "https://www.youtube.com/watch?v=first",
        ),
        (
            "https://youtube.com/watch?foo=bar",
            None,
        ),
        (
            "https://m.youtube.com/watch?v=abc",
            "https://m.youtube.com/watch?v=abc",
        ),
        (
            "https://youtu.be/abc).",
            "https://youtu.be/abc",
        ),
        (
            "https://youtu.be/abc?t=12",
            "https://youtu.be/abc?t=12",
        ),
        # Clipboard payloads may or may not carry a trailing newline; both
        # must extract. wl-paste --watch streams them line-by-line.
        ("https://youtu.be/abc123\n", "https://youtu.be/abc123"),
        (
            "https://www.youtube.com/watch?v=abc123\n\n",
            "https://www.youtube.com/watch?v=abc123",
        ),
        # Playlist URLs come in two common shapes; both must extract.
        (
            "https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
            "https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
        ),
        (
            "https://youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
            "https://youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
        ),
        (
            "https://www.youtube.com/watch?v=abc123&list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
            "https://www.youtube.com/watch?v=abc123&list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
        ),
        ("https://www.youtube.com/playlist?foo=bar", None),
    ],
)
def test_extract_youtube_url(text, expected):
    assert extract_youtube_url(text) == expected


class _FakeStream:
    """Stands in for Gio.DataInputStream; completion is synchronous here."""

    def __init__(self, line):
        self._line = line
        self.reads = 0
        self.closed = False

    def read_line_finish_utf8(self, result):
        return self._line, 0

    def read_line_async(self, io_priority, cancellable, callback):
        self.reads += 1

    def close(self, cancellable):
        self.closed = True


def _armed(monitor, line):
    """Put the monitor in the state it has while wl-paste is running."""
    stream = _FakeStream(line)
    monitor._stdout = stream
    monitor._cancellable = Gio.Cancellable()
    return stream


# wl-paste is not ours: it dies on OOM, compositor restarts and session
# teardown. The monitor used to `return` on EOF and never read again, so a
# single helper death left the app permanently deaf with no log line at all.


def test_eof_respawns_helper_instead_of_going_silent():
    monitor = ClipboardMonitor(QueueStore())
    stream = _armed(monitor, None)

    monitor._on_line_read(stream, None)

    assert monitor._restart_source != 0, "EOF must schedule a respawn"
    assert stream.reads == 0, "a dead stream cannot be rearmed"
    monitor.stop()


def test_restart_is_logged(caplog):
    monitor = ClipboardMonitor(QueueStore())
    stream = _armed(monitor, None)

    with caplog.at_level("WARNING"):
        monitor._on_line_read(stream, None)

    assert "wl-paste" in caplog.text
    monitor.stop()


def test_successful_line_enqueues_and_rearms():
    store = QueueStore()
    monitor = ClipboardMonitor(store)
    stream = _armed(monitor, "https://youtu.be/abc123\n")

    monitor._on_line_read(stream, None)

    assert [item.url for item in store.get_all()] == ["https://youtu.be/abc123"]
    assert stream.reads == 1, "monitor must keep listening after a hit"
    assert monitor._restart_source == 0
    monitor.stop()


def test_healthy_line_resets_backoff():
    monitor = ClipboardMonitor(QueueStore())
    monitor._restart_delay = MAX_RESTART_DELAY_SECONDS
    stream = _armed(monitor, "https://youtu.be/abc123\n")

    monitor._on_line_read(stream, None)

    assert monitor._restart_delay == RESTART_DELAY_SECONDS
    monitor.stop()


def test_restart_backoff_grows_and_is_capped():
    monitor = ClipboardMonitor(QueueStore())
    _armed(monitor, None)
    delays = []
    monitor.start = lambda: delays.append(monitor._restart_delay)

    for _ in range(8):
        monitor._restart_source = 0
        monitor._restart()

    assert delays == [4, 8, 16, 30, 30, 30, 30, 30]
    assert monitor._restart_delay == MAX_RESTART_DELAY_SECONDS
    monitor.stop()


def test_failed_respawn_is_retried_not_raised():
    monitor = ClipboardMonitor(QueueStore())
    _armed(monitor, None)

    def boom():
        raise RuntimeError("Failed to start wl-paste --watch")

    monitor.start = boom
    monitor._restart()

    assert monitor._restart_source != 0, "a failed respawn must retry later"
    monitor.stop()


def test_stop_cancels_pending_restart():
    monitor = ClipboardMonitor(QueueStore())
    stream = _armed(monitor, None)
    monitor._on_line_read(stream, None)
    assert monitor._restart_source != 0

    monitor.stop()

    assert monitor._restart_source == 0
    assert monitor._cancellable is None


# Binary clipboard payloads (an image, a NUL-laden blob) make GLib fail the
# UTF-8 conversion of the line. Before 2026-11-29 the monitor treated that as a
# dead helper and respawned wl-paste every 30 s forever (192 WARNINGs/day), while
# the clipboard itself was perfectly readable.


def _conversion_error():
    """Produce a real g_convert_error, as read_line_finish_utf8 raises it."""
    ds = Gio.DataInputStream.new(Gio.MemoryInputStream.new_from_data(b"\xff\xfe\n"))
    try:
        ds.read_line_utf8(None)
    except GLib.Error as exc:
        return exc
    raise AssertionError("expected a UTF-8 conversion error")


class _ConversionErrorStream(_FakeStream):
    def __init__(self):
        super().__init__(None)
        self.error = _conversion_error()

    def read_line_finish_utf8(self, result):
        raise self.error


def test_non_utf8_clipboard_payload_is_skipped_not_respawned(caplog):
    monitor = ClipboardMonitor(QueueStore())
    stream = _ConversionErrorStream()
    monitor._restart_delay = MAX_RESTART_DELAY_SECONDS
    monitor._stdout = stream
    monitor._cancellable = Gio.Cancellable()

    with caplog.at_level("WARNING"):
        monitor._on_line_read(stream, None)

    assert monitor._restart_source == 0, "helper is healthy; respawn is wrong"
    assert stream.reads == 1, "monitor must keep reading the same stream"
    assert monitor._restart_delay == RESTART_DELAY_SECONDS
    assert "wl-paste" not in caplog.text
    monitor.stop()


def test_extract_source_url_routes_rutube():
    url = "https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/"
    assert extract_source_url(url) == (url, "rutube")
    assert extract_youtube_url(url) is None


def test_rutube_line_enqueues_with_source():
    store = QueueStore()
    monitor = ClipboardMonitor(store)
    url = "https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/"
    stream = _armed(monitor, url + "\n")

    monitor._on_line_read(stream, None)

    items = store.get_all()
    assert [item.url for item in items] == [url]
    assert items[0].source == "rutube"
    assert stream.reads == 1
    monitor.stop()


def test_extract_source_url_routes_vk():
    url = "https://vkvideo.ru/video-18403220_456239696"
    assert extract_source_url(url) == (url, "vk")
    assert extract_youtube_url(url) is None


def test_vk_line_enqueues_with_source():
    store = QueueStore()
    monitor = ClipboardMonitor(store)
    url = "https://vkvideo.ru/video-18403220_456239696"
    stream = _armed(monitor, url + "\n")

    monitor._on_line_read(stream, None)

    items = store.get_all()
    assert [item.url for item in items] == [url]
    assert items[0].source == "vk"
    assert stream.reads == 1
    monitor.stop()
