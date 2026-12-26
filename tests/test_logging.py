"""A failure on his PC leaves a trace, and the trace holds no invoice content."""
import logging

import pytest

from pharmafly_assistant import logging_setup
from pharmafly_assistant.pipeline import orchestrator


@pytest.fixture()
def fresh_logging(tmp_path):
    logger = logging.getLogger(logging_setup.LOGGER_NAME)
    old = (list(logger.handlers), logger.level, logger.propagate,
           logging_setup._LOG_CONFIGURED)
    for h in list(logger.handlers):
        logger.removeHandler(h)
    logging_setup._LOG_CONFIGURED = False
    yield tmp_path / "logs"
    for h in list(logger.handlers):
        h.close()
        logger.removeHandler(h)
    for h in old[0]:
        logger.addHandler(h)
    logger.setLevel(old[1])
    logger.propagate = old[2]
    logging_setup._LOG_CONFIGURED = old[3]


def _flush():
    for h in logging.getLogger(logging_setup.LOGGER_NAME).handlers:
        h.flush()


def test_failure_is_written_with_the_error_type_only(fresh_logging):
    logging_setup.setup_logging(fresh_logging)
    logging_setup.log_failure("watch: process_file",
                              ValueError("CEFAXONE 1GM price 37.000 line 4"))
    _flush()
    text = (fresh_logging / "assistant.log").read_text(encoding="utf-8")
    assert "watch: process_file failed: ValueError" in text
    assert "CEFAXONE" not in text and "37.000" not in text


def test_module_loggers_reach_the_file(fresh_logging):
    """The pipeline logs under its own module name; it must land in the file."""
    logging_setup.setup_logging(fresh_logging)
    logging.getLogger(orchestrator.__name__).warning("grid read failed: %s", "KeyError")
    _flush()
    assert "grid read failed: KeyError" in (fresh_logging / "assistant.log").read_text(
        encoding="utf-8")


def test_pipeline_warnings_log_the_type_not_the_message():
    import inspect
    src = inspect.getsource(orchestrator)
    assert 'log.warning("grid read failed: %s", exc)' not in src
    assert 'log.warning("numeric column re-read failed: %s", exc)' not in src


def test_startup_is_wired_in_both_entry_points():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    assert "setup_logging(settings.logs_dir)" in (
        root / "src/pharmafly_assistant/cli.py").read_text(encoding="utf-8")
    assert (root / "launcher.py").read_text(encoding="utf-8").count(
        "setup_logging(settings.logs_dir)") >= 2
