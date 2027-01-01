import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest

from my_ytd.infrastructure import logging_setup

APP_LOGGER = "my_ytd"


def _app_handlers():
    return [
        handler
        for handler in logging.getLogger(APP_LOGGER).handlers
        if getattr(handler, "_my_ytd_file_handler", False)
    ]


@pytest.fixture(autouse=True)
def _clean_app_logger():
    yield
    logger = logging.getLogger(APP_LOGGER)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()


def test_configure_logging_writes_my_ytd_records_to_file(tmp_path, caplog):
    log_file = tmp_path / "logs" / "my_ytd.log"
    handler = logging_setup.configure_logging(str(log_file))

    assert handler is not None
    with caplog.at_level(logging.INFO, logger=APP_LOGGER):
        logging.getLogger("my_ytd.test").info("лог для файла")
    handler.flush()

    text = log_file.read_text(encoding="utf-8")
    assert "my_ytd.test" in text
    assert "лог для файла" in text
    assert "INFO" in text


def test_configure_logging_uses_log_path_from_platform_paths(tmp_path):
    handler = logging_setup.configure_logging(
        platform="linux", environ={"HOME": str(tmp_path)}
    )

    assert handler is not None
    expected = os.path.join(str(tmp_path), ".config", "my_ytd", "my_ytd.log")
    assert os.path.isfile(expected)


def test_repeated_setup_replaces_old_file_handler(tmp_path, caplog):
    logging_setup.configure_logging(str(tmp_path / "old.log"))
    second = logging_setup.configure_logging(str(tmp_path / "new.log"))

    assert _app_handlers() == [second]
    with caplog.at_level(logging.INFO, logger=APP_LOGGER):
        logging.getLogger("my_ytd.switch").info("только в новый")
    second.flush()

    assert "только в новый" in (tmp_path / "new.log").read_text(encoding="utf-8")
    assert "только в новый" not in (tmp_path / "old.log").read_text(encoding="utf-8")


def test_file_log_rotates_when_large(tmp_path, caplog):
    log_file = tmp_path / "my_ytd.log"
    handler = logging_setup.configure_logging(
        str(log_file), max_bytes=200, backup_count=1
    )

    assert handler is not None
    with caplog.at_level(logging.INFO, logger=APP_LOGGER):
        log = logging.getLogger("my_ytd.rotate")
        for index in range(10):
            log.info("сообщение %d %s", index, "x" * 50)
    handler.flush()

    assert log_file.is_file()
    assert (tmp_path / "my_ytd.log.1").is_file()


def test_unwritable_log_path_logs_warning_and_returns_none(tmp_path, caplog):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger=APP_LOGGER):
        handler = logging_setup.configure_logging(str(blocker / "my_ytd.log"))

    assert handler is None
    assert _app_handlers() == []
    assert "файл-лог недоступен" in caplog.text
