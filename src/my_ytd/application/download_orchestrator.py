from __future__ import annotations

import logging
import threading
from typing import Callable, Optional

import gi

from ..infrastructure.disk_monitor import DiskMonitor
from ..infrastructure.network_monitor import NetworkMonitor
from ..infrastructure.yt_dlp_runner import YtDlpRunner
from .config_service import ConfigService
from .history import HistoryStore
from .models import DownloadItem, DownloadType, Status
from .queue_store import QueueStore
from .sources import YOUTUBE, source_by_id, source_for_url

gi.require_version("GLib", "2.0")

from gi.repository import GLib

logger = logging.getLogger(__name__)

# Как часто перепроверять заполненный диск, пока в очереди есть ожидающие:
# иначе после очистки места загрузки не возобновятся до следующего события.
DISK_RETRY_SECONDS = 10


class DownloadOrchestrator:
    """Schedules pending queue items into yt-dlp worker threads.

    Integrates with ``DiskMonitor`` and ``NetworkMonitor`` to:
    * block new downloads when disk space is below the configured threshold;
    * pause active downloads when connectivity is lost;
    * resume ``PAUSED`` items when connectivity returns.
    """

    def __init__(
        self,
        config_service: ConfigService,
        queue_store: QueueStore,
        runner: YtDlpRunner | None = None,
        disk_monitor: DiskMonitor | None = None,
        network_monitor: NetworkMonitor | None = None,
        history_store: HistoryStore | None = None,
    ):
        self._config = config_service
        self._queue_store = queue_store
        self._runner = runner
        self._disk_monitor = disk_monitor
        self._network_monitor = network_monitor
        self._history = history_store
        self._active: set[str] = set()
        self._disk_warning_emitted: bool = False
        self._disk_blocked: bool = False
        self._disk_retry_source: int = 0
        self._shutdown: bool = False
        self._refreshing_pending: bool = False
        self._cancel_events: dict[str, threading.Event] = {}
        self._item_added_handler = queue_store.connect(
            "item-added", self._on_item_added
        )
        self._item_updated_handler = queue_store.connect(
            "item-updated", self._on_item_updated
        )
        self._item_removed_handler = queue_store.connect(
            "item-removed", self._on_item_removed
        )
        if self._network_monitor is not None:
            self._connectivity_handler = self._network_monitor.connect(
                "connectivity-changed", self._on_connectivity_changed
            )
        else:
            self._connectivity_handler = 0
        self._config_handler = config_service.connect(
            "config-changed", self._on_config_changed
        )
        self._pump()

    def set_max_parallel(self, value: int) -> None:
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = 1
        value = max(1, min(10, value))
        self._config.set("general.max_parallel", value)

    def shutdown(self) -> None:
        self._shutdown = True
        if self._disk_retry_source:
            GLib.source_remove(self._disk_retry_source)
            self._disk_retry_source = 0
        if self._item_added_handler:
            self._queue_store.disconnect(self._item_added_handler)
            self._item_added_handler = 0
        if self._item_updated_handler:
            self._queue_store.disconnect(self._item_updated_handler)
            self._item_updated_handler = 0
        if self._item_removed_handler:
            self._queue_store.disconnect(self._item_removed_handler)
            self._item_removed_handler = 0
        if self._connectivity_handler:
            self._network_monitor.disconnect(self._connectivity_handler)
            self._connectivity_handler = 0
        if self._config_handler:
            self._config.disconnect(self._config_handler)
            self._config_handler = 0

    def _on_config_changed(
        self, _service: ConfigService, key_path: str, _value
    ) -> None:
        if key_path == "general.max_parallel":
            self._pump()

    def _on_item_added(self, _store: QueueStore, item_id: str) -> None:
        self._pump()

    def _on_item_updated(self, _store: QueueStore, item_id: str) -> None:
        item = self._queue_store.get(item_id)
        if item is not None and item.status == Status.CANCELLED:
            self._cancel_active(item_id)
        # Элемент стал ожидающим (например, пользователь выбрал режим в
        # уведомлении): запускаем очередь сразу, а не ждём следующего события.
        if item is not None and item.status == Status.PENDING:
            self._pump()

    def _on_item_removed(self, _store: QueueStore, item_id: str) -> None:
        # Элемент могли убрать, пока воркер ещё жив (например, отмена
        # PAUSED-загрузки): сначала будим воркер, потом освобождаем слот.
        event = self._cancel_events.pop(item_id, None)
        if event is not None:
            event.set()
        self._active.discard(item_id)
        self._pump()

    def _cancel_active(self, item_id: str) -> None:
        event = self._cancel_events.get(item_id)
        if event is not None:
            event.set()

    def _on_connectivity_changed(self, _monitor: NetworkMonitor, online: bool) -> None:
        if not online:
            self._pause_active_downloads()
        else:
            self._disk_warning_emitted = False
            self._pump()

    def _pause_active_downloads(self) -> None:
        for item_id in list(self._active):
            item = self._queue_store.get(item_id)
            if item is not None and item.status == Status.DOWNLOADING:
                self._queue_store.update(item_id, status=Status.PAUSED)
        # Слот из _active НЕ освобождаем: воркер ещё не завершился. Иначе при
        # быстром возврате сети _pump запустит второй воркер на тот же элемент,
        # а _on_complete старого воркера воскресит PAUSED и собьёт новый запуск.

    def _can_start(self) -> bool:
        if self._disk_monitor is None:
            return True
        has_space = self._disk_monitor.has_enough_space()
        if not has_space:
            if not self._disk_warning_emitted:
                self._disk_warning_emitted = True
                self._queue_store.emit("low-disk-space")
        else:
            self._disk_warning_emitted = False
        return has_space

    def _schedule_disk_retry(self) -> None:
        if self._shutdown or self._disk_retry_source:
            return
        self._disk_retry_source = GLib.timeout_add_seconds(
            DISK_RETRY_SECONDS, self._on_disk_retry
        )

    def _cancel_disk_retry(self) -> None:
        if self._disk_retry_source:
            GLib.source_remove(self._disk_retry_source)
            self._disk_retry_source = 0

    def _on_disk_retry(self) -> bool:
        self._disk_retry_source = 0
        if self._shutdown:
            return False
        self._pump()
        return False

    def _pump(self) -> None:
        if self._shutdown:
            return
        max_parallel = max(1, int(self._config.max_parallel))
        candidates = [
            item
            for item in (
                self._queue_store.get_by_status(Status.PENDING)
                + self._queue_store.get_by_status(Status.PAUSED)
            )
            if item.id not in self._active
        ]
        if not candidates:
            # Нечего запускать: не пугаем «мало места» на пустой очереди и не
            # крутим таймер перепроверки впустую.
            self._disk_blocked = False
            self._disk_warning_emitted = False
            self._cancel_disk_retry()
            self._refresh_pending_messages()
            return
        self._disk_blocked = not self._can_start()
        if self._disk_blocked:
            self._schedule_disk_retry()
        else:
            self._cancel_disk_retry()
        while (
            not self._disk_blocked
            and len(self._active) < max_parallel
            and self._start_next_pending()
        ):
            pass
        self._refresh_pending_messages()

    @staticmethod
    def _source_for(item: DownloadItem):
        try:
            return source_by_id(item.source)
        except ValueError:
            return source_for_url(item.url) or YOUTUBE

    def _transport_available(self, item: DownloadItem) -> bool:
        """Можно ли качать элемент сейчас: доступна цель его источника."""
        if self._network_monitor is None:
            return True
        source = self._source_for(item)
        reachable = getattr(self._network_monitor, "reachable", None)
        if reachable is None:
            return self._network_monitor.online
        return reachable(source.probe_url)

    def _transport_block_reason(self, item: DownloadItem) -> Optional[str]:
        """Почему элемент не стартует: сеть или конкретный источник недоступен."""
        if self._network_monitor is None or self._transport_available(item):
            return None
        if not self._network_monitor.online:
            return "Ждёт сеть"
        source = self._source_for(item)
        return f"Ждёт сеть: {source.label} недоступен"

    def _refresh_pending_messages(self) -> None:
        """Показать в очереди причину, по которой PENDING-элемент не стартует.

        Без этого при блокировке обоих probe-адресов (или одного источника)
        элемент молча висит «Ожидание». Сообщение живёт в error_message только
        пока элемент PENDING и снимается, когда транспорт снова доступен.
        """
        if self._refreshing_pending:
            return
        self._refreshing_pending = True
        try:
            for item in self._queue_store.get_by_status(Status.PENDING):
                if item.id in self._active:
                    continue
                reason = self._transport_block_reason(item)
                if reason is None and self._disk_blocked:
                    reason = "Ждёт место на диске"
                if item.error_message != reason:
                    self._queue_store.update(item.id, error_message=reason)
        finally:
            self._refreshing_pending = False

    def _start_next_pending(self) -> bool:
        pending = self._queue_store.get_by_status(Status.PENDING)
        paused = self._queue_store.get_by_status(Status.PAUSED)
        candidates = sorted(
            pending + paused,
            key=lambda item: item.created_at,
        )
        item = next(
            (
                candidate
                for candidate in candidates
                if candidate.id not in self._active
                and self._transport_available(candidate)
            ),
            None,
        )
        if item is None:
            return False
        self._active.add(item.id)

        cancel_event = threading.Event()
        self._cancel_events[item.id] = cancel_event

        self._queue_store.update(item.id, status=Status.DOWNLOADING, error_message=None)

        item_type = self._resolve_item_type(item)
        if item_type != item.type:
            self._queue_store.update(item.id, type=item_type)
            item = self._queue_store.get(item.id) or item

        runner = self._runner if self._runner is not None else YtDlpRunner()
        runner.run_in_thread(
            item,
            self._config,
            on_progress=lambda pct, iid=item.id: self._on_progress(iid, pct),
            on_title=lambda title, iid=item.id: self._on_title(iid, title),
            on_complete=lambda result: self._on_complete(result),
            should_pause=self._make_should_pause(item),
            cancel_event=cancel_event,
        )
        return True

    def _make_should_pause(self, item: DownloadItem) -> Callable[[], bool]:
        """Пауза при потере сети целиком (ни один адрес не отвечает)."""
        if self._network_monitor is None:
            return lambda: False
        return lambda: not self._network_monitor.online

    @classmethod
    def _resolve_item_type(cls, item: DownloadItem) -> DownloadType:
        # Элемент из старой очереди или с неизвестным source_id:
        # классифицируем по URL, иначе считаем одиночным видео.
        return cls._source_for(item).classify(item.url)

    def _on_progress(self, item_id: str, percent: int) -> None:
        if item_id in self._active:
            self._queue_store.update(item_id, progress=percent)

    def _on_title(self, item_id: str, title: str) -> None:
        if item_id in self._active:
            self._queue_store.update(item_id, title=title)

    def _on_complete(self, result) -> None:
        item_id = result.item_id
        self._active.discard(item_id)
        self._cancel_events.pop(item_id, None)

        item = self._queue_store.get(item_id)
        if item is None:
            self._pump()
            return

        if item.status == Status.CANCELLED or result.cancelled:
            self._queue_store.remove(item_id)
            self._pump()
            return

        if result.paused:
            if self._queue_store.get(item_id) is not None:
                self._queue_store.update(
                    item_id,
                    status=Status.PAUSED,
                    error_message="Paused: network connectivity lost",
                )
            self._pump()
            return

        updates: dict[str, object] = {"progress": 100}
        if result.success:
            updates["status"] = Status.COMPLETED
            if result.title:
                updates["title"] = result.title
            if result.path:
                updates["path"] = result.path
        else:
            updates["status"] = Status.FAILED
            updates["error_message"] = result.error_message or "Unknown error"
        if self._queue_store.get(item_id) is not None:
            self._queue_store.update(item_id, **updates)
        self._record_history(item_id, result)
        self._pump()

    def _record_history(self, item_id: str, result) -> None:
        """Записать итог загрузки в историю; её сбой не должен ронять очередь."""
        if self._history is None:
            return
        item = self._queue_store.get(item_id)
        if item is None:
            return
        error_message = None
        if not result.success:
            error_message = result.error_message or "Unknown error"
        try:
            self._history.record(
                item,
                success=bool(result.success),
                error_message=error_message,
                path=result.path or item.path,
            )
        except Exception:  # pragma: no cover - defensive
            logger.warning("could not record download history", exc_info=True)
