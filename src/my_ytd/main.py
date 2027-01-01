import logging
import os
import sys

from .gtk_env import disable_gdk_portals

# До импорта GTK: иначе Gtk.FileDialog уходит в xdg-desktop-portal (FileChooser),
# который в сессии niri сломан, и кнопка «Обзор» в настройках молча не работает.
disable_gdk_portals()

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib

from .application.choice import apply_choice, decode_action_target
from .application.cli import (
    configure_stdio,
    format_usage,
    format_version,
    parse_cli_args,
    resolve_start_hidden,
    wants_help,
    wants_version,
)
from .application.clipboard_monitor import ClipboardMonitor
from .application.config_service import ConfigService
from .application.download_orchestrator import DownloadOrchestrator
from .application.history import HistoryStore
from .application.queue_store import QueueStore
from .application.sources import match_url
from .infrastructure import single_instance
from .infrastructure.disk_monitor import DiskMonitor
from .infrastructure.logging_setup import configure_logging
from .infrastructure.network_monitor import NetworkMonitor
from .infrastructure.notifications import NotificationService
from .infrastructure.platform import WINDOWS, current_os, select_clipboard_backend
from .window import MyYtdWindow

logger = logging.getLogger(__name__)


class MyYtdApplication(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id="com.my_ytd.app",
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.config_service = None
        self.window = None
        self.queue_store = None
        self.history_store = None
        self.clipboard_monitor = None
        self.download_orchestrator = None
        self.notification_service = None
        self.disk_monitor = None
        self.network_monitor = None
        self._start_hidden = False
        self._activated = False
        self._pending_settings = False
        self._pending_urls = False
        self._held = False
        self._inbox_dir: str | None = None
        self._inbox_source = 0
        # Кнопки уведомления «ссылка из буфера»: target = "<choice>|<item_id>".
        choose = Gio.SimpleAction.new("choose", GLib.VariantType.new("s"))
        choose.connect("activate", self._on_choose_action)
        self.add_action(choose)

    def _on_choose_action(self, _action, parameter) -> None:
        decoded = decode_action_target(parameter.get_string())
        if decoded is None or self.queue_store is None:
            return
        choice, item_id = decoded
        apply_choice(self.queue_store, item_id, choice)

    def do_activate(self):
        if self.config_service is None:
            self.config_service = ConfigService()
        if self.queue_store is None:
            self.queue_store = QueueStore()
        if self.history_store is None:
            self.history_store = HistoryStore()
        if self.disk_monitor is None:
            self.disk_monitor = DiskMonitor(self.config_service)
        if self.network_monitor is None:
            self.network_monitor = NetworkMonitor(
                config_service=self.config_service,
            )
            self.network_monitor.start()
        if self.download_orchestrator is None:
            self.download_orchestrator = DownloadOrchestrator(
                self.config_service,
                self.queue_store,
                disk_monitor=self.disk_monitor,
                network_monitor=self.network_monitor,
                history_store=self.history_store,
            )
        if self.notification_service is None:
            self.notification_service = NotificationService(
                self, self.config_service, self.queue_store
            )
        if self.clipboard_monitor is None:
            self.clipboard_monitor = ClipboardMonitor(
                self.queue_store,
                self.config_service,
                backend=select_clipboard_backend(),
            )
            try:
                self.clipboard_monitor.start()
            except RuntimeError as exc:
                # Помощник мог исчезнуть между выбором backend'а и запуском;
                # приложение продолжает работать без мониторинга буфера.
                logger.warning("Clipboard monitor failed to start: %s", exc)
        if self.window is not None and self.window.get_surface() is None:
            self.window = None
        if not self._held:
            self.hold()
            self._held = True
        need_window = (
            self._pending_settings or self._pending_urls or not self._start_hidden
        )
        if self.window is None and need_window:
            self.window = MyYtdWindow(
                application=self,
                config_service=self.config_service,
                queue_store=self.queue_store,
                history_store=self.history_store,
            )
            self.window.connect("destroy", self._on_window_destroyed)
        if self._pending_settings and self.window is not None:
            self.window.show_settings()
            self._pending_settings = False
        self._pending_urls = False
        if self.window is not None:
            self.window.present()
        self._activated = True

    def _on_window_destroyed(self, _window):
        if self.window is not None:
            self.window.shutdown()
        self.window = None

    def _apply_cli_args(self, args: list[str]) -> None:
        """Применить аргументы запуска: свои из командной строки или второго
        экземпляра (Windows, inbox)."""
        hidden, settings, urls = parse_cli_args(args)
        self._start_hidden = resolve_start_hidden(
            activated=self._activated,
            hidden=hidden,
            was_hidden=self._start_hidden,
        )
        if settings:
            self._pending_settings = True
        if urls:
            self._pending_urls = True
        self.activate()
        if self.queue_store is not None:
            for url in urls:
                found = match_url(url)
                source_id = found[1] if found is not None else "youtube"
                if (
                    self.config_service is not None
                    and not self.config_service.source_enabled(source_id)
                ):
                    continue
                self.queue_store.add(url, source=source_id)

    def do_command_line(self, command_line):
        self._apply_cli_args(command_line.get_arguments()[1:])
        return 0

    def attach_inbox(self, inbox_dir: str | None = None) -> None:
        r"""Принимать аргументы от второго экземпляра (Windows single-instance).

        Inbox — каталог с JSON-заявками в ``%APPDATA%\my_ytd\ipc``; старые
        заявки упавшего процесса отбрасываются, новые применяются раз в 250 мс.
        """
        self._inbox_dir = (
            single_instance.default_inbox_dir() if inbox_dir is None else inbox_dir
        )
        single_instance.clear_requests(self._inbox_dir)
        if not self._inbox_source:
            self._inbox_source = GLib.timeout_add(
                single_instance.INBOX_POLL_INTERVAL_MS, self._poll_inbox
            )

    def _poll_inbox(self) -> bool:
        if self._inbox_dir is not None:
            for args in single_instance.take_requests(self._inbox_dir):
                self._apply_cli_args(args)
        return GLib.SOURCE_CONTINUE

    def do_shutdown(self):
        if self._inbox_source:
            GLib.source_remove(self._inbox_source)
            self._inbox_source = 0
        if self.clipboard_monitor is not None:
            self.clipboard_monitor.stop()
            self.clipboard_monitor = None
        if self.notification_service is not None:
            self.notification_service.shutdown()
            self.notification_service = None
        if self.download_orchestrator is not None:
            self.download_orchestrator.shutdown()
            self.download_orchestrator = None
        if self.network_monitor is not None:
            self.network_monitor.shutdown()
            self.network_monitor = None
        if self.disk_monitor is not None:
            self.disk_monitor = None
        Adw.Application.do_shutdown(self)


def _print_out(text: str) -> None:
    """Напечатать в консоль; у Windows-твина pythonw sys.stdout может быть None."""
    if sys.stdout is None:
        return
    sys.stdout.write(text)
    if not text.endswith("\n"):
        sys.stdout.write("\n")


def main():
    # UTF-8 до --help/--version и до настройки лога: иначе перенаправленный
    # вывод на Windows в ANSI-кодировке (cp1252) падает на кириллице.
    configure_stdio()
    args = sys.argv[1:]
    # --help/--version — до GUI и до single-instance: иначе запуск уходил в
    # Gtk-приложение (или в уже работающий экземпляр) и висел без справки.
    if wants_help(args):
        _print_out(format_usage(os.path.basename(sys.argv[0]) or "my_ytd"))
        return 0
    if wants_version(args):
        _print_out(format_version())
        return 0
    configure_logging()
    lock = None
    if current_os() == WINDOWS:
        # На Windows GApplication не даёт single-instance (нет D-Bus):
        # первый экземпляр держит мьютекс и inbox, второй передаёт аргументы.
        status, lock = single_instance.acquire_or_forward(args)
        if status == "secondary":
            logger.info("аргументы переданы запущенному экземпляру my_ytD")
            return 0
    app = MyYtdApplication()
    if lock is not None:
        app.attach_inbox()
    try:
        return app.run(sys.argv)
    finally:
        if lock is not None:
            lock.release()


if __name__ == "__main__":
    sys.exit(main())
