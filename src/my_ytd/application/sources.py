"""Реестр политик источников загрузок.

Единственное место в приложении, где источники различаются: какие URL им
принадлежат, нужен ли им прокси, какой TLS-impersonate включать и когда ссылка
означает плейлист. Слои (модель, раннер, сеть, UI) работают с `DownloadItem.source`
и этим реестром, а не с именами источников по месту.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .models import DownloadType

# Хвост ссылки: пунктуация, которой люди обрамляют URL в тексте, в ссылку не входит.
_TAIL_CHAR = r"[^\s\.,;:!?\"')\]]"
_TAIL_ANY = _TAIL_CHAR + "*"
_TAIL_ONE = _TAIL_CHAR + "+"

# Необязательный завершающий слэш и query-строка (utm и т.п.).
_RUTUBE_SUFFIX = rf"(?:/)?(?:\?{_TAIL_ANY})?"

_RUTUBE_ID = r"[0-9a-f]{32}"

_YOUTUBE_PATTERNS = (
    re.compile(
        rf"https?://(?:[a-z0-9-]+\.)?youtube\.com/watch[?#]{_TAIL_ANY}(?:\bv={_TAIL_ONE})",
        re.IGNORECASE,
    ),
    re.compile(
        rf"https?://(?:[a-z0-9-]+\.)?youtube\.com/playlist[?#]{_TAIL_ANY}(?:\blist={_TAIL_ONE})",
        re.IGNORECASE,
    ),
    re.compile(
        r"https?://youtu\.be/[^\s?#\.,;:!?\"')\]]+(?:\?[^\s#\.,;:!?\"')\]]+)?",
        re.IGNORECASE,
    ),
)

# VK Видео: vk.com / vkvideo.ru / vk.ru, включая m/new/vksport-поддомены.
_VK_HOST = r"(?:(?:m|new|vksport)\.)?vk(?:video)?\.(?:ru|com)"
_VK_SUFFIX = rf"(?:/)?(?:\?{_TAIL_ANY})?"

_VK_PATTERNS = (
    # Прямая ссылка на видео/клип: /video-123_456, /video123_456, /clip-…
    re.compile(
        rf"https?://{_VK_HOST}/(?:video|clip)-?\d+_\d+(?![0-9A-Za-z]){_VK_SUFFIX}",
        re.IGNORECASE,
    ),
    # Встраиваемый плеер: /video_ext.php?oid=…&id=…&hash=…
    re.compile(
        rf"https?://{_VK_HOST}/video_ext\.php\?{_TAIL_ONE}",
        re.IGNORECASE,
    ),
    # Форма z=: /feed?z=video-…, /videos-…?z=video-…, /clips-…?z=clip-…
    re.compile(
        rf"https?://{_VK_HOST}/[^\s?#]*\?{_TAIL_ANY}\bz=(?:video|clip)-?\d+_\d+"
        rf"(?![0-9A-Za-z]){_TAIL_ANY}",
        re.IGNORECASE,
    ),
    # Плейлисты: /playlist/-123_456 и /video/playlist/-123_2
    re.compile(
        rf"https?://{_VK_HOST}/(?:video/)?playlist/-?\d+_-?\d+(?![0-9A-Za-z]){_VK_SUFFIX}",
        re.IGNORECASE,
    ),
    # Каналы и пользователи (/@name) осознанно не принимаются: экстрактор
    # yt-dlp 2026.08.19/2026.12.12 падает на них с «Unable to extract cursor
    # data» (VK сменил разметку). Вернуть, когда апстрим починит.
)

# Одиночные видео, shorts, embed, плейлисты и каналы. Live-стримы
# поддерживаются extractor'ом yt-dlp, но осознанно не принимаются: загрузка
# идёт до конца эфира и может длиться бесконечно.
_RUTUBE_PATTERNS = (
    re.compile(
        rf"https?://(?:www\.)?rutube\.ru/video/(?:private/)?{_RUTUBE_ID}(?![0-9A-Za-z]){_RUTUBE_SUFFIX}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"https?://(?:www\.)?rutube\.ru/shorts/{_RUTUBE_ID}(?![0-9A-Za-z]){_RUTUBE_SUFFIX}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"https?://(?:www\.)?rutube\.ru/(?:video/|play/)?embed/\d+(?![0-9A-Za-z]){_RUTUBE_SUFFIX}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"https?://(?:www\.)?rutube\.ru/plst/\d+(?![0-9A-Za-z]){_RUTUBE_SUFFIX}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"https?://(?:www\.)?rutube\.ru/channel/\d+(?![0-9A-Za-z])(?:/(?:videos|shorts|playlists))?/?{_RUTUBE_SUFFIX}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"https?://(?:www\.)?rutube\.ru/u/\w+(?![-\w.])(?:/(?:videos|shorts|playlists))?/?{_RUTUBE_SUFFIX}",
        re.IGNORECASE,
    ),
)


@dataclass(frozen=True)
class Source:
    """Политика одного источника: URL, транспорт и классификация ссылки."""

    id: str
    label: str
    patterns: tuple[re.Pattern[str], ...]
    # Адрес, доступность которого означает «источник можно качать». Проба идёт
    # тем же маршрутом, что и загрузка (системная сеть/VPN или прокси из настроек).
    probe_url: str
    impersonate: Optional[str] = None
    playlist_pattern: Optional[re.Pattern[str]] = None
    # Нормализация URL перед передачей в yt-dlp (например, shorts → video).
    normalize_pattern: Optional[tuple[re.Pattern[str], str]] = None
    # Query-параметры, без которых yt-dlp теряет качество: Rutube отдаёт 4K/2K
    # только на `?4k=true` (плеер ставит его сам), по умолчанию — 1080p.
    download_query: tuple[tuple[str, str], ...] = ()

    def match(self, text: str) -> Optional[str]:
        """Вернуть ссылку источника из произвольного текста, иначе None."""
        if not text:
            return None
        for pattern in self.patterns:
            found = pattern.search(text)
            if found is not None:
                return found.group(0).rstrip(".,;:!?)]'\"")
        return None

    def normalize(self, url: str) -> str:
        """Привести ссылку к форме, которую лучше понимает yt-dlp."""
        if self.normalize_pattern is None:
            return url
        pattern, replacement = self.normalize_pattern
        return pattern.sub(replacement, url)

    def download_url(self, url: str) -> str:
        """URL для yt-dlp: нормализованный плюс обязательные query-параметры."""
        url = self.normalize(url)
        if not self.download_query or self.classify(url) is not DownloadType.VIDEO:
            return url
        parts = urlsplit(url)
        pairs = parse_qsl(parts.query, keep_blank_values=True)
        present = {key for key, _ in pairs}
        for key, value in self.download_query:
            if key not in present:
                pairs.append((key, value))
        return urlunsplit(parts._replace(query=urlencode(pairs)))

    def owns(self, url: str) -> bool:
        return self.match(url) is not None

    def classify(self, url: str) -> DownloadType:
        if self.playlist_pattern is not None and self.playlist_pattern.search(url):
            return DownloadType.PLAYLIST
        return DownloadType.VIDEO


YOUTUBE = Source(
    id="youtube",
    label="YouTube",
    patterns=_YOUTUBE_PATTERNS,
    probe_url="https://www.youtube.com/generate_204",
    impersonate="chrome",
    playlist_pattern=re.compile(r"list=|/playlist", re.IGNORECASE),
)

RUTUBE = Source(
    id="rutube",
    label="Rutube",
    patterns=_RUTUBE_PATTERNS,
    probe_url="https://rutube.ru/",
    impersonate=None,
    playlist_pattern=re.compile(r"/plst/|/channel/|/u/", re.IGNORECASE),
    # yt-dlp RutubeIE не знает /shorts/ и идёт через generic-фолбэк по разметке
    # страницы. Тот же id качается через /video/, поэтому нормализуем заранее.
    normalize_pattern=(
        re.compile(r"/shorts/(?=[0-9a-f]{32}(?:[/?#]|$))", re.IGNORECASE),
        "/video/",
    ),
    # Без 4k=true API Rutube отдаёт балансер максимум до 1920x1080; с ним —
    # 2560x1440 и 3840x2160 (плеер Rutube добавляет параметр сам).
    download_query=(("4k", "true"),),
)

VK = Source(
    id="vk",
    label="VK Видео",
    patterns=_VK_PATTERNS,
    probe_url="https://vkvideo.ru/",
    impersonate=None,
    # Плейлисты /playlist/… (в т.ч. /video/playlist/…). Каналы /@name пока
    # не поддерживаются (см. комментарий в _VK_PATTERNS).
    playlist_pattern=re.compile(r"/playlist/", re.IGNORECASE),
)

SOURCES: tuple[Source, ...] = (YOUTUBE, RUTUBE, VK)

_BY_ID = {source.id: source for source in SOURCES}


def source_by_id(source_id: str) -> Source:
    try:
        return _BY_ID[source_id]
    except KeyError as exc:
        raise ValueError(f"unknown source: {source_id}") from exc


def match_url(text: str) -> Optional[tuple[str, str]]:
    """Найти ссылку любого источника, самую раннюю в тексте: (url, source_id).

    Порядок источников в реестре решает только ничьи (одна и та же позиция),
    а не приоритет: буфер «rutube-ссылка, потом youtube» отдаёт Rutube, как
    старый единственный regex отдавал самую левую ссылку.
    """
    if not text:
        return None
    best: Optional[tuple[int, str, str]] = None
    for source in SOURCES:
        for pattern in source.patterns:
            found = pattern.search(text)
            if found is None:
                continue
            if best is None or found.start() < best[0]:
                best = (
                    found.start(),
                    found.group(0).rstrip(".,;:!?)]'\""),
                    source.id,
                )
    return None if best is None else (best[1], best[2])


def source_for_url(url: str) -> Optional[Source]:
    for source in SOURCES:
        if source.owns(url):
            return source
    return None


def default_source_for_url(url: str) -> str:
    """source_id для ссылки; неизвестные ссылки считаем YouTube (совместимость)."""
    source = source_for_url(url)
    return source.id if source is not None else YOUTUBE.id
