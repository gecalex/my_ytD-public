import io
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from my_ytd import __version__
from my_ytd.application.cli import (
    configure_stdio,
    format_usage,
    format_version,
    parse_cli_args,
    resolve_start_hidden,
    wants_help,
    wants_version,
)


def test_empty_args():
    assert parse_cli_args([]) == (False, False, [])


def test_hidden_only():
    assert parse_cli_args(["--hidden"]) == (True, False, [])


def test_settings_only():
    assert parse_cli_args(["--settings"]) == (False, True, [])


def test_hidden_and_settings():
    assert parse_cli_args(["--hidden", "--settings"]) == (True, True, [])


@pytest.mark.parametrize(
    "arg",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/",
        "https://rutube.ru/shorts/d0cf835a93aa97ab43db0c1bc1d8578c/",
    ],
)
def test_url_only(arg):
    assert parse_cli_args([arg]) == (False, False, [arg])


def test_url_with_flag():
    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert parse_cli_args(["--settings", url]) == (False, True, [url])


def test_url_with_hidden():
    url = "https://youtu.be/dQw4w9WgXcQ"
    assert parse_cli_args(["--hidden", url]) == (True, False, [url])


def test_non_url_args_ignored():
    assert parse_cli_args(["--unknown", "plain text"]) == (False, False, [])


def test_multiple_urls():
    u1 = "https://www.youtube.com/watch?v=one"
    u2 = "https://youtu.be/two"
    assert parse_cli_args([u1, u2]) == (False, False, [u1, u2])


def test_rutube_live_and_tags_are_not_collected():
    for arg in (
        "https://rutube.ru/live/video/abc/",
        "https://rutube.ru/live/video/d0cf835a93aa97ab43db0c1bc1d8578c/",
        "https://rutube.ru/tags/video/abc/",
    ):
        assert parse_cli_args([arg]) == (False, False, [])


def test_rutube_playlist_and_channel_are_collected():
    for arg in (
        "https://rutube.ru/plst/246941/",
        "https://rutube.ru/channel/123/",
    ):
        assert parse_cli_args([arg]) == (False, False, [arg])


def test_vk_video_clip_and_playlist_are_collected():
    for arg in (
        "https://vkvideo.ru/video-18403220_456239696",
        "https://vk.com/clip-74006511_456247211",
        "https://vk.com/video_ext.php?oid=-77521&id=162222515&hash=abc",
        "https://vkvideo.ru/playlist/-204353299_426",
    ):
        assert parse_cli_args([arg]) == (False, False, [arg])


def test_vk_channels_live_and_wall_are_not_collected():
    for arg in (
        "https://vk.com/video/@mobidevices",
        "https://vkvideo.ru/@mobidevices",
        "https://live.vkvideo.ru/panterka",
        "https://vk.com/wall-123_456",
    ):
        assert parse_cli_args([arg]) == (False, False, [])


def test_resolve_start_hidden_for_daemon_and_manual_launch():
    # Первый запуск из systemd с --hidden — без окна.
    assert resolve_start_hidden(activated=False, hidden=True, was_hidden=False) is True
    # Первый обычный запуск — с окном.
    assert (
        resolve_start_hidden(activated=False, hidden=False, was_hidden=False) is False
    )
    # Ручной запуск при уже работающем демоне обязан показать окно.
    assert resolve_start_hidden(activated=True, hidden=False, was_hidden=True) is False
    # Явный --hidden в повторном запуске по-прежнему скрывает окно.
    assert resolve_start_hidden(activated=True, hidden=True, was_hidden=False) is True


def test_help_flags_are_detected():
    assert wants_help(["--help"]) is True
    assert wants_help(["-h"]) is True
    assert wants_help(["--hidden", "https://youtu.be/x", "--help"]) is True
    assert wants_help(["--hidden", "https://youtu.be/x"]) is False
    assert wants_help([]) is False


def test_version_flag_is_detected():
    assert wants_version(["--version"]) is True
    assert wants_version(["--hidden", "--version"]) is True
    assert wants_version(["--hidden"]) is False
    assert wants_version([]) is False


def test_format_usage_lists_cli_options():
    usage = format_usage()

    assert "Использование:" in usage
    assert "my_ytd [--hidden] [--settings] [URL ...]" in usage
    assert "--hidden" in usage and "--settings" in usage
    assert "--help" in usage and "--version" in usage


def test_format_usage_uses_program_name():
    assert "my_ytd-gui [--hidden]" in format_usage("my_ytd-gui")


def test_format_version_matches_package_version():
    assert format_version() == f"my_ytd {__version__}"


def test_configure_stdio_reconfigures_cp1252_stream_to_utf8():
    """Перенаправленный вывод Windows (cp1252) не должен падать на кириллице."""
    buffer = io.BytesIO()
    # newline="\n": на Windows TextIOWrapper иначе превращает \n в \r\n,
    # а тест проверяет именно перекодировку cp1252 → UTF-8.
    stream = io.TextIOWrapper(buffer, encoding="cp1252", errors="strict", newline="\n")

    configure_stdio((stream,))
    stream.write("Использование:\n")
    stream.flush()

    assert buffer.getvalue() == "Использование:\n".encode("utf-8")


def test_configure_stdio_skips_streams_without_reconfigure():
    """pythonw (sys.stdout is None) и заглушки без reconfigure не роняют запуск."""
    configure_stdio((object(), None))


def test_configure_stdio_ignores_reconfigure_errors():
    class Broken:
        def reconfigure(self, **_kwargs):
            raise ValueError("closed")

    configure_stdio((Broken(),))
