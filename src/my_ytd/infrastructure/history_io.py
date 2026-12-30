"""Хранение истории последних загрузок (JSON рядом с конфигом)."""

from __future__ import annotations

import json
import os
from typing import Any

from .config_io import CONFIG_DIR

HISTORY_PATH = os.path.join(CONFIG_DIR, "history.json")


def load_history(path: str | None = None) -> list[dict[str, Any]]:
    """Прочитать записи истории; битый или отсутствующий файл — пустой список."""
    if path is None:
        path = HISTORY_PATH
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [entry for entry in data if isinstance(entry, dict)]


def save_history(entries: list[dict[str, Any]], path: str | None = None) -> None:
    """Атомарно записать историю (temp + fsync + replace)."""
    if path is None:
        path = HISTORY_PATH
    dir_name = os.path.dirname(path) or "."
    os.makedirs(dir_name, exist_ok=True)
    tmp_path = f"{path}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise
