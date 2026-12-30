from collections.abc import Callable

from gi.repository import Gtk

from ..application.choice import (
    CHOICE_AUDIO,
    CHOICE_SKIP,
    CHOICE_VIDEO,
    apply_choice,
)
from ..application.models import DownloadItem, Status
from ..application.queue_store import QueueStore


class QueueTab(Gtk.Box):
    """GTK4/Libadwaita widget that renders the download queue.

    The widget listens to ``QueueStore`` signals and updates three sections:
    active downloads (with progress bars), pending downloads (with queue
    positions), and completed/failed downloads (with status labels).
    """

    __gtype_name__ = "MyYtdQueueTab"

    def __init__(
        self,
        queue_store: QueueStore,
        open_folder: Callable[[str], bool] | None = None,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._store = queue_store
        self._open_folder = open_folder
        self._rows: dict[str, Gtk.Widget] = {}

        self.set_spacing(12)
        self.set_margin_top(12)
        self.set_margin_bottom(12)
        self.set_margin_start(12)
        self.set_margin_end(12)

        self._empty_label = Gtk.Label(label="Очередь пуста")
        self._empty_label.set_visible(False)
        self.append(self._empty_label)

        self._awaiting_section = self._create_section("Ожидают выбора")
        self._active_section = self._create_section("Активные")
        self._pending_section = self._create_section("Ожидающие")
        self._clear_completed_button = Gtk.Button(label="Убрать завершённые")
        self._clear_completed_button.connect(
            "clicked", self._on_clear_completed_clicked
        )
        self._completed_section = self._create_section(
            "Завершённые", self._clear_completed_button
        )

        self.append(self._awaiting_section)
        self.append(self._active_section)
        self.append(self._pending_section)
        self.append(self._completed_section)

        self._item_added_handler = queue_store.connect(
            "item-added", self._on_item_added
        )
        self._item_updated_handler = queue_store.connect(
            "item-updated", self._on_item_updated
        )
        self._item_removed_handler = queue_store.connect(
            "item-removed", self._on_item_removed
        )

        self._refresh()

    def _create_section(
        self, title: str, header_button: Gtk.Widget | None = None
    ) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.set_spacing(6)
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        label = Gtk.Label(label=title)
        label.set_halign(Gtk.Align.START)
        label.set_hexpand(True)
        label.add_css_class("title-4")
        header.append(label)
        if header_button is not None:
            header.append(header_button)
        box.append(header)
        list_box = Gtk.ListBox()
        list_box.set_selection_mode(Gtk.SelectionMode.NONE)
        list_box.add_css_class("boxed-list")
        box._list_box = list_box
        box.append(list_box)
        return box

    def shutdown(self) -> None:
        if self._item_added_handler:
            self._store.disconnect(self._item_added_handler)
            self._item_added_handler = 0
        if self._item_updated_handler:
            self._store.disconnect(self._item_updated_handler)
            self._item_updated_handler = 0
        if self._item_removed_handler:
            self._store.disconnect(self._item_removed_handler)
            self._item_removed_handler = 0

    def _on_item_added(self, _store: QueueStore, item_id: str) -> None:
        self._refresh()
        self._update_empty_state()

    def _on_item_updated(self, _store: QueueStore, item_id: str) -> None:
        item = self._store.get(item_id)
        if item is None:
            return
        self._update_row(item)
        self._reorder_sections()
        self._update_empty_state()

    def _on_item_removed(self, _store: QueueStore, item_id: str) -> None:
        row = self._rows.pop(item_id, None)
        if row is not None:
            self._remove_row_from_parent(row)
        if hasattr(self, "_widget_cache"):
            self._widget_cache.pop(item_id, None)
        self._reorder_sections()
        self._update_empty_state()

    def _sections(self) -> tuple[Gtk.Box, ...]:
        return (
            self._awaiting_section,
            self._active_section,
            self._pending_section,
            self._completed_section,
        )

    def _remove_row_from_parent(self, row: Gtk.Widget) -> None:
        for section in self._sections():
            list_box = section._list_box
            if row.get_parent() == list_box:
                list_box.remove(row)
                return

    def _refresh(self) -> None:
        for row in list(self._rows.values()):
            self._remove_row_from_parent(row)
        self._rows.clear()
        for item in self._store.get_all():
            self._add_row(item)
        self._reorder_sections()
        self._update_empty_state()

    def _add_row(self, item: DownloadItem) -> None:
        row = self._build_row(item)
        self._rows[item.id] = row
        self._place_row(item, row)

    def _update_row(self, item: DownloadItem) -> None:
        row = self._rows.get(item.id)
        if row is None:
            self._add_row(item)
            return
        # Recreate the row contents to reflect status changes.
        new_row = self._build_row(item)
        self._remove_row_from_parent(row)
        self._rows[item.id] = new_row
        row.unparent()
        self._place_row(item, new_row)

    def _place_row(self, item: DownloadItem, row: Gtk.Widget) -> None:
        self._remove_row_from_parent(row)
        if item.status == Status.AWAITING_CHOICE:
            self._awaiting_section._list_box.append(row)
        elif item.status in (Status.DOWNLOADING, Status.PAUSED):
            self._active_section._list_box.append(row)
        elif item.status == Status.PENDING:
            self._pending_section._list_box.append(row)
        else:
            self._completed_section._list_box.append(row)

    def _build_row(self, item: DownloadItem) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.item_id = item.id
        hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        hbox.set_margin_start(12)
        hbox.set_margin_end(12)
        hbox.set_margin_top(6)
        hbox.set_margin_bottom(6)
        row.set_child(hbox)

        title = item.title or item.url or "(без названия)"
        title_label = Gtk.Label(label=title)
        title_label.set_halign(Gtk.Align.START)
        title_label.set_hexpand(True)
        title_label.set_ellipsize(3)  # Pango.EllipsizeMode.END
        hbox.append(title_label)

        if item.status == Status.AWAITING_CHOICE:
            hint = Gtk.Label(label="Выбери режим")
            hbox.append(hint)
            for label, choice in (
                ("Скачать", CHOICE_VIDEO),
                ("Только аудио", CHOICE_AUDIO),
                ("Пропустить", CHOICE_SKIP),
            ):
                button = Gtk.Button(label=label)
                if choice == CHOICE_VIDEO:
                    button.add_css_class("suggested-action")
                button.connect("clicked", self._on_choice_clicked, item.id, choice)
                hbox.append(button)
            return row
        if item.status in (Status.DOWNLOADING, Status.PAUSED):
            progress_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            progress_bar = Gtk.ProgressBar()
            progress_bar.set_fraction(item.progress / 100.0)
            progress_bar.set_show_text(False)
            progress_box.append(progress_bar)
            percent_label = Gtk.Label(label=f"{item.progress}%")
            progress_box.append(percent_label)
            hbox.append(progress_box)
            self._row_widgets(item.id).update(
                progress_bar=progress_bar, percent_label=percent_label
            )
        elif item.status == Status.PENDING:
            # Позиция в очереди (#N) + причина ожидания, если она есть.
            pending = sorted(
                self._store.get_by_status(Status.PENDING),
                key=lambda candidate: candidate.created_at,
            )
            position = next(
                (
                    index + 1
                    for index, candidate in enumerate(pending)
                    if candidate.id == item.id
                ),
                0,
            )
            position_label = Gtk.Label(label=f"#{position}")
            hbox.append(position_label)
            self._row_widgets(item.id).update(pending_label=position_label)
            if item.error_message:
                reason_label = Gtk.Label(label=item.error_message)
                hbox.append(reason_label)
                self._row_widgets(item.id).update(reason_label=reason_label)
        elif item.status == Status.COMPLETED:
            status_label = Gtk.Label(label="Готово")
            hbox.append(status_label)
            self._row_widgets(item.id).update(status_label=status_label)
        elif item.status == Status.CANCELLED:
            status_label = Gtk.Label(label="Отменено")
            hbox.append(status_label)
            self._row_widgets(item.id).update(status_label=status_label)
        elif item.status == Status.FAILED:
            reason = item.error_message or "неизвестно"
            if len(reason) > 200:
                reason = reason[:200] + "…"
            status_label = Gtk.Label(label=f"Ошибка: {reason}")
            status_label.set_ellipsize(3)
            status_label.set_max_width_chars(80)
            # Полный хвост вывода yt-dlp (несколько строк) виден в подсказке.
            status_label.set_tooltip_text(item.error_message or "")
            hbox.append(status_label)
            self._row_widgets(item.id).update(status_label=status_label)

        if item.status == Status.COMPLETED:
            open_button = Gtk.Button(label="Открыть папку")
            open_button.connect("clicked", self._on_open_folder_clicked, item.id)
            hbox.append(open_button)

        if item.status in (Status.FAILED, Status.CANCELLED):
            retry_button = Gtk.Button(label="Повторить")
            retry_button.connect("clicked", self._on_retry_clicked, item.id)
            hbox.append(retry_button)

        if item.status in (Status.PENDING, Status.DOWNLOADING, Status.PAUSED):
            cancel_button = Gtk.Button(label="Отмена")
            cancel_button.connect("clicked", self._on_cancel_clicked, item.id)
            hbox.append(cancel_button)

        return row

    def _row_widgets(self, item_id: str) -> dict:
        if not hasattr(self, "_widget_cache"):
            self._widget_cache = {}
        return self._widget_cache.setdefault(item_id, {})

    def _on_cancel_clicked(self, _button: Gtk.Button, item_id: str) -> None:
        self._store.cancel(item_id)

    def _on_retry_clicked(self, _button: Gtk.Button, item_id: str) -> None:
        self._store.retry(item_id)

    def _on_open_folder_clicked(self, _button: Gtk.Button, item_id: str) -> None:
        if self._open_folder is None:
            return
        item = self._store.get(item_id)
        if item is None or not item.path:
            return
        self._open_folder(item.path)

    def _on_clear_completed_clicked(self, _button: Gtk.Button) -> None:
        for item in self._store.get_all():
            if item.status in (Status.COMPLETED, Status.FAILED, Status.CANCELLED):
                self._store.remove(item.id)

    def _on_choice_clicked(
        self, _button: Gtk.Button, item_id: str, choice: str
    ) -> None:
        apply_choice(self._store, item_id, choice)

    def _reorder_sections(self) -> None:
        pending_items = [
            item for item in self._store.get_all() if item.status == Status.PENDING
        ]
        pending_items.sort(key=lambda item: item.created_at)
        positions = {item.id: idx + 1 for idx, item in enumerate(pending_items)}

        for item_id, row in self._rows.items():
            item = self._store.get(item_id)
            if item is None or item.status != Status.PENDING:
                continue
            hbox = row.get_child()
            if not isinstance(hbox, Gtk.Box):
                continue
            widget = hbox.get_first_child()
            while widget is not None:
                if isinstance(widget, Gtk.Label) and widget.get_label().startswith("#"):
                    widget.set_label(f"#{positions[item_id]}")
                    break
                widget = widget.get_next_sibling()

        for section in self._sections():
            section.set_visible(section._list_box.get_row_at_index(0) is not None)

    def _update_empty_state(self) -> None:
        has_any = bool(self._store.get_all())
        self._empty_label.set_visible(not has_any)
        for section in self._sections():
            section.set_visible(
                has_any and section._list_box.get_row_at_index(0) is not None
            )
