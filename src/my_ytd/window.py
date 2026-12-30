import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from .infrastructure.folder_opener import open_folder
from .presentation.controllers.settings_controller import SettingsController
from .presentation.views.settings_view import SettingsView
from .ui.history_tab import HistoryTab
from .ui.queue_tab import QueueTab


class MyYtdWindow(Adw.ApplicationWindow):
    def __init__(
        self, application, config_service, queue_store=None, history_store=None
    ):
        super().__init__(application=application)
        self.config_service = config_service
        self.queue_store = queue_store
        self.history_store = history_store
        self.set_title("my_ytD")
        self.set_default_size(800, 600)
        self.connect("close-request", self._on_close_request)

        header = Adw.HeaderBar()
        header.set_title_widget(Gtk.Label(label="my_ytD", css_classes=["title"]))

        content = Adw.ToolbarView()
        content.add_top_bar(header)

        self._view_stack = Adw.ViewStack()
        self._view_stack.set_vexpand(True)

        if self.queue_store is not None:
            self._queue_tab = QueueTab(
                self.queue_store, open_folder=self._open_download_folder
            )
            self._view_stack.add_titled(self._queue_tab, "queue", "Очередь")
        else:
            self._queue_tab = None

        if self.history_store is not None:
            self._history_tab = HistoryTab(
                self.history_store,
                self.queue_store,
                open_folder=self._open_download_folder,
            )
            self._view_stack.add_titled(self._history_tab, "history", "История")
        else:
            self._history_tab = None

        self._settings_view = SettingsView()
        self._settings_controller = SettingsController(
            self._settings_view, self.config_service
        )
        self._view_stack.add_titled(self._settings_view, "settings", "Настройки")

        switcher = Adw.ViewSwitcher()
        switcher.set_stack(self._view_stack)
        switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(switcher)
        box.append(self._view_stack)
        content.set_content(box)

        self.set_content(content)

    def _on_close_request(self, _widget) -> bool:
        self.destroy()
        return True

    def shutdown(self) -> None:
        """Отцепить вкладки от store при закрытии окна.

        Демон продолжает работать после закрытия окна; без этого старые
        вкладки оставались подписанными на QueueStore/HistoryStore и при каждой
        загрузке перестраивали виджеты уже уничтоженного окна.
        """
        if self._queue_tab is not None:
            self._queue_tab.shutdown()
        if self._history_tab is not None:
            self._history_tab.shutdown()

    def _open_download_folder(self, path: str) -> bool:
        target = path or self.config_service.download_path
        return open_folder(target, self.config_service.open_folder_command)

    def show_settings(self) -> None:
        self._view_stack.set_visible_child_name("settings")
