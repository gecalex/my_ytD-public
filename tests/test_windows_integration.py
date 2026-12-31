"""Интеграционные тесты Windows: настоящие Win32-вызовы без фейков.

Проверяются буфер обмена (через ``ctypes.windll``), именованный мьютекс и
inbox одноэкземплярности, реальные платформенные пути. На Linux и других ОС
весь модуль пропускается: Win32-API там нет. Тесты меняют содержимое буфера
обмена и в конце очищают его.
"""

import ctypes
import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from my_ytd.infrastructure import platform as platform_module
from my_ytd.infrastructure import platform_paths
from my_ytd.infrastructure import single_instance as si
from my_ytd.infrastructure.platform import read_windows_clipboard

pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="только Windows: реальные Win32-вызовы (буфер, мьютекс)",
)

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
OPEN_CLIPBOARD_ATTEMPTS = 10
OPEN_CLIPBOARD_RETRY_SECONDS = 0.1


def _clipboard_libraries():
    """Вернуть ``(user32, kernel32)`` с явными прототипами (хендлы — c_void_p)."""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = ctypes.c_int
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_int
    user32.CreateWindowExW.argtypes = [
        ctypes.c_uint,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_uint,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    user32.CreateWindowExW.restype = ctypes.c_void_p
    user32.DestroyWindow.argtypes = [ctypes.c_void_p]
    user32.DestroyWindow.restype = ctypes.c_int
    user32.RegisterClipboardFormatW.argtypes = [ctypes.c_wchar_p]
    user32.RegisterClipboardFormatW.restype = ctypes.c_uint
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_int
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p
    return user32, kernel32


def _open_clipboard(user32, owner) -> bool:
    """Открыть буфер обмена с ретраями: его может держать другое приложение."""
    for attempt in range(OPEN_CLIPBOARD_ATTEMPTS):
        if user32.OpenClipboard(owner):
            return True
        if attempt + 1 < OPEN_CLIPBOARD_ATTEMPTS:
            time.sleep(OPEN_CLIPBOARD_RETRY_SECONDS)
    return False


def _create_owner_window(user32):
    """Скрытое окно STATIC: валидный владелец буфера для EmptyClipboard."""
    return user32.CreateWindowExW(
        0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None
    )


def _set_clipboard_data(format_id: int, data: bytes) -> bool:
    """Положить байты в буфер в формате ``format_id``; False — буфер недоступен."""
    user32, kernel32 = _clipboard_libraries()
    # OpenClipboard(None) + EmptyClipboard обнуляют владельца, и тогда по MSDN
    # SetClipboardData падает. Владельцем делаем скрытое окно класса STATIC —
    # тот же приём, что использует pyperclip.
    owner = _create_owner_window(user32)
    try:
        if not _open_clipboard(user32, owner):
            return False
        block = None
        try:
            if not user32.EmptyClipboard():
                return False
            block = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            if not block:
                return False
            pointer = kernel32.GlobalLock(block)
            if not pointer:
                return False
            try:
                ctypes.memmove(pointer, data, len(data))
            finally:
                kernel32.GlobalUnlock(block)
            if not user32.SetClipboardData(format_id, block):
                return False
            # После успешного SetClipboardData памятью владеет система.
            block = None
            return True
        finally:
            if block:
                kernel32.GlobalFree(block)
            user32.CloseClipboard()
    finally:
        if owner:
            user32.DestroyWindow(owner)


def _set_clipboard_text(text: str) -> bool:
    """Записать Unicode-текст в буфер: UTF-16LE с завершающим NUL."""
    return _set_clipboard_data(CF_UNICODETEXT, (text + "\0").encode("utf-16-le"))


def _clear_clipboard() -> bool:
    """Опустошить буфер обмена через EmptyClipboard (с owner-окном)."""
    user32, _kernel32 = _clipboard_libraries()
    # И после очистки владелец не NULL: окно создаём и уничтожаем, как при
    # записи, чтобы не оставлять буфер с owner = NULL.
    owner = _create_owner_window(user32)
    try:
        if not _open_clipboard(user32, owner):
            return False
        try:
            return bool(user32.EmptyClipboard())
        finally:
            user32.CloseClipboard()
    finally:
        if owner:
            user32.DestroyWindow(owner)


def _register_clipboard_format(name: str) -> int:
    user32, _kernel32 = _clipboard_libraries()
    return int(user32.RegisterClipboardFormatW(name))


# --- буфер обмена ---


def test_cf_unicode_text_constant_matches_win32():
    assert platform_module.CF_UNICODETEXT == CF_UNICODETEXT == 13


def test_clipboard_text_roundtrip_with_cyrillic_and_url():
    text = f"Привет, мир! https://example.com/watch?v={uuid.uuid4().hex}"
    if not _set_clipboard_text(text):
        pytest.skip("буфер обмена недоступен в этой сессии")
    try:
        assert read_windows_clipboard() == text
        assert read_windows_clipboard() == text  # повторное чтение не ломается
        if not _clear_clipboard():
            pytest.skip("буфер обмена недоступен в этой сессии")
        assert read_windows_clipboard() is None
    finally:
        _clear_clipboard()


def test_empty_clipboard_reads_as_none():
    if not _clear_clipboard():
        pytest.skip("буфер обмена недоступен в этой сессии")
    assert read_windows_clipboard() is None


def test_non_text_clipboard_format_reads_as_none():
    # CF_TEXT класть нельзя: Windows синтезирует CF_UNICODETEXT из CF_TEXT
    # (Synthesized Clipboard Formats), и чтение вернуло бы строку. Свой
    # зарегистрированный формат так не конвертируется — это и есть «не-текст».
    format_id = _register_clipboard_format(f"my_ytD-test-{uuid.uuid4().hex}")
    if not format_id:
        pytest.skip("не удалось зарегистрировать формат буфера обмена")
    if not _set_clipboard_data(format_id, b"not a unicode text"):
        pytest.skip("буфер обмена недоступен в этой сессии")
    # HGLOBAL зарегистрированного формата (~18 байт) вручную не освобождаем:
    # свой WndProc ради WM_DESTROYCLIPBOARD не заводим (DefWindowProc его не
    # обрабатывает), а полноценный класс окна ради этого нита не нужен —
    # хендл освободит EmptyClipboard в finally.
    try:
        assert read_windows_clipboard() is None
    finally:
        _clear_clipboard()


# --- именованный мьютекс и inbox ---


def test_real_mutex_primary_secondary_and_release(tmp_path):
    name = f"Local\\my_ytD-test-{uuid.uuid4().hex}"
    first_args = ["https://example.com/a"]
    second_args = ["https://example.com/c"]

    status, lock = si.acquire_or_forward(first_args, inbox_dir=str(tmp_path), name=name)
    assert status == "primary"
    assert lock is not None
    try:
        assert lock.held is True
        assert lock.name == name

        second_status, second_lock = si.acquire_or_forward(
            second_args, inbox_dir=str(tmp_path), name=name
        )
        assert second_status == "secondary"
        assert second_lock is None
        assert si.take_requests(str(tmp_path)) == [second_args]
    finally:
        lock.release()

    status_after_release, lock_after_release = si.acquire_or_forward(
        first_args, inbox_dir=str(tmp_path), name=name
    )
    try:
        assert status_after_release == "primary"
        assert lock_after_release is not None
        assert lock_after_release.held is True
        assert lock_after_release.name == name
    finally:
        if lock_after_release is not None:
            lock_after_release.release()


# --- реальные платформенные пути ---


def _expected_config_dir() -> str:
    """Ожидаемый каталог конфига Windows (как в platform_paths.config_dir)."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return os.path.join(appdata, "my_ytd")
    home = (
        os.environ.get("USERPROFILE")
        or os.environ.get("HOME")
        or os.path.expanduser("~")
    )
    return os.path.join(home, "AppData", "Roaming", "my_ytd")


def test_config_dir_uses_real_appdata_on_windows():
    actual = platform_paths.config_dir()

    assert actual == _expected_config_dir()
    assert os.path.basename(actual) == "my_ytd"


def test_default_inbox_dir_is_ipc_under_config_dir():
    actual = si.default_inbox_dir()

    assert actual == os.path.join(_expected_config_dir(), "ipc")
    assert actual == os.path.join(platform_paths.config_dir(), "ipc")
