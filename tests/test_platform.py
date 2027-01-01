import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from my_ytd.infrastructure import config_io, history_io, platform_paths
from my_ytd.infrastructure import platform as platform_module


def test_current_os_maps_nix_platform_names():
    assert platform_module.current_os("linux") == platform_module.LINUX
    assert platform_module.current_os("linux2") == platform_module.LINUX
    assert platform_module.current_os("freebsd14") == platform_module.LINUX
    assert platform_module.current_os("darwin") == platform_module.MACOS
    assert platform_module.current_os("win32") == platform_module.WINDOWS


def test_current_os_defaults_to_sys_platform(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert platform_module.current_os() == platform_module.MACOS


def test_no_window_kwargs_hides_child_console_only_on_windows():
    assert platform_module.no_window_kwargs("win32") == {
        "creationflags": platform_module.CREATE_NO_WINDOW
    }
    assert platform_module.no_window_kwargs("linux") == {}
    assert platform_module.no_window_kwargs("darwin") == {}


def test_linux_config_dir_is_xdg_like_before(monkeypatch):
    monkeypatch.setenv("HOME", "/home/tester")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)

    config_dir = os.path.join("/home/tester", ".config", "my_ytd")
    assert platform_paths.config_dir(platform="linux") == config_dir
    assert platform_paths.config_path(platform="linux") == os.path.join(
        config_dir, "config.toml"
    )
    assert platform_paths.history_path(platform="linux") == os.path.join(
        config_dir, "history.json"
    )


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="XDG-пути — POSIX-семантика: ntpath.isabs('/tmp/...') в Python 3.13+ = False",
)
def test_linux_honors_absolute_xdg_config_home(monkeypatch):
    monkeypatch.setenv("HOME", "/home/tester")
    monkeypatch.setenv("XDG_CONFIG_HOME", "/tmp/xdg-config")

    assert platform_paths.config_dir(platform="linux") == os.path.join(
        "/tmp/xdg-config", "my_ytd"
    )


def test_linux_ignores_relative_xdg_config_home():
    env = {"HOME": "/home/tester", "XDG_CONFIG_HOME": "relative/config"}

    assert platform_paths.config_dir(platform="linux", environ=env) == os.path.join(
        "/home/tester", ".config", "my_ytd"
    )


def test_windows_config_dir_uses_appdata():
    env = {"APPDATA": "/appdata/roaming", "USERPROFILE": "/users/tester"}

    assert platform_paths.config_dir(platform="win32", environ=env) == os.path.join(
        "/appdata/roaming", "my_ytd"
    )


def test_windows_config_dir_falls_back_to_profile_appdata():
    env = {"USERPROFILE": "/users/tester"}

    assert platform_paths.config_dir(platform="win32", environ=env) == os.path.join(
        "/users/tester", "AppData", "Roaming", "my_ytd"
    )


def test_macos_config_dir_uses_application_support():
    env = {"HOME": "/Users/tester"}

    assert platform_paths.config_dir(platform="darwin", environ=env) == os.path.join(
        "/Users/tester", "Library", "Application Support", "my_ytd"
    )


def test_module_constants_still_point_to_the_same_config_dir():
    # Старый код и тесты импортируют CONFIG_DIR/CONFIG_PATH/HISTORY_PATH как
    # константы; они должны остаться согласованными после переезда в platform_paths.
    assert config_io.CONFIG_DIR == platform_paths.config_dir()
    assert config_io.CONFIG_PATH == os.path.join(config_io.CONFIG_DIR, "config.toml")
    assert os.path.dirname(history_io.HISTORY_PATH) == config_io.CONFIG_DIR
    assert os.path.basename(history_io.HISTORY_PATH) == "history.json"


def test_default_download_path_is_unchanged():
    assert platform_paths.default_download_path() == "~/Downloads/my_ytD/"
    assert config_io.DEFAULT_CONFIG["general"]["download_path"] == "~/Downloads/my_ytD/"


def test_log_path_lives_in_config_dir_on_each_os():
    assert platform_paths.log_path(
        platform="linux", environ={"HOME": "/home/tester"}
    ) == os.path.join("/home/tester", ".config", "my_ytd", "my_ytd.log")
    assert platform_paths.log_path(
        platform="win32", environ={"APPDATA": "/appdata/roaming"}
    ) == os.path.join("/appdata/roaming", "my_ytd", "my_ytd.log")
    assert platform_paths.log_path(
        platform="darwin", environ={"HOME": "/Users/tester"}
    ) == os.path.join(
        "/Users/tester", "Library", "Application Support", "my_ytd", "my_ytd.log"
    )


def _which(mapping):
    return lambda name: mapping.get(name)


def test_select_clipboard_wayland_prefers_wl_paste():
    backend = platform_module.select_clipboard_backend(
        environ={"WAYLAND_DISPLAY": "wayland-0"},
        which=_which({"wl-paste": "/usr/bin/wl-paste", "xclip": "/usr/bin/xclip"}),
        platform="linux",
    )

    assert backend == platform_module.ClipboardBackend("wayland")


def test_select_clipboard_wayland_from_session_type():
    backend = platform_module.select_clipboard_backend(
        environ={"XDG_SESSION_TYPE": "wayland"},
        which=_which({"wl-paste": "/usr/bin/wl-paste"}),
        platform="linux",
    )

    assert backend is not None
    assert backend.kind == "wayland"


def test_select_clipboard_x11_uses_xclip():
    backend = platform_module.select_clipboard_backend(
        environ={"DISPLAY": ":0"},
        which=_which({"xclip": "/usr/bin/xclip"}),
        platform="linux",
    )

    assert backend == platform_module.ClipboardBackend(
        "poll", ("xclip", "-selection", "clipboard", "-o")
    )


def test_select_clipboard_x11_falls_back_to_xsel():
    backend = platform_module.select_clipboard_backend(
        environ={"DISPLAY": ":0"},
        which=_which({"xsel": "/usr/bin/xsel"}),
        platform="linux",
    )

    assert backend == platform_module.ClipboardBackend(
        "poll", ("xsel", "--clipboard", "--output")
    )


def test_select_clipboard_xwayland_uses_x11_when_wl_paste_missing():
    backend = platform_module.select_clipboard_backend(
        environ={"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"},
        which=_which({"xclip": "/usr/bin/xclip"}),
        platform="linux",
    )

    assert backend is not None
    assert backend.kind == "poll"
    assert backend.command[0] == "xclip"


def test_select_clipboard_none_without_display_environment():
    backend = platform_module.select_clipboard_backend(
        environ={},
        which=_which({"wl-paste": "/usr/bin/wl-paste", "xclip": "/usr/bin/xclip"}),
        platform="linux",
    )

    assert backend is None


def test_select_clipboard_linux_without_helpers_is_none():
    backend = platform_module.select_clipboard_backend(
        environ={"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"},
        which=_which({}),
        platform="linux",
    )

    assert backend is None


def test_select_clipboard_macos_polling():
    backend = platform_module.select_clipboard_backend(
        environ={}, which=_which({"pbpaste": "/usr/bin/pbpaste"}), platform="darwin"
    )

    assert backend == platform_module.ClipboardBackend("poll", ("pbpaste",))
    assert (
        platform_module.select_clipboard_backend(
            environ={}, which=_which({}), platform="darwin"
        )
        is None
    )


def test_select_clipboard_windows_prefers_win32_api(monkeypatch):
    monkeypatch.setattr(platform_module, "_win32_clipboard_available", lambda: True)
    backend = platform_module.select_clipboard_backend(
        environ={},
        which=_which(
            {"powershell": r"C:\Windows\powershell.exe", "pwsh": "/usr/bin/pwsh"}
        ),
        platform="win32",
    )

    assert backend == platform_module.ClipboardBackend("win32")


def test_select_clipboard_windows_powershell_fallback(monkeypatch):
    # Если Win32 API недоступен (нет ctypes.windll), остаётся прежний путь
    # через PowerShell/pwsh.
    monkeypatch.setattr(platform_module, "_win32_clipboard_available", lambda: False)
    backend = platform_module.select_clipboard_backend(
        environ={},
        which=_which({"powershell": r"C:\Windows\powershell.exe"}),
        platform="win32",
    )

    assert backend is not None
    assert backend.kind == "poll"
    assert backend.command == (
        "powershell",
        "-NoProfile",
        "-Command",
        "Get-Clipboard -Raw",
    )
    pwsh = platform_module.select_clipboard_backend(
        environ={}, which=_which({"pwsh": "/usr/bin/pwsh"}), platform="win32"
    )
    assert pwsh is not None and pwsh.command[0] == "pwsh"
    assert (
        platform_module.select_clipboard_backend(
            environ={}, which=_which({}), platform="win32"
        )
        is None
    )


def test_select_clipboard_windows_win32_does_not_need_external_tools(monkeypatch):
    monkeypatch.setattr(platform_module, "_win32_clipboard_available", lambda: True)
    backend = platform_module.select_clipboard_backend(
        environ={}, which=_which({}), platform="win32"
    )

    assert backend == platform_module.ClipboardBackend("win32")


def test_notifications_supported_on_linux_and_windows():
    assert platform_module.notifications_supported("linux") is True
    assert platform_module.notifications_supported("win32") is True
    assert platform_module.notifications_supported("darwin") is False


def test_win32_clipboard_api_detection_follows_ctypes_windll(monkeypatch):
    monkeypatch.setattr(platform_module, "ctypes", SimpleNamespace())
    assert platform_module._win32_clipboard_available() is False
    assert platform_module._win32_clipboard_api() is None

    monkeypatch.setattr(platform_module, "ctypes", SimpleNamespace(windll=object()))
    assert platform_module._win32_clipboard_available() is True


class _FakeClipboardApi:
    """Фейковый Win32 API буфера: пишет вызовы и отдаёт заданные результаты."""

    def __init__(
        self,
        text="https://youtu.be/win32",
        *,
        open_ok=True,
        handle=0x1234,
        pointer=0x5678,
        read_error=None,
    ):
        self.text = text
        self.open_ok = open_ok
        self.handle = handle
        self.pointer = pointer
        self.read_error = read_error
        self.calls = []

    def open_clipboard(self):
        self.calls.append(("open",))
        return self.open_ok

    def get_clipboard_data(self, fmt):
        self.calls.append(("get", fmt))
        return self.handle

    def global_lock(self, handle):
        self.calls.append(("lock", handle))
        return self.pointer

    def global_unlock(self, handle):
        self.calls.append(("unlock", handle))

    def close_clipboard(self):
        self.calls.append(("close",))

    def wstring_at(self, pointer):
        self.calls.append(("wstring", pointer))
        if self.read_error is not None:
            raise self.read_error
        return self.text


def test_read_windows_clipboard_reads_unicode_text_and_releases():
    api = _FakeClipboardApi()

    assert platform_module.read_windows_clipboard(api) == "https://youtu.be/win32"
    assert api.calls == [
        ("open",),
        ("get", platform_module.CF_UNICODETEXT),
        ("lock", 0x1234),
        ("wstring", 0x5678),
        ("unlock", 0x1234),
        ("close",),
    ]


def test_read_windows_clipboard_none_when_open_fails():
    api = _FakeClipboardApi(open_ok=False)

    assert platform_module.read_windows_clipboard(api) is None
    assert api.calls == [("open",)]


def test_read_windows_clipboard_none_for_empty_buffer():
    api = _FakeClipboardApi(handle=0)

    assert platform_module.read_windows_clipboard(api) is None
    assert api.calls == [("open",), ("get", platform_module.CF_UNICODETEXT), ("close",)]


def test_read_windows_clipboard_none_when_lock_fails():
    api = _FakeClipboardApi(pointer=0)

    assert platform_module.read_windows_clipboard(api) is None
    assert api.calls == [
        ("open",),
        ("get", platform_module.CF_UNICODETEXT),
        ("lock", 0x1234),
        ("close",),
    ]


def test_read_windows_clipboard_error_releases_handles(caplog):
    api = _FakeClipboardApi(read_error=OSError("boom"))

    with caplog.at_level("DEBUG"):
        assert platform_module.read_windows_clipboard(api) is None

    assert api.calls[-2:] == [("unlock", 0x1234), ("close",)]
    assert "Win32 clipboard read failed" in caplog.text


def test_read_windows_clipboard_none_without_win32(monkeypatch):
    monkeypatch.setattr(platform_module, "_win32_clipboard_api", lambda: None)

    assert platform_module.read_windows_clipboard() is None
