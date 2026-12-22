import logging
import re
import sys
import threading

import pytest

from sc4pimx import logsetup

STAMP = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} "


@pytest.fixture
def clean_logging():
    """Put the process-wide logging state back as it was."""
    logger = logging.getLogger("sc4pimx")
    before = (logger.level, logger.propagate, list(logger.handlers))
    hooks = (sys.excepthook, threading.excepthook)
    yield
    for handler in list(logger.handlers):
        if handler not in before[2]:
            logger.removeHandler(handler)
            handler.close()
    logger.setLevel(before[0])
    logger.propagate = before[1]
    sys.excepthook, threading.excepthook = hooks


def test_logging_is_configured_once_from_config_toml(monkeypatch, tmp_path, capsys, clean_logging):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.delenv("SC4PIM_LOG_LEVEL", raising=False)
    data_dir = tmp_path / "sc4pimx"
    data_dir.mkdir()
    (data_dir / "config.toml").write_text(
        '[Logging]\nLevel = " warning "\nFilename = "app.log"\nConsole = "yes"\n', encoding="utf-8"
    )

    logger = logsetup.configure_logging()

    assert logger.name == "sc4pimx"
    assert logger.level == logging.WARNING
    assert logger.propagate is False

    again = logsetup.configure_logging(logging.DEBUG)
    assert again.name == "sc4pimx"
    assert again.level == logging.WARNING

    child = logging.getLogger("sc4pimx.sample")
    child.info("too quiet")
    child.warning("loud enough")

    error = ValueError("boom")
    sys.excepthook(ValueError, error, None)

    text = (data_dir / "app.log").read_text(encoding="utf-8")
    console = capsys.readouterr().err
    for output in (text, console):
        lines = output.splitlines()
        assert re.fullmatch(STAMP + r"WARNING sc4pimx\.sample: loud enough", lines[0])
        assert re.fullmatch(STAMP + r"CRITICAL sc4pimx: Unhandled exception", lines[1])
        assert lines[-1] == "ValueError: boom"
        assert output.count("loud enough") == 1
        assert "too quiet" not in output
