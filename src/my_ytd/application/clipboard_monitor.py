import logging
from typing import Optional

from gi.repository import Gio, GLib

from .models import Status
from .queue_store import QueueStore
from .sources import YOUTUBE, match_url

logger = logging.getLogger(__name__)

# wl-paste is a long-lived helper we do not control: it can be killed by an OOM,
# a compositor restart or a session teardown. When its stdout closes we must
# respawn it, otherwise the monitor goes permanently deaf with no visible error.
RESTART_DELAY_SECONDS = 2
MAX_RESTART_DELAY_SECONDS = 30


def extract_source_url(text: str) -> Optional[tuple[str, str]]:
    """Найти ссылку поддерживаемого источника: (url, source_id)."""
    return match_url(text)


def extract_youtube_url(text: str) -> Optional[str]:
    """Совместимость: ссылка YouTube или None."""
    return YOUTUBE.match(text)


class ClipboardMonitor:
    def __init__(self, queue_store: QueueStore, config_service=None):
        self._queue_store = queue_store
        self._config_service = config_service
        self._process: Optional[Gio.Subprocess] = None
        self._stdout: Optional[Gio.InputStream] = None
        self._cancellable: Optional[Gio.Cancellable] = None
        self._restart_source = 0
        self._restart_delay = RESTART_DELAY_SECONDS

    def start(self) -> None:
        if self._process is not None:
            return

        try:
            # "cat; echo" appends a newline per clipboard change; plain "cat"
            # streams changes back-to-back without line breaks, so read_line_async
            # would never see a complete line.
            self._process = Gio.Subprocess.new(
                ["wl-paste", "--watch", "sh", "-c", "cat; echo"],
                Gio.SubprocessFlags.STDOUT_PIPE,
            )
        except GLib.Error as exc:
            self._process = None
            raise RuntimeError("Failed to start wl-paste --watch") from exc

        self._cancellable = Gio.Cancellable()
        stdout = self._process.get_stdout_pipe()
        if stdout is None:
            self.stop()
            raise RuntimeError("wl-paste --watch did not provide stdout")
        self._stdout = Gio.DataInputStream.new(stdout)
        self._read_line()

    def _read_line(self) -> None:
        if self._stdout is None or self._cancellable is None:
            return
        self._stdout.read_line_async(
            io_priority=GLib.PRIORITY_DEFAULT,
            cancellable=self._cancellable,
            callback=self._on_line_read,
        )

    def _on_line_read(
        self,
        stream: Gio.DataInputStream,
        result: Gio.AsyncResult,
    ) -> None:
        if self._cancellable is None or self._cancellable.is_cancelled():
            return

        try:
            line, _ = stream.read_line_finish_utf8(result)
        except GLib.Error as exc:
            if exc.matches(
                GLib.convert_error_quark(),
                int(GLib.ConvertError.ILLEGAL_SEQUENCE),
            ):
                # The clipboard holds non-UTF-8 bytes (an image, a binary blob).
                # GLib has already consumed that line before failing the
                # conversion, so wl-paste is healthy: skip it and keep reading.
                # Respawning here used to loop every 30 s, flooding the journal.
                logger.debug("Skipping non-UTF-8 clipboard payload: %s", exc)
                self._restart_delay = RESTART_DELAY_SECONDS
                self._read_line()
                return
            self._schedule_restart(f"clipboard read failed: {exc}")
            return

        if line is None:
            # EOF: wl-paste exited. Without a respawn the monitor would sit here
            # forever, silently ignoring every future copy.
            self._schedule_restart("clipboard stream closed (wl-paste exited)")
            return

        # A line got through, so the helper is healthy: reset the backoff.
        self._restart_delay = RESTART_DELAY_SECONDS

        found = extract_source_url(line)
        if found is not None:
            url, source_id = found
            if self._source_enabled(source_id):
                self._on_url_found(url, source_id)
            else:
                logger.debug("Ignoring %s URL: source is disabled", source_id)

        self._read_line()

    def _on_url_found(self, url: str, source_id: str) -> None:
        if self._auto_download():
            self._queue_store.add(url, source=source_id)
            return
        # Ждём выбора пользователя. Повторная копия той же ссылки, пока она
        # ещё не решена, не плодит дубликатов.
        if self._queue_store.find_awaiting(url) is not None:
            return
        self._queue_store.add(url, source=source_id, status=Status.AWAITING_CHOICE)

    def _auto_download(self) -> bool:
        if self._config_service is None:
            return False
        return bool(self._config_service.clipboard_auto_download)

    def _source_enabled(self, source_id: str) -> bool:
        if self._config_service is None:
            return True
        return self._config_service.source_enabled(source_id)

    def _schedule_restart(self, reason: str) -> None:
        if self._restart_source:
            return
        logger.warning(
            "%s; respawning wl-paste --watch in %ds", reason, self._restart_delay
        )
        self._restart_source = GLib.timeout_add_seconds(
            self._restart_delay, self._restart
        )

    def _restart(self) -> bool:
        self._restart_source = 0
        self.stop()
        self._restart_delay = min(self._restart_delay * 2, MAX_RESTART_DELAY_SECONDS)
        try:
            self.start()
        except RuntimeError as exc:
            self._schedule_restart(str(exc))
        return GLib.SOURCE_REMOVE

    def stop(self) -> None:
        if self._restart_source:
            GLib.source_remove(self._restart_source)
            self._restart_source = 0

        if self._cancellable is not None:
            self._cancellable.cancel()
            self._cancellable = None

        stdout = self._stdout
        self._stdout = None
        if stdout is not None:
            try:
                stdout.close(None)
            except GLib.Error:
                pass

        process = self._process
        self._process = None
        if process is not None:
            try:
                process.force_exit()
            except GLib.Error:
                pass
