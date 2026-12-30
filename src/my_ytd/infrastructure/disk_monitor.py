import os
import shutil

from ..application.config_service import ConfigService


class DiskMonitor:
    """Reports free disk space for the configured download path."""

    def __init__(self, config_service: ConfigService):
        self._config = config_service

    @staticmethod
    def free_space(path: str) -> int:
        """Return free space in megabytes for the filesystem containing *path*.

        The configured download path may not exist yet (fresh setup before the
        first download); fall back to the nearest existing ancestor so a
        missing directory does not crash the scheduler.
        """
        expanded = os.path.expanduser(path or ".")
        if not expanded:
            expanded = "."
        while not os.path.exists(expanded):
            parent = os.path.dirname(expanded)
            if parent == expanded:
                break
            expanded = parent
        usage = shutil.disk_usage(expanded)
        return int(usage.free / (1024 * 1024))

    def has_enough_space(self, path: str | None = None) -> bool:
        """Return True if free space at *path* is at least ``min_free_space_mb``."""
        target = path if path is not None else self._config.download_path
        return self.free_space(target) >= self._config.min_free_space_mb
