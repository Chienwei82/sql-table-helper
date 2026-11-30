"""The redacting diagnostic log (DESIGN §8.2/§12, S-sec-3/S-sec-4).

The plant-secret battery: known credentials are pushed through every shape a leaked
message could realistically take — a connection string, a driver error, a bare
literal, a brace-quoted ODBC value — and the test asserts the written text never
carries them. The audit log has the same battery; this one exists because that log
records Applies only, and "what did the app do" is a different question.

The rule the tests exist to pin (DESIGN §8.2): ``liblog`` output is sanitized at the
*provider boundary*, and the filter here is the second, shape-blind line of defence.
"""

import logging
import stat
import sys
from collections.abc import Iterator
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest

from mssql_manager_tui.infra.logging import (
    APP_LOG_NAME,
    MASK,
    RedactingFilter,
    add_secret_mask,
    redact,
    reset_secret_masks,
    setup_logging,
    shutdown_logging,
)


@pytest.fixture(autouse=True)
def _clean_logging_state() -> Iterator[None]:
    """Isolate the two pieces of module state between tests."""
    reset_secret_masks()
    yield
    shutdown_logging()
    reset_secret_masks()


def test_structured_pairs_are_masked() -> None:
    """``PWD=``, ``password=``, ``UID=``, ``Trusted_Connection=`` pairs all go dark."""
    for raw, leaked in [
        ("Driver={x};PWD=hunter2;Database=ERP", "hunter2"),
        ("password=topsecret-1;server=db", "topsecret-1"),
        ("UID=sa;Server=sql01", "UID=sa"),
        ("User Id=corp\\svc;Encrypt=yes", "corp\\svc"),
        ("Trusted_Connection=Yes;", "Trusted_Connection=Yes"),
    ]:
        masked = redact(raw)
        assert leaked not in masked
        assert MASK in masked


def test_brace_quoted_password_masking_has_no_tail() -> None:
    """``PWD={a;b}`` hides a ``;``: the braced form must be masked whole (review 2, #1)."""
    masked = redact("connect failed: DRIVER={x};PWD={hunt;er2}")
    assert "hunt" not in masked
    assert "er2" not in masked


def test_a_registered_secret_is_masked_wherever_it_appears() -> None:
    """The literal mask covers shapes no pattern knows — the belt-and-braces layer."""
    add_secret_mask("sup3r-s3cret")
    masked = redact("login failed for user sa (password referred: sup3r-s3cret)")
    assert "sup3r-s3cret" not in masked


def test_a_delimiter_bearing_secret_leaves_no_tail() -> None:
    """Masking whole first is the difference between hiding `hunter2;TAIL` and leaking it."""
    add_secret_mask("hunter2;TAIL")
    assert redact("auth says hunter2;TAIL was rejected") == "auth says *** was rejected"


def test_short_secrets_are_ignored_by_the_literal_mask() -> None:
    """A 1-2 char literal would garble every log line; the pair patterns still apply."""
    add_secret_mask("ab")
    masked = redact("PWD=ab; and ab plainly said")
    assert "PWD=ab" not in masked  # the structured form is masked by pattern…
    assert "ab plainly said" in masked  # …noise-free, the bare short word says


def test_the_filter_collapses_args_and_keeps_the_record() -> None:
    """Records are redacted *after* formatting, and never dropped."""
    add_secret_mask("hunter2")
    record = logging.LogRecord(
        name=f"{APP_LOG_NAME}.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="connecting with %s",
        args=("PWD=hunter2",),
        exc_info=None,
    )
    assert RedactingFilter().filter(record) is True
    assert "hunter2" not in str(record.msg)
    assert record.args == ()


def test_unbalanced_format_args_do_not_raise() -> None:
    """A record logging cannot format still passes through the filter, redacted."""
    record = logging.LogRecord(
        name=f"{APP_LOG_NAME}.test",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="driver said PWD=hunter2 %s %d",
        args=("one",),
        exc_info=None,
    )
    assert RedactingFilter().filter(record) is True
    assert "hunter2" not in str(record.msg)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes (0600/0700)")
def test_setup_creates_owner_only_file_and_missing_parent(tmp_path: Path) -> None:
    """0600 file in a created 0700 directory — the mode at *creation*, not after."""
    log_file = tmp_path / "nested" / "deeper" / "app.log"
    handler = setup_logging(log_file)
    handler.flush()
    assert log_file.exists()
    assert stat.S_IMODE(log_file.stat().st_mode) & 0o777 == 0o600
    assert stat.S_IMODE(log_file.parent.stat().st_mode) & 0o777 == 0o700


def test_records_reach_the_file_redacted(tmp_path: Path) -> None:
    """The full pipe: a planted secret in a child-logger record never hits the disk."""
    add_secret_mask("hunter2")
    log_file = tmp_path / "app.log"
    setup_logging(log_file)
    logging.getLogger(f"{APP_LOG_NAME}.connection").info(
        "connect failed: DRIVER={x};PWD=hunter2;tail"
    )
    shutdown_logging()  # close before reading, so the bytes are on disk
    assert "hunter2" not in log_file.read_text(encoding="utf-8")
    assert MASK in log_file.read_text(encoding="utf-8")


def test_setup_is_idempotent_replacing_the_previous_handler(tmp_path: Path) -> None:
    """A second setup must not stack handlers — one log location at a time."""
    first_file = tmp_path / "first.log"
    second_file = tmp_path / "second.log"
    setup_logging(first_file)
    setup_logging(second_file)
    app_logger = logging.getLogger(APP_LOG_NAME)
    rotating = [h for h in app_logger.handlers if isinstance(h, RotatingFileHandler)]
    assert len(rotating) == 1

    logging.getLogger(APP_LOG_NAME).info("after the switch")
    shutdown_logging()
    assert "after the switch" not in first_file.read_text(encoding="utf-8")
    assert "after the switch" in second_file.read_text(encoding="utf-8")


def test_setup_returns_a_rotating_handler_with_the_filter_attached(tmp_path: Path) -> None:
    """Rotation and redaction are wired into the handler setup builds."""
    handler = setup_logging(tmp_path / "app.log", debug=True)
    assert isinstance(handler, RotatingFileHandler)
    assert handler.maxBytes > 0 and handler.backupCount > 0
    assert any(isinstance(f, RedactingFilter) for f in handler.filters)
    assert logging.getLogger(APP_LOG_NAME).level == logging.DEBUG


def test_no_stderr_leak_when_no_file_is_configured(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The import-time NullHandler keeps the "handler of last resort" out of it.

    Without it, a WARNING from a library-style logger prints raw, *unfiltered* text
    to stderr — a redaction bypass nobody opted into.
    """
    assert any(isinstance(h, logging.NullHandler) for h in logging.getLogger(APP_LOG_NAME).handlers)
    logging.getLogger(f"{APP_LOG_NAME}.child").warning("PWD=hunter2 in a warning")
    captured = capsys.readouterr()
    assert "hunter2" not in captured.err + captured.out
