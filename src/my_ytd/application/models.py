from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import Optional


class Status(Enum):
    # Ссылка найдена в буфере, пользователь ещё не выбрал режим загрузки.
    AWAITING_CHOICE = auto()
    PENDING = auto()
    DOWNLOADING = auto()
    PAUSED = auto()
    COMPLETED = auto()
    FAILED = auto()
    CANCELLED = auto()


class DownloadType(Enum):
    VIDEO = auto()
    AUDIO = auto()
    PLAYLIST = auto()


@dataclass(frozen=True, slots=True)
class DownloadItem:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    url: str = ""
    title: str = ""
    type: DownloadType = DownloadType.VIDEO
    source: str = "youtube"
    status: Status = Status.PENDING
    # Режим, выбранный для элемента: только аудио (формат — из настроек [audio]).
    audio_only: bool = False
    progress: int = 0
    error_message: Optional[str] = None
    path: Optional[str] = None
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
