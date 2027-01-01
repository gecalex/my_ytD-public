"""Guard на --impersonate и деградация без флага.

--impersonate требует yt-dlp с curl_cffi; без него бинарь падает на старте.
Гвард спрашивает у самого yt-dlp список целей и не добавляет флаг, если цели
нет; если флаг всё же не сработал (или упорные 403/429), run() один раз
повторяет загрузку без impersonation.
"""

import io
import os
import sys
import threading
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from my_ytd.application.models import DownloadItem
from my_ytd.infrastructure import yt_dlp_runner as runner_module
from my_ytd.infrastructure.yt_dlp_runner import RunResult, YtDlpRunner


class _Config:
    download_path = "/tmp/my_ytD"
    max_parallel = 3
    playlists_enabled = False
    subtitles_enabled = False
    video_format = "bestvideo+bestaudio/mp4"
    quality = "best"
    audio_mode = False
    audio_format = "mp3"
    audio_bitrate = "192k"


class _FakePopen:
    def __init__(self, output):
        self.stdout = io.StringIO(output)
        self.returncode = 0

    def wait(self, timeout=None):
        return 0

    def terminate(self):
        pass

    def kill(self):
        pass


@pytest.fixture
def item():
    return DownloadItem(url="https://www.youtube.com/watch?v=dQw4w9WgXcQ")


@pytest.fixture(autouse=True)
def _clear_impersonate_cache():
    runner_module._impersonate_targets.cache_clear()
    yield
    runner_module._impersonate_targets.cache_clear()


def _completed(stdout="", stderr="", returncode=0):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def _table(*rows):
    return (
        "[info] Available impersonate targets\n"
        "Client          OS           Source\n"
        "--------------------------------------\n" + "".join(f"{row}\n" for row in rows)
    )


# --- опрос yt-dlp: --list-impersonate-targets -------------------------------


def test_impersonate_probe_runs_list_targets(monkeypatch):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        seen.update(kwargs)
        return _completed(stdout=_table("Chrome-133      Macos-15     curl_cffi"))

    monkeypatch.setattr(runner_module.subprocess, "run", fake_run)

    runner_module._impersonate_targets("fake-ytdlp-cmd")

    assert seen["cmd"] == [
        "fake-ytdlp-cmd",
        "--ignore-config",
        "--list-impersonate-targets",
    ]
    # Опрос идёт с UTF-8-выводом, как и загрузка (см. _yt_dlp_env).
    assert seen["encoding"] == "utf-8"
    assert seen["env"]["PYTHONUTF8"] == "1"
    assert seen["env"]["PYTHONIOENCODING"] == "utf-8"


def test_impersonate_probe_reads_available_rows(monkeypatch):
    output = _table(
        "Chrome          -            curl_cffi (unavailable)",
        "Chrome-133      Macos-15     curl_cffi",
        "Safari-18.0     Ios-18.0     curl_cffi",
    )
    monkeypatch.setattr(
        runner_module.subprocess, "run", lambda *a, **k: _completed(stdout=output)
    )

    targets = runner_module._impersonate_targets("fake-ytdlp-available")

    assert "chrome-133" in targets
    assert "safari-18.0" in targets
    assert "chrome" not in targets  # недоступная строка пропущена
    assert runner_module.impersonate_target_available("fake-ytdlp-available", "chrome")


def test_impersonate_probe_treats_unavailable_rows_as_missing(monkeypatch):
    output = _table("Chrome          -            curl_cffi (unavailable)")
    monkeypatch.setattr(
        runner_module.subprocess, "run", lambda *a, **k: _completed(stdout=output)
    )

    available = runner_module.impersonate_target_available(
        "fake-ytdlp-missing", "chrome"
    )

    assert available is False


def test_impersonate_probe_unknown_when_option_unsupported(monkeypatch):
    """Старый yt-dlp без --list-impersonate-targets: не знаем — оставляем флаг."""
    monkeypatch.setattr(
        runner_module.subprocess,
        "run",
        lambda *a, **k: _completed(
            returncode=2, stderr="no such option: --list-impersonate-targets"
        ),
    )

    assert runner_module.impersonate_target_available("fake-ytdlp-old", "chrome")


def test_impersonate_probe_unknown_when_binary_missing(monkeypatch):
    def boom(*_args, **_kwargs):
        raise FileNotFoundError("yt-dlp")

    monkeypatch.setattr(runner_module.subprocess, "run", boom)

    assert runner_module.impersonate_target_available("fake-ytdlp-nobin", "chrome")


# --- guard в build_args -----------------------------------------------------


def test_build_args_omits_impersonate_when_target_unavailable(item, monkeypatch):
    monkeypatch.setattr(runner_module, "_find_yt_dlp", lambda: "yt-dlp")
    monkeypatch.setattr(
        runner_module, "impersonate_target_available", lambda executable, target: False
    )

    args = YtDlpRunner.build_args(item, _Config())

    assert "--impersonate" not in args
    assert item.url in args
    assert args[0] == "yt-dlp"


def test_build_args_keeps_impersonate_when_target_available(item, monkeypatch):
    monkeypatch.setattr(runner_module, "_find_yt_dlp", lambda: "yt-dlp")
    monkeypatch.setattr(
        runner_module, "impersonate_target_available", lambda executable, target: True
    )

    args = YtDlpRunner.build_args(item, _Config())

    assert args[args.index("--impersonate") + 1] == "chrome"


def test_build_args_impersonate_false_omits_flag(item, monkeypatch):
    monkeypatch.setattr(runner_module, "_find_yt_dlp", lambda: "yt-dlp")
    monkeypatch.setattr(
        runner_module, "impersonate_target_available", lambda executable, target: True
    )

    args = YtDlpRunner.build_args(item, _Config(), impersonate=False)

    assert "--impersonate" not in args
    assert item.url in args


def test_build_args_guard_uses_probe_table(item, monkeypatch):
    monkeypatch.setattr(runner_module, "_find_yt_dlp", lambda: "yt-dlp")
    monkeypatch.setattr(
        runner_module.subprocess,
        "run",
        lambda *a, **k: _completed(
            stdout=_table("Chrome          -            curl_cffi (unavailable)")
        ),
    )

    args = YtDlpRunner.build_args(item, _Config())

    assert "--impersonate" not in args
    assert item.url in args


# --- деградация в run(): один повтор без --impersonate ----------------------


def _stub_impersonate_ready(monkeypatch):
    monkeypatch.setattr(runner_module, "_find_yt_dlp", lambda: "yt-dlp")
    monkeypatch.setattr(
        runner_module, "impersonate_target_available", lambda executable, target: True
    )


def _fake_run_once(results, calls):
    """Fake _run_once: пишет переданный impersonate (None = вызов по умолчанию)."""

    def fake_run_once(
        item,
        config,
        on_progress,
        on_title,
        should_pause=None,
        cancel_event=None,
        **kwargs,
    ):
        calls.append(kwargs.get("impersonate"))
        return results[min(len(calls) - 1, len(results) - 1)]

    return staticmethod(fake_run_once)


def test_run_retries_once_without_impersonate_on_missing_target(monkeypatch):
    calls: list = []
    _stub_impersonate_ready(monkeypatch)
    monkeypatch.setattr(
        YtDlpRunner,
        "_run_once",
        _fake_run_once(
            [
                RunResult(
                    item_id="x",
                    success=False,
                    error_message='ERROR: Impersonate target "chrome" is not '
                    "available. Use --list-impersonate-targets to see available "
                    "targets.",
                ),
                RunResult(item_id="x", success=True, path="/tmp"),
            ],
            calls,
        ),
    )

    result = YtDlpRunner.run(
        DownloadItem(url="https://youtu.be/x"),
        _Config(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )

    assert result.success is True
    assert calls == [None, False]


def test_run_retries_without_impersonate_after_403_exhausted(monkeypatch):
    calls: list = []
    _stub_impersonate_ready(monkeypatch)
    monkeypatch.setattr(YtDlpRunner, "_RETRY_DELAYS_SECONDS", (0.0,))
    failure = RunResult(
        item_id="x",
        success=False,
        error_message="ERROR: unable to download video data: HTTP Error 403: Forbidden",
    )
    monkeypatch.setattr(
        YtDlpRunner,
        "_run_once",
        _fake_run_once(
            [failure, failure, RunResult(item_id="x", success=True, path="/tmp")],
            calls,
        ),
    )

    result = YtDlpRunner.run(
        DownloadItem(url="https://youtu.be/x"),
        _Config(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )

    assert result.success is True
    assert calls == [None, None, False]


def test_run_does_not_retry_without_impersonate_on_permanent_error(monkeypatch):
    calls: list = []
    _stub_impersonate_ready(monkeypatch)
    monkeypatch.setattr(
        YtDlpRunner,
        "_run_once",
        _fake_run_once(
            [
                RunResult(
                    item_id="x", success=False, error_message="ERROR: Video unavailable"
                )
            ],
            calls,
        ),
    )

    result = YtDlpRunner.run(
        DownloadItem(url="https://youtu.be/x"),
        _Config(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )

    assert result.success is False
    assert calls == [None]


def test_run_does_not_retry_without_impersonate_on_bot_wall(monkeypatch):
    calls: list = []
    _stub_impersonate_ready(monkeypatch)
    wall = (
        "ERROR: [youtube] x: Sign in to confirm you're not a bot\n"
        "ERROR: unable to download video data: HTTP Error 403: Forbidden"
    )
    monkeypatch.setattr(
        YtDlpRunner,
        "_run_once",
        _fake_run_once(
            [RunResult(item_id="x", success=False, error_message=wall)], calls
        ),
    )

    result = YtDlpRunner.run(
        DownloadItem(url="https://youtu.be/x"),
        _Config(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )

    assert result.success is False
    assert calls == [None]


def test_run_skips_fallback_when_probe_disabled_impersonate(monkeypatch):
    calls: list = []
    monkeypatch.setattr(runner_module, "_find_yt_dlp", lambda: "yt-dlp")
    monkeypatch.setattr(
        runner_module, "impersonate_target_available", lambda executable, target: False
    )
    monkeypatch.setattr(YtDlpRunner, "_RETRY_DELAYS_SECONDS", (0.0,))
    failure = RunResult(
        item_id="x", success=False, error_message="HTTP Error 403: Forbidden"
    )
    monkeypatch.setattr(
        YtDlpRunner, "_run_once", _fake_run_once([failure, failure, failure], calls)
    )

    result = YtDlpRunner.run(
        DownloadItem(url="https://youtu.be/x"),
        _Config(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )

    assert result.success is False
    assert calls == [None, None]


def test_run_fallback_returns_cancelled_when_cancel_event_set(monkeypatch):
    calls: list = []
    event = threading.Event()
    monkeypatch.setattr(runner_module, "_find_yt_dlp", lambda: "yt-dlp")
    monkeypatch.setattr(
        runner_module, "impersonate_target_available", lambda executable, target: True
    )

    def fake_run_once(
        item,
        config,
        on_progress,
        on_title,
        should_pause=None,
        cancel_event=None,
        **kwargs,
    ):
        calls.append(kwargs.get("impersonate"))
        event.set()
        return RunResult(
            item_id=item.id,
            success=False,
            error_message='ERROR: Impersonate target "chrome" is not available.',
        )

    monkeypatch.setattr(YtDlpRunner, "_run_once", staticmethod(fake_run_once))

    result = YtDlpRunner.run(
        DownloadItem(url="https://youtu.be/x"),
        _Config(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
        cancel_event=event,
    )

    assert result.cancelled is True
    assert calls == [None]


def test_run_once_impersonate_false_builds_args_without_flag(item, monkeypatch):
    monkeypatch.setattr(runner_module, "_find_yt_dlp", lambda: "yt-dlp")
    monkeypatch.setattr(
        runner_module, "_yt_dlp_version", lambda executable: "2026.08.19"
    )
    monkeypatch.setattr(
        runner_module, "impersonate_target_available", lambda executable, target: True
    )
    seen = {}

    def fake_popen(args, **kwargs):
        seen["args"] = args
        return _FakePopen("[download] Destination: /tmp/x/Video.mp4\n")

    monkeypatch.setattr(runner_module.subprocess, "Popen", fake_popen)

    result = YtDlpRunner._run_once(
        item,
        _Config(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
        impersonate=False,
    )

    assert result.success is True
    assert "--impersonate" not in seen["args"]
    assert item.url in seen["args"]
