import io
import logging
import os
import sys
from dataclasses import replace
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import gi

gi.require_version("GLib", "2.0")


from my_ytd.application.models import DownloadItem, DownloadType
from my_ytd.infrastructure import yt_dlp_runner as yt_dlp_runner_module
from my_ytd.infrastructure.yt_dlp_runner import RunResult, YtDlpRunner


class FakeConfig:
    download_path = "/tmp/my_ytD"
    max_parallel = 3
    playlists_enabled = False
    subtitles_enabled = False
    video_format = "bestvideo+bestaudio/mp4"
    quality = "best"
    audio_mode = False
    audio_format = "mp3"
    audio_bitrate = "192k"


class FakeConfigAudio(FakeConfig):
    audio_mode = True
    audio_format = "opus"
    audio_bitrate = "320k"


class FakeConfigSubtitles(FakeConfig):
    subtitles_enabled = True


class FakeConfigPlaylist(FakeConfig):
    playlists_enabled = True


class FakeConfigQuality(FakeConfig):
    quality = "720p"


class FakeConfigQHD(FakeConfig):
    quality = "1440p"


class FakeConfigBestVideo(FakeConfig):
    video_format = "best/mp4"


@pytest.fixture
def item():
    return DownloadItem(url="https://www.youtube.com/watch?v=dQw4w9WgXcQ")


@pytest.fixture(autouse=True)
def _impersonate_target_available(monkeypatch):
    """Юнит-тесты не опрашивают настоящий yt-dlp: цель --impersonate доступна."""
    monkeypatch.setattr(
        yt_dlp_runner_module,
        "impersonate_target_available",
        lambda executable, target: True,
    )


def test_build_args_video_default(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    args = YtDlpRunner.build_args(item, FakeConfig())
    assert args[0] == "yt-dlp"
    assert "--ignore-config" in args
    assert "--impersonate" in args
    assert args[args.index("--impersonate") + 1] == "chrome"
    assert "youtube:player_client=web" not in args
    assert item.url in args
    fmt_index = args.index("-f")
    assert "bestvideo[ext=mp4]+bestaudio[ext=m4a]" in args[fmt_index + 1]
    merge_index = args.index("--merge-output-format")
    assert args[merge_index + 1] == "mp4"
    output_idx = args.index("-o")
    assert FakeConfig.download_path in args[output_idx + 1]


def test_build_args_audio_mode(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    args = YtDlpRunner.build_args(item, FakeConfigAudio())
    assert "--impersonate" in args
    assert args[args.index("--impersonate") + 1] == "chrome"
    assert "-x" in args
    assert "--audio-format" in args
    idx = args.index("--audio-format")
    assert args[idx + 1] == "opus"
    assert "--audio-quality" in args
    assert args[args.index("--audio-quality") + 1] == "320k"
    # Audio files must carry embedded cover art, otherwise players show
    # a black screen instead of the thumbnail (bug: no cover for audio).
    assert "--embed-thumbnail" in args


def test_youtube_audio_mode_prefers_audio_only_stream(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    args = YtDlpRunner.build_args(item, FakeConfigAudio())
    fmt = args[args.index("-f") + 1]
    assert fmt == "bestaudio[language^=ru]/bestaudio/best"


def test_rutube_audio_mode_caps_source_at_360p(item, monkeypatch):
    """У Rutube нет аудиопотоков: источник для mp3 ограничен 360p.

    Иначе yt-dlp тянет 1080p/1440p целиком ради извлечения звука.
    """
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    rutube_item = replace(item, url=RUTUBE_URL, source="rutube")
    args = YtDlpRunner.build_args(rutube_item, FakeConfigAudio())
    fmt = args[args.index("-f") + 1]
    assert fmt == "bestaudio/best[height<=360]/worst"
    assert "bestaudio[language^=ru]" not in fmt


def test_rutube_audio_only_item_caps_source_without_global_mode(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    audio_item = replace(item, url=RUTUBE_URL, source="rutube", audio_only=True)
    args = YtDlpRunner.build_args(audio_item, FakeConfig())
    assert args[args.index("-f") + 1] == "bestaudio/best[height<=360]/worst"


def test_build_args_video_mode_has_no_embed_thumbnail(item, monkeypatch):
    """Cover art embedding is an audio-only option; video args stay unchanged."""
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    args = YtDlpRunner.build_args(item, FakeConfig())
    assert "--embed-thumbnail" not in args


def test_build_args_audio_uses_distinct_output_template(item, monkeypatch):
    """Аудио не должно писаться в тот же файл, что и видео.

    yt-dlp на Rutube тянет видео-дорожку, извлекает mp3 и удаляет исходный
    mp4: при общем шаблоне это стирало уже скачанное видео с тем же названием.
    """
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    video_args = YtDlpRunner.build_args(item, FakeConfig())
    audio_args = YtDlpRunner.build_args(item, FakeConfigAudio())

    video_out = video_args[video_args.index("-o") + 1]
    audio_out = audio_args[audio_args.index("-o") + 1]

    # Сравниваем имена и каталог, а не полную строку: на Windows build_args
    # нормализует «/tmp/...» в абсолютный путь вида C:\tmp\... (ntpath.isabs
    # для «/tmp» в Python 3.13+ False) — тест не должен зависеть от ОС.
    assert os.path.basename(video_out) == "%(title)s.%(ext)s"
    assert os.path.basename(audio_out) == "%(title)s [audio].%(ext)s"
    assert os.path.dirname(video_out) == os.path.dirname(audio_out)
    assert audio_out != video_out


def test_audio_only_item_gets_audio_template_without_global_mode(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    audio_item = replace(item, audio_only=True)

    args = YtDlpRunner.build_args(audio_item, FakeConfig())

    assert args[args.index("-o") + 1].endswith("%(title)s [audio].%(ext)s")


def test_build_args_audio_playlist_keeps_audio_suffix(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    playlist_item = replace(item, type=DownloadType.PLAYLIST)
    config = FakeConfigAudio()
    config.playlists_enabled = True

    args = YtDlpRunner.build_args(playlist_item, config)
    output = args[args.index("-o") + 1]

    assert "%(playlist_title,uploader,playlist_id)s" in output
    assert output.endswith("%(title)s [audio].%(ext)s")


def test_display_title_strips_audio_suffix_only_for_audio():
    assert YtDlpRunner._display_title("Песня [audio]", True) == "Песня"
    assert YtDlpRunner._display_title("Песня [audio]", False) == "Песня [audio]"
    assert YtDlpRunner._display_title("Песня", True) == "Песня"


class _FakePopen:
    def __init__(self, output: str, return_code: int = 0):
        self.stdout = io.StringIO(output)
        self._return_code = return_code

    def wait(self, timeout=None):
        return self._return_code

    def terminate(self):
        pass

    def kill(self):
        pass


def test_run_once_strips_audio_suffix_from_title(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._yt_dlp_version",
        lambda _executable: "2026.08.19",
    )
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner.subprocess.Popen",
        lambda *_args, **_kwargs: _FakePopen(
            "[download] Destination: /tmp/nix-shell.abc/Песня [audio].mp4\n"
        ),
    )
    titles: list[str] = []

    result = YtDlpRunner._run_once(
        replace(item, audio_only=True),
        FakeConfig(),
        on_progress=lambda _pct: None,
        on_title=titles.append,
    )

    assert titles == ["Песня"]
    assert result.success is True
    assert result.title == "Песня"


def test_run_once_passes_no_window_flag_on_windows(item, monkeypatch):
    """GUI-твин (pythonw) не должен показывать чёрное окно yt-dlp."""
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._yt_dlp_version",
        lambda _executable: "2026.08.19",
    )
    seen: dict = {}

    def fake_popen(*_args, **kwargs):
        seen.update(kwargs)
        return _FakePopen("[download] Destination: /tmp/x/Видео.mp4\n")

    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner.subprocess.Popen", fake_popen
    )
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner.platform_module.current_os",
        lambda *_args: "windows",
    )

    result = YtDlpRunner._run_once(
        item,
        FakeConfig(),
        on_progress=lambda _pct: None,
        on_title=lambda _t: None,
    )

    assert result.success is True
    # CREATE_NO_WINDOW: на Linux-хосте константы в subprocess нет, значение Win32 фиксировано.
    assert seen["creationflags"] == 0x08000000


def test_run_once_asks_yt_dlp_for_utf8_output(item, monkeypatch):
    """Кириллица в названиях не должна теряться без UTF-8-режима (VM 01.01.2027).

    Запуск из ярлыка/автозапуска на Windows идёт без ``PYTHONUTF8``: stdout
    yt-dlp получал cp1252, и в очередь/историю/тосты попадало обрезанное
    название («DeepSeek -» вместо полного заголовка ролика VK). Дочернему
    процессу выставляем UTF-8 и читаем вывод как UTF-8.
    """
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._yt_dlp_version",
        lambda _executable: "2026.08.19",
    )
    seen: dict = {}
    title = "Трамп отменяет гранты ⧸⧸ DeepSeek - Революция в ИИ"

    def fake_popen(*_args, **kwargs):
        seen.update(kwargs)
        return _FakePopen(
            "[download] Destination: C:\\Users\\Quickemu\\Downloads\\my_ytD\\"
            f"{title} [audio].mp4\n"
        )

    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner.subprocess.Popen", fake_popen
    )
    titles: list[str] = []

    result = YtDlpRunner._run_once(
        replace(item, audio_only=True),
        FakeConfig(),
        on_progress=lambda _pct: None,
        on_title=titles.append,
    )

    assert seen["encoding"] == "utf-8"
    assert seen["errors"] == "replace"
    assert seen["env"]["PYTHONUTF8"] == "1"
    assert seen["env"]["PYTHONIOENCODING"] == "utf-8"
    assert result.title == title
    assert titles == [title]


def test_run_once_uses_merged_path_and_clean_title_for_dash(item, monkeypatch):
    """Регрессия: при DASH-слиянии в очередь/историю попадало «Title.f251»."""
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._yt_dlp_version",
        lambda _executable: "2026.08.19",
    )
    output = (
        "[info] BaW_jenozKc: Downloading 1 format(s): 395+251\n"
        "[download] Destination: /tmp/my_ytD/Me at the zoo.f395.mp4\n"
        "[download] Destination: /tmp/my_ytD/Me at the zoo.f251.webm\n"
        '[Merger] Merging formats into "/tmp/my_ytD/Me at the zoo.mp4"\n'
    )
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner.subprocess.Popen",
        lambda *_args, **_kwargs: _FakePopen(output),
    )
    titles: list[str] = []

    result = YtDlpRunner._run_once(
        item,
        FakeConfig(),
        on_progress=lambda _pct: None,
        on_title=titles.append,
    )

    assert result.success is True
    assert result.title == "Me at the zoo"
    assert titles == ["Me at the zoo"]
    assert result.path == "/tmp/my_ytD"


def test_run_once_playlist_uses_playlist_title_and_folder(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._yt_dlp_version",
        lambda _executable: "2026.08.19",
    )
    output = (
        "[download] Downloading playlist: My Playlist\n"
        "[info] one: Downloading 1 format(s): 18\n"
        "[download] Destination: /tmp/my_ytD/My Playlist/One.mp4\n"
        "[info] two: Downloading 1 format(s): 18\n"
        "[download] Destination: /tmp/my_ytD/My Playlist/Two.mp4\n"
    )
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner.subprocess.Popen",
        lambda *_args, **_kwargs: _FakePopen(output),
    )
    playlist_item = replace(
        item,
        url="https://www.youtube.com/playlist?list=PL123",
        type=DownloadType.PLAYLIST,
    )
    titles: list[str] = []

    result = YtDlpRunner._run_once(
        playlist_item,
        FakeConfigPlaylist(),
        on_progress=lambda _pct: None,
        on_title=titles.append,
    )

    assert result.success is True
    assert result.title == "My Playlist"
    assert result.path == "/tmp/my_ytD/My Playlist"
    assert titles == ["My Playlist"]


def test_bot_wall_403_is_not_retried_as_transient():
    from my_ytd.infrastructure.yt_dlp_runner import format_error_tail

    bot_wall = format_error_tail(
        [
            "ERROR: unable to download video data: HTTP Error 403: Forbidden",
            "ERROR: [youtube] x: Sign in to confirm you're not a bot",
        ]
    )
    assert (
        YtDlpRunner._is_transient_http_error(
            RunResult(item_id="x", success=False, error_message=bot_wall)
        )
        is False
    )
    assert (
        YtDlpRunner._is_transient_http_error(
            RunResult(
                item_id="x",
                success=False,
                error_message="HTTP Error 403: Forbidden",
            )
        )
        is True
    )


def test_build_args_subtitles(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    args = YtDlpRunner.build_args(item, FakeConfigSubtitles())
    assert "--write-subs" in args
    assert "--embed-subs" in args


def test_build_args_playlist(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    playlist_item = replace(item, type=DownloadType.PLAYLIST)
    args = YtDlpRunner.build_args(playlist_item, FakeConfigPlaylist())
    assert "--impersonate" in args
    assert args[args.index("--impersonate") + 1] == "chrome"
    assert "--yes-playlist" in args
    output_idx = args.index("-o")
    assert "%(playlist_title,uploader,playlist_id)s" in args[output_idx + 1]


def test_build_args_playlist_limit_adds_playlist_end(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    playlist_item = replace(item, type=DownloadType.PLAYLIST)
    config = FakeConfigPlaylist()
    config.playlist_limit = 10
    args = YtDlpRunner.build_args(playlist_item, config)
    assert args[args.index("--playlist-end") + 1] == "10"


def test_build_args_playlist_limit_zero_is_unlimited(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    playlist_item = replace(item, type=DownloadType.PLAYLIST)
    config = FakeConfigPlaylist()
    config.playlist_limit = 0
    args = YtDlpRunner.build_args(playlist_item, config)
    assert "--playlist-end" not in args


def test_build_args_no_playlist(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    playlist_item = replace(item, type=DownloadType.PLAYLIST)
    args = YtDlpRunner.build_args(playlist_item, FakeConfig())
    assert "--no-playlist" in args


def test_build_args_quality(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    args = YtDlpRunner.build_args(item, FakeConfigQuality())
    fmt_index = args.index("-f")
    assert "height<=720" in args[fmt_index + 1]


def test_build_args_quality_qhd(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    args = YtDlpRunner.build_args(item, FakeConfigQHD())
    fmt_index = args.index("-f")
    assert "bestvideo[height<=1440][ext=mp4]+bestaudio[ext=m4a]" in args[fmt_index + 1]


def test_build_args_best_video_quality(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    args = YtDlpRunner.build_args(item, FakeConfigBestVideo())
    fmt_index = args.index("-f")
    assert args[fmt_index + 1] == "best[ext=mp4]/best"


@pytest.mark.parametrize(
    "cfg",
    [
        FakeConfig,
        FakeConfigAudio,
        FakeConfigSubtitles,
        FakeConfigPlaylist,
        FakeConfigQuality,
        FakeConfigQHD,
        FakeConfigBestVideo,
    ],
)
def test_build_args_no_forced_player_client(item, cfg, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    args = YtDlpRunner.build_args(item, cfg())
    assert "--extractor-args" not in args
    assert "youtube:player_client=web" not in args


def test_run_retries_transient_403_then_succeeds(monkeypatch):
    """HTTP 403 from googlevideo is often a transient bot-wall answer for a
    given proxy exit node — run() must retry instead of failing at once."""
    calls = {"count": 0}

    def fake_run_once(
        item, config, on_progress, on_title, should_pause=None, cancel_event=None
    ):
        calls["count"] += 1
        if calls["count"] < 3:
            return RunResult(
                item_id=item.id,
                success=False,
                error_message="ERROR: unable to download video data: "
                "HTTP Error 403: Forbidden",
            )
        return RunResult(item_id=item.id, success=True, path="/tmp")

    monkeypatch.setattr(YtDlpRunner, "_run_once", staticmethod(fake_run_once))
    monkeypatch.setattr(YtDlpRunner, "_RETRY_DELAYS_SECONDS", (0.0, 0.0))

    result = YtDlpRunner.run(
        DownloadItem(url="https://youtu.be/x"),
        FakeConfig(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )
    assert result.success is True
    assert calls["count"] == 3


def test_run_does_not_retry_on_permanent_error(monkeypatch):
    calls = {"count": 0}

    def fake_run_once(
        item, config, on_progress, on_title, should_pause=None, cancel_event=None
    ):
        calls["count"] += 1
        return RunResult(
            item_id=item.id,
            success=False,
            error_message="ERROR: Video unavailable",
        )

    monkeypatch.setattr(YtDlpRunner, "_run_once", staticmethod(fake_run_once))

    result = YtDlpRunner.run(
        DownloadItem(url="https://youtu.be/x"),
        FakeConfig(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )
    assert result.success is False
    assert calls["count"] == 1


def test_run_does_not_retry_when_cancelled(monkeypatch):
    calls = {"count": 0}

    def fake_run_once(
        item, config, on_progress, on_title, should_pause=None, cancel_event=None
    ):
        calls["count"] += 1
        return RunResult(
            item_id=item.id,
            success=False,
            cancelled=True,
            error_message="ERROR: unable to download video data: "
            "HTTP Error 403: Forbidden",
        )

    monkeypatch.setattr(YtDlpRunner, "_run_once", staticmethod(fake_run_once))

    result = YtDlpRunner.run(
        DownloadItem(url="https://youtu.be/x"),
        FakeConfig(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )
    assert result.cancelled is True
    assert calls["count"] == 1


def test_run_in_thread_marshals_ui_callbacks_via_idle_add(monkeypatch):
    """Regression: on_progress/on_title/on_complete must be posted to the GLib
    main loop via GLib.idle_add, never called directly from the worker thread
    (GTK widgets crash when mutated off the main loop)."""
    idle_calls: list[str] = []
    progress_calls: list[int] = []
    title_calls: list[str] = []
    complete_calls: list[bool] = []

    def fake_idle_add(callback, *args):
        name = callback.__name__ if hasattr(callback, "__name__") else str(callback)
        idle_calls.append(name)
        callback(*args)
        return True

    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner.GLib.idle_add", fake_idle_add
    )

    def fake_run(
        item, config, on_progress, on_title, should_pause=None, cancel_event=None
    ):
        # Simulate the worker thread reporting progress/title straight into
        # the callback wrappers run_in_thread built.
        on_progress(42)
        on_title("hello")
        return RunResult(
            item_id=item.id,
            success=True,
            title="test title",
            path="/tmp",
        )

    monkeypatch.setattr(YtDlpRunner, "run", staticmethod(fake_run))

    def fake_thread_new(_name, worker, _data):
        worker(None)

    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner.GLib.Thread.new", fake_thread_new
    )

    def on_progress(pct):
        progress_calls.append(pct)

    def on_title(title):
        title_calls.append(title)

    def on_complete(result):
        complete_calls.append(result.success)

    YtDlpRunner.run_in_thread(
        DownloadItem(url="https://youtu.be/x"),
        FakeConfig(),
        on_progress,
        on_title,
        on_complete,
    )

    # The worker-thread callbacks must go through idle_add, not mutate UI
    # directly.
    assert "on_progress" in idle_calls, (
        "on_progress must be marshalled via GLib.idle_add"
    )
    assert "on_title" in idle_calls, "on_title must be marshalled via GLib.idle_add"
    assert "on_complete" in idle_calls, (
        "on_complete must be marshalled via GLib.idle_add"
    )
    assert progress_calls == [42]
    assert title_calls == ["hello"]
    assert complete_calls == [True]


RUTUBE_URL = "https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/"


def test_build_args_rutube_is_direct_and_has_no_impersonate(item, monkeypatch):
    """Rutube доступен без VPN: env-прокси должен быть явно отключён."""
    monkeypatch.setenv("HTTPS_PROXY", "socks5://127.0.0.1:2080")
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    rutube_item = replace(item, url=RUTUBE_URL, source="rutube")

    args = YtDlpRunner.build_args(rutube_item, FakeConfig())

    assert "--impersonate" not in args
    assert args[args.index("--proxy") + 1] == ""


def test_build_args_youtube_ignores_env_proxy(item, monkeypatch):
    """Переменные окружения не влияют на маршрут: прокси только из настроек."""
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:12334")
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )

    args = YtDlpRunner.build_args(item, FakeConfig())

    assert args[args.index("--proxy") + 1] == ""
    assert args[args.index("--impersonate") + 1] == "chrome"


def test_build_args_youtube_uses_configured_proxy(item, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:12334")
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    config = FakeConfig()
    config.proxy = "http://127.0.0.1:8080"

    args = YtDlpRunner.build_args(item, config)

    assert args[args.index("--proxy") + 1] == "http://127.0.0.1:8080"


def test_rutube_playlist_enabled_uses_yes_playlist_and_fallback_folder(
    item, monkeypatch
):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    playlist_item = replace(
        item,
        url="https://rutube.ru/plst/246941/",
        source="rutube",
        type=DownloadType.PLAYLIST,
    )

    args = YtDlpRunner.build_args(playlist_item, FakeConfigPlaylist())

    assert "--yes-playlist" in args
    assert "--impersonate" not in args
    output_idx = args.index("-o")
    assert "%(playlist_title,uploader,playlist_id)s" in args[output_idx + 1]


def test_rutube_playlist_disabled_fails_fast(item, monkeypatch):
    playlist_item = replace(
        item,
        url="https://rutube.ru/plst/246941/",
        source="rutube",
        type=DownloadType.PLAYLIST,
    )

    def _boom(*_args, **_kwargs):
        raise AssertionError("yt-dlp must not start for a disabled Rutube playlist")

    monkeypatch.setattr(YtDlpRunner, "_run_once", classmethod(_boom))

    result = YtDlpRunner.run(
        playlist_item,
        FakeConfig(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )

    assert result.success is False
    assert "Плейлисты" in result.error_message


def test_rutube_shorts_is_normalized_and_requests_4k(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    shorts_id = "d0cf835a93aa97ab43db0c1bc1d8578c"
    shorts = replace(
        item,
        url=f"https://rutube.ru/shorts/{shorts_id}/",
        source="rutube",
    )

    args = YtDlpRunner.build_args(shorts, FakeConfig())

    assert args[-1] == f"https://rutube.ru/video/{shorts_id}/?4k=true"
    assert "--impersonate" not in args
    assert args[args.index("--proxy") + 1] == ""


def test_audio_quality_best_maps_to_numeric_zero(item, monkeypatch):
    """«best» не парсится yt-dlp (float_or_none → None) и даёт 128k CBR.
    Приложение должно передавать числовой 0 — лучшее VBR."""
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )

    class BestQualityConfig(FakeConfigAudio):
        audio_bitrate = "best"

    args = YtDlpRunner.build_args(item, BestQualityConfig())

    assert args[args.index("--audio-quality") + 1] == "0"


def test_audio_quality_bitrate_passthrough(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    config = FakeConfigAudio()
    config.audio_bitrate = "320k"

    args = YtDlpRunner.build_args(item, config)

    assert args[args.index("--audio-quality") + 1] == "320k"


def test_quality_cap_has_unbounded_fallback(item, monkeypatch):
    """Если все потоки выше капа, лучше взять лучший безлимитный, чем упасть."""
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    config = FakeConfig()
    config.quality = "720p"
    args = YtDlpRunner.build_args(item, config)
    fmt = args[args.index("-f") + 1]
    assert "/best[height<=720]/best" in fmt
    assert fmt.endswith("/best")


def test_quality_cap_unbounded_fallback_for_best_container(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    config = FakeConfigBestVideo()
    config.quality = "720p"
    args = YtDlpRunner.build_args(item, config)
    assert (
        args[args.index("-f") + 1]
        == "best[height<=720][ext=mp4]/best[height<=720]/best"
    )


def test_build_args_4k_quality_limits_height(item, monkeypatch):
    """2160p в настройках → потолок height<=2160, а не best."""
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    config = FakeConfig()
    config.quality = "2160p"
    args = YtDlpRunner.build_args(item, config)
    assert "bestvideo[height<=2160][ext=mp4]" in args[args.index("-f") + 1]


def test_rutube_quality_is_per_source(item, monkeypatch):
    """Качество Rutube берётся из rutube_quality, YouTube — из quality."""
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    config = FakeConfig()
    config.quality = "1080p"
    config.rutube_quality = "2160p"
    rutube_item = replace(item, url=RUTUBE_URL, source="rutube")

    rutube_args = YtDlpRunner.build_args(rutube_item, config)
    youtube_args = YtDlpRunner.build_args(item, config)

    rutube_fmt = rutube_args[rutube_args.index("-f") + 1]
    youtube_fmt = youtube_args[youtube_args.index("-f") + 1]
    assert "bestvideo[height<=2160][ext=mp4]" in rutube_fmt
    assert "bestvideo[height<=1080][ext=mp4]" in youtube_fmt


# ── VK Видео ────────────────────────────────────────────────────────────────

VK_URL = "https://vkvideo.ru/video-18403220_456239696"
VK_PLAYLIST_URL = "https://vkvideo.ru/playlist/-204353299_426"


def test_build_args_vk_is_direct_and_has_no_impersonate(item, monkeypatch):
    """VK доступен напрямую, без VPN и без --impersonate."""
    monkeypatch.setenv("HTTPS_PROXY", "socks5://127.0.0.1:2080")
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    vk_item = replace(item, url=VK_URL, source="vk")

    args = YtDlpRunner.build_args(vk_item, FakeConfig())

    assert "--impersonate" not in args
    assert args[args.index("--proxy") + 1] == ""
    assert args[-1] == VK_URL


def test_vk_audio_mode_uses_audio_only_stream(item, monkeypatch):
    """У VK есть отдельные аудиопотоки: видео качать не нужно."""
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    vk_item = replace(item, url=VK_URL, source="vk")

    args = YtDlpRunner.build_args(vk_item, FakeConfigAudio())

    assert args[args.index("-f") + 1] == "bestaudio/best"


def test_vk_quality_is_per_source(item, monkeypatch):
    """Качество VK берётся из vk_quality, остальные источники не задеты."""
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    config = FakeConfig()
    config.quality = "720p"
    config.vk_quality = "1440p"
    config.rutube_quality = "1080p"
    vk_item = replace(item, url=VK_URL, source="vk")
    rutube_item = replace(item, url=RUTUBE_URL, source="rutube")

    vk_fmt = YtDlpRunner.build_args(vk_item, config)
    rutube_fmt = YtDlpRunner.build_args(rutube_item, config)
    youtube_fmt = YtDlpRunner.build_args(item, config)

    vk_selector = vk_fmt[vk_fmt.index("-f") + 1]
    assert vk_selector == ("bestvideo*[height<=1440]+bestaudio/best[height<=1440]/best")
    assert "bestvideo[height<=1080][ext=mp4]" in rutube_fmt[rutube_fmt.index("-f") + 1]
    assert "bestvideo[height<=720][ext=mp4]" in youtube_fmt[youtube_fmt.index("-f") + 1]


def test_vk_quality_best_has_no_height_cap(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    config = FakeConfig()
    config.quality = "best"
    config.vk_quality = "best"
    vk_item = replace(item, url=VK_URL, source="vk")

    args = YtDlpRunner.build_args(vk_item, config)

    assert args[args.index("-f") + 1] == "bestvideo*+bestaudio/best"


def test_vk_playlist_enabled_uses_yes_playlist_and_fallback_folder(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    playlist_item = replace(
        item,
        url=VK_PLAYLIST_URL,
        source="vk",
        type=DownloadType.PLAYLIST,
    )

    args = YtDlpRunner.build_args(playlist_item, FakeConfigPlaylist())

    assert "--yes-playlist" in args
    assert "--impersonate" not in args
    output_idx = args.index("-o")
    assert "%(playlist_title,uploader,playlist_id)s" in args[output_idx + 1]
    assert args[-1] == VK_PLAYLIST_URL


def test_vk_playlist_disabled_fails_fast(item, monkeypatch):
    playlist_item = replace(
        item,
        url=VK_PLAYLIST_URL,
        source="vk",
        type=DownloadType.PLAYLIST,
    )

    def _boom(*_args, **_kwargs):
        raise AssertionError("yt-dlp must not start for a disabled VK playlist")

    monkeypatch.setattr(YtDlpRunner, "_run_once", classmethod(_boom))

    result = YtDlpRunner.run(
        playlist_item,
        FakeConfig(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )

    assert result.success is False
    assert "VK Видео" in result.error_message
    assert "Плейлисты" in result.error_message


# ── Версия yt-dlp при старте загрузки ──────────────────────────────────────


@pytest.fixture
def version_cache():
    """Сбросить кэш версии до и после теста (lru_cache общий на процесс)."""
    import my_ytd.infrastructure.yt_dlp_runner as runner_module

    runner_module._yt_dlp_version.cache_clear()
    yield runner_module
    # monkeypatch мог подменить функцию на lambda без cache_clear;
    # финализатор фикстуры выполняется раньше отката monkeypatch.
    cache_clear = getattr(runner_module._yt_dlp_version, "cache_clear", None)
    if cache_clear is not None:
        cache_clear()


def test_parse_yt_dlp_version(version_cache):
    parse = version_cache.parse_yt_dlp_version
    assert parse("2026.08.19") == (2026, 8, 19)
    assert parse("2026.08.19.232703") == (2026, 8, 19)
    assert parse("yt-dlp 2026.8.9") == (2026, 8, 9)
    assert parse("") is None
    assert parse("garbage") is None


def test_yt_dlp_version_runs_version_flag_and_caches(monkeypatch, version_cache):
    calls: list[list[str]] = []
    seen: dict = {}

    def fake_run(argv, **kwargs):
        calls.append(argv)
        seen.update(kwargs)
        return SimpleNamespace(returncode=0, stdout="2026.08.19\n")

    monkeypatch.setattr(version_cache.subprocess, "run", fake_run)

    assert version_cache._yt_dlp_version("yt-dlp") == "2026.08.19"
    assert calls == [["yt-dlp", "--version"]]
    assert seen["encoding"] == "utf-8"
    assert seen["env"]["PYTHONUTF8"] == "1"
    assert seen["env"]["PYTHONIOENCODING"] == "utf-8"
    # Повторный вызов берёт кэш, а не запускает бинарь заново.
    assert version_cache._yt_dlp_version("yt-dlp") == "2026.08.19"
    assert len(calls) == 1


def test_yt_dlp_version_probe_failure_returns_none(monkeypatch, version_cache):
    monkeypatch.setattr(
        version_cache.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=1, stdout=""),
    )
    assert version_cache._yt_dlp_version("yt-dlp") is None


def test_log_yt_dlp_version_warns_for_old_version(monkeypatch, caplog, version_cache):
    monkeypatch.setattr(version_cache, "_yt_dlp_version", lambda _exe: "2026.06.09")
    with caplog.at_level(logging.INFO, logger="my_ytd.infrastructure.yt_dlp_runner"):
        YtDlpRunner._log_yt_dlp_version("yt-dlp")
    assert "yt-dlp version 2026.06.09" in caplog.text
    assert "older than tested 2026.08.19" in caplog.text


def test_log_yt_dlp_version_silent_for_tested_version(
    monkeypatch, caplog, version_cache
):
    monkeypatch.setattr(version_cache, "_yt_dlp_version", lambda _exe: "2026.08.19")
    with caplog.at_level(logging.INFO, logger="my_ytd.infrastructure.yt_dlp_runner"):
        YtDlpRunner._log_yt_dlp_version("yt-dlp")
    assert "yt-dlp version 2026.08.19" in caplog.text
    assert "older than tested" not in caplog.text


def test_log_yt_dlp_version_warns_when_probe_fails(monkeypatch, caplog, version_cache):
    monkeypatch.setattr(version_cache, "_yt_dlp_version", lambda _exe: None)
    with caplog.at_level(logging.INFO, logger="my_ytd.infrastructure.yt_dlp_runner"):
        YtDlpRunner._log_yt_dlp_version("yt-dlp")
    assert "could not determine yt-dlp version" in caplog.text


def test_run_once_logs_yt_dlp_version(item, monkeypatch, caplog, version_cache):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    monkeypatch.setattr(version_cache, "_yt_dlp_version", lambda _exe: "2026.08.19")
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner.subprocess.Popen",
        lambda *_args, **_kwargs: _FakePopen(""),
    )
    with caplog.at_level(logging.INFO, logger="my_ytd.infrastructure.yt_dlp_runner"):
        result = YtDlpRunner._run_once(
            item,
            FakeConfig(),
            on_progress=lambda _pct: None,
            on_title=lambda _title: None,
        )
    assert result.success is True
    assert "yt-dlp version 2026.08.19" in caplog.text


# ── Понятные ошибки: хвост вывода и подсказка про бот-стену ─────────────────


def test_format_error_tail_keeps_multiple_lines():
    from my_ytd.infrastructure.yt_dlp_runner import format_error_tail

    text = format_error_tail(["WARNING: [youtube] something", "ERROR: [youtube] nope"])
    assert text == "WARNING: [youtube] something\nERROR: [youtube] nope"
    assert format_error_tail(["", "  "]) == ""


def test_format_error_tail_adds_bot_wall_hint():
    from my_ytd.infrastructure.yt_dlp_runner import BOT_WALL_HINT, format_error_tail

    for message in (
        "ERROR: [youtube] dQw4w9WgXcQ: Sign in to confirm you're not a bot. "
        "Use --cookies-from-browser or --cookies for the authentication.",
        "ERROR: [youtube] x: Sign in to confirm you’re not a bot.",
    ):
        text = format_error_tail([message])
        assert text.startswith(BOT_WALL_HINT)
        assert "not a bot" in text
        assert "VPN" in text


def test_format_error_tail_hint_only_for_bot_wall():
    from my_ytd.infrastructure.yt_dlp_runner import BOT_WALL_HINT, format_error_tail

    text = format_error_tail(["ERROR: Video unavailable"])
    assert BOT_WALL_HINT not in text
    assert text == "ERROR: Video unavailable"


def test_format_error_tail_truncates_keeping_the_end():
    from my_ytd.infrastructure.yt_dlp_runner import (
        ERROR_TAIL_MAX_CHARS,
        format_error_tail,
    )

    text = format_error_tail(["x" * 5000 + "TAIL"])
    assert text.endswith("TAIL")
    assert len(text) == ERROR_TAIL_MAX_CHARS + 1  # ведущее «…» + хвост


def test_run_once_error_message_has_output_tail_and_skips_progress(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._yt_dlp_version",
        lambda _executable: "2026.08.19",
    )
    output = (
        "WARNING: [youtube] dQw4w9WgXcQ: Some warning\n"
        "[download]  42.0% of ~10.00MiB at 1.00MiB/s ETA 00:05\n"
        "ERROR: [youtube] dQw4w9WgXcQ: Sign in to confirm you're not a bot.\n"
        "Use --cookies-from-browser or --cookies for the authentication.\n"
    )
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner.subprocess.Popen",
        lambda *_args, **_kwargs: _FakePopen(output, return_code=1),
    )

    result = YtDlpRunner._run_once(
        item,
        FakeConfig(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )

    assert result.success is False
    assert "VPN" in result.error_message  # подсказка — в начале сообщения
    assert "WARNING: [youtube]" in result.error_message
    assert "Use --cookies-from-browser" in result.error_message
    assert "[download]  42.0%" not in result.error_message
    assert result.error_message.startswith("YouTube просит подтвердить")


def test_run_once_error_message_without_bot_wall_is_tail(item, monkeypatch):
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._find_yt_dlp", lambda: "yt-dlp"
    )
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner._yt_dlp_version",
        lambda _executable: "2026.08.19",
    )
    output = (
        "ERROR: unable to download video data: HTTP Error 403: Forbidden\n"
        "more context line\n"
    )
    monkeypatch.setattr(
        "my_ytd.infrastructure.yt_dlp_runner.subprocess.Popen",
        lambda *_args, **_kwargs: _FakePopen(output, return_code=1),
    )

    result = YtDlpRunner._run_once(
        item,
        FakeConfig(),
        on_progress=lambda _pct: None,
        on_title=lambda _title: None,
    )

    assert result.success is False
    assert "HTTP Error 403" in result.error_message
    assert "more context line" in result.error_message
    assert "VPN" not in result.error_message


def test_yt_dlp_candidates_search_next_to_python_first(monkeypatch, tmp_path):
    monkeypatch.setattr(
        yt_dlp_runner_module.sys, "executable", str(tmp_path / "bin" / "python")
    )
    monkeypatch.setattr(
        yt_dlp_runner_module.platform_module,
        "current_os",
        lambda platform=None: "linux",
    )

    candidates = yt_dlp_runner_module._yt_dlp_candidates()

    assert candidates[0] == str(tmp_path / "bin" / "yt-dlp")
    assert "yt-dlp" in candidates
    assert candidates[-1] == "/run/current-system/sw/bin/yt-dlp"


def test_yt_dlp_candidates_use_exe_suffix_on_windows(monkeypatch, tmp_path):
    monkeypatch.setattr(
        yt_dlp_runner_module.sys, "executable", str(tmp_path / "python.exe")
    )
    monkeypatch.setattr(
        yt_dlp_runner_module.platform_module,
        "current_os",
        lambda platform=None: "windows",
    )

    assert yt_dlp_runner_module._yt_dlp_candidates()[0] == str(tmp_path / "yt-dlp.exe")


def test_find_yt_dlp_resolves_venv_sibling_when_path_lookup_fails(
    monkeypatch, tmp_path
):
    exe = tmp_path / "yt-dlp"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setattr(
        yt_dlp_runner_module.sys, "executable", str(tmp_path / "python")
    )
    monkeypatch.setattr(yt_dlp_runner_module, "YTDLP_EXECUTABLES", [str(exe), "yt-dlp"])
    monkeypatch.setattr(
        yt_dlp_runner_module.shutil,
        "which",
        lambda name: name if os.path.exists(name) else None,
    )

    assert yt_dlp_runner_module._find_yt_dlp() == str(exe)


def test_find_yt_dlp_raises_when_nothing_found(monkeypatch):
    monkeypatch.setattr(yt_dlp_runner_module, "YTDLP_EXECUTABLES", ["yt-dlp"])
    monkeypatch.setattr(yt_dlp_runner_module.shutil, "which", lambda name: None)

    with pytest.raises(RuntimeError, match="yt-dlp executable not found"):
        yt_dlp_runner_module._find_yt_dlp()
