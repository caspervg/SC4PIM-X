import contextlib
import logging
import os
import re
import sys
import threading

from sc4pimx import logsetup, paths


@contextlib.contextmanager
def restored_process_state(names):
    """Put the environment variables, the logger and the exception hooks back afterwards."""
    before = {name: os.environ.get(name) for name in names}
    logger = logging.getLogger("sc4pimx")
    state = (logger.level, logger.propagate, list(logger.handlers))
    hooks = (sys.excepthook, threading.excepthook)
    try:
        yield
    finally:
        for handler in list(logger.handlers):
            if handler not in state[2]:
                logger.removeHandler(handler)
                handler.close()
        logger.setLevel(state[0])
        logger.propagate = state[1]
        sys.excepthook, threading.excepthook = hooks
        for name, value in before.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def scenario_log_level_from_environment_with_rotation(tmp_path):
    with restored_process_state(("APPDATA", "SC4PIM_LOG_LEVEL")):
        os.environ["APPDATA"] = str(tmp_path)
        os.environ["SC4PIM_LOG_LEVEL"] = " error "
        data_dir = paths.ensure_user_data_dir()
        (data_dir / "config.toml").write_text(
            '[Logging]\nLevel = "DEBUG"\nConsole = "off"\nFile = "1"\nEnabled = "maybe"\n'
            'Filename = "   "\nMaxBytes = 0\nBackupCount = "1"\n',
            encoding="utf-8",
        )
        logger = logsetup.configure_logging()
        child = logging.getLogger("sc4pimx.sample")
        child.warning("below the level")
        child.error("first")
        child.error("second")
        child.error("third")
        files = {}
        for path in sorted(data_dir.glob("*.log*")):
            text = path.read_text(encoding="utf-8")
            files[path.name] = re.sub(r"(?m)^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} ", "<time> ", text)
        return logger.name, logger.level, logger.propagate, files
