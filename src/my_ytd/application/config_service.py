import os

import gi

gi.require_version("GObject", "2.0")

from gi.repository import GObject

from ..infrastructure.config_io import DEFAULT_CONFIG, load_config, save_config


class ConfigService(GObject.GObject):
    __gtype_name__ = "MyYtdConfigService"

    __gsignals__ = {
        "config-changed": (GObject.SignalFlags.RUN_FIRST, None, (str, object)),
    }

    def __init__(self):
        super().__init__()
        try:
            self._data = load_config()
        except Exception:
            self._data = {
                k: dict(v) if isinstance(v, dict) else v
                for k, v in DEFAULT_CONFIG.items()
            }

    def get(self, key_path: str, default=None):
        if key_path is None:
            return default
        *parts, last = key_path.split(".")
        data = self._data
        for part in parts:
            data = data.get(part, {})
            if not isinstance(data, dict):
                return default
        return data.get(last, default)

    def set(self, key_path: str, value) -> None:
        if key_path is None:
            return
        *parts, last = key_path.split(".")
        data = self._data
        for part in parts:
            if part not in data or not isinstance(data[part], dict):
                data[part] = {}
            data = data[part]
        data[last] = value
        try:
            save_config(self._data)
        except OSError:
            pass
        self.emit("config-changed", key_path, value)

    @property
    def download_path(self):
        default = DEFAULT_CONFIG["general"]["download_path"]
        value = self._data.get("general", {}).get("download_path", default)
        if not isinstance(value, str) or not value.strip():
            value = default
        expanded = os.path.expanduser(value.strip())
        # Путь-файл (или пустая строка после expanduser) сломал бы yt-dlp:
        # падаем на путь по умолчанию, как это делает load_config.
        if not expanded or os.path.isfile(expanded):
            expanded = os.path.expanduser(default)
        return expanded

    @property
    def max_parallel(self):
        value = self._data.get("general", {}).get(
            "max_parallel", DEFAULT_CONFIG["general"]["max_parallel"]
        )
        try:
            return max(1, int(value))
        except (TypeError, ValueError):
            return DEFAULT_CONFIG["general"]["max_parallel"]

    @property
    def open_folder_command(self) -> str:
        value = self._data.get("general", {}).get(
            "open_folder_command",
            DEFAULT_CONFIG["general"]["open_folder_command"],
        )
        if not isinstance(value, str):
            return ""
        return value.strip()

    @property
    def proxy(self):
        value = self._data.get("network", {}).get(
            "proxy", DEFAULT_CONFIG["network"]["proxy"]
        )
        if not isinstance(value, str):
            return None
        return value.strip() or None

    @property
    def clipboard_auto_download(self) -> bool:
        return bool(
            self._data.get("clipboard", {}).get(
                "auto_download", DEFAULT_CONFIG["clipboard"]["auto_download"]
            )
        )

    def source_enabled(self, source_id: str) -> bool:
        return bool(
            self._data.get("sources", {}).get(
                source_id, DEFAULT_CONFIG["sources"].get(source_id, True)
            )
        )

    @property
    def playlists_enabled(self):
        return self._data.get("youtube", {}).get(
            "playlists", DEFAULT_CONFIG["youtube"]["playlists"]
        )

    @property
    def playlist_limit(self) -> int:
        value = self._data.get("youtube", {}).get(
            "playlist_limit", DEFAULT_CONFIG["youtube"]["playlist_limit"]
        )
        try:
            value = int(value)
        except (TypeError, ValueError):
            return DEFAULT_CONFIG["youtube"]["playlist_limit"]
        return max(0, value)

    @property
    def subtitles_enabled(self):
        return self._data.get("youtube", {}).get(
            "subtitles", DEFAULT_CONFIG["youtube"]["subtitles"]
        )

    @property
    def video_format(self):
        return self._data.get("youtube", {}).get(
            "video_format", DEFAULT_CONFIG["youtube"]["video_format"]
        )

    @property
    def quality(self):
        return self._data.get("youtube", {}).get(
            "quality", DEFAULT_CONFIG["youtube"]["quality"]
        )

    @property
    def rutube_quality(self):
        return self._data.get("rutube", {}).get(
            "quality", DEFAULT_CONFIG["rutube"]["quality"]
        )

    @property
    def vk_quality(self):
        return self._data.get("vk", {}).get("quality", DEFAULT_CONFIG["vk"]["quality"])

    def quality_for(self, source_id: str) -> str:
        """Качество по источнику: у Rutube и VK своя настройка, у YouTube — своя."""
        if source_id == "rutube":
            return self.rutube_quality
        if source_id == "vk":
            return self.vk_quality
        return self.quality

    @property
    def audio_mode(self):
        return self._data.get("audio", {}).get(
            "audio_mode", DEFAULT_CONFIG["audio"]["audio_mode"]
        )

    @property
    def audio_format(self):
        return self._data.get("audio", {}).get(
            "audio_format", DEFAULT_CONFIG["audio"]["audio_format"]
        )

    @property
    def audio_bitrate(self):
        return self._data.get("audio", {}).get(
            "bitrate", DEFAULT_CONFIG["audio"]["bitrate"]
        )

    @property
    def min_free_space_mb(self):
        value = self._data.get("resilience", {}).get(
            "min_free_space_mb", DEFAULT_CONFIG["resilience"]["min_free_space_mb"]
        )
        try:
            return max(0, int(value))
        except (TypeError, ValueError):
            return DEFAULT_CONFIG["resilience"]["min_free_space_mb"]

    @property
    def connectivity_probe_interval_seconds(self):
        value = self._data.get("resilience", {}).get(
            "connectivity_probe_interval_seconds",
            DEFAULT_CONFIG["resilience"]["connectivity_probe_interval_seconds"],
        )
        try:
            return max(1, int(value))
        except (TypeError, ValueError):
            return DEFAULT_CONFIG["resilience"]["connectivity_probe_interval_seconds"]
