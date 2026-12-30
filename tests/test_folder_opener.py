import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from my_ytd.infrastructure import folder_opener


def _which(mapping):
    return lambda name: mapping.get(name)


def test_auto_prefers_yazi_in_kitty(monkeypatch):
    monkeypatch.setattr(
        folder_opener.shutil,
        "which",
        _which({"yazi": "/usr/bin/yazi", "kitty": "/usr/bin/kitty"}),
    )

    argv = folder_opener.build_open_folder_argv("/data/videos", platform="linux")

    assert argv == ["/usr/bin/kitty", "--directory", "/data/videos", "/usr/bin/yazi"]


def test_auto_falls_back_to_xdg_open(monkeypatch):
    monkeypatch.setattr(
        folder_opener.shutil,
        "which",
        _which({"xdg-open": "/usr/bin/xdg-open"}),
    )

    argv = folder_opener.build_open_folder_argv("/data/videos", platform="linux")

    assert argv == ["/usr/bin/xdg-open", "/data/videos"]


def test_auto_returns_none_when_nothing_found(monkeypatch):
    monkeypatch.setattr(folder_opener.shutil, "which", _which({}))

    assert (
        folder_opener.build_open_folder_argv("/data/videos", platform="linux") is None
    )


def test_custom_command_substitutes_placeholder():
    argv = folder_opener.build_open_folder_argv(
        "/data/videos", "kitty --directory {path} yazi"
    )

    assert argv == ["kitty", "--directory", "/data/videos", "yazi"]


def test_custom_command_appends_path_without_placeholder():
    argv = folder_opener.build_open_folder_argv("/data/videos", "/usr/local/bin/open")

    assert argv == ["/usr/local/bin/open", "/data/videos"]


def test_custom_command_expands_tilde(monkeypatch):
    monkeypatch.setenv("HOME", "/home/tester")
    # ntpath.expanduser на Windows смотрит на USERPROFILE, а не на HOME.
    monkeypatch.setenv("USERPROFILE", "/home/tester")
    expected = os.path.expanduser("~/Downloads")
    assert expected.endswith("Downloads")
    assert "/home/tester" in expected

    argv = folder_opener.build_open_folder_argv("~/Downloads", "yazi {path}")

    assert argv == ["yazi", expected]


def test_open_folder_spawns_detached_process(tmp_path, monkeypatch):
    monkeypatch.setattr(
        folder_opener.shutil,
        "which",
        _which({"yazi": "/usr/bin/yazi", "kitty": "/usr/bin/kitty"}),
    )
    created = []

    class _FakeProcess:
        def wait(self):
            return 0

    def fake_popen(argv, **kwargs):
        created.append((argv, kwargs))
        return _FakeProcess()

    monkeypatch.setattr(folder_opener.subprocess, "Popen", fake_popen)

    assert folder_opener.open_folder(str(tmp_path), platform="linux") is True
    argv, kwargs = created[0]
    assert argv == [
        "/usr/bin/kitty",
        "--directory",
        str(tmp_path),
        "/usr/bin/yazi",
    ]
    assert kwargs["start_new_session"] is True


def test_open_folder_missing_dir_does_not_spawn(tmp_path, monkeypatch):
    spawned = []
    monkeypatch.setattr(
        folder_opener.subprocess,
        "Popen",
        lambda *args, **kwargs: spawned.append(args),
    )

    assert folder_opener.open_folder(str(tmp_path / "nope")) is False
    assert spawned == []


def test_open_folder_spawn_failure_is_logged_not_raised(tmp_path, monkeypatch):
    monkeypatch.setattr(
        folder_opener.shutil,
        "which",
        _which({"yazi": "/usr/bin/yazi", "kitty": "/usr/bin/kitty"}),
    )

    def failing_popen(argv, **kwargs):
        raise OSError("no such executable")

    monkeypatch.setattr(folder_opener.subprocess, "Popen", failing_popen)

    assert folder_opener.open_folder(str(tmp_path), platform="linux") is False


def test_malformed_custom_command_is_logged_not_raised(tmp_path):
    assert folder_opener.open_folder(str(tmp_path), 'kitty "unclosed') is False


def test_auto_windows_uses_explorer(monkeypatch):
    monkeypatch.setattr(folder_opener.shutil, "which", _which({}))

    argv = folder_opener.build_open_folder_argv("/data/videos", platform="win32")

    assert argv == ["explorer", "/data/videos"]


def test_auto_windows_finds_explorer_in_path(monkeypatch):
    monkeypatch.setattr(
        folder_opener.shutil,
        "which",
        _which({"explorer": "C:/Windows/explorer.exe"}),
    )

    argv = folder_opener.build_open_folder_argv("/data/videos", platform="win32")

    assert argv == ["C:/Windows/explorer.exe", "/data/videos"]


def test_auto_macos_uses_open(monkeypatch):
    monkeypatch.setattr(folder_opener.shutil, "which", _which({}))

    argv = folder_opener.build_open_folder_argv("/data/videos", platform="darwin")

    assert argv == ["open", "/data/videos"]


def test_auto_macos_finds_open_in_path(monkeypatch):
    monkeypatch.setattr(
        folder_opener.shutil, "which", _which({"open": "/usr/bin/open"})
    )

    argv = folder_opener.build_open_folder_argv("/data/videos", platform="darwin")

    assert argv == ["/usr/bin/open", "/data/videos"]


def test_custom_command_wins_on_windows():
    argv = folder_opener.build_open_folder_argv(
        "/data/videos", "explorer /select,{path}", platform="win32"
    )

    assert argv == ["explorer", "/select,/data/videos"]


def test_open_folder_windows_does_not_pass_posix_only_session_flag(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(folder_opener.shutil, "which", _which({}))
    created = []

    class _FakeProcess:
        def wait(self):
            return 0

    def fake_popen(argv, **kwargs):
        created.append((argv, kwargs))
        return _FakeProcess()

    monkeypatch.setattr(folder_opener.subprocess, "Popen", fake_popen)

    assert folder_opener.open_folder(str(tmp_path), platform="win32") is True
    argv, kwargs = created[0]
    assert argv == ["explorer", str(tmp_path)]
    assert "start_new_session" not in kwargs
    assert kwargs["stdout"] is folder_opener.subprocess.DEVNULL


def test_open_folder_macos_spawns_detached_open(tmp_path, monkeypatch):
    monkeypatch.setattr(folder_opener.shutil, "which", _which({}))
    created = []

    class _FakeProcess:
        def wait(self):
            return 0

    monkeypatch.setattr(
        folder_opener.subprocess,
        "Popen",
        lambda argv, **kwargs: created.append((argv, kwargs)) or _FakeProcess(),
    )

    assert folder_opener.open_folder(str(tmp_path), platform="darwin") is True
    argv, kwargs = created[0]
    assert argv == ["open", str(tmp_path)]
    assert kwargs["start_new_session"] is True


def test_linux_auto_prefers_kitty_yazi_even_with_explorer_present(monkeypatch):
    monkeypatch.setattr(
        folder_opener.shutil,
        "which",
        _which({"yazi": "/usr/bin/yazi", "kitty": "/usr/bin/kitty", "explorer": "x"}),
    )

    argv = folder_opener.build_open_folder_argv("/data/videos", platform="linux")

    assert argv == ["/usr/bin/kitty", "--directory", "/data/videos", "/usr/bin/yazi"]
