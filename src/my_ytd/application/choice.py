"""Выбор пользователя для ссылки, найденной в буфере: скачать, только аудио, пропустить.

Один и тот же вход для уведомления (кнопки демона), главного окна и тестов.
"""

from __future__ import annotations

from typing import Optional

from .models import Status
from .queue_store import QueueStore

CHOICE_VIDEO = "video"
CHOICE_AUDIO = "audio"
CHOICE_SKIP = "skip"
CHOICES = (CHOICE_VIDEO, CHOICE_AUDIO, CHOICE_SKIP)


def apply_choice(store: QueueStore, item_id: str, choice: str) -> bool:
    """Применить выбор к элементу, который ждёт решения. False — элемента нет
    или он уже не ждёт выбора (например, пользователь ответил в другом месте)."""
    if choice not in CHOICES:
        raise ValueError(f"unknown choice: {choice}")
    item = store.get(item_id)
    if item is None or item.status != Status.AWAITING_CHOICE:
        return False
    if choice == CHOICE_SKIP:
        store.remove(item_id)
        return True
    store.update(
        item_id,
        status=Status.PENDING,
        audio_only=(choice == CHOICE_AUDIO),
    )
    return True


def encode_action_target(choice: str, item_id: str) -> str:
    return f"{choice}|{item_id}"


def decode_action_target(value: str) -> Optional[tuple[str, str]]:
    choice, sep, item_id = value.partition("|")
    if not sep or choice not in CHOICES or not item_id:
        return None
    return choice, item_id
