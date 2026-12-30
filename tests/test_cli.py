import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from my_ytd.application.cli import parse_cli_args, resolve_start_hidden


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
