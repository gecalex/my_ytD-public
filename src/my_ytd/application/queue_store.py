import dataclasses

from gi.repository import GObject

from .models import DownloadItem, DownloadType, Status
from .sources import default_source_for_url, source_by_id


class QueueStore(GObject.GObject):
    __gtype_name__ = "MyYtdQueueStore"

    __gsignals__ = {
        "item-added": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "item-updated": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "item-removed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        # Диск заполнен: оркестратор не может стартовать PENDING-элементы.
        # Сигнал отдельный, чтобы не плодить фиктивные элементы в очереди.
        "low-disk-space": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self):
        super().__init__()
        self._items: dict[str, DownloadItem] = {}

    def add(
        self,
        url: str,
        title: str = "",
        source: str = "",
        status: Status = Status.PENDING,
        audio_only: bool = False,
    ) -> DownloadItem:
        if not url:
            raise ValueError("url is required")
        if source:
            source_by_id(source)  # явный источник обязан существовать
        else:
            source = default_source_for_url(url)
        item = DownloadItem(
            url=url,
            title=title,
            type=DownloadType.VIDEO,
            source=source,
            status=status,
            audio_only=audio_only,
        )
        self._items[item.id] = item
        self.emit("item-added", item.id)
        return item

    def update(self, item_id: str, **kwargs) -> None:
        existing = self._items.get(item_id)
        if existing is None:
            raise KeyError(item_id)

        if not kwargs:
            return

        new_item = existing
        for key, value in kwargs.items():
            if key == "id":
                continue
            if not hasattr(existing, key):
                raise ValueError(f"unknown field: {key}")
            new_item = dataclasses.replace(new_item, **{key: value})

        self._items[item_id] = new_item
        self.emit("item-updated", item_id)

    def remove(self, item_id: str) -> DownloadItem | None:
        item = self._items.pop(item_id, None)
        if item is not None:
            self.emit("item-removed", item_id)
        return item

    def get(self, item_id: str) -> DownloadItem | None:
        return self._items.get(item_id)

    def find_awaiting(self, url: str) -> DownloadItem | None:
        """Элемент с этой ссылкой, который ещё ждёт выбора режима."""
        for item in self._items.values():
            if item.url == url and item.status == Status.AWAITING_CHOICE:
                return item
        return None

    def get_by_status(self, status: Status) -> list[DownloadItem]:
        return [item for item in self._items.values() if item.status == status]

    def get_all(self) -> list[DownloadItem]:
        return list(self._items.values())

    def cancel(self, item_id: str) -> bool:
        """Cancel a pending, active or paused download.

        Pending/paused items are removed immediately. Active items are flagged
        CANCELLED so the orchestrator can abort the runner and remove them.
        """
        item = self._items.get(item_id)
        if item is None:
            return False

        if item.status in (Status.AWAITING_CHOICE, Status.PENDING, Status.PAUSED):
            self.remove(item_id)
            return True

        # Active items: mark cancelled; orchestrator will observe the flag
        # and remove the record after the runner exits.
        if item.status == Status.DOWNLOADING:
            self.update(item_id, status=Status.CANCELLED)
            return True

        return False

    def retry(self, item_id: str) -> bool:
        """Вернуть упавший или отменённый элемент в очередь (PENDING).

        Ошибка и прогресс сбрасываются; оркестратор сам увидит item-updated
        и запустит загрузку заново.
        """
        item = self._items.get(item_id)
        if item is None or item.status not in (Status.FAILED, Status.CANCELLED):
            return False
        self.update(
            item_id,
            status=Status.PENDING,
            error_message=None,
            progress=0,
        )
        return True
