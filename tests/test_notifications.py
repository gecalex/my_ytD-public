import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import gi

gi.require_version("Gio", "2.0")

from gi.repository import Gio

from my_ytd.application.models import DownloadType, Status
from my_ytd.application.queue_store import QueueStore
from my_ytd.infrastructure import notifications as notifications_module
from my_ytd.infrastructure.notifications import NotificationService


class FakeConfig:
    def __init__(self, **overrides):
        self._notifications = {
            "on_url_detected": True,
            "on_download_start": True,
            "on_download_complete": True,
            "on_download_error": True,
        }
        self._notifications.update(overrides)

    def get(self, key_path, default=None):
        if not key_path.startswith("notifications."):
            return default
        toggle = key_path.split(".", 1)[1]
        return self._notifications.get(toggle, default)


class FakeApplication:
    def __init__(self):
        self.notifications: list[tuple[str, str, str]] = []
        self.notification_objects: list = []

    def send_notification(self, notification_id: str, notification) -> None:
        title = getattr(notification, "my_ytd_title", "")
        body = getattr(notification, "my_ytd_body", "")
        self.notifications.append((notification_id, title, body))
        self.notification_objects.append(notification)


@pytest.fixture
def store():
    return QueueStore()


@pytest.fixture
def app():
    return FakeApplication()


def make_service(app, store, **overrides):
    config = FakeConfig(**overrides)
    return NotificationService(app, config, store)


def test_detection_notification(store, app):
    service = make_service(app, store)
    item = store.add("https://www.youtube.com/watch?v=dQw4w9WgXcQ", title="Rick Astley")

    assert len(app.notifications) == 1
    nid, title, body = app.notifications[0]
    assert nid == f"my_ytd-detect-{item.id}"
    assert title == "Обнаружена ссылка"
    assert body == "Начинаю загрузку: Rick Astley"

    service.shutdown()


def test_detection_notification_disabled(store, app):
    service = make_service(app, store, on_url_detected=False)
    store.add("https://www.youtube.com/watch?v=dQw4w9WgXcQ", title="Rick Astley")

    assert app.notifications == []

    service.shutdown()


def test_detection_fallback_to_url(store, app):
    service = make_service(app, store)
    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    store.add(url)

    assert len(app.notifications) == 1
    assert app.notifications[0][2] == f"Начинаю загрузку: {url}"

    service.shutdown()


def test_start_notification(store, app):
    service = make_service(app, store)
    item = store.add("https://www.youtube.com/watch?v=start", title="Start Me")
    store.update(item.id, status=Status.DOWNLOADING)

    assert len(app.notifications) == 2
    nid, title, body = app.notifications[1]
    assert nid == f"my_ytd-start-{item.id}"
    assert title == "Загрузка началась"
    assert body == "Начинаю загрузку: Start Me"

    service.shutdown()


def test_start_notification_disabled(store, app):
    service = make_service(app, store, on_download_start=False)
    item = store.add("https://www.youtube.com/watch?v=start", title="Start Me")
    store.update(item.id, status=Status.DOWNLOADING)

    # only detection notification is present
    assert len(app.notifications) == 1
    assert app.notifications[0][1] == "Обнаружена ссылка"

    service.shutdown()


def test_completion_notification(store, app):
    service = make_service(app, store)
    item = store.add("https://www.youtube.com/watch?v=done", title="Done Me")
    store.update(item.id, status=Status.DOWNLOADING)
    store.update(item.id, status=Status.COMPLETED)

    assert len(app.notifications) == 3
    nid, title, body = app.notifications[2]
    assert nid == f"my_ytd-done-{item.id}"
    assert title == "Загрузка завершена"
    assert body == "Готово: Done Me"

    service.shutdown()


def test_completion_notification_disabled(store, app):
    service = make_service(app, store, on_download_complete=False)
    item = store.add("https://www.youtube.com/watch?v=done", title="Done Me")
    store.update(item.id, status=Status.DOWNLOADING)
    store.update(item.id, status=Status.COMPLETED)

    # only detection and start notifications are present
    assert len(app.notifications) == 2

    service.shutdown()


def test_failure_notification(store, app):
    service = make_service(app, store)
    item = store.add("https://www.youtube.com/watch?v=fail", title="Fail Me")
    store.update(item.id, status=Status.DOWNLOADING)
    store.update(item.id, status=Status.FAILED, error_message="network unreachable")

    assert len(app.notifications) == 3
    nid, title, body = app.notifications[2]
    assert nid == f"my_ytd-error-{item.id}"
    assert title == "Ошибка загрузки"
    assert body == "Ошибка: Fail Me — network unreachable"

    service.shutdown()


def test_failure_notification_disabled(store, app):
    service = make_service(app, store, on_download_error=False)
    item = store.add("https://www.youtube.com/watch?v=fail", title="Fail Me")
    store.update(item.id, status=Status.DOWNLOADING)
    store.update(item.id, status=Status.FAILED, error_message="oops")

    # detection and start only
    assert len(app.notifications) == 2

    service.shutdown()


def test_failure_reason_snipped(store, app):
    service = make_service(app, store)
    item = store.add("https://www.youtube.com/watch?v=fail", title="Fail Me")
    store.update(item.id, status=Status.DOWNLOADING)
    long_reason = "x" * 300
    store.update(item.id, status=Status.FAILED, error_message=long_reason)

    body = app.notifications[2][2]
    assert body.startswith("Ошибка: Fail Me —")
    assert body.endswith("…")
    assert len(body.split(" — ", 1)[1]) == 200

    service.shutdown()


def test_playlist_completion_notification(store, app):
    service = make_service(app, store)
    item = store.add("https://www.youtube.com/playlist?list=PL123", title="My Playlist")
    store.update(item.id, type=DownloadType.PLAYLIST)
    store.update(item.id, status=Status.DOWNLOADING)
    store.update(item.id, status=Status.COMPLETED)

    assert len(app.notifications) == 3
    assert app.notifications[2][2] == "Готово: My Playlist"

    service.shutdown()


def test_no_notification_without_app(store, app):
    service = make_service(None, store)
    store.add("https://www.youtube.com/watch?v=lonely", title="No App")

    assert app.notifications == []

    service.shutdown()


def test_all_notifications_disabled(store, app):
    service = make_service(
        app,
        store,
        on_url_detected=False,
        on_download_start=False,
        on_download_complete=False,
        on_download_error=False,
    )
    item = store.add("https://www.youtube.com/watch?v=quiet", title="Silent")
    store.update(item.id, status=Status.DOWNLOADING)
    store.update(item.id, status=Status.FAILED, error_message="boom")

    assert app.notifications == []

    service.shutdown()


def test_low_disk_space_notification_respects_toggle(store, app):
    service = make_service(app, store)
    store.emit("low-disk-space")

    assert any(
        nid == "my_ytd-low-disk" and "Недостаточно места на диске" in body
        for nid, _title, body in app.notifications
    )
    service.shutdown()

    before = len(app.notifications)
    muted = make_service(app, store, on_low_disk_space=False)
    store.emit("low-disk-space")
    assert len(app.notifications) == before
    muted.shutdown()


def test_retry_after_failure_notifies_start_and_finish_again(store, app):
    service = make_service(app, store)
    item = store.add("https://www.youtube.com/watch?v=retry", title="Retry Me")
    store.update(item.id, status=Status.DOWNLOADING)
    store.update(item.id, status=Status.FAILED, error_message="boom")
    before_retry = len(app.notifications)

    store.update(item.id, status=Status.PENDING, error_message=None, progress=0)
    store.update(item.id, status=Status.DOWNLOADING)
    store.update(item.id, status=Status.COMPLETED)

    after = app.notifications[before_retry:]
    assert any(nid == f"my_ytd-start-{item.id}" for nid, _title, _body in after)
    assert any(nid == f"my_ytd-done-{item.id}" for nid, _title, _body in after)

    service.shutdown()


class _FailingApplication(FakeApplication):
    def send_notification(self, notification_id: str, notification) -> None:
        raise RuntimeError("notification backend exploded")


def test_send_failure_is_logged_not_raised(store, caplog):
    app = _FailingApplication()
    service = make_service(app, store)

    with caplog.at_level("WARNING"):
        item = store.add("https://www.youtube.com/watch?v=boom", title="Boom")
        store.update(item.id, status=Status.DOWNLOADING)

    assert "failed to send notification" in caplog.text
    assert app.notifications == []
    service.shutdown()


def test_macos_platform_skips_sending(store, app, caplog, monkeypatch):
    monkeypatch.setattr(
        notifications_module.platform_module,
        "notifications_supported",
        lambda platform=None: False,
    )
    monkeypatch.setattr(
        notifications_module.platform_module,
        "current_os",
        lambda platform=None: notifications_module.platform_module.MACOS,
    )
    service = make_service(app, store)

    with caplog.at_level("DEBUG"):
        store.add("https://www.youtube.com/watch?v=mac", title="macOS")

    assert app.notifications == []
    assert "notifications are not supported" in caplog.text
    service.shutdown()


def test_windows_sends_gio_notification_without_dbus(store, app, monkeypatch):
    monkeypatch.setattr(
        notifications_module.platform_module,
        "current_os",
        lambda platform=None: notifications_module.platform_module.WINDOWS,
    )
    dbus_checks = []
    monkeypatch.setattr(
        notifications_module,
        "session_bus_available",
        lambda: dbus_checks.append(1) or False,
    )
    service = make_service(app, store)
    item = store.add("https://www.youtube.com/watch?v=win", title="Windows")

    assert app.notifications == [
        (
            f"my_ytd-detect-{item.id}",
            "Обнаружена ссылка",
            "Начинаю загрузку: Windows",
        )
    ]
    # На Windows D-Bus не нужен: уведомление уходит через Win32-бэкенд GLib.
    assert dbus_checks == []
    service.shutdown()


def test_windows_real_gio_app_delivers_without_session_bus(
    store, tmp_path, monkeypatch
):
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(
        notifications_module.platform_module,
        "current_os",
        lambda platform=None: notifications_module.platform_module.WINDOWS,
    )
    app = _RealGioApplication()
    service = make_service(app, store)
    item = store.add("https://www.youtube.com/watch?v=winbus", title="Win Bus")

    assert f"my_ytd-detect-{item.id}" in app.notifications
    assert notifications_module.session_bus_available() is False
    service.shutdown()


def test_windows_choice_notification_drops_buttons_and_adds_hint(
    store, app, monkeypatch
):
    monkeypatch.setattr(
        notifications_module.platform_module,
        "current_os",
        lambda platform=None: notifications_module.platform_module.WINDOWS,
    )
    service = make_service(app, store)
    item = store.add(
        "https://www.youtube.com/watch?v=choice",
        title="Choice Me",
        status=Status.AWAITING_CHOICE,
    )

    assert len(app.notifications) == 1
    nid, title, body = app.notifications[0]
    assert nid == f"my_ytd-choice-{item.id}"
    assert title == "Ссылка из буфера"
    assert body == "Choice Me\nВыбери действие в окне my_ytD"
    assert app.notification_objects[0].my_ytd_buttons == ()
    service.shutdown()


def test_linux_choice_notification_keeps_buttons(store, app):
    service = make_service(app, store)
    item = store.add(
        "https://www.youtube.com/watch?v=choicelinux",
        title="Choice Linux",
        status=Status.AWAITING_CHOICE,
    )

    nid, _title, body = app.notifications[0]
    assert nid == f"my_ytd-choice-{item.id}"
    assert body == "Choice Linux"
    assert len(app.notification_objects[0].my_ytd_buttons) == 3
    service.shutdown()


class _RealGioApplication(Gio.Application):
    def __init__(self):
        super().__init__(application_id="com.my_ytd.test_bus")
        self.notifications: list[str] = []

    def send_notification(self, notification_id: str, notification) -> None:
        self.notifications.append(notification_id)


def test_gio_app_without_session_bus_skips_delivery(
    store, caplog, tmp_path, monkeypatch
):
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    app = _RealGioApplication()
    service = make_service(app, store)

    with caplog.at_level("DEBUG"):
        store.add("https://www.youtube.com/watch?v=busless", title="Busless")

    assert app.notifications == []
    assert "no D-Bus session bus" in caplog.text

    (tmp_path / "bus").write_text("")
    item = store.add("https://www.youtube.com/watch?v=hasbus", title="Has Bus")
    assert f"my_ytd-detect-{item.id}" in app.notifications
    assert notifications_module.session_bus_available() is True
    service.shutdown()


def test_session_bus_available_prefers_env(monkeypatch):
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/nonexistent")
    assert notifications_module.session_bus_available() is True

    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/tmp/definitely-missing-dir")
    assert notifications_module.session_bus_available() is False
