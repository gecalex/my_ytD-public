from collections.abc import Callable
from datetime import datetime

from gi.repository import Gtk

from ..application.history import HistoryEntry, HistoryStore
from ..application.models import Status
from ..application.queue_store import QueueStore

UNFINISHED_STATUSES = (
    Status.AWAITING_CHOICE,
    Status.PENDING,
    Status.DOWNLOADING,
    Status.PAUSED,
)


class HistoryTab(Gtk.Box):
    """Вкладка «История»: последние загрузки и причины ошибок."""

    __gtype_name__ = "MyYtdHistoryTab"

    def __init__(
        self,
        history_store: HistoryStore,
        queue_store: QueueStore | None = None,
        open_folder: Callable[[str], bool] | None = None,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._store = history_store
        self._queue_store = queue_store
        self._open_folder = open_folder
        self.set_spacing(12)
        self.set_margin_top(12)
        self.set_margin_bottom(12)
        self.set_margin_start(12)
        self.set_margin_end(12)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        title = Gtk.Label(label="Последние загрузки")
        title.set_halign(Gtk.Align.START)
        title.set_hexpand(True)
        title.add_css_class("title-4")
        header.append(title)
        self._clear_button = Gtk.Button(label="Очистить историю")
        self._clear_button.connect("clicked", self._on_clear_clicked)
        header.append(self._clear_button)
        self.append(header)

        self._empty_label = Gtk.Label(label="История пуста")
        self._empty_label.set_visible(False)
        self.append(self._empty_label)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._list_box = Gtk.ListBox()
        self._list_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self._list_box.add_css_class("boxed-list")
        scrolled.set_child(self._list_box)
        self.append(scrolled)

        self._changed_handler = history_store.connect("changed", self._on_changed)
        self._refresh()

    def shutdown(self) -> None:
        if self._changed_handler:
            self._store.disconnect(self._changed_handler)
            self._changed_handler = 0

    def _on_changed(self, _store) -> None:
        self._refresh()

    def _on_clear_clicked(self, _button) -> None:
        self._store.clear()

    def _on_retry_clicked(self, _button, entry: HistoryEntry) -> None:
        """Повторить загрузку из истории: добавить ссылку в очередь заново."""
        if self._queue_store is None:
            return
        for item in self._queue_store.get_all():
            if item.url == entry.url and item.status in UNFINISHED_STATUSES:
                # Такая ссылка уже в работе — второй раз не добавляем.
                return
        self._queue_store.add(
            entry.url,
            title=entry.title,
            source=entry.source,
            audio_only=entry.audio_only,
        )

    def _on_delete_clicked(self, _button, entry: HistoryEntry) -> None:
        self._store.remove(entry.id)

    def _on_open_folder_clicked(self, _button, entry: HistoryEntry) -> None:
        if self._open_folder is None or not entry.path:
            return
        self._open_folder(entry.path)

    def _refresh(self) -> None:
        row = self._list_box.get_row_at_index(0)
        while row is not None:
            self._list_box.remove(row)
            row = self._list_box.get_row_at_index(0)
        entries = self._store.get_all()
        for entry in entries:
            self._list_box.append(self._build_row(entry))
        self._empty_label.set_visible(not entries)
        self._clear_button.set_sensitive(bool(entries))

    def _build_row(self, entry: HistoryEntry) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        outer.set_margin_start(12)
        outer.set_margin_end(12)
        outer.set_margin_top(6)
        outer.set_margin_bottom(6)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        content.set_hexpand(True)

        title_label = Gtk.Label(label=entry.title or entry.url or "(без названия)")
        title_label.set_halign(Gtk.Align.START)
        title_label.set_hexpand(True)
        title_label.set_ellipsize(3)
        content.append(title_label)

        if entry.success:
            status = "Готово"
        else:
            first_line = (entry.error_message or "неизвестно").splitlines()[0]
            status = f"Ошибка: {first_line}"
        status_label = Gtk.Label(label=status)
        status_label.set_halign(Gtk.Align.START)
        status_label.set_ellipsize(3)
        status_label.set_max_width_chars(80)
        if entry.error_message:
            status_label.set_tooltip_text(entry.error_message)
        content.append(status_label)

        when = _format_when(entry.finished_at)
        if when:
            time_label = Gtk.Label(label=when)
            time_label.set_halign(Gtk.Align.START)
            time_label.add_css_class("dim-label")
            content.append(time_label)
        outer.append(content)

        if entry.path:
            open_button = Gtk.Button(label="Открыть папку")
            open_button.connect("clicked", self._on_open_folder_clicked, entry)
            outer.append(open_button)
        retry_button = Gtk.Button(label="Повторить")
        retry_button.connect("clicked", self._on_retry_clicked, entry)
        outer.append(retry_button)
        delete_button = Gtk.Button(label="Удалить")
        delete_button.connect("clicked", self._on_delete_clicked, entry)
        outer.append(delete_button)

        row.set_child(outer)
        return row


def _format_when(iso: str) -> str:
    if not iso:
        return ""
    try:
        moment = datetime.fromisoformat(iso)
    except ValueError:
        return ""
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    return moment.strftime("%d.%m.%Y %H:%M")
