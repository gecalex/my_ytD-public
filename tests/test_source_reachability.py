"""Доступность источников: прокси только из настроек, без привязки к Hiddify.

Раньше раннер проверял TCP-порт прокси из HTTPS_PROXY и писал «Hiddify отключён».
Теперь: переменные окружения игнорируются, а готовность источника определяет
ответ его probe_url (системный маршрут или прокси из настроек).
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from my_ytd.application.models import DownloadItem
from my_ytd.application.sources import RUTUBE, YOUTUBE
from my_ytd.infrastructure.yt_dlp_runner import RunResult, YtDlpRunner

PROXY_ENV_KEYS = (
    "HTTPS_PROXY",
    "https_proxy",
    "HTTP_PROXY",
    "http_proxy",
    "ALL_PROXY",
    "all_proxy",
)


class FakeConfig:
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


@pytest.fixture(autouse=True)
def _no_proxy_env(monkeypatch):
    for key in PROXY_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def _fake_run_once(calls):
    def fake(cls, item, config, **kwargs):
        calls.append(item.url)
        return RunResult(item_id=item.id, success=True)

    return classmethod(fake)


def test_dead_env_proxy_does_not_block_youtube(monkeypatch):
    """Мёртвый HTTPS_PROXY больше не останавливает загрузку: env игнорируется."""
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    calls = []
    monkeypatch.setattr(YtDlpRunner, "_run_once", _fake_run_once(calls))

    result = YtDlpRunner.run(
        DownloadItem(url="https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
        FakeConfig(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )

    assert result.success is True
    assert calls == ["https://www.youtube.com/watch?v=dQw4w9WgXcQ"]


def test_no_proxy_port_check_remains():
    """Проверки TCP-порта прокси и сообщения про VPN в раннере больше нет."""
    assert not hasattr(YtDlpRunner, "proxy_unreachable_message")
    import my_ytd.infrastructure.yt_dlp_runner as runner_module

    assert not hasattr(runner_module, "_proxy_endpoint")


def test_rutube_runs_with_direct_route(monkeypatch):
    calls = []
    monkeypatch.setattr(YtDlpRunner, "_run_once", _fake_run_once(calls))
    item = DownloadItem(
        url="https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/",
        source=RUTUBE.id,
    )

    result = YtDlpRunner.run(
        item,
        FakeConfig(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )

    assert result.success is True
    assert calls == [item.url]


def test_youtube_probe_target_is_registry_value():
    assert YOUTUBE.probe_url.startswith("https://www.youtube.com/")
