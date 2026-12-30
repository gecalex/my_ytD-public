"""История последних загрузок: что скачалось, что упало и почему.

Хранится в `~/.config/my_ytd/history.json` (последние HISTORY_LIMIT записей).
Пишется из главного потока: оркестратор получает результат через GLib.idle_add.
"""

from __future__ import annotations

import dataclasses
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

import gi

gi.require_version("GObject", "2.0")

from gi.repository import GObject

from ..infrastructure.history_io import load_history, save_history

logger = logging.getLogger(__name__)

HISTORY_LIMIT = 50


@dataclasses.dataclass(frozen=True, slots=True)
class HistoryEntry:
    id: str
    url: str
    title: str = ""
    source: str = "youtube"
    audio_only: bool = False
    success: bool = False
    error_message: Optional[str] = None
    path: Optional[str] = None
    finished_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "HistoryEntry":
        """Толерантный разбор: лишние поля игнорируются, обязательны id и url."""
        if not isinstance(data.get("id"), str) or not isinstance(data.get("url"), str):
            raise ValueError("history entry requires string id and url")
        error_message = data.get("error_message")
        path = data.get("path")
        return cls(
            id=data["id"],
            url=data["url"],
            title=str(data.get("title") or ""),
            source=str(data.get("source") or "youtube"),
            audio_only=bool(data.get("audio_only", False)),
            success=bool(data.get("success", False)),
            error_message=error_message if isinstance(error_message, str) else None,
            path=path if isinstance(path, str) else None,
            finished_at=str(data.get("finished_at") or ""),
        )


class HistoryStore(GObject.GObject):
    """Список последних итогов загрузок, новые — первыми."""

    __gtype_name__ = "MyYtdHistoryStore"

    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, path: str | None = None, limit: int = HISTORY_LIMIT):
        super().__init__()
        self._path = path
        self._limit = max(1, int(limit))
        entries: list[HistoryEntry] = []
        for raw in load_history(path):
            try:
                entries.append(HistoryEntry.from_dict(raw))
            except (ValueError, TypeError):
                continue
        entries.sort(key=lambda entry: entry.finished_at, reverse=True)
        self._entries = entries[: self._limit]

    @property
    def limit(self) -> int:
        return self._limit

    def get_all(self) -> list[HistoryEntry]:
        return list(self._entries)

    def record(
        self,
        item,
        *,
        success: bool,
        error_message: Optional[str] = None,
        path: Optional[str] = None,
    ) -> HistoryEntry:
        """Добавить запись о завершённой загрузке (сверху списка)."""
        entry = HistoryEntry(
            # У записи свой id, а не id элемента очереди: один и тот же элемент
            # после «Повторить» может попасть в историю дважды, и удаление
            # одной записи не должно затрагивать другую.
            id=uuid.uuid4().hex,
            url=getattr(item, "url", ""),
            title=getattr(item, "title", "") or "",
            source=getattr(item, "source", "youtube") or "youtube",
            audio_only=bool(getattr(item, "audio_only", False)),
            success=bool(success),
            error_message=error_message,
            path=path or getattr(item, "path", None),
            finished_at=datetime.now(timezone.utc).isoformat(),
        )
        self._entries.insert(0, entry)
        del self._entries[self._limit :]
        self._save()
        self.emit("changed")
        return entry

    def clear(self) -> None:
        if not self._entries:
            return
        self._entries.clear()
        self._save()
        self.emit("changed")

    def remove(self, entry_id: str) -> bool:
        """Удалить одну запись истории по id; False, если такой нет."""
        for index, entry in enumerate(self._entries):
            if entry.id == entry_id:
                del self._entries[index]
                self._save()
                self.emit("changed")
                return True
        return False

    def _save(self) -> None:
        try:
            save_history([entry.to_dict() for entry in self._entries], self._path)
        except OSError as exc:
            logger.warning("could not persist download history: %s", exc)
