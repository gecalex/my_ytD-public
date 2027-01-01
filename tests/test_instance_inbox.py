import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from my_ytd import __version__
from my_ytd import main as main_module
from my_ytd.application.cli import format_usage
from my_ytd.infrastructure import single_instance
from my_ytd.main import MyYtdApplication

URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


@pytest.fixture(autouse=True)
def _no_real_file_logging(monkeypatch):
    """main() в тестах не создаёт настоящий файл-лог в ~/.config."""
    monkeypatch.setattr(main_module, "configure_logging", lambda *args, **kwargs: None)


class _FakeApplication:
    """Приложение-заглушка: только то, что нужно inbox-таймеру и main()."""

    def __init__(self):
        self._inbox_dir = None
        self._inbox_source = 0
        self.applied: list[list[str]] = []
        self.attached_inbox = None
        self.ran_argv = None

    def _apply_cli_args(self, args):
        self.applied.append(list(args))

    def attach_inbox(self, inbox_dir=None):
        MyYtdApplication.attach_inbox(self, inbox_dir)

    def _poll_inbox(self):
        return MyYtdApplication._poll_inbox(self)

    def run(self, argv):
        self.ran_argv = list(argv)
        return 0


def test_attach_inbox_clears_stale_requests_and_starts_timer(tmp_path, monkeypatch):
    (tmp_path / "00000000000000000001-1.json").write_text(
        '{"args": ["--settings"]}', encoding="utf-8"
    )
    added = []
    monkeypatch.setattr(
        main_module.GLib,
        "timeout_add",
        lambda interval, callback: added.append((interval, callback)) or 77,
    )
    app = _FakeApplication()

    MyYtdApplication.attach_inbox(app, str(tmp_path))

    assert app._inbox_dir == str(tmp_path)
    assert app._inbox_source == 77
    assert added[0][0] == single_instance.INBOX_POLL_INTERVAL_MS
    assert os.listdir(tmp_path) == []  # старая заявка упавшего процесса убрана
    # Повторный attach не плодит второй таймер.
    MyYtdApplication.attach_inbox(app, str(tmp_path))
    assert len(added) == 1


def test_poll_inbox_applies_requests_in_order_and_removes_files(tmp_path):
    single_instance.write_request(
        ["--settings"], inbox_dir=str(tmp_path), pid=1, now_ns=100
    )
    single_instance.write_request([URL], inbox_dir=str(tmp_path), pid=1, now_ns=200)
    app = _FakeApplication()
    app._inbox_dir = str(tmp_path)

    assert MyYtdApplication._poll_inbox(app) is True

    assert app.applied == [["--settings"], [URL]]
    assert os.listdir(tmp_path) == []


def test_poll_inbox_without_dir_is_noop():
    app = _FakeApplication()

    assert MyYtdApplication._poll_inbox(app) is True
    assert app.applied == []


def test_main_on_windows_secondary_exits_before_app_is_created(monkeypatch):
    monkeypatch.setattr(main_module, "current_os", lambda: main_module.WINDOWS)
    monkeypatch.setattr(
        main_module.single_instance,
        "acquire_or_forward",
        lambda args: ("secondary", None),
    )

    def forbidden_app():
        raise AssertionError("second instance must not create Gtk application")

    monkeypatch.setattr(main_module, "MyYtdApplication", forbidden_app)

    assert main_module.main() == 0


def test_main_primary_attaches_inbox_and_releases_lock(monkeypatch):
    released = []

    class _FakeLock:
        def release(self):
            released.append(True)

    app = _FakeApplication()
    created = []

    def fake_app_factory():
        created.append(app)
        app.attach_inbox = lambda inbox_dir=None: setattr(
            app, "attached_inbox", inbox_dir
        )
        return app

    monkeypatch.setattr(main_module, "current_os", lambda: main_module.WINDOWS)
    monkeypatch.setattr(
        main_module.single_instance,
        "acquire_or_forward",
        lambda args: ("primary", _FakeLock()),
    )
    monkeypatch.setattr(main_module, "MyYtdApplication", fake_app_factory)

    assert main_module.main() == 0
    assert created == [app]
    # inbox_dir=None → attach_inbox берёт default; в тесте проверяем сам вызов.
    assert hasattr(app, "attached_inbox")
    assert released == [True]
    assert app.ran_argv[0] == sys.argv[0]


def test_main_primary_without_lock_does_not_attach_inbox(monkeypatch):
    app = _FakeApplication()
    created = []
    monkeypatch.setattr(main_module, "current_os", lambda: main_module.WINDOWS)
    monkeypatch.setattr(
        main_module.single_instance,
        "acquire_or_forward",
        lambda args: ("primary", None),
    )
    monkeypatch.setattr(
        main_module,
        "MyYtdApplication",
        lambda: created.append(app) or app,
    )

    assert main_module.main() == 0
    assert created == [app]
    assert app._inbox_source == 0


def _forbid_app_and_instance(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("help/version must not reach the app or single-instance")

    monkeypatch.setattr(main_module, "MyYtdApplication", forbidden)
    monkeypatch.setattr(main_module.single_instance, "acquire_or_forward", forbidden)


def test_main_help_prints_usage_and_exits_before_app(monkeypatch, capsys):
    _forbid_app_and_instance(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["my_ytd", "--help"])

    assert main_module.main() == 0

    out = capsys.readouterr().out
    assert out == format_usage("my_ytd")
    assert "Использование:" in out
    assert "--hidden" in out
    assert "--version" in out


def test_main_help_short_flag_works(monkeypatch, capsys):
    _forbid_app_and_instance(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["my_ytd", "-h"])

    assert main_module.main() == 0
    assert "Использование:" in capsys.readouterr().out


def test_main_version_prints_version_and_exits_before_app(monkeypatch, capsys):
    _forbid_app_and_instance(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["my_ytd", "--version"])

    assert main_module.main() == 0
    assert capsys.readouterr().out.strip() == f"my_ytd {__version__}"


def test_main_help_without_stdout_does_not_crash(monkeypatch):
    """Windows-твин pythonw: sys.stdout is None — --help не должен падать."""
    _forbid_app_and_instance(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["my_ytd", "--help"])
    monkeypatch.setattr(sys, "stdout", None)

    assert main_module.main() == 0


def test_main_help_writes_utf8_when_stdout_is_cp1252(monkeypatch):
    """Windows без PYTHONUTF8: перенаправленный --help падал на кириллице.

    Воспроизведение VM-находки 01.01.2027: при ``my_ytd.exe --help > help.txt``
    с ANSI-кодировкой cp1252 справка с русским текстом падала с
    UnicodeEncodeError; main() должен переключить поток на UTF-8.
    """
    _forbid_app_and_instance(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["my_ytd", "--help"])
    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", stream)

    assert main_module.main() == 0

    stream.flush()
    assert "Использование:" in buffer.getvalue().decode("utf-8")


def test_main_configures_logging_before_single_instance(monkeypatch):
    order = []

    def configure_logging():
        order.append("logging")

    def acquire(*args, **kwargs):
        order.append("instance")
        return ("secondary", None)

    monkeypatch.setattr(main_module, "configure_logging", configure_logging)
    monkeypatch.setattr(main_module, "current_os", lambda: main_module.WINDOWS)
    monkeypatch.setattr(main_module.single_instance, "acquire_or_forward", acquire)
    monkeypatch.setattr(sys, "argv", ["my_ytd", "--hidden"])

    assert main_module.main() == 0
    assert order == ["logging", "instance"]
