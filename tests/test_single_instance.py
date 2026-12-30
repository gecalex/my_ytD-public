import json
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from my_ytd.infrastructure import platform_paths
from my_ytd.infrastructure import single_instance as si

URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


class _FakeMutexApi:
    """Фейковый Win32-мьютекс: запоминает вызовы и отдаёт заданный результат."""

    def __init__(
        self,
        *,
        handle=0x55,
        already_exists=False,
        create_error=None,
        close_error=None,
    ):
        self.handle = handle
        self.already_exists = already_exists
        self.create_error = create_error
        self.close_error = close_error
        self.created: list[str] = []
        self.closed: list[object] = []

    def create(self, name):
        self.created.append(name)
        if self.create_error is not None:
            raise self.create_error
        return self.handle, self.already_exists

    def close(self, handle):
        self.closed.append(handle)
        if self.close_error is not None:
            raise self.close_error


# --- inbox: файловые заявки второго экземпляра ---


def test_inbox_dir_is_under_config_dir(monkeypatch):
    monkeypatch.setattr(platform_paths, "config_dir", lambda: "/tmp/appdata/my_ytd")

    assert si.default_inbox_dir() == os.path.join("/tmp/appdata/my_ytd", "ipc")


def test_write_and_take_request_roundtrip(tmp_path):
    path = si.write_request(["--settings", URL], inbox_dir=str(tmp_path), pid=7)
    assert path is not None
    assert os.path.dirname(path) == str(tmp_path)
    assert os.listdir(tmp_path) == [os.path.basename(path)]  # .tmp не остался

    assert si.take_requests(str(tmp_path)) == [["--settings", URL]]
    assert os.listdir(tmp_path) == []


def test_empty_args_request_is_preserved(tmp_path):
    si.write_request([], inbox_dir=str(tmp_path), pid=7)

    # Ручной запуск без аргументов: первый экземпляр должен показать окно.
    assert si.take_requests(str(tmp_path)) == [[]]


def test_requests_are_taken_in_write_order(tmp_path):
    si.write_request(["--second"], inbox_dir=str(tmp_path), pid=20, now_ns=200)
    si.write_request(["--third"], inbox_dir=str(tmp_path), pid=10, now_ns=300)
    si.write_request(["--first"], inbox_dir=str(tmp_path), pid=30, now_ns=100)

    assert si.take_requests(str(tmp_path)) == [["--first"], ["--second"], ["--third"]]


def test_corrupted_request_is_skipped_and_removed(tmp_path, caplog):
    (tmp_path / "00000000000000000001-1.json").write_text("{not json", encoding="utf-8")
    si.write_request([URL], inbox_dir=str(tmp_path), pid=2, now_ns=2)

    with caplog.at_level("WARNING"):
        assert si.take_requests(str(tmp_path)) == [[URL]]

    assert "битая заявка" in caplog.text
    assert os.listdir(tmp_path) == []


@pytest.mark.parametrize("payload", [{"args": "oops"}, {"nope": 1}, [URL]])
def test_request_without_args_list_is_dropped(tmp_path, payload, caplog):
    (tmp_path / "00000000000000000001-1.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )

    with caplog.at_level("WARNING"):
        assert si.take_requests(str(tmp_path)) == []

    assert "без списка аргументов" in caplog.text
    assert os.listdir(tmp_path) == []


def test_tmp_and_other_files_are_ignored_by_take(tmp_path):
    (tmp_path / "00000000000000000001-1.json.tmp").write_text("{}", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("keep", encoding="utf-8")

    assert si.take_requests(str(tmp_path)) == []
    assert sorted(os.listdir(tmp_path)) == [
        "00000000000000000001-1.json.tmp",
        "notes.txt",
    ]


def test_take_requests_missing_dir_returns_empty(tmp_path):
    assert si.take_requests(str(tmp_path / "missing")) == []


def test_take_requests_file_instead_of_dir_is_logged(tmp_path, caplog):
    blocked = tmp_path / "not-a-dir"
    blocked.write_text("x", encoding="utf-8")

    with caplog.at_level("WARNING"):
        assert si.take_requests(str(blocked)) == []

    assert "не удалось прочитать очередь заявок" in caplog.text


def test_clear_requests_removes_requests_and_tmp_only(tmp_path):
    (tmp_path / "a.json").write_text("{}", encoding="utf-8")
    (tmp_path / "b.json.tmp").write_text("{}", encoding="utf-8")
    (tmp_path / "keep.txt").write_text("x", encoding="utf-8")

    si.clear_requests(str(tmp_path))

    assert os.listdir(tmp_path) == ["keep.txt"]


def test_clear_requests_missing_dir_is_noop(tmp_path):
    si.clear_requests(str(tmp_path / "missing"))


# --- мьютекс и выбор роли при запуске ---


def test_mutex_name_is_session_local():
    assert si.MUTEX_NAME.startswith("Local\\")
    assert "my_ytD" in si.MUTEX_NAME


def test_primary_creates_mutex_and_release_closes_handle(tmp_path):
    api = _FakeMutexApi(already_exists=False)

    status, lock = si.acquire_or_forward(["--hidden"], inbox_dir=str(tmp_path), api=api)

    assert status == "primary"
    assert lock is not None
    assert lock.held is True
    assert api.created == [si.MUTEX_NAME]
    assert si.take_requests(str(tmp_path)) == []

    lock.release()
    assert api.closed == [0x55]
    assert lock.held is False

    lock.release()  # повторный release безопасен
    assert api.closed == [0x55]


def test_secondary_writes_request_closes_handle_and_does_not_lock(tmp_path):
    api = _FakeMutexApi(already_exists=True)

    status, lock = si.acquire_or_forward([URL], inbox_dir=str(tmp_path), api=api)

    assert status == "secondary"
    assert lock is None
    assert api.closed == [0x55]
    assert si.take_requests(str(tmp_path)) == [[URL]]


def test_secondary_roundtrips_empty_args(tmp_path):
    api = _FakeMutexApi(already_exists=True)

    status, lock = si.acquire_or_forward([], inbox_dir=str(tmp_path), api=api)

    assert status == "secondary"
    assert lock is None
    assert si.take_requests(str(tmp_path)) == [[]]


def test_secondary_with_unwritable_inbox_starts_unlocked(tmp_path, caplog):
    api = _FakeMutexApi(already_exists=True)
    blocked = tmp_path / "not-a-dir"
    blocked.write_text("x", encoding="utf-8")

    with caplog.at_level("WARNING"):
        status, lock = si.acquire_or_forward([URL], inbox_dir=str(blocked), api=api)

    assert status == "primary"
    assert lock is None
    assert api.closed == [0x55]
    assert "аргументы не переданы работающему экземпляру" in caplog.text


def test_disabled_without_win32_api(monkeypatch):
    monkeypatch.setattr(si, "_win32_mutex_api", lambda: None)

    assert si.acquire_or_forward([URL]) == ("disabled", None)


def test_disabled_when_create_mutex_fails(tmp_path, caplog):
    api = _FakeMutexApi(handle=0)

    with caplog.at_level("WARNING"):
        status, lock = si.acquire_or_forward([], inbox_dir=str(tmp_path), api=api)

    assert (status, lock) == ("disabled", None)
    assert api.created == [si.MUTEX_NAME]
    assert api.closed == []
    assert "не удалось создать мьютекс" in caplog.text


def test_disabled_when_create_mutex_raises(tmp_path, caplog):
    api = _FakeMutexApi(create_error=OSError("no kernel32"))

    with caplog.at_level("WARNING"):
        status, lock = si.acquire_or_forward([], inbox_dir=str(tmp_path), api=api)

    assert (status, lock) == ("disabled", None)
    assert "не удалось создать мьютекс" in caplog.text


def test_release_close_error_is_logged_not_raised(caplog):
    api = _FakeMutexApi(close_error=OSError("boom"))
    lock = si.InstanceLock(api, 0x99)

    with caplog.at_level("DEBUG"):
        lock.release()

    assert lock.held is False
    assert "не удалось закрыть мьютекс" in caplog.text


def test_custom_mutex_name_is_used(tmp_path):
    api = _FakeMutexApi(already_exists=False)

    status, lock = si.acquire_or_forward(
        [], inbox_dir=str(tmp_path), api=api, name="Local\\my_ytD-test"
    )

    assert status == "primary"
    assert api.created == ["Local\\my_ytD-test"]
    assert lock is not None
    assert lock.name == "Local\\my_ytD-test"
    lock.release()


def test_win32_mutex_api_is_none_without_win32(monkeypatch):
    monkeypatch.setattr(si, "ctypes", SimpleNamespace())

    assert si._win32_mutex_api() is None
