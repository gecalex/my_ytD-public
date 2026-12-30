import pytest

from my_ytd.application.models import DownloadType
from my_ytd.application.sources import (
    RUTUBE,
    SOURCES,
    VK,
    YOUTUBE,
    default_source_for_url,
    match_url,
    source_by_id,
    source_for_url,
)

RUTUBE_ID = "d0cf835a93aa97ab43db0c1bc1d8578c"


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube"),
        ),
        (
            "https://youtu.be/dQw4w9WgXcQ",
            ("https://youtu.be/dQw4w9WgXcQ", "youtube"),
        ),
        (
            "https://www.youtube.com/playlist?list=PL123",
            ("https://www.youtube.com/playlist?list=PL123", "youtube"),
        ),
        (
            f"https://rutube.ru/video/{RUTUBE_ID}/",
            (f"https://rutube.ru/video/{RUTUBE_ID}/", "rutube"),
        ),
        (
            f"https://www.rutube.ru/video/{RUTUBE_ID}",
            (f"https://www.rutube.ru/video/{RUTUBE_ID}", "rutube"),
        ),
        (
            f"https://rutube.ru/video/private/{RUTUBE_ID}/",
            (f"https://rutube.ru/video/private/{RUTUBE_ID}/", "rutube"),
        ),
        (
            f"https://rutube.ru/shorts/{RUTUBE_ID}/",
            (f"https://rutube.ru/shorts/{RUTUBE_ID}/", "rutube"),
        ),
        (
            "https://rutube.ru/play/embed/123456",
            ("https://rutube.ru/play/embed/123456", "rutube"),
        ),
        (
            "https://rutube.ru/video/embed/654321",
            ("https://rutube.ru/video/embed/654321", "rutube"),
        ),
        (
            "https://rutube.ru/plst/246941/",
            ("https://rutube.ru/plst/246941/", "rutube"),
        ),
        (
            "https://rutube.ru/channel/12345/",
            ("https://rutube.ru/channel/12345/", "rutube"),
        ),
        (
            "https://rutube.ru/channel/12345/videos",
            ("https://rutube.ru/channel/12345/videos", "rutube"),
        ),
        (
            "https://rutube.ru/u/gazprom/",
            ("https://rutube.ru/u/gazprom/", "rutube"),
        ),
        (
            f"https://rutube.ru/video/{RUTUBE_ID}/?utm_source=tg",
            (f"https://rutube.ru/video/{RUTUBE_ID}/?utm_source=tg", "rutube"),
        ),
    ],
)
def test_match_supported_urls(text, expected):
    assert match_url(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "https://rutube.ru/live/video/abc123/",
        f"https://rutube.ru/live/video/{RUTUBE_ID}/",
        "https://rutube.ru/u/my-channel/",
        "https://rutube.ru/tags/video/abc123/",
        "https://example.com/video/abc",
        "просто текст без ссылки",
        "",
    ],
)
def test_rejects_unsupported_or_foreign_urls(text):
    assert match_url(text) is None


def test_strips_trailing_punctuation():
    text = f"Смотри: https://rutube.ru/video/{RUTUBE_ID}/, круто"
    assert match_url(text) == (f"https://rutube.ru/video/{RUTUBE_ID}/", "rutube")


def test_registry_policy_values():
    assert YOUTUBE.probe_url == "https://www.youtube.com/generate_204"
    assert YOUTUBE.impersonate == "chrome"
    assert RUTUBE.probe_url == "https://rutube.ru/"
    assert RUTUBE.impersonate is None
    assert VK.probe_url == "https://vkvideo.ru/"
    assert VK.impersonate is None
    assert [source.id for source in SOURCES] == ["youtube", "rutube", "vk"]


def test_source_by_id_and_unknown_id():
    assert source_by_id("rutube") is RUTUBE
    assert source_by_id("vk") is VK
    with pytest.raises(ValueError):
        source_by_id("vimeo")


def test_source_for_url_and_default():
    assert source_for_url(f"https://rutube.ru/video/{RUTUBE_ID}/") is RUTUBE
    assert source_for_url("https://youtu.be/x") is YOUTUBE
    assert source_for_url("https://vkvideo.ru/video-18403220_456239696") is VK
    assert source_for_url("https://example.com/x") is None
    assert default_source_for_url(f"https://rutube.ru/video/{RUTUBE_ID}/") == "rutube"
    assert default_source_for_url("https://example.com/x") == "youtube"
    assert default_source_for_url("https://vk.com/video-1_2") == "vk"


def test_classify():
    assert (
        YOUTUBE.classify("https://www.youtube.com/watch?v=1&list=PL1")
        == DownloadType.PLAYLIST
    )
    assert (
        YOUTUBE.classify("https://www.youtube.com/playlist?list=PL1")
        == DownloadType.PLAYLIST
    )
    assert YOUTUBE.classify("https://youtu.be/1") == DownloadType.VIDEO
    assert (
        RUTUBE.classify(f"https://rutube.ru/video/{RUTUBE_ID}/") == DownloadType.VIDEO
    )
    assert RUTUBE.classify("https://rutube.ru/plst/246941/") == DownloadType.PLAYLIST
    assert RUTUBE.classify("https://rutube.ru/channel/12345/") == DownloadType.PLAYLIST
    assert RUTUBE.classify("https://rutube.ru/u/gazprom/") == DownloadType.PLAYLIST
    assert (
        VK.classify("https://vkvideo.ru/video-18403220_456239696") == DownloadType.VIDEO
    )
    assert VK.classify("https://vk.com/clip-74006511_456247211") == DownloadType.VIDEO
    assert (
        VK.classify("https://vk.com/video-93049196_456239755?list=ln-abc")
        == DownloadType.VIDEO
    )
    assert (
        VK.classify("https://vkvideo.ru/playlist/-204353299_426")
        == DownloadType.PLAYLIST
    )
    assert (
        VK.classify("https://vk.com/video/playlist/-174476437_2")
        == DownloadType.PLAYLIST
    )


@pytest.mark.parametrize(
    "text",
    [
        # 33-й hex-символ: это уже не Rutube-ID, обрезать его нельзя.
        "https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578cz/",
        "https://rutube.ru/shorts/d0cf835a93aa97ab43db0c1bc1d8578cz/",
        # embed-ID — только цифры.
        "https://rutube.ru/play/embed/123abc",
        "https://rutube.ru/channel/123abc/",
    ],
)
def test_partial_ids_are_not_matched(text):
    assert match_url(text) is None


def test_takes_earliest_link_in_text():
    """Ссылки двух источников: берём ту, что раньше в тексте, а не по приоритету."""
    text = f"сначала https://rutube.ru/video/{RUTUBE_ID}/ потом https://youtu.be/dQw4w9WgXcQ"
    assert match_url(text) == (f"https://rutube.ru/video/{RUTUBE_ID}/", "rutube")


def test_rutube_shorts_normalized_to_video():
    """yt-dlp не знает /shorts/ и идёт generic-фолбэком; тот же id есть в /video/."""
    url = f"https://rutube.ru/shorts/{RUTUBE_ID}/"
    assert RUTUBE.normalize(url) == f"https://rutube.ru/video/{RUTUBE_ID}/"
    assert (
        YOUTUBE.normalize("https://youtu.be/dQw4w9WgXcQ")
        == "https://youtu.be/dQw4w9WgXcQ"
    )


def test_rutube_download_url_requests_4k():
    """Плеер Rutube ставит ?4k=true; без него балансер отдаёт только 1080p."""
    url = f"https://rutube.ru/video/{RUTUBE_ID}/"
    assert RUTUBE.download_url(url) == f"https://rutube.ru/video/{RUTUBE_ID}/?4k=true"


def test_rutube_download_url_keeps_share_query():
    url = f"https://rutube.ru/video/{RUTUBE_ID}/?r=wd"
    assert (
        RUTUBE.download_url(url) == f"https://rutube.ru/video/{RUTUBE_ID}/?r=wd&4k=true"
    )


def test_rutube_download_url_skips_playlists_and_channels():
    for url in ("https://rutube.ru/plst/123/", "https://rutube.ru/channel/123/"):
        assert RUTUBE.download_url(url) == url


def test_rutube_shorts_download_url_gets_4k_after_normalize():
    url = f"https://rutube.ru/shorts/{RUTUBE_ID}/"
    assert RUTUBE.download_url(url) == f"https://rutube.ru/video/{RUTUBE_ID}/?4k=true"


def test_youtube_download_url_unchanged():
    url = "https://youtu.be/dQw4w9WgXcQ"
    assert YOUTUBE.download_url(url) == url


@pytest.mark.parametrize(
    "text",
    [
        "https://vk.com/video-18403220_456239696",
        "https://vk.com/video205387401_165548505",
        "https://vkvideo.ru/video-18403220_456239696",
        "https://m.vk.com/video-123_456",
        "https://new.vk.com/video-123_456",
        "https://vksport.vkvideo.ru/video-124096712_456240773",
        "https://vk.ru/video-220754053_456242564",
        "https://vk.com/clip-74006511_456247211",
        "https://vk.com/clip30014565_456240946",
        "https://vkvideo.ru/clip-46346559_456239132",
        "https://vk.com/video_ext.php?oid=-77521&id=162222515&hash=87b046504ccd8bfa",
        "https://vk.com/videos-77521?z=video-77521_162222515%2Fclub77521",
        "https://vk.com/feed?z=video-43215063_166094326%2Fbb50cacd3177146d7a",
        "https://vk.com/clips-74006511?z=clip-74006511_456247211",
        "https://vk.com/video?z=video-123_456",
        "https://vk.com/video-93049196_456239755?list=ln-cBjJ7S4jYYx3ADnmDT",
        "https://vkvideo.ru/playlist/-204353299_426",
        "https://vk.com/video/playlist/-174476437_2",
        "https://vkvideo.ru/playlist/-51890028_-2",
    ],
)
def test_vk_urls_are_matched(text):
    assert match_url(text) == (text, "vk")


@pytest.mark.parametrize(
    "text",
    [
        # Каналы @name: экстрактор yt-dlp 2026.12.12 падает на них — не берём.
        "https://vk.com/video/@mobidevices",
        "https://vkvideo.ru/@mobidevices",
        "https://vk.com/video/@mobidevices?section=uploaded",
        # Live VK Play — вне области (загрузка шла бы до конца эфира).
        "https://live.vkvideo.ru/panterka",
        # Записи на стене и прочие ссылки VK — не видео.
        "https://vk.com/wall-123_456",
        "https://vk.com/feed",
        "https://vk.cc/abc",
        # Неполные id.
        "https://vk.com/video-123",
        "https://vk.com/video-123_456abc",
        "https://vkvideo.ru/playlist/-123",
    ],
)
def test_vk_unsupported_urls_are_rejected(text):
    assert match_url(text) is None


def test_vk_link_is_found_in_surrounding_text():
    text = "глянь https://vkvideo.ru/video-123_456, прикольно"
    assert match_url(text) == ("https://vkvideo.ru/video-123_456", "vk")


def test_vk_takes_earliest_link_against_other_sources():
    text = "сначала https://vk.com/video-1_2 потом https://youtu.be/dQw4w9WgXcQ"
    assert match_url(text) == ("https://vk.com/video-1_2", "vk")
