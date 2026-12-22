from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import tempfile
import threading
from pathlib import Path

from . import config
from .paths import ensure_user_data_dir

LOGGER_NAME = "sc4pimx"
LOG_FILENAME = "sc4pimx.log"

_configured = False
_previous_excepthook = None
_previous_threading_excepthook = None


def _as_bool(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    text = value.strip().lower() if isinstance(value, str) else None
    if text in ("1", "true", "yes", "on"):
        return True
    return False if text in ("0", "false", "no", "off") else default


def _as_int(value, default: int, minimum: int = 0) -> int:
    try:
        return max(minimum, int(value))
    except (TypeError, ValueError):
        return default


def _as_level(value, default: int = logging.INFO) -> int:
    if isinstance(value, int):
        return value
    if not isinstance(value, str):
        return default
    text = value.strip().upper()
    return int(text) if text.isdecimal() else logging.getLevelNamesMapping().get(text, default)


def _load_config() -> tuple[dict, BaseException | None]:
    error = None
    try:
        raw = config.load().get("Logging", {})
    except Exception as exc:
        raw, error = {}, exc
    if not isinstance(raw, dict):
        raw = {}
    options = {
        "enabled": _as_bool(raw.get("Enabled"), True),
        "level": _as_level(raw.get("Level")),
        "file": _as_bool(raw.get("File"), True),
        "console": _as_bool(raw.get("Console"), True),
        "filename": str(raw.get("Filename", LOG_FILENAME)).strip() or LOG_FILENAME,
        "max_bytes": _as_int(raw.get("MaxBytes"), 2_000_000, minimum=1),
        "backup_count": _as_int(raw.get("BackupCount"), 3),
    }
    if "SC4PIM_LOG_LEVEL" in os.environ:
        options["level"] = _as_level(os.environ["SC4PIM_LOG_LEVEL"], options["level"])
    return options, error


def install_excepthooks(logger: logging.Logger | None = None) -> None:
    global _previous_excepthook, _previous_threading_excepthook
    logger = logger or logging.getLogger(LOGGER_NAME)
    if _previous_excepthook is None:
        _previous_excepthook = sys.excepthook

        def log_unhandled(exc_type, exc, tb):
            if issubclass(exc_type, KeyboardInterrupt):
                _previous_excepthook(exc_type, exc, tb)
            else:
                logger.critical("Unhandled exception", exc_info=(exc_type, exc, tb))

        sys.excepthook = log_unhandled
    if _previous_threading_excepthook is None:
        _previous_threading_excepthook = threading.excepthook

        def log_in_thread(args):
            if args.exc_type is not SystemExit:
                logger.critical(
                    "Unhandled exception in thread %s",
                    args.thread.name if args.thread else "<unknown>",
                    exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
                )

        threading.excepthook = log_in_thread


def configure_logging(level: int | None = None) -> logging.Logger:
    """Attach handlers to the "sc4pimx" logger; only the first call has an effect."""
    global _configured
    logger = logging.getLogger(LOGGER_NAME)
    if _configured:
        return logger
    options, config_error = _load_config()
    level = options["level"] if level is None else level
    logger.setLevel(level)
    logger.propagate = False
    formatter = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S")

    def attach(handler):
        handler.setFormatter(formatter)
        logger.addHandler(handler)

    errors, log_path = [], None
    if options["enabled"] and options["file"]:
        for filename in (options["filename"], Path(tempfile.gettempdir()) / LOG_FILENAME):
            try:
                path = Path(filename)
                if not path.is_absolute():
                    path = ensure_user_data_dir() / path
                attach(logging.handlers.RotatingFileHandler(
                    path, maxBytes=options["max_bytes"], backupCount=options["backup_count"], encoding="utf-8"))
                log_path = path
                break
            except OSError as exc:
                errors.append(exc)
    # stderr is None in a windowed PyInstaller build.
    console = options["enabled"] and options["console"] and sys.stderr is not None
    if console:
        attach(logging.StreamHandler())
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    install_excepthooks(logger)
    _configured = True
    if config_error is not None:
        logger.warning("Could not read logging config; using defaults", exc_info=config_error)
    for error in errors:
        logger.warning("Could not open configured log file", exc_info=error)
    logger.debug("Logging configured level=%s file=%s console=%s handlers=%d",
                 logging.getLevelName(level), log_path or "disabled", console, len(logger.handlers))
    return logger
