import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import gi

gi.require_version("Gio", "2.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gio, GLib, Gtk

from my_ytd.application.clipboard_monitor import ClipboardMonitor
from my_ytd.application.config_service import ConfigService
from my_ytd.application.queue_store import QueueStore
from my_ytd.infrastructure import config_io
from my_ytd.presentation.controllers import (
    settings_controller as settings_controller_module,
)
from my_ytd.presentation.controllers.settings_controller import SettingsController
from my_ytd.presentation.views import settings_view
from my_ytd.presentation.views.settings_view import SettingsView

RUTUBE_URL = "https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/"


def _service(tmp_path, monkeypatch, text=None):
    path = tmp_path / "config.toml"
    if text is not None:
        path.write_text(text)
    monkeypatch.setattr(config_io, "CONFIG_PATH", str(path))
    return ConfigService(), path


def test_default_config_enables_both_sources_and_empty_proxy(tmp_path, monkeypatch):
    service, _ = _service(tmp_path, monkeypatch)

    assert service.source_enabled("youtube") is True
    assert service.source_enabled("rutube") is True
    assert service.source_enabled("vk") is True
    assert service.proxy is None


def test_old_config_is_backfilled_with_sources_and_network(tmp_path, monkeypatch):
    old = """
[general]
download_path = "~/Downloads/my_ytD/"
max_parallel = 2

[youtube]
playlists = false
subtitles = false
video_format = "bestvideo+bestaudio/mp4"
quality = "best"
"""
    service, path = _service(tmp_path, monkeypatch, old)

    assert service.source_enabled("rutube") is True
    saved = path.read_text()
    assert "[sources]" in saved
    assert "[network]" in saved


def test_open_folder_command_defaults_empty_and_is_trimmed(tmp_path, monkeypatch):
    service, _ = _service(tmp_path, monkeypatch)
    assert service.open_folder_command == ""

    service.set("general.open_folder_command", "  kitty --directory {path} yazi  ")

    assert service.open_folder_command == "kitty --directory {path} yazi"


def test_open_folder_command_ignores_non_string(tmp_path, monkeypatch):
    service, _ = _service(tmp_path, monkeypatch, "[general]\nopen_folder_command = 5\n")

    assert service.open_folder_command == ""


def test_source_toggle_roundtrips(tmp_path, monkeypatch):
    service, _ = _service(tmp_path, monkeypatch)

    service.set("sources.rutube", False)

    assert service.source_enabled("rutube") is False
    reloaded = ConfigService()
    assert reloaded.source_enabled("rutube") is False


def test_proxy_roundtrips_and_blank_means_env(tmp_path, monkeypatch):
    service, _ = _service(tmp_path, monkeypatch)

    service.set("network.proxy", " http://127.0.0.1:12334 ")
    assert service.proxy == "http://127.0.0.1:12334"

    service.set("network.proxy", "")
    assert service.proxy is None


class _ConfigStub:
    def __init__(self, enabled):
        self._enabled = enabled

    def source_enabled(self, source_id):
        return self._enabled.get(source_id, True)


class _FakeStream:
    def __init__(self, line):
        self._line = line
        self.reads = 0

    def read_line_finish_utf8(self, result):
        return self._line, 0

    def read_line_async(self, io_priority, cancellable, callback):
        self.reads += 1

    def close(self, cancellable):
        pass


def test_clipboard_ignores_disabled_source():
    store = QueueStore()
    monitor = ClipboardMonitor(store, _ConfigStub({"rutube": False}))
    stream = _FakeStream(RUTUBE_URL + "\n")
    monitor._stdout = stream
    monitor._cancellable = Gio.Cancellable()

    monitor._on_line_read(stream, None)

    assert store.get_all() == []
    assert stream.reads == 1
    monitor.stop()


def test_settings_sources_page_writes_config(tmp_path, monkeypatch):
    service, _ = _service(tmp_path, monkeypatch)
    view = SettingsView()
    controller = SettingsController(view, service)

    assert view._youtube_source_switch.get_active() is True
    assert view._rutube_source_switch.get_active() is True
    assert view._vk_source_switch.get_active() is True

    view._rutube_source_switch.set_active(False)
    assert service.get("sources.rutube") is False

    view._vk_source_switch.set_active(False)
    assert service.get("sources.vk") is False

    view._proxy_entry.set_text("http://127.0.0.1:9999")
    view._proxy_entry.emit("activate")
    assert service.proxy == "http://127.0.0.1:9999"
    assert controller is not None


def test_rutube_settings_page_mentions_playlists_and_vk_audio():
    view = SettingsView()
    pages = {page.get_name(): page.get_child() for page in view._sub_stack.get_pages()}

    def rows_text(name):
        # ScrolledWindow оборачивает ListBox в Viewport.
        list_box = pages[name].get_child().get_child()
        texts = []
        child = list_box.get_first_child()
        while child is not None:
            texts.append(f"{child.get_title()}: {child.get_subtitle()}")
            child = child.get_next_sibling()
        return "\n".join(texts)

    assert "Плейлисты (/plst/…)" in rows_text("rutube")
    assert "Скачивать плейлисты" in rows_text("rutube")
    assert "Плейлисты (/playlist/…)" in rows_text("vk")
    assert "Отдельные аудиопотоки" in rows_text("vk")


def test_playlist_limit_defaults_backfills_and_settings_roundtrip(
    tmp_path, monkeypatch
):
    service, path = _service(tmp_path, monkeypatch)
    assert service.playlist_limit == 50
    assert "playlist_limit = 50" in path.read_text()

    view = SettingsView()
    controller = SettingsController(view, service)
    view._playlists_switch.set_active(True)
    assert view._playlist_limit_dropdown.get_sensitive() is True
    assert (
        view._playlist_limit_model.get_string(
            view._playlist_limit_dropdown.get_selected()
        )
        == "50"
    )

    view._playlist_limit_dropdown.set_selected(4)
    assert service.playlist_limit == 0

    view._playlists_switch.set_active(False)
    assert view._playlist_limit_dropdown.get_sensitive() is False
    reloaded = ConfigService()
    assert reloaded.playlist_limit == 0
    assert controller is not None


def test_old_config_gets_default_playlist_limit(tmp_path, monkeypatch):
    old = """
[general]
download_path = "~/Downloads/my_ytD/"
max_parallel = 2

[youtube]
playlists = false
"""
    service, path = _service(tmp_path, monkeypatch, old)
    assert service.playlist_limit == 50
    assert "playlist_limit = 50" in path.read_text()


def test_rutube_quality_defaults_backfills_and_selects_per_source(
    tmp_path, monkeypatch
):
    old = """
[general]
download_path = "~/Downloads/my_ytD/"
max_parallel = 2

[youtube]
quality = "720p"
"""
    service, path = _service(tmp_path, monkeypatch, old)

    assert service.rutube_quality == "1440p"
    assert "[rutube]" in path.read_text()
    assert service.quality_for("rutube") == "1440p"
    assert service.quality_for("youtube") == "720p"


def test_rutube_quality_roundtrips(tmp_path, monkeypatch):
    service, _ = _service(tmp_path, monkeypatch)

    service.set("rutube.quality", "2160p")

    assert service.rutube_quality == "2160p"
    reloaded = ConfigService()
    assert reloaded.quality_for("rutube") == "2160p"


def test_vk_quality_defaults_backfills_and_selects_per_source(tmp_path, monkeypatch):
    old = """
[general]
download_path = "~/Downloads/my_ytD/"
max_parallel = 2

[youtube]
quality = "720p"
"""
    service, path = _service(tmp_path, monkeypatch, old)

    assert service.vk_quality == "1440p"
    saved = path.read_text()
    assert "[vk]" in saved
    assert "vk = true" in saved
    assert service.source_enabled("vk") is True
    assert service.quality_for("vk") == "1440p"
    assert service.quality_for("rutube") == "1440p"
    assert service.quality_for("youtube") == "720p"


def test_vk_quality_roundtrips_through_settings(tmp_path, monkeypatch):
    service, _ = _service(tmp_path, monkeypatch)
    view = SettingsView()
    controller = SettingsController(view, service)

    view._vk_quality_dropdown.set_selected(3)  # "1080p"

    assert service.vk_quality == "1080p"
    reloaded = ConfigService()
    assert reloaded.quality_for("vk") == "1080p"
    assert controller is not None


def test_download_path_empty_or_file_falls_back_to_default(tmp_path, monkeypatch):
    service, _ = _service(tmp_path, monkeypatch)
    default_path = os.path.expanduser("~/Downloads/my_ytD/")
    a_file = tmp_path / "not-a-directory"
    a_file.write_text("x")

    service.set("general.download_path", str(a_file))
    assert service.download_path == default_path

    service.set("general.download_path", "   ")
    assert service.download_path == default_path


def test_settings_controller_applies_browse_path_and_rejects_invalid(
    tmp_path, monkeypatch
):
    service, _ = _service(tmp_path, monkeypatch)
    view = SettingsView()
    controller = SettingsController(view, service)
    target = tmp_path / "downloads"
    target.mkdir()

    controller._apply_download_path(str(target))
    assert view._download_path_entry.get_text() == str(target)
    assert service.get("general.download_path") == str(target)

    # Пустое поле по Enter не затирает конфиг.
    view._download_path_entry.set_text("")
    view._download_path_entry.emit("activate")
    assert service.get("general.download_path") == str(target)
    assert view._download_path_entry.get_text() == service.download_path

    # Путь к существующему файлу не принимается.
    a_file = tmp_path / "file"
    a_file.write_text("x")
    view._download_path_entry.set_text(str(a_file))
    view._download_path_entry.emit("activate")
    assert service.get("general.download_path") == str(target)
    assert view._download_path_entry.get_text() == service.download_path


def test_settings_controller_saves_open_folder_command_on_activate(
    tmp_path, monkeypatch
):
    service, _ = _service(tmp_path, monkeypatch)
    view = SettingsView()
    controller = SettingsController(view, service)

    view._open_folder_command_entry.set_text("  kitty --directory {path} yazi  ")
    view._open_folder_command_entry.emit("activate")

    assert service.open_folder_command == "kitty --directory {path} yazi"
    assert controller is not None


def test_open_folder_hint_follows_os():
    linux_subtitle, linux_placeholder = settings_view.open_folder_command_hints("linux")
    windows_subtitle, windows_placeholder = settings_view.open_folder_command_hints(
        "win32"
    )
    macos_subtitle, macos_placeholder = settings_view.open_folder_command_hints(
        "darwin"
    )

    assert linux_placeholder == "kitty --directory {path} yazi"
    assert "kitty + yazi" in linux_subtitle
    assert windows_placeholder == "explorer {path}"
    assert "explorer" in windows_subtitle
    assert macos_placeholder == "open {path}"
    assert "open" in macos_subtitle


def test_hotkeys_page_follows_os():
    """На Windows вкладка «Горячие клавиши» не должна слать к niri/systemd.

    VM-проверка 01.01.2027: на Windows показывался Linux-текст про
    `~/.config/niri/config.kdl`, `Mod+Shift+O` и `my_ytd.service`.
    """
    windows = settings_view.hotkeys_markup("win32")
    linux = settings_view.hotkeys_markup("linux")

    assert "niri" not in windows
    assert "systemd" not in windows
    assert "Mod+Shift+O" not in windows
    assert "Автозапуск" in windows
    assert "--settings" in windows
    assert "niri" in linux
    assert "Mod+Shift+O" in linux
    assert "my_ytd.service" in linux


def test_open_folder_entry_uses_os_hint(monkeypatch):
    monkeypatch.setattr(
        settings_view.platform_module,
        "current_os",
        lambda platform=None: settings_view.platform_module.WINDOWS,
    )
    view = SettingsView()

    assert view._open_folder_command_entry.get_placeholder_text() == "explorer {path}"


def test_settings_controller_logs_folder_chooser_errors(caplog, tmp_path, monkeypatch):
    service, _ = _service(tmp_path, monkeypatch)
    view = SettingsView()
    controller = SettingsController(view, service)

    class FailingDialog:
        def select_folder_finish(self, _result):
            raise GLib.Error.new_literal(
                Gtk.dialog_error_quark(), "Delegated FileChooser call failed", 0
            )

    with caplog.at_level("WARNING"):
        controller._on_folder_selected(FailingDialog(), None, None)
    assert "folder chooser failed" in caplog.text

    caplog.clear()

    class DismissedDialog:
        def select_folder_finish(self, _result):
            raise GLib.Error.new_literal(
                Gtk.dialog_error_quark(),
                "Dismissed by user",
                Gtk.DialogError.DISMISSED,
            )

    with caplog.at_level("WARNING"):
        controller._on_folder_selected(DismissedDialog(), None, None)
    assert "folder chooser failed" not in caplog.text


def test_settings_controller_browse_button_opens_folder_dialog(tmp_path, monkeypatch):
    service, _ = _service(tmp_path, monkeypatch)
    view = SettingsView()
    controller = SettingsController(view, service)

    created = []

    class FakeFileDialog:
        def __init__(self):
            self.title = None
            self.calls = []
            created.append(self)

        def set_title(self, title):
            self.title = title

        def select_folder(self, parent, cancellable, callback, user_data):
            self.calls.append((parent, cancellable, callback, user_data))

    monkeypatch.setattr(settings_controller_module.Gtk, "FileDialog", FakeFileDialog)
    view._browse_button.emit("clicked")

    assert len(created) == 1
    assert created[0].title == "Выберите папку для сохранения"
    assert created[0].calls[0][0] is view.get_root()
    assert created[0].calls[0][2] == controller._on_folder_selected
