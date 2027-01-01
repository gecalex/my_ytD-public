from __future__ import annotations

import dataclasses
import functools
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from typing import Callable, Optional

import gi
from gi.repository import GLib

from ..application.models import DownloadItem, DownloadType
from ..application.sources import (
    RUTUBE,
    VK,
    YOUTUBE,
    Source,
    source_by_id,
    source_for_url,
)
from . import platform as platform_module

gi.require_version("GLib", "2.0")

log = logging.getLogger(__name__)


def _yt_dlp_env() -> dict[str, str]:
    """Окружение дочернего yt-dlp с UTF-8-выводом независимо от локали.

    Запуск из ярлыка/автозапуска на Windows идёт без ``PYTHONUTF8``: stdout
    yt-dlp получает ANSI-кодировку машины (cp1252 на en-US), и кириллица из
    названий и путей теряется. В очередь, историю и тост попадало обрезанное
    название («DeepSeek -» вместо полного заголовка ролика VK, VM-проверка
    01.01.2027). Дочернему процессу включаем UTF-8, а вывод читаем как UTF-8.
    """
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


# Порядок поиска yt-dlp: рядом с текущим интерпретатором (venv/pipx и
# Nix-замыкание), затем PATH, затем императивные Nix-профили. Так бинарь
# находится и без активированного venv, когда my_ytd запущен по полному пути.
def _yt_dlp_candidates() -> list[str]:
    exe_name = (
        "yt-dlp.exe"
        if platform_module.current_os() == platform_module.WINDOWS
        else "yt-dlp"
    )
    candidates = []
    python_dir = os.path.dirname(sys.executable)
    if python_dir:
        candidates.append(os.path.join(python_dir, exe_name))
    candidates += [
        "yt-dlp",
        os.path.expanduser("~/.nix-profile/bin/yt-dlp"),
        "/run/current-system/sw/bin/yt-dlp",
    ]
    return candidates


YTDLP_EXECUTABLES = _yt_dlp_candidates()


def _find_yt_dlp() -> str:
    for candidate in YTDLP_EXECUTABLES:
        if shutil.which(candidate):
            return candidate
    raise RuntimeError("yt-dlp executable not found")


# --impersonate требует yt-dlp, собранный с curl_cffi. Без него бинарь падает
# на старте («Impersonate target "chrome" is not available»), поэтому список
# целей спрашиваем у самого бинаря один раз на процесс: таблица
# `--list-impersonate-targets` перечисляет и недоступные строки с пометкой
# «(unavailable)».
@functools.lru_cache(maxsize=None)
def _impersonate_targets(executable: str) -> Optional[frozenset[str]]:
    """Доступные цели --impersonate у yt-dlp или None, если опрос не удался."""
    try:
        completed = subprocess.run(
            [executable, "--ignore-config", "--list-impersonate-targets"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_yt_dlp_env(),
            timeout=10,
            check=False,
            **platform_module.no_window_kwargs(),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    output = "\n".join((completed.stdout or "", completed.stderr or ""))
    targets = set()
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("Client", "[", "-")):
            continue
        parts = stripped.split()
        if len(parts) < 3 or "(unavailable)" in stripped:
            continue
        targets.add(parts[0].lower())
    return frozenset(targets)


def impersonate_target_available(executable: str, target: str) -> bool:
    """Поддерживает ли этот yt-dlp цель --impersonate <target>.

    Неудачный опрос (старый бинарь без --list-impersonate-targets, таймаут,
    бинарь не найден) — это «неизвестно», а не «нет»: флаг остаётся в argv, а
    если он всё же не поддерживается, run() поймает ошибку и повторит без него.
    """
    targets = _impersonate_targets(executable)
    if targets is None:
        return True
    name = target.lower()
    for available in targets:
        if available == name or available.startswith(name + "-"):
            return True
    log.warning(
        "yt-dlp %s не поддерживает --impersonate %s — запуск без impersonation",
        executable,
        target,
    )
    return False


def _effective_impersonate_target(
    item: DownloadItem, executable: Optional[str] = None
) -> Optional[str]:
    """Цель --impersonate для элемента или None (источник не просит/yt-dlp не умеет)."""
    target = _source_for_item(item).impersonate
    if not target:
        return None
    if executable is None:
        try:
            executable = _find_yt_dlp()
        except RuntimeError:
            return target
    if not impersonate_target_available(executable, target):
        return None
    return target


# Версия yt-dlp, с которой приложение проверено: фикс SABR/403 для YouTube
# (spec-fix-ytdlp-player-client-format) пришёл в апстрим 2026.08.19. Старый
# бинарь из PATH/профиля тоже может стоять; тогда предупреждаем в журнале.
YTDLP_MIN_VERSION = (2026, 8, 19)
YTDLP_MIN_VERSION_STR = "2026.08.19"

_YTDLP_VERSION_RE = re.compile(r"(\d{4})\.(\d{1,2})\.(\d{1,2})")


def parse_yt_dlp_version(text: str) -> Optional[tuple[int, int, int]]:
    """ "2026.08.19" (и nightly-хвосты вроде .232703) → (2026, 8, 19)."""
    match = _YTDLP_VERSION_RE.search(text or "")
    if match is None:
        return None
    return tuple(int(part) for part in match.groups())


@functools.lru_cache(maxsize=None)
def _yt_dlp_version(executable: str) -> Optional[str]:
    """Версия `yt-dlp --version` или None, если бинарь не ответил.

    Результат кэшируется на процесс: бинарь из Nix-замыкания неизменяем,
    а опрос на каждую загрузку лишний.
    """
    try:
        completed = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_yt_dlp_env(),
            timeout=5,
            check=False,
            **platform_module.no_window_kwargs(),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    lines = [line.strip() for line in (completed.stdout or "").splitlines()]
    lines = [line for line in lines if line]
    return lines[0] if lines else None


# Прокси — только опция в настройках ([network].proxy). Переменные окружения
# (HTTPS_PROXY и т.п.) не используются: приложение не привязано к конкретному
# VPN-клиенту. Пустое значение = прямое соединение, маршрут выбирает система
# (VPN уровня IP работает без прокси).
def _proxy_url(config=None) -> Optional[str]:
    """Прокси из настроек или None (прямое соединение)."""
    configured = getattr(config, "proxy", None) if config is not None else None
    return configured or None


_QUALITY_HEIGHTS = {
    "best": None,
    "2160p": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
    "360p": 360,
}

_PROGRESS_RE = re.compile(r"\[download\]\s+(?P<percent>\d+(?:\.\d+)?)%")

# Пути итоговых файлов yt-dlp. При скачивании DASH-дорожек yt-dlp сначала пишет
# временные `Title.f<id>.mp4` / `Title.f<id>.m4a`, а итоговое имя сообщает
# только строка `[Merger] Merging formats into "..."`; если брать имя из
# `Destination`, в очередь и историю попадало «Me at the zoo.f251».
_FORMATS_RE = re.compile(r"Downloading \d+ format\(s\):\s+(?P<formats>\S+)")
_DESTINATION_RE = re.compile(r"^\[download\]\s+Destination:\s+(?P<path>.+?)\s*$")
_MERGER_RE = re.compile(r'^\[Merger\]\s+Merging formats into "(?P<path>.+)"\s*$')
_EXTRACT_AUDIO_RE = re.compile(r"^\[ExtractAudio\]\s+Destination:\s+(?P<path>.+?)\s*$")
_ALREADY_DOWNLOADED_RE = re.compile(
    r"^\[download\]\s+(?P<path>.+?)\s+has already been downloaded"
)
_PLAYLIST_START_RE = re.compile(
    r"^\[download\]\s+Downloading playlist:\s+(?P<title>.+?)\s*$"
)

# Аудио-режим идёт в отдельный файл: yt-dlp для Rutube тянет видео-дорожку
# (отдельного аудиопотока нет), извлекает из неё mp3 и удаляет исходный mp4.
# С общим шаблоном имени это стирало уже скачанное видео с тем же названием.
AUDIO_SUFFIX = " [audio]"

# Для ошибок в очередь/уведомления берём хвост вывода yt-dlp, а не одну
# последнюю строку: причина падения (бот-стена, форматная лестница) часто
# занимает несколько строк, а последней оказывается обрезанный прогресс.
ERROR_TAIL_LINES = 12
ERROR_TAIL_MAX_CHARS = 2000

# YouTube отвечает этой фразой вместо форматов, когда IP заподозрен в
# бот-активности; это не лечится повтором, поэтому даём подсказку.
_BOT_WALL_RE = re.compile(
    r"sign\s+in\s+to\s+confirm\s+you.?re\s+not\s+a\s+bot", re.IGNORECASE
)
BOT_WALL_HINT = (
    "YouTube просит подтвердить, что ты не бот — проверь, что VPN включён "
    "(или прокси в настройках), и повтори загрузку."
)

# --impersonate сняли/он не сработал: yt-dlp ругается на impersonation/curl_cffi
# (нет зависимости, старый бинарь) или упорные 403/429 — повод один раз
# попробовать без флага.
_IMPERSONATE_ERROR_RE = re.compile(r"impersonat|curl_cffi", re.IGNORECASE)
_TRANSIENT_HTTP_RE = re.compile(r"HTTP Error (403|429)")


def format_error_tail(lines: list[str]) -> str:
    """Собрать сообщение об ошибке из хвоста вывода yt-dlp.

    Хвост хранится от конца: последние строки важнее первых. Если в выводе
    распознана бот-стена YouTube, подсказка ставится в начало — её увидят и в
    очереди, и в уведомлении, где длинный текст обрезается.
    """
    details = "\n".join(line for line in lines if line).strip()
    if len(details) > ERROR_TAIL_MAX_CHARS:
        details = "…" + details[-ERROR_TAIL_MAX_CHARS:]
    if details and _BOT_WALL_RE.search(details):
        return f"{BOT_WALL_HINT}\n{details}"
    return details


@dataclasses.dataclass
class RunResult:
    item_id: str
    success: bool
    title: str = ""
    path: str = ""
    error_message: Optional[str] = None
    paused: bool = False
    cancelled: bool = False


def _source_for_item(item: DownloadItem) -> Source:
    """Политика источника элемента; неизвестный source_id — по URL, иначе YouTube."""
    try:
        return source_by_id(item.source)
    except ValueError:
        return source_for_url(item.url) or YOUTUBE


class YtDlpRunner:
    """Blocking yt-dlp wrapper. Must run from a GLib.Thread."""

    @staticmethod
    def proxy_url(config=None) -> Optional[str]:
        """Прокси из настроек ([network].proxy) или None для прямого соединения."""
        return _proxy_url(config)

    @staticmethod
    def _ensure_parent(path: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)

    @staticmethod
    def _log_yt_dlp_version(executable: str) -> None:
        """Залогировать версию yt-dlp; предупредить, если она ниже проверенной."""
        version = _yt_dlp_version(executable)
        if version is None:
            log.warning("could not determine yt-dlp version (%s)", executable)
            return
        log.info("yt-dlp version %s (%s)", version, executable)
        parsed = parse_yt_dlp_version(version)
        if parsed is None:
            log.warning("unparsable yt-dlp version %r (%s)", version, executable)
        elif parsed < YTDLP_MIN_VERSION:
            log.warning(
                "yt-dlp %s is older than tested %s (%s): YouTube downloads may fail "
                "with HTTP 403 / 'Requested format is not available' — update yt-dlp",
                version,
                YTDLP_MIN_VERSION_STR,
                executable,
            )

    @staticmethod
    def _container(video_format: str) -> Optional[str]:
        _, _, maybe = video_format.rpartition("/")
        return maybe if maybe in ("mp4", "webm") else None

    @staticmethod
    def _format_selector(
        video_format: str, quality: str, audio_mode: bool, source_id: str
    ) -> str:
        # Prefer the Russian dub when YouTube offers one (language=ru);
        # otherwise fall back to the default (usually English original).
        ru = "[language^=ru]"
        if audio_mode:
            if source_id == RUTUBE.id:
                # У Rutube нет отдельных аудиопотоков: yt-dlp качает видео и
                # извлекает дорожку. Берём лучший поток не выше 360p — это в
                # разы меньше трафика, чем 1080p/1440p, а звук не хуже, чем у
                # самого лёгкого 144p.
                return "bestaudio/best[height<=360]/worst"
            if source_id == VK.id:
                # У VK есть отдельные аудиопотоки (m4a/opus): видео не качаем.
                return "bestaudio/best"
            return f"bestaudio{ru}/bestaudio/best"
        if source_id == VK.id:
            return YtDlpRunner._vk_video_selector(quality)
        base, _, container = video_format.rpartition("/")
        if container not in ("mp4", "webm"):
            base, container = video_format, None
        height = _QUALITY_HEIGHTS.get(quality)
        if quality not in _QUALITY_HEIGHTS:
            log.warning("Unknown quality %r, treated as best", quality)
        height_clause = f"[height<={height}]" if height is not None else ""
        # При капе нужен безлимитный хвост: иначе ролик, у которого все потоки
        # выше капа, падает с «Requested format is not available».
        unbounded = "/best" if height_clause else ""

        if base.startswith("bestvideo+bestaudio"):
            if container is None:
                return (
                    f"bestvideo{height_clause}+bestaudio{ru}"
                    f"/bestvideo{height_clause}+bestaudio"
                    f"/best{height_clause}"
                )
            video_ext = f"[ext={container}]"
            audio_ext = "[ext=m4a]" if container == "mp4" else "[ext=webm]"
            return (
                f"bestvideo{height_clause}{video_ext}+bestaudio{ru}{audio_ext}"
                f"/bestvideo{height_clause}{video_ext}+bestaudio{audio_ext}"
                f"/bestvideo{height_clause}+bestaudio{ru}"
                f"/bestvideo{height_clause}+bestaudio"
                f"/best{height_clause}{unbounded}"
            )

        if container is None:
            return f"best{height_clause}/best"
        return f"best{height_clause}[ext={container}]/best{height_clause}{unbounded}"

    @staticmethod
    def _vk_video_selector(quality: str) -> str:
        """Селектор VK: лучший поток ≤ капа — прогрессивный или DASH+аудио.

        У VK есть прогрессивные ``url*`` (видео+звук) и DASH-потоки ``dash_*``.
        ``bestvideo*`` выбирает формат с видео (со звуком или без) и при равном
        разрешении предпочитает прогрессивный; ``+bestaudio`` добавляет аудио,
        только если выбранный поток без звука. ``/best`` — безлимитный хвост:
        ролик, у которого все потоки выше капа, не должен падать.
        """
        height = _QUALITY_HEIGHTS.get(quality)
        if quality not in _QUALITY_HEIGHTS:
            log.warning("Unknown quality %r, treated as best", quality)
        if height is None:
            return "bestvideo*+bestaudio/best"
        cap = f"[height<={height}]"
        return f"bestvideo*{cap}+bestaudio/best{cap}/best"

    @staticmethod
    def _is_audio(item: DownloadItem, config) -> bool:
        """Аудио — по выбору элемента или по глобальному аудио-режиму."""
        return bool(item.audio_only or config.audio_mode)

    @staticmethod
    def _output_template(download_dir: str, *, audio: bool, playlist: bool) -> str:
        """Шаблон имени yt-dlp; аудио получает отдельный суффикс.

        Суффикс не даёт аудио-загрузке (в том числе промежуточному видео
        Rutube) совпасть с уже скачанным видео и затереть его.
        """
        filename = f"%(title)s{AUDIO_SUFFIX if audio else ''}.%(ext)s"
        if playlist:
            template = os.path.join(
                download_dir,
                "%(playlist_title,uploader,playlist_id)s",
                filename,
            )
        else:
            template = os.path.join(download_dir, filename)
        if not os.path.isabs(template):
            template = os.path.abspath(template)
        return template

    @staticmethod
    def _display_title(title: str, audio: bool) -> str:
        """Убрать служебный суффикс аудио из названия для UI/уведомлений."""
        if audio and title.endswith(AUDIO_SUFFIX):
            return title[: -len(AUDIO_SUFFIX)]
        return title

    @staticmethod
    def _title_from_path(path: str) -> str:
        """Название из пути итогового файла: без каталога и расширения."""
        base = re.split(r"[/\\]", path.strip())[-1]
        stem, sep, _ext = base.rpartition(".")
        return stem if sep and stem else base

    @staticmethod
    def build_args(
        item: DownloadItem, config, *, impersonate: bool = True
    ) -> list[str]:
        """Build yt-dlp argv from config without executing it.

        ``impersonate=False`` — попытка без ``--impersonate`` (ретрай, когда
        флаг оказался нерабочим).
        """
        executable = _find_yt_dlp()
        download_dir = config.download_path
        audio = YtDlpRunner._is_audio(item, config)
        playlist = bool(item.type == DownloadType.PLAYLIST and config.playlists_enabled)
        output_template = YtDlpRunner._output_template(
            download_dir, audio=audio, playlist=playlist
        )

        source = _source_for_item(item)
        quality = config.quality
        if source.id == RUTUBE.id:
            quality = getattr(config, "rutube_quality", quality)
        elif source.id == VK.id:
            quality = getattr(config, "vk_quality", quality)
        # Ambient ~/.config/yt-dlp/config и /etc/yt-dlp.conf не должны
        # подмешивать флаги (уже ловили self-inflicted player_client).
        args = [executable, "--ignore-config"]
        target = (
            _effective_impersonate_target(item, executable) if impersonate else None
        )
        if target:
            args.extend(["--impersonate", target])
        args.extend(
            [
                "--no-warnings",
                "--newline",
                "--progress",
                "-f",
                YtDlpRunner._format_selector(
                    config.video_format, quality, audio, source.id
                ),
                "-o",
                output_template,
            ]
        )

        # Пустая строка явно отключает прокси из окружения yt-dlp: маршрут
        # задаёт только настройка [network].proxy, иначе система/VPN.
        args.extend(["--proxy", _proxy_url(config) or ""])

        container = YtDlpRunner._container(config.video_format)
        if container is not None:
            args.extend(["--merge-output-format", container])

        if item.type == DownloadType.PLAYLIST and config.playlists_enabled:
            args.append("--yes-playlist")
            # Канал/плейлист может содержать сотни роликов: по умолчанию
            # ограничиваем первые N, 0 — явное «без лимита».
            limit = getattr(config, "playlist_limit", 0)
            try:
                limit = int(limit)
            except (TypeError, ValueError):
                limit = 0
            if limit > 0:
                args.extend(["--playlist-end", str(limit)])
        elif item.type == DownloadType.PLAYLIST and not config.playlists_enabled:
            args.append("--no-playlist")

        if config.subtitles_enabled:
            args.extend(["--write-subs", "--embed-subs"])

        if audio:
            # yt-dlp понимает только число 0–10 (0 — лучшее VBR) или битрейт
            # вроде 192k. Строка "best" для --audio-quality не парсится:
            # float_or_none("best") → None, и ffmpeg молча пишет 128k CBR.
            quality = str(config.audio_bitrate).strip()
            quality = {"best": "0", "worst": "10"}.get(quality.lower(), quality)
            args.extend(
                [
                    "-x",
                    "--audio-format",
                    config.audio_format,
                    "--audio-quality",
                    quality,
                    # Embed the video thumbnail as cover art so music players
                    # show an image instead of a black screen (Snaptube-style).
                    "--embed-thumbnail",
                ]
            )

        # /shorts/ yt-dlp тянет через generic-фолбэк по разметке страницы;
        # тот же id качается через /video/, поэтому источник нормализует URL.
        args.append(source.download_url(item.url))
        return args

    # YouTube bot-wall answers 403 on googlevideo intermittently (per exit
    # node of the SOCKS5 proxy), so a single failure is often transient —
    # retry with growing backoff before surfacing the error to the user.
    _RETRY_DELAYS_SECONDS = (2.0, 5.0, 10.0)

    @classmethod
    def playlist_unavailable_message(cls, item: DownloadItem, config) -> Optional[str]:
        """Плейлист выключен в настройках, а источник не умеет брать один ролик.

        YouTube с ``--no-playlist`` скачивает видео из watch?list=, а Rutube на
        /plst/, /channel/ и /u/ этот флаг игнорирует и всё равно тянет весь
        список. Поэтому такой элемент лучше остановить с понятным сообщением.
        """
        if item.type != DownloadType.PLAYLIST or config.playlists_enabled:
            return None
        source = _source_for_item(item)
        if source.id == YOUTUBE.id:
            return None
        return (
            f"Плейлисты и каналы {source.label} выключены в настройках — включи"
            " «Скачивать плейлисты» или дай ссылку на одно видео."
        )

    @classmethod
    def run(
        cls,
        item: DownloadItem,
        config,
        on_progress: Callable[[int], None],
        on_title: Callable[[str], None],
        should_pause: Optional[Callable[[], bool]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> RunResult:
        playlist_error = cls.playlist_unavailable_message(item, config)
        if playlist_error is not None:
            log.warning(
                "playlist disabled, download skipped: %s — %s", item.url, playlist_error
            )
            return RunResult(
                item_id=item.id,
                success=False,
                title=item.title,
                error_message=playlist_error,
            )

        target = _effective_impersonate_target(item)
        result = None
        attempts = len(cls._RETRY_DELAYS_SECONDS) + 1
        for attempt in range(attempts):
            if attempt > 0:
                delay = cls._RETRY_DELAYS_SECONDS[attempt - 1]
                log.info(
                    "yt-dlp retry %d/%d in %.1fs: %s",
                    attempt,
                    attempts - 1,
                    delay,
                    item.url,
                )
                if cancel_event is not None:
                    if cancel_event.wait(delay):
                        return RunResult(
                            item_id=item.id,
                            success=False,
                            cancelled=True,
                            title=item.title,
                            error_message="Cancelled",
                        )
                else:
                    time.sleep(delay)

            result = cls._run_once(
                item,
                config,
                on_progress=on_progress,
                on_title=on_title,
                should_pause=should_pause,
                cancel_event=cancel_event,
            )
            if not cls._is_transient_http_error(result):
                break

        if (
            target
            and result is not None
            and cls._should_retry_without_impersonation(result)
        ):
            if cancel_event is not None and cancel_event.is_set():
                return RunResult(
                    item_id=item.id,
                    success=False,
                    cancelled=True,
                    title=item.title,
                    error_message="Cancelled",
                )
            log.warning(
                "yt-dlp failed with --impersonate %s (%s); "
                "retrying once without impersonation",
                target,
                item.url,
            )
            result = cls._run_once(
                item,
                config,
                on_progress=on_progress,
                on_title=on_title,
                should_pause=should_pause,
                cancel_event=cancel_event,
                impersonate=False,
            )
        return result

    @staticmethod
    def _is_transient_http_error(result: RunResult) -> bool:
        """403/429 from googlevideo are usually per-IP bot-wall hiccups.

        Бот-стена («Sign in to confirm you're not a bot») повтором не лечится:
        подсказка в тексте ошибки прямо просит проверить VPN/прокси и не
        тратить на неё три попытки с задержками 2+5+10 секунд.
        """
        if (
            result.success
            or result.cancelled
            or result.paused
            or result.error_message is None
        ):
            return False
        if _BOT_WALL_RE.search(result.error_message) is not None:
            return False
        return _TRANSIENT_HTTP_RE.search(result.error_message) is not None

    @staticmethod
    def _should_retry_without_impersonation(result: RunResult) -> bool:
        """Пробовать ли после неудачи с --impersonate ещё раз без флага.

        Бот-стена по IP от impersonation не лечится, а без флага YouTube шлёт
        её ещё охотнее — попытку не тратим. Ошибка про impersonation/curl_cffi
        или упорные 403/429 (флаг не помог после всех ретраев; дрейф отпечатка,
        смена антибот-политик) — повод для одной попытки без флага.
        """
        if (
            result.success
            or result.cancelled
            or result.paused
            or result.error_message is None
        ):
            return False
        if _BOT_WALL_RE.search(result.error_message) is not None:
            return False
        if _IMPERSONATE_ERROR_RE.search(result.error_message) is not None:
            return True
        return _TRANSIENT_HTTP_RE.search(result.error_message) is not None

    @classmethod
    def _run_once(
        cls,
        item: DownloadItem,
        config,
        on_progress: Callable[[int], None],
        on_title: Callable[[str], None],
        should_pause: Optional[Callable[[], bool]] = None,
        cancel_event: Optional[threading.Event] = None,
        impersonate: bool = True,
    ) -> RunResult:
        args = cls.build_args(item, config, impersonate=impersonate)
        cls._log_yt_dlp_version(args[0])
        audio = cls._is_audio(item, config)
        log.info("yt-dlp start: %s", " ".join(args[1:]))
        try:
            process = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=_yt_dlp_env(),
                bufsize=1,
                universal_newlines=True,
                **platform_module.no_window_kwargs(),
            )
        except Exception as exc:  # pragma: no cover - tested via mock
            return RunResult(
                item_id=item.id,
                success=False,
                error_message=f"Failed to start yt-dlp: {exc}",
            )

        title_extracted = ""
        file_title = ""
        last_path = ""
        reported_title = ""
        expect_merge = False
        playlist = bool(item.type == DownloadType.PLAYLIST and config.playlists_enabled)
        error_tail: deque[str] = deque(maxlen=ERROR_TAIL_LINES)
        cancelled = False
        try:
            for line in process.stdout:  # type: ignore[union-attr]
                if should_pause is not None and should_pause():
                    try:
                        process.terminate()
                    except Exception:
                        pass
                    return RunResult(
                        item_id=item.id,
                        success=False,
                        paused=True,
                        title=title_extracted or file_title or item.title,
                        error_message="Paused: network connectivity lost",
                    )

                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    try:
                        process.terminate()
                    except Exception:
                        pass
                    break

                line = line.rstrip()
                if line and not _PROGRESS_RE.search(line):
                    error_tail.append(line)
                progress_match = _PROGRESS_RE.search(line)
                if progress_match:
                    percent = float(progress_match.group("percent"))
                    on_progress(int(percent))
                    continue

                formats_match = _FORMATS_RE.search(line)
                if formats_match:
                    # При выборе «видео+аудио» yt-dlp сначала пишет временные
                    # потоки .f<id>; итоговое имя появится в строке [Merger].
                    expect_merge = "+" in formats_match.group("formats")

                playlist_match = _PLAYLIST_START_RE.match(line)
                if playlist_match is not None and playlist:
                    title_extracted = playlist_match.group("title").strip()
                    if title_extracted and title_extracted != reported_title:
                        reported_title = title_extracted
                        on_title(title_extracted)

                final_path = ""
                destination_match = _DESTINATION_RE.match(line)
                if destination_match is not None:
                    if not expect_merge:
                        final_path = destination_match.group("path")
                else:
                    merger_match = _MERGER_RE.match(line)
                    if merger_match is not None:
                        final_path = merger_match.group("path")
                        expect_merge = False
                    else:
                        extract_match = _EXTRACT_AUDIO_RE.match(line)
                        if extract_match is not None:
                            final_path = extract_match.group("path")
                            expect_merge = False
                        else:
                            already_match = _ALREADY_DOWNLOADED_RE.match(line)
                            if already_match is not None:
                                final_path = already_match.group("path")

                if final_path:
                    last_path = final_path.strip()
                    file_title = cls._display_title(
                        cls._title_from_path(last_path), audio
                    )
                    # У плейлиста заголовок — имя списка, а не последнего ролика.
                    if not playlist and file_title and file_title != reported_title:
                        title_extracted = file_title
                        reported_title = file_title
                        on_title(file_title)
        finally:
            process.stdout.close()  # type: ignore[union-attr]
            try:
                return_code = process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    process.kill()
                except Exception:
                    pass
                return_code = process.wait(timeout=5)

        effective_title = title_extracted or file_title or item.title
        final_dir = os.path.dirname(last_path) if last_path else ""

        if cancelled:
            return RunResult(
                item_id=item.id,
                success=False,
                cancelled=True,
                title=effective_title,
                error_message="Cancelled",
            )

        if return_code == 0:
            log.info("yt-dlp done: %s", effective_title or item.url)
            return RunResult(
                item_id=item.id,
                success=True,
                title=effective_title,
                path=final_dir or config.download_path,
            )

        error_msg = format_error_tail(list(error_tail)) or (
            f"yt-dlp exited with code {return_code}"
        )
        log.warning("yt-dlp failed (rc=%d): %s — %s", return_code, item.url, error_msg)
        return RunResult(
            item_id=item.id,
            success=False,
            title=effective_title,
            error_message=error_msg,
        )

    @staticmethod
    def run_in_thread(
        item: DownloadItem,
        config,
        on_progress: Callable[[int], None],
        on_title: Callable[[str], None],
        on_complete: Callable[[RunResult], None],
        should_pause: Optional[Callable[[], bool]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> None:
        """Convenience: spawn a GLib.Thread that runs yt-dlp and reports back."""

        def _thread_worker(_data=None) -> None:
            result = YtDlpRunner.run(
                item,
                config,
                on_progress=lambda pct: GLib.idle_add(on_progress, pct),
                on_title=lambda title: GLib.idle_add(on_title, title),
                should_pause=should_pause,
                cancel_event=cancel_event,
            )
            GLib.idle_add(on_complete, result)

        GLib.Thread.new(None, _thread_worker, None)
