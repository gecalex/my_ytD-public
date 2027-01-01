import os
import socket
import sys
import threading
import time
from typing import Callable, Optional

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from gi.repository import GLib

from my_ytd.application.download_orchestrator import DownloadOrchestrator
from my_ytd.application.models import DownloadItem, Status
from my_ytd.application.queue_store import QueueStore
from my_ytd.infrastructure.disk_monitor import DiskMonitor
from my_ytd.infrastructure.network_monitor import NetworkMonitor
from my_ytd.infrastructure.notifications import NotificationService
from my_ytd.infrastructure.yt_dlp_runner import RunResult, YtDlpRunner


def _pump_glib():
    """Run pending GLib idle callbacks (e.g. deferred signal emission)."""
    ctx = GLib.MainContext.default()
    while ctx.iteration(False):
        pass


class FakeConfig:
    download_path = "/tmp/my_ytD"
    max_parallel = 2
    playlists_enabled = False
    subtitles_enabled = False
    video_format = "bestvideo+bestaudio/mp4"
    quality = "best"
    audio_mode = False
    audio_format = "mp3"
    audio_bitrate = "192k"
    min_free_space_mb = 100
    connectivity_probe_interval_seconds = 30

    def get(self, key_path, default=None):
        if key_path == "notifications.on_download_paused":
            return True
        if key_path == "notifications.on_download_resumed":
            return True
        if key_path == "notifications.on_low_disk_space":
            return True
        if key_path.startswith("notifications."):
            return True
        return default

    def set(self, key_path, value):
        if key_path == "general.max_parallel":
            self.max_parallel = value

    def connect(self, _signal: str, _handler) -> int:
        return 1

    def disconnect(self, _handler_id: int) -> None:
        pass


class FakeConfigLowSpace(FakeConfig):
    min_free_space_mb = 100_000_000

    def get(self, key_path, default=None):
        return True if key_path.startswith("notifications.") else default


class FakeConfigNoSpace(FakeConfig):
    min_free_space_mb = 0


class CountingRunner(YtDlpRunner):
    def __init__(self, complete_immediately: bool = True, pause_after: int = 0):
        self.starts = 0
        self.pause_checks: list[bool] = []
        self._complete_immediately = complete_immediately
        self._pause_after = pause_after
        self.last_item: Optional[DownloadItem] = None
        self.last_should_pause: Optional[Callable[[], bool]] = None
        self.last_cancel_event = None

    def run_in_thread(
        self,
        item: DownloadItem,
        config,
        on_progress: Callable[[int], None],
        on_title: Callable[[str], None],
        on_complete: Callable[[RunResult], None],
        should_pause: Optional[Callable[[], bool]] = None,
        cancel_event=None,
    ) -> None:
        self.starts += 1
        self.last_item = item
        self.last_should_pause = should_pause
        self.last_cancel_event = cancel_event
        if self._complete_immediately:
            paused = False
            if should_pause is not None and self._pause_after > 0:
                for _ in range(self._pause_after):
                    self.pause_checks.append(should_pause())
                    if self.pause_checks[-1]:
                        paused = True
                        break
            if paused:
                on_complete(
                    RunResult(
                        item_id=item.id,
                        success=False,
                        paused=True,
                        title=item.title,
                        path=config.download_path,
                        error_message="Paused: network connectivity lost",
                    )
                )
            else:
                on_complete(
                    RunResult(
                        item_id=item.id,
                        success=True,
                        title="Fake Title",
                        path=config.download_path,
                    )
                )


class FakeDiskMonitor:
    def __init__(self, has_space: bool = True):
        self._has_space = has_space
        self.calls = 0

    def has_enough_space(self, path=None) -> bool:
        self.calls += 1
        return self._has_space


class FakeNetworkMonitor:
    def __init__(self, online: bool = True):
        self._online = online
        self._handlers: list[Callable[[bool], None]] = []
        self.connect_calls = 0
        self._reach: dict[str, bool] = {}

    @property
    def online(self) -> bool:
        return self._online

    def reachable(self, url: str) -> bool:
        return self._reach.get(url, self._online)

    def set_reachable(self, url: str, reachable: bool) -> None:
        self._reach[url] = reachable
        for handler in self._handlers:
            if handler is not None:
                handler(self, self._online)

    def connect(self, signal: str, handler: Callable) -> int:
        if signal == "connectivity-changed":
            self.connect_calls += 1
            self._handlers.append(handler)
        return len(self._handlers)

    def disconnect(self, handler_id: int) -> None:
        if 0 < handler_id <= len(self._handlers):
            self._handlers[handler_id - 1] = None

    def set_online(self, online: bool) -> None:
        self._online = online
        for handler in self._handlers:
            if handler is not None:
                handler(self, online)


@pytest.fixture
def store():
    return QueueStore()


@pytest.fixture
def config():
    return FakeConfig()


@pytest.fixture
def low_space_config():
    return FakeConfigLowSpace()


@pytest.fixture
def fake_app():
    class App:
        def __init__(self):
            self.notifications: list[tuple[str, str, str]] = []

        def send_notification(self, notification_id: str, notification) -> None:
            title = getattr(notification, "my_ytd_title", "")
            body = getattr(notification, "my_ytd_body", "")
            self.notifications.append((notification_id, title, body))

    return App()


def test_disk_monitor_free_space(tmp_path):
    monitor = DiskMonitor(FakeConfig())
    free_mb = monitor.free_space(str(tmp_path))
    assert free_mb > 0
    assert monitor.has_enough_space(str(tmp_path))


def test_disk_monitor_free_space_falls_back_for_missing_path(tmp_path):
    """Regression: download path may not exist yet (fresh setup); free_space
    must fall back to the nearest existing ancestor instead of raising."""
    monitor = DiskMonitor(FakeConfig())
    missing = tmp_path / "not" / "created" / "yet"
    free_mb = monitor.free_space(str(missing))
    assert free_mb > 0


def test_disk_monitor_blocks_when_low_space(store, low_space_config, tmp_path):
    # Point the download path at a real directory so disk_usage works
    # deterministically regardless of the host machine state.
    low_space_config.download_path = str(tmp_path)
    monitor = DiskMonitor(low_space_config)
    runner = CountingRunner()
    orchestrator = DownloadOrchestrator(
        low_space_config, store, runner, disk_monitor=monitor
    )
    item = store.add("https://www.youtube.com/watch?v=dQw4w9WgXcQ")

    assert runner.starts == 0
    assert store.get(item.id).status == Status.PENDING

    orchestrator.shutdown()


def test_disk_monitor_allows_when_enough_space(store, config, tmp_path):
    no_space_config = FakeConfigNoSpace()
    no_space_config.download_path = str(tmp_path)
    monitor = DiskMonitor(no_space_config)
    runner = CountingRunner()
    orchestrator = DownloadOrchestrator(
        no_space_config, store, runner, disk_monitor=monitor
    )
    item = store.add("https://www.youtube.com/watch?v=dQw4w9WgXcQ")

    assert runner.starts == 1
    assert store.get(item.id).status == Status.COMPLETED

    orchestrator.shutdown()


def test_network_pause_active_downloads(store, config):
    net = FakeNetworkMonitor(online=True)
    runner = CountingRunner(complete_immediately=False, pause_after=1)
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)
    item = store.add("https://www.youtube.com/watch?v=dQw4w9WgXcQ")

    assert store.get(item.id).status == Status.DOWNLOADING

    net.set_online(False)
    # CountingRunner simulates runner observing should_pause() and exiting.
    orchestrator._on_complete(
        RunResult(
            item_id=item.id,
            success=False,
            paused=True,
            error_message="Paused: network connectivity lost",
        )
    )
    assert store.get(item.id).status == Status.PAUSED

    orchestrator.shutdown()


def test_network_resumes_paused_downloads(store, config):
    net = FakeNetworkMonitor(online=False)
    runner = CountingRunner(complete_immediately=True)
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)
    item = store.add("https://www.youtube.com/watch?v=dQw4w9WgXcQ")

    # Initially offline: no downloads start.
    assert runner.starts == 0
    assert store.get(item.id).status == Status.PENDING

    net.set_online(True)
    # _pump is triggered by the signal, completing immediately.
    assert runner.starts == 1
    assert store.get(item.id).status == Status.COMPLETED

    orchestrator.shutdown()


def test_network_pause_prevents_new_starts(store, config):
    net = FakeNetworkMonitor(online=False)
    runner = CountingRunner()
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)
    item = store.add("https://www.youtube.com/watch?v=dQw4w9WgXcQ")

    assert runner.starts == 0
    assert store.get(item.id).status == Status.PENDING

    orchestrator.shutdown()


def test_pending_item_reports_waiting_for_network(store, config):
    net = FakeNetworkMonitor(online=False)
    runner = CountingRunner()
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)
    item = store.add("https://www.youtube.com/watch?v=dQw4w9WgXcQ")

    assert runner.starts == 0
    assert store.get(item.id).status == Status.PENDING
    assert store.get(item.id).error_message == "Ждёт сеть"

    net.set_online(True)
    assert store.get(item.id).status == Status.COMPLETED
    assert store.get(item.id).error_message is None

    orchestrator.shutdown()


def test_pending_item_reports_unreachable_source(store, config):
    net = FakeNetworkMonitor(online=True)
    net.set_reachable("https://rutube.ru/", False)
    runner = CountingRunner()
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)
    item = store.add(
        "https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/",
        source="rutube",
    )

    assert runner.starts == 0
    assert store.get(item.id).status == Status.PENDING
    assert store.get(item.id).error_message == "Ждёт сеть: Rutube недоступен"

    net.set_reachable("https://rutube.ru/", True)
    assert store.get(item.id).status == Status.COMPLETED
    assert store.get(item.id).error_message is None

    orchestrator.shutdown()


def test_should_pause_callable_passed_to_runner(store, config):
    net = FakeNetworkMonitor(online=True)
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)
    store.add("https://www.youtube.com/watch?v=dQw4w9WgXcQ")

    assert runner.last_should_pause is not None
    assert runner.last_should_pause() is False

    # Полная потеря сети ставит загрузку на паузу, независимо от источника.
    net.set_online(False)
    assert runner.last_should_pause() is True

    orchestrator.shutdown()


def test_should_pause_direct_source_when_offline(store, config):
    net = FakeNetworkMonitor(online=True)
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)
    store.add(
        "https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/",
        source="rutube",
    )

    assert runner.last_should_pause() is False
    net.set_online(False)
    assert runner.last_should_pause() is True

    orchestrator.shutdown()


def test_pause_notification_emitted(store, fake_app):
    config = FakeConfig()
    service = NotificationService(fake_app, config, store)
    item = store.add("https://www.youtube.com/watch?v=pause", title="Pause Me")
    store.update(
        item.id,
        status=Status.PAUSED,
        error_message="Paused: network connectivity lost",
    )

    assert any(
        nid == f"my_ytd-pause-{item.id}"
        and body == "Нет интернета, загрузка продолжится при восстановлении соединения"
        for nid, _, body in fake_app.notifications
    )

    service.shutdown()


def test_resume_notification_emitted(store, fake_app):
    config = FakeConfig()
    service = NotificationService(fake_app, config, store)
    item = store.add("https://www.youtube.com/watch?v=resume", title="Resume Me")
    store.update(
        item.id,
        status=Status.PAUSED,
        error_message="Paused: network connectivity lost",
    )
    store.update(item.id, status=Status.DOWNLOADING)

    assert any(
        nid == f"my_ytd-resume-{item.id}" and title == "Загрузка возобновлена"
        for nid, title, _ in fake_app.notifications
    )

    service.shutdown()


def test_low_disk_space_notification_emitted(store, fake_app):
    config = FakeConfigLowSpace()
    monitor = FakeDiskMonitor(has_space=False)
    runner = CountingRunner()
    service = NotificationService(fake_app, config, store)
    orchestrator = DownloadOrchestrator(config, store, runner, disk_monitor=monitor)
    store.add("https://www.youtube.com/watch?v=no-space")

    assert any(
        "Недостаточно места на диске" in body for _, _, body in fake_app.notifications
    )

    service.shutdown()
    orchestrator.shutdown()


def test_network_monitor_signal_emits_when_state_changes():
    monitor = NetworkMonitor(probe_interval_seconds=1, online_initial=True)
    received = []

    def handler(_monitor, online):
        received.append(online)

    handler_id = monitor.connect("connectivity-changed", handler)

    # Force an offline state change through the internal probe result.
    original_probe = monitor._probe
    try:
        monitor._probe = lambda: False
        monitor._run_probe()
        _pump_glib()
        assert received == [False]
        monitor._probe = lambda: True
        monitor._run_probe()
        _pump_glib()
        assert received == [False, True]
    finally:
        monitor._probe = original_probe
        monitor.disconnect(handler_id)
        monitor.shutdown()


def test_network_monitor_probe_failure_treated_as_offline():
    monitor = NetworkMonitor(probe_interval_seconds=3600, online_initial=True)
    monitor._probe = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
    monitor._run_probe()
    assert monitor.online is False
    monitor.shutdown()


def test_proxy_from_env_socks(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "socks5://127.0.0.1:2080")
    assert NetworkMonitor._proxy_from_env() == "socks5://127.0.0.1:2080"


def test_proxy_from_env_http(monkeypatch):
    monkeypatch.setenv("ALL_PROXY", "http://proxy.local:3128")
    assert NetworkMonitor._proxy_from_env() == "http://proxy.local:3128"


def test_proxy_from_env_absent(monkeypatch):
    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    monkeypatch.delenv("ALL_PROXY", raising=False)
    monkeypatch.delenv("https_proxy", raising=False)
    monkeypatch.delenv("all_proxy", raising=False)
    assert NetworkMonitor._proxy_from_env() is None


def test_probe_uses_curl_directly_even_with_proxy_env(monkeypatch):
    import my_ytd.infrastructure.network_monitor as nm

    monkeypatch.setenv("HTTPS_PROXY", "socks5://127.0.0.1:2080")
    monkeypatch.setattr(
        "my_ytd.infrastructure.network_monitor.NetworkMonitor._find_curl",
        lambda self: "/fake/curl",
    )
    calls = {}

    class FakeResult:
        returncode = 0
        stdout = "204\n"
        stderr = ""

    def fake_run(args, **kwargs):
        calls["args"] = args
        return FakeResult()

    monkeypatch.setattr(nm.subprocess, "run", fake_run)

    monitor = NetworkMonitor(probe_interval_seconds=3600)
    assert monitor._probe() is True
    args = calls["args"]
    assert args[:4] == ["/fake/curl", "-4", "--noproxy", "*"]
    assert "socks5://127.0.0.1:2080" not in args
    monitor.shutdown()


def test_probe_curl_outputs_to_os_devnull(monkeypatch):
    """Windows: /dev/null там не существует, curl-проба падала всегда.

    VM-проверка 01.01.2027: проба сети через curl на Windows возвращала
    rc!=0 (файл вывода не открывался), и каждый цикл тратился на фолбэк в
    urllib. Вывод должен идти в os.devnull («NUL» на Windows), ответ — в UTF-8.
    """
    import my_ytd.infrastructure.network_monitor as nm

    monkeypatch.setattr(
        "my_ytd.infrastructure.network_monitor.NetworkMonitor._find_curl",
        lambda self: "/fake/curl",
    )
    monkeypatch.setattr(nm.os, "devnull", "NUL")
    calls = {}

    class FakeResult:
        returncode = 0
        stdout = "204\n"
        stderr = ""

    def fake_run(args, **kwargs):
        calls["args"] = args
        calls["kwargs"] = kwargs
        return FakeResult()

    monkeypatch.setattr(nm.subprocess, "run", fake_run)

    monitor = NetworkMonitor(probe_interval_seconds=3600)
    assert monitor._probe() is True
    args = calls["args"]
    assert args[args.index("--output") + 1] == "NUL"
    assert "/dev/null" not in args
    assert calls["kwargs"]["encoding"] == "utf-8"
    monitor.shutdown()


def test_probe_curl_http_error_reported_offline(monkeypatch):
    import my_ytd.infrastructure.network_monitor as nm

    monkeypatch.setenv("HTTPS_PROXY", "socks5://127.0.0.1:2080")
    monkeypatch.setattr(
        "my_ytd.infrastructure.network_monitor.NetworkMonitor._find_curl",
        lambda self: "/fake/curl",
    )

    class FakeResult:
        returncode = 0
        stdout = "403\n"
        stderr = ""

    monkeypatch.setattr(nm.subprocess, "run", lambda *a, **k: FakeResult())
    # Второй адрес тоже через curl: иначе urllib пойдёт в настоящую сеть.
    monkeypatch.setattr(
        nm.NetworkMonitor, "_probe_with_urllib", lambda self, url: False
    )

    monitor = NetworkMonitor(probe_interval_seconds=3600)
    assert monitor._probe() is False
    monitor.shutdown()


def test_probe_uses_urllib_when_no_proxy(monkeypatch):
    import my_ytd.infrastructure.network_monitor as nm

    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    monkeypatch.delenv("ALL_PROXY", raising=False)
    monkeypatch.delenv("https_proxy", raising=False)
    monkeypatch.delenv("all_proxy", raising=False)
    called = {"n": 0}

    class FakeResp:
        status = 204

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class FakeOpener:
        def open(self, request, timeout=10):
            called["n"] += 1
            return FakeResp()

    monkeypatch.setattr(nm.urllib.request, "build_opener", lambda *args: FakeOpener())
    monkeypatch.setattr(nm.NetworkMonitor, "_find_curl", lambda self: None)

    monitor = NetworkMonitor(probe_interval_seconds=3600)
    assert monitor._probe() is True
    assert called["n"] >= 1
    monitor.shutdown()


def test_download_orchestrator_shutdown_disconnects_network_handler(store, config):
    net = FakeNetworkMonitor(online=True)
    runner = CountingRunner()
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)
    assert net.connect_calls == 1
    orchestrator.shutdown()
    # After shutdown, connectivity changes should not crash.
    net.set_online(False)


RUTUBE_URL = "https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/"


def _closed_port() -> int:
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    port = srv.getsockname()[1]
    srv.close()
    return port


def test_rutube_starts_even_when_youtube_proxy_is_dead(store, config, monkeypatch):
    """Мёртвый прокси не должен глобально блокировать очередь: YouTube стартует
    и падает с понятным сообщением, Rutube качается напрямую."""
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{_closed_port()}")
    net = FakeNetworkMonitor(online=True)
    runner = CountingRunner()
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)

    store.add("https://youtu.be/abc")
    rutube = store.add(RUTUBE_URL)

    assert runner.starts == 2
    assert runner.last_item.url == rutube.url
    assert store.get(rutube.id).status == Status.COMPLETED
    orchestrator.shutdown()


def test_rutube_is_blocked_when_direct_internet_is_offline(store, config):
    net = FakeNetworkMonitor(online=False)
    runner = CountingRunner()
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)

    item = store.add(RUTUBE_URL)

    assert runner.starts == 0
    assert store.get(item.id).status == Status.PENDING
    orchestrator.shutdown()


def test_youtube_waits_until_its_target_is_reachable(store, config):
    """Сеть в целом есть, YouTube недоступен: элемент ждёт в очереди и стартует
    сам, как только цель источника ответила (без перезапуска приложения)."""
    from my_ytd.application.sources import YOUTUBE as YT

    net = FakeNetworkMonitor(online=True)
    net.set_reachable(YT.probe_url, False)
    runner = CountingRunner()
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)

    item = store.add("https://youtu.be/abc")
    assert runner.starts == 0
    assert store.get(item.id).status == Status.PENDING

    net.set_reachable(YT.probe_url, True)

    assert runner.starts == 1
    assert store.get(item.id).status == Status.COMPLETED
    orchestrator.shutdown()


def test_rutube_not_blocked_by_youtube_unreachable(store, config):
    """Недоступность YouTube не блокирует Rutube."""
    from my_ytd.application.sources import YOUTUBE as YT

    net = FakeNetworkMonitor(online=True)
    net.set_reachable(YT.probe_url, False)
    runner = CountingRunner()
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)

    item = store.add("https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/")

    assert runner.starts == 1
    assert store.get(item.id).status == Status.COMPLETED
    orchestrator.shutdown()


def test_probe_falls_back_to_second_url(monkeypatch):
    """google может быть заблокирован провайдером, а Rutube доступен — проба
    не должна объявлять сеть недоступной по одному адресу."""
    import my_ytd.infrastructure.network_monitor as nm

    monkeypatch.setattr(nm.NetworkMonitor, "_find_curl", lambda self: "/fake/curl")
    monkeypatch.setattr(
        nm.NetworkMonitor, "_probe_with_urllib", lambda self, url: False
    )
    seen: list[str] = []

    class FakeResult:
        def __init__(self, returncode: int, stdout: str):
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = ""

    def fake_run(args, **_kwargs):
        url = args[-1]
        seen.append(url)
        if "rutube" in url:
            return FakeResult(0, "200\n")
        return FakeResult(7, "000\n")

    monkeypatch.setattr(nm.subprocess, "run", fake_run)

    monitor = NetworkMonitor(probe_interval_seconds=3600)
    try:
        assert monitor._probe() is True
        assert "https://rutube.ru/" in seen
    finally:
        monitor.shutdown()


def test_low_disk_empty_queue_does_not_notify_or_schedule(store, config, fake_app):
    monitor = FakeDiskMonitor(has_space=False)
    service = NotificationService(fake_app, config, store)
    orchestrator = DownloadOrchestrator(
        config, store, CountingRunner(), disk_monitor=monitor
    )

    assert fake_app.notifications == []
    assert orchestrator._disk_retry_source == 0

    orchestrator.shutdown()
    service.shutdown()


def test_low_disk_blocks_without_fake_queue_item_and_retries(store, config):
    monitor = FakeDiskMonitor(has_space=False)
    runner = CountingRunner()
    orchestrator = DownloadOrchestrator(config, store, runner, disk_monitor=monitor)
    item = store.add("https://www.youtube.com/watch?v=space")

    assert runner.starts == 0
    assert store.get("__low_disk_space__") is None
    assert [entry.id for entry in store.get_all()] == [item.id]
    pending = store.get(item.id)
    assert pending.status == Status.PENDING
    assert pending.error_message == "Ждёт место на диске"

    # Место освободилось — таймер перепроверки сам запускает очередь.
    source_id = orchestrator._disk_retry_source
    assert source_id
    GLib.source_remove(source_id)
    orchestrator._disk_retry_source = 0
    monitor._has_space = True
    orchestrator._on_disk_retry()

    assert runner.starts == 1
    assert store.get(item.id).status == Status.COMPLETED
    orchestrator.shutdown()


def test_paused_worker_keeps_slot_so_reconnect_does_not_duplicate(store, config):
    net = FakeNetworkMonitor(online=True)
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)
    item = store.add("https://www.youtube.com/watch?v=race")

    assert runner.starts == 1
    net.set_online(False)
    assert store.get(item.id).status == Status.PAUSED
    assert item.id in orchestrator._active

    # Сеть вернулась, но старый воркер ещё не завершился: второй запуск не нужен.
    net.set_online(True)
    assert runner.starts == 1
    assert store.get(item.id).status == Status.PAUSED

    # Старый воркер завершился с paused — только теперь слот свободен.
    orchestrator._on_complete(
        RunResult(
            item_id=item.id,
            success=False,
            paused=True,
            error_message="Paused: network connectivity lost",
        )
    )
    assert runner.starts == 2
    assert store.get(item.id).status == Status.DOWNLOADING
    assert item.id in orchestrator._active
    orchestrator.shutdown()


def test_cancel_paused_item_signals_live_worker_to_stop(store, config):
    net = FakeNetworkMonitor(online=True)
    runner = CountingRunner(complete_immediately=False)
    orchestrator = DownloadOrchestrator(config, store, runner, network_monitor=net)
    item = store.add("https://www.youtube.com/watch?v=cancel-paused")

    net.set_online(False)
    assert store.get(item.id).status == Status.PAUSED
    assert runner.last_cancel_event is not None
    assert not runner.last_cancel_event.is_set()

    assert store.cancel(item.id) is True
    assert store.get(item.id) is None
    assert runner.last_cancel_event.is_set()
    assert runner.starts == 1

    orchestrator._on_complete(RunResult(item_id=item.id, success=False, cancelled=True))
    assert runner.starts == 1
    orchestrator.shutdown()


def test_network_probe_timer_does_not_block_main_thread():
    monitor = NetworkMonitor(probe_interval_seconds=3600, online_initial=True)
    started = threading.Event()
    release = threading.Event()

    def slow_probe():
        started.set()
        release.wait(2)
        return False

    monitor._probe = slow_probe
    try:
        before = time.monotonic()
        monitor._on_probe_timer()
        elapsed = time.monotonic() - before
        assert elapsed < 0.5
        assert started.wait(1)
        release.set()

        deadline = time.monotonic() + 2
        while monitor.online and time.monotonic() < deadline:
            _pump_glib()
            time.sleep(0.01)
        assert monitor.online is False
    finally:
        release.set()
        monitor.shutdown()


def test_urllib_probe_treats_redirect_loop_as_reachable(monkeypatch):
    import urllib.error

    monitor = NetworkMonitor(probe_interval_seconds=3600)
    seen_requests = []

    class _LoopOpener:
        def open(self, request, timeout=None):
            seen_requests.append(request)
            raise urllib.error.HTTPError(request.full_url, 302, "Found", {}, None)

    monkeypatch.setattr(
        "urllib.request.build_opener", lambda *_args, **_kwargs: _LoopOpener()
    )
    try:
        assert monitor._probe_with_urllib("https://vkvideo.ru/") is True
        assert seen_requests[0].get_method() == "GET"
    finally:
        monitor.shutdown()
