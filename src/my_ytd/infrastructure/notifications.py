from __future__ import annotations

import logging
import os
from typing import Optional

import gi

gi.require_version("Gio", "2.0")

from gi.repository import Gio, GLib

from ..application.choice import (
    CHOICE_AUDIO,
    CHOICE_SKIP,
    CHOICE_VIDEO,
    encode_action_target,
)
from ..application.models import DownloadItem, Status
from . import platform as platform_module

logger = logging.getLogger(__name__)

# Действие приложения, которое обрабатывает кнопки уведомления выбора.
CHOICE_ACTION = "app.choose"


_MAX_REASON_LENGTH = 200
_URL_SNIP_LENGTH = 60


def session_bus_available() -> bool:
    """Есть ли сессионная шина D-Bus: через неё на Linux идут уведомления."""
    if os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return True
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    return bool(runtime) and os.path.exists(os.path.join(runtime, "bus"))


class NotificationService:
    """Emits Gio.Notification for queue events gated by config toggles."""

    def __init__(self, application, config, queue_store):
        self._app = application
        self._config = config
        self._queue_store = queue_store
        self._started_ids: set[str] = set()
        self._finished_ids: set[str] = set()
        self._paused_ids: set[str] = set()
        self._item_added_handler = queue_store.connect(
            "item-added", self._on_item_added
        )
        self._item_updated_handler = queue_store.connect(
            "item-updated", self._on_item_updated
        )
        self._item_removed_handler = queue_store.connect(
            "item-removed", self._on_item_removed
        )
        self._low_disk_handler = queue_store.connect(
            "low-disk-space", self._on_low_disk_space
        )

    def shutdown(self) -> None:
        if self._item_added_handler:
            self._queue_store.disconnect(self._item_added_handler)
            self._item_added_handler = 0
        if self._item_updated_handler:
            self._queue_store.disconnect(self._item_updated_handler)
            self._item_updated_handler = 0
        if self._item_removed_handler:
            self._queue_store.disconnect(self._item_removed_handler)
            self._item_removed_handler = 0
        if self._low_disk_handler:
            self._queue_store.disconnect(self._low_disk_handler)
            self._low_disk_handler = 0

    def _is_enabled(self, toggle: str) -> bool:
        # Unknown toggles default to True only if absent from config; rely on
        # Config backfilling defaults so real usage is predictable.
        value = self._config.get(f"notifications.{toggle}")
        if value is None:
            return True
        return bool(value)

    @staticmethod
    def choice_notification_id(item_id: str) -> str:
        return f"my_ytd-choice-{item_id}"

    def _send(
        self,
        notification_id: str,
        title: str,
        body: str,
        buttons: tuple[tuple[str, str], ...] = (),
    ) -> None:
        if self._app is None:
            return
        kind = platform_module.current_os()
        if not platform_module.notifications_supported():
            logger.debug(
                "notifications are not supported on %s; skipping %s",
                kind,
                notification_id,
            )
            return
        if (
            kind == platform_module.LINUX
            and isinstance(self._app, Gio.Application)
            and not session_bus_available()
        ):
            # На Linux Gio.Notification идёт через D-Bus org.freedesktop.Notifications;
            # без сессионной шины отправлять некуда — пишем в журнал и живём дальше.
            # На Windows шина не нужна: работает встроенный Win32-бэкенд GLib.
            logger.debug(
                "no D-Bus session bus; skipping notification %s", notification_id
            )
            return
        if kind == platform_module.WINDOWS and buttons:
            # Win32-бэкенд GLib показывает простой тост и не умеет кнопки действий
            # (GNotification.add_button он игнорирует с предупреждением). Кнопки
            # убираем, а пользователю говорим, где сделать выбор.
            body = f"{body}\nВыбери действие в окне my_ytD"
            buttons = ()
        notification = Gio.Notification.new(title)
        notification.set_body(body)
        for label, target in buttons:
            notification.add_button_with_target(
                label, CHOICE_ACTION, GLib.Variant("s", target)
            )
        # GNotification does not expose getters for title/body in PyGObject,
        # and GObject data methods are unsupported. Attach plain Python attributes
        # so tests can inspect emitted notifications without a real daemon.
        notification.my_ytd_title = title
        notification.my_ytd_body = body
        notification.my_ytd_buttons = tuple(buttons)
        try:
            self._app.send_notification(notification_id, notification)
        except Exception as exc:
            # Notification delivery failures must not break the main loop or
            # download orchestration. Log and continue.
            logger.warning("failed to send notification %r: %s", notification_id, exc)

    @staticmethod
    def _display_title(item: DownloadItem) -> str:
        if item.title:
            return item.title
        url = item.url
        if len(url) > _URL_SNIP_LENGTH:
            url = url[: _URL_SNIP_LENGTH - 1] + "…"
        return url

    @staticmethod
    def _snip_reason(reason: Optional[str]) -> str:
        if not reason or not reason.strip():
            return "неизвестная ошибка"
        reason = reason.strip()
        if len(reason) > _MAX_REASON_LENGTH:
            reason = reason[: _MAX_REASON_LENGTH - 1] + "…"
        return reason

    def _emit(self, notification_id: str, title: str, body: str) -> None:
        # Wrapper so tests can spy on calls without relying on Gio internals.
        self._send(notification_id, title, body)

    def _withdraw(self, notification_id: str) -> None:
        if self._app is None:
            return
        try:
            self._app.withdraw_notification(notification_id)
        except Exception:
            pass

    def _send_choice(self, item: DownloadItem) -> None:
        """Уведомление с тремя кнопками: скачать, только аудио, пропустить."""
        buttons = (
            ("Скачать", encode_action_target(CHOICE_VIDEO, item.id)),
            ("Только аудио", encode_action_target(CHOICE_AUDIO, item.id)),
            ("Пропустить", encode_action_target(CHOICE_SKIP, item.id)),
        )
        self._send(
            self.choice_notification_id(item.id),
            "Ссылка из буфера",
            self._display_title(item),
            buttons=buttons,
        )

    def _on_item_added(self, _store, item_id: str) -> None:
        if not self._is_enabled("on_url_detected"):
            return
        item = self._queue_store.get(item_id)
        if item is None:
            return
        if item.status == Status.AWAITING_CHOICE:
            self._send_choice(item)
            return
        # Avoid duplicate detection notifications if an item is re-added after
        # removal or during bulk restore.
        if item_id in self._started_ids:
            return
        title = "Обнаружена ссылка"
        body = f"Начинаю загрузку: {self._display_title(item)}"
        self._send(f"my_ytd-detect-{item_id}", title, body)

    def _on_item_removed(self, _store, item_id: str) -> None:
        self._started_ids.discard(item_id)
        self._finished_ids.discard(item_id)
        self._paused_ids.discard(item_id)
        self._withdraw(self.choice_notification_id(item_id))

    def _on_low_disk_space(self, _store) -> None:
        if not self._is_enabled("on_low_disk_space"):
            return
        self._send(
            "my_ytd-low-disk",
            "Мало места на диске",
            "Недостаточно места на диске — новые загрузки ждут, пока место "
            "не освободится",
        )

    def _on_item_updated(self, _store, item_id: str) -> None:
        item = self._queue_store.get(item_id)
        if item is None:
            return
        if item.status == Status.PENDING:
            # Повтор после FAILED/CANCELLED — это новая попытка: она снова
            # должна получить уведомления о старте и завершении.
            self._started_ids.discard(item_id)
            self._finished_ids.discard(item_id)
            self._paused_ids.discard(item_id)
        if item.status != Status.AWAITING_CHOICE:
            # Ответ дан (в уведомлении или в окне) — уведомление больше не нужно.
            self._withdraw(self.choice_notification_id(item_id))

        if item.status == Status.DOWNLOADING and item_id not in self._started_ids:
            # Skip terminal re-runs: do not re-emit start if item already finished.
            if item_id in self._finished_ids:
                return
            was_paused = item_id in self._paused_ids
            self._paused_ids.discard(item_id)
            if was_paused and self._is_enabled("on_download_resumed"):
                self._send(
                    f"my_ytd-resume-{item_id}",
                    "Загрузка возобновлена",
                    f"Загрузка возобновлена: {self._display_title(item)}",
                )
            self._started_ids.add(item_id)
            if self._is_enabled("on_download_start"):
                self._send(
                    f"my_ytd-start-{item_id}",
                    "Загрузка началась",
                    f"Начинаю загрузку: {self._display_title(item)}",
                )
            return

        if item.status == Status.COMPLETED:
            if item_id in self._started_ids:
                self._started_ids.discard(item_id)
            if item_id not in self._finished_ids:
                self._finished_ids.add(item_id)
            if not self._is_enabled("on_download_complete"):
                return
            body = f"Готово: {self._display_title(item)}"
            self._send(f"my_ytd-done-{item_id}", "Загрузка завершена", body)
            return

        if item.status == Status.FAILED:
            if item_id in self._started_ids:
                self._started_ids.discard(item_id)
            if item_id not in self._finished_ids:
                self._finished_ids.add(item_id)
            if not self._is_enabled("on_download_error"):
                return
            reason = self._snip_reason(item.error_message)
            body = f"Ошибка: {self._display_title(item)} — {reason}"
            self._send(f"my_ytd-error-{item_id}", "Ошибка загрузки", body)
            return

        if item.status == Status.PAUSED:
            self._started_ids.discard(item_id)
            self._paused_ids.add(item_id)
            if not self._is_enabled("on_download_paused"):
                return
            self._send(
                f"my_ytd-pause-{item_id}",
                "Загрузка приостановлена",
                "Нет интернета, загрузка продолжится при восстановлении соединения",
            )
            return

        if item.status == Status.CANCELLED:
            self._started_ids.discard(item_id)
            self._paused_ids.discard(item_id)
            return
