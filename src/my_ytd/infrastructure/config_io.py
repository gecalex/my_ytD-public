import os
import tomllib

import tomli_w

from . import platform_paths

DEFAULT_CONFIG = {
    "general": {
        "download_path": platform_paths.DEFAULT_DOWNLOAD_PATH,
        "max_parallel": 3,
        # Пусто — авто: yazi в новом окне kitty, иначе xdg-open.
        # Пример: "kitty --directory {path} yazi".
        "open_folder_command": "",
    },
    "youtube": {
        "playlists": False,
        # Сколько первых роликов брать из плейлиста/канала (0 — без лимита).
        "playlist_limit": 50,
        "subtitles": False,
        "video_format": "bestvideo+bestaudio/mp4",
        "quality": "best",
    },
    "rutube": {
        "quality": "1440p",
    },
    "vk": {
        "quality": "1440p",
    },
    "sources": {
        "youtube": True,
        "rutube": True,
        "vk": True,
    },
    "clipboard": {
        # False — ссылка из буфера ждёт выбора (скачать / только аудио / пропустить).
        # True — качать сразу, как раньше.
        "auto_download": False,
    },
    "network": {
        # Пусто — берём HTTPS_PROXY из окружения (обратная совместимость).
        "proxy": "",
    },
    "audio": {
        "audio_mode": False,
        "audio_format": "mp3",
        "bitrate": "192k",
    },
    "notifications": {
        "on_url_detected": True,
        "on_download_start": True,
        "on_download_complete": True,
        "on_download_error": True,
        "on_download_paused": True,
        "on_download_resumed": True,
        "on_low_disk_space": True,
    },
    "resilience": {
        "min_free_space_mb": 100,
        "connectivity_probe_interval_seconds": 30,
    },
}

CONFIG_DIR = platform_paths.config_dir()
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.toml")


def _deep_copy(value):
    if isinstance(value, dict):
        return {k: _deep_copy(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_deep_copy(v) for v in value]
    return value


def load_config(path: str | None = None) -> dict:
    if path is None:
        path = CONFIG_PATH
    dir_name = os.path.dirname(path) or "."
    if os.path.isfile(dir_name):
        os.remove(dir_name)
    os.makedirs(dir_name, exist_ok=True)

    if not os.path.exists(path):
        data = _deep_copy(DEFAULT_CONFIG)
        save_config(data, path)
        return data

    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (tomllib.TOMLDecodeError, OSError):
        data = _deep_copy(DEFAULT_CONFIG)
        save_config(data, path)
        return data

    changed = False
    for section, defaults in DEFAULT_CONFIG.items():
        if section not in data or not isinstance(data.get(section), dict):
            data[section] = _deep_copy(defaults)
            changed = True
        else:
            for key, value in defaults.items():
                if key not in data[section]:
                    data[section][key] = _deep_copy(value)
                    changed = True
    if changed:
        save_config(data, path)

    general = data.get("general")
    if isinstance(general, dict):
        download_path = general.get(
            "download_path", DEFAULT_CONFIG["general"]["download_path"]
        )
        if not isinstance(download_path, str):
            download_path = DEFAULT_CONFIG["general"]["download_path"]
            general["download_path"] = download_path
            save_config(data, path)
        download_path = os.path.expanduser(download_path)
        if os.path.isfile(download_path):
            download_path = os.path.expanduser(
                DEFAULT_CONFIG["general"]["download_path"]
            )
            general["download_path"] = download_path
            save_config(data, path)
        try:
            os.makedirs(download_path, exist_ok=True)
        except OSError:
            download_path = os.path.expanduser(
                DEFAULT_CONFIG["general"]["download_path"]
            )
            general["download_path"] = download_path
            save_config(data, path)
            os.makedirs(download_path, exist_ok=True)

    return data


def save_config(data: dict, path: str | None = None) -> None:
    if path is None:
        path = CONFIG_PATH
    dir_name = os.path.dirname(path) or "."
    os.makedirs(dir_name, exist_ok=True)
    tmp_path = f"{path}.tmp"
    try:
        with open(tmp_path, "wb") as f:
            tomli_w.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise
