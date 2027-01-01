import logging
import subprocess
from typing import Optional

from gi.repository import Gio, GLib

from ..infrastructure import platform as platform_module
from ..infrastructure.platform import ClipboardBackend
from .models import Status
from .queue_store import QueueStore
from .sources import YOUTUBE, match_url

logger = logging.getLogger(__name__)

# wl-paste is a long-lived helper we do not control: it can be killed by an OOM,
# a compositor restart or a session teardown. When its stdout closes we must
# respawn it, otherwise the monitor goes permanently deaf with no visible error.
RESTART_DELAY_SECONDS = 2
MAX_RESTART_DELAY_SECONDS = 30

# X11 (xclip/xsel), macOS (pbpaste) и Windows (Win32 API/PowerShell) читаются
# опросом: отдельного watch-режима у этих утилит нет. Интервал — компромисс
# между отзывчивостью и лишними запусками процесса.
POLL_INTERVAL_MS = 500
POLL_TIMEOUT_SECONDS = 2

_DEFAULT_BACKEND = object()

# Подсказка в лог, когда backend'а нет: текст различается по ОС, чтобы
# пользователь понимал, что именно поставить/починить.
_UNAVAILABLE_HINTS = {
    platform_module.WINDOWS: (
        "Мониторинг буфера обмена недоступен: не найден Win32 API буфера "
        "или PowerShell (powershell/pwsh)"
    ),
    platform_module.MACOS: "Мониторинг буфера обмена недоступен: не найден pbpaste",
    platform_module.LINUX: (
        "Мониторинг буфера обмена недоступен: нет ни Wayland (wl-paste), "
        "ни X11 (xclip/xsel)"
    ),
}


def unavailable_backend_hint(platform: str | None = None) -> str:
    """Текст предупреждения для ``ClipboardMonitor.start()`` при ``backend is None``."""
    kind = platform_module.current_os(platform)
    return _UNAVAILABLE_HINTS.get(kind, _UNAVAILABLE_HINTS[platform_module.LINUX])


def extract_source_url(text: str) -> Optional[tuple[str, str]]:
    """Найти ссылку поддерживаемого источника: (url, source_id)."""
    return match_url(text)


def extract_youtube_url(text: str) -> Optional[str]:
    """Совместимость: ссылка YouTube или None."""
    return YOUTUBE.match(text)


class ClipboardMonitor:
    def __init__(
        self,
        queue_store: QueueStore,
        config_service=None,
        backend: ClipboardBackend | None = _DEFAULT_BACKEND,
    ):
        self._queue_store = queue_store
        self._config_service = config_service
        # Без явного backend'а — прежний Wayland-поток wl-paste (так монитор
        # создают старые тесты и код до выбора backend'а в main).
        if backend is _DEFAULT_BACKEND:
            backend = ClipboardBackend("wayland")
        self._backend = backend
        self._process: Optional[Gio.Subprocess] = None
        self._stdout: Optional[Gio.InputStream] = None
        self._cancellable: Optional[Gio.Cancellable] = None
        self._restart_source = 0
        self._restart_delay = RESTART_DELAY_SECONDS
        self._poll_source = 0
        self._poll_primed = False
        self._last_poll_text: Optional[str] = None

    def start(self) -> None:
        backend = self._backend
        if backend is None:
            logger.warning("%s", unavailable_backend_hint())
            return
        if backend.kind == "wayland":
            self._start_wayland()
            return
        if backend.kind in ("poll", "win32"):
            self._start_polling()
            return
        logger.warning("Неизвестный backend буфера обмена: %r", backend.kind)

    def _start_wayland(self) -> None:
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

    def _start_polling(self) -> None:
        if self._poll_source:
            return
        self._poll_primed = False
        self._last_poll_text = None
        # Первый опрос — по таймеру, а не в start(): запуск приложения не
        # должен ждать внешнюю утилиту.
        self._poll_source = GLib.timeout_add(POLL_INTERVAL_MS, self._poll)

    def _poll(self) -> bool:
        """Один такт опроса буфера (xclip/xsel/pbpaste/Win32 API/PowerShell)."""
        backend = self._backend
        if backend is None or backend.kind not in ("poll", "win32"):
            return GLib.SOURCE_REMOVE
        if backend.kind == "win32":
            text = self._read_win32_clipboard()
        else:
            text = self._read_clipboard(backend.command)
        if not self._poll_primed:
            # Снимок — результат первого опроса, каким бы он ни был (в том числе
            # None: пустой буфер или картинка). Ссылка, скопированная до запуска
            # приложения, не должна скачаться сама, но и первая ссылка после
            # старта не должна проглатываться как снимок: при старте с картинкой
            # она терялась (Windows, VM-проверка 0.7.2).
            self._poll_primed = True
            self._last_poll_text = text
        elif text is not None and text != self._last_poll_text:
            self._last_poll_text = text
            for line in text.splitlines():
                self._handle_clipboard_text(line)
        return True

    @staticmethod
    def _read_win32_clipboard() -> Optional[str]:
        """Прочитать буфер Windows через Win32 API (без запуска процессов)."""
        return platform_module.read_windows_clipboard()

    @staticmethod
    def _read_clipboard(command: tuple[str, ...]) -> Optional[str]:
        try:
            completed = subprocess.run(
                list(command),
                capture_output=True,
                timeout=POLL_TIMEOUT_SECONDS,
                check=False,
                **platform_module.no_window_kwargs(),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.debug("Буфер обмена: ошибка чтения %s: %s", command[0], exc)
            return None
        if completed.returncode != 0:
            # Пустой буфер (xclip возвращает 1) — штатный случай, не ошибка.
            logger.debug(
                "Буфер обмена: %s завершился с кодом %s",
                command[0],
                completed.returncode,
            )
            return None
        return completed.stdout.decode("utf-8", errors="replace")

    def _handle_clipboard_text(self, text: str) -> None:
        found = extract_source_url(text)
        if found is None:
            return
        url, source_id = found
        if self._source_enabled(source_id):
            self._on_url_found(url, source_id)
        else:
            logger.debug("Ignoring %s URL: source is disabled", source_id)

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

        self._handle_clipboard_text(line)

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

        if self._poll_source:
            GLib.source_remove(self._poll_source)
            self._poll_source = 0
        self._poll_primed = False
        self._last_poll_text = None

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
