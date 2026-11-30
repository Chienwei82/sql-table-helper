"""The diagnostic log: one rotating, redacted file where the app records what it did.

The audit log (:mod:`mssql_manager_tui.storage.audit`) answers "what was written to
which database"; this module answers "what did the app itself do" — connects,
disconnects, worker failures. Until now that trail simply did not exist: a failure in
the field left nothing behind but an on-screen toast.

Every record reaches the file through :class:`RedactingFilter` (DESIGN §8.2, S-sec-3/4):

* structured credential fragments are masked by pattern — ``PWD=``, ``password=``,
  ``UID=``, ``Trusted_Connection=`` pairs, **including ODBC brace-quoted values** (the
  shape whose tail ``sanitize_connection_string`` leaked in review round 2);
* the literal secrets of the live session are masked wherever they appear — the
  belt-and-braces layer that catches message shapes no pattern knows.

Notes on the seams:

* :func:`redact` is pure string work, so the redaction rules are unit-tested without
  a file, a handler or a terminal;
* the file's *location* is decided by the caller (``storage.paths.log_file_path``), so
  this module stays free of any storage import the layering forbids;
* a :class:`logging.NullHandler` is attached at import, so library-style logging never
  spills to stderr through the "handler of last resort" when no file is configured —
  an unfiltered path aimed straight at raw stderr by accident.
"""

import contextlib
import logging
import os
import re
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

__all__ = [
    "APP_LOG_NAME",
    "MASK",
    "RedactingFilter",
    "add_secret_mask",
    "redact",
    "reset_secret_masks",
    "setup_logging",
    "shutdown_logging",
]

#: The logger namespace every module in this app logs under. Child loggers
#: (``mssql_manager_tui.connection``…) propagate here and nowhere else: the handler
#: is attached to this logger only, so an ambient root-logging configuration (pytest,
#: another app embedding us) never bypasses the redacting filter.
APP_LOG_NAME = "mssql_manager_tui"

#: What every masked fragment becomes.
MASK = "***"

#: ODBC brace-quoted credential values: ``PWD={hunt;er2}`` hides a ``;`` the plain
#: pattern would split on — the exact shape whose tail once leaked into logs.
_BRACED_PAIR = re.compile(r"(?i)\b(?:password|pwd)\s*=\s*\{[^{}]*\}")

#: Plain ``key=value`` pairs as they appear in connection strings and driver errors.
_SECRET_PAIR = re.compile(r"(?i)\b(?:password|pwd)\s*=\s*[^;\s}]+")
#: ``UID``/``User Id``: usernames are masked too (they name an account, DESIGN §8.2).
_USER_PAIR = re.compile(r"(?i)\b(?:uid|user\s*id)\s*=\s*[^;\s}]+")
_TRUSTED_PAIR = re.compile(r"(?i)\btrusted_connection\s*=\s*[^;\s}]+")

_STRUCTURAL_PATTERNS = (_BRACED_PAIR, _SECRET_PAIR, _USER_PAIR, _TRUSTED_PAIR)

_lock = threading.Lock()
#: Literal secrets (the live session's password) masked wherever they appear. Applied
#: *before* the structural patterns so a secret split by a pattern's delimiter is
#: consumed whole rather than leaving an unmasked tail behind.
_secrets: list[str] = []

#: A secret shorter than this is ignored by the literal mask: masking every "ab" in
#: a log would garble it beyond use, and the structured patterns still cover the
#: pair forms a 1-2 char secret could realistically appear in.
_MIN_SECRET_LENGTH = 3


def add_secret_mask(secret: str) -> None:
    """Register the literal secret of the live session for position-blind masking.

    Called the moment a password is resolved, before anything can log it. Short
    values are ignored (see ``_MIN_SECRET_LENGTH``); callers never rely on this as
    their only defence — messages are sanitized at the provider boundary first.
    """
    if not secret or len(secret) < _MIN_SECRET_LENGTH:
        return
    with _lock:
        if secret not in _secrets:
            _secrets.append(secret)


def reset_secret_masks() -> None:
    """Forget every registered secret (test isolation only)."""
    with _lock:
        _secrets.clear()


def redact(text: str) -> str:
    """Mask every credential-shaped fragment in ``text`` (S-sec-3).

    Literal session secrets first, then the structural patterns — that order is the
    difference between masking ``hunter2;TAIL`` whole and leaking its tail.
    """
    with _lock:
        for secret in tuple(_secrets):
            text = text.replace(secret, MASK)
    for pattern in _STRUCTURAL_PATTERNS:
        text = pattern.sub(MASK, text)
    return text


class RedactingFilter(logging.Filter):
    """Collapse a record into its redacted message before any handler formats it.

    The patterns are applied to the *formatted* text (``record.getMessage()``) and the
    result is written back into ``msg`` with the args cleared, so no handler down the
    chain can re-format around raw args. Returns ``True`` always: redaction never
    drops a record, whatever it contains.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(record.getMessage())
        except Exception:  # unbalanced %-args: show the template rather than raise
            record.msg = redact(str(record.msg))
        record.args = ()
        return True


#: The one file handler ever attached; kept so a second ``setup_logging`` replaces it
#: instead of stacking duplicates (tests run this in-process many times).
_active_handler: RotatingFileHandler | None = None


def setup_logging(path: Path, *, debug: bool = False) -> logging.Handler:
    """Attach the rotating, redacting file handler and return it.

    The parent directory is created ``0700`` and the file ``0600`` — created with
    that mode *before* the handler opens it, where the audit log's chmod-after-write
    once left it world-readable for the duration. A failed setup is the caller's to
    handle: an unusable log location must never stop the app, so
    :func:`mssql_manager_tui.cli.main` wraps the call.

    Idempotent: a second call replaces the previous handler rather than stacking.
    """
    global _active_handler
    path.parent.mkdir(parents=True, exist_ok=True)
    # Platform-specific filesystems may refuse the mode; redaction does not depend on
    # it, only the local file-access policy does.
    with contextlib.suppress(OSError):
        os.chmod(path.parent, 0o700)
    if not path.exists():
        # Pre-create at 0600 so the handler never opens a world-readable file.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.close(fd)
    handler = RotatingFileHandler(path, maxBytes=1_048_576, backupCount=5, encoding="utf-8")
    handler.addFilter(RedactingFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-8s %(name)s %(message)s"))
    logger = logging.getLogger(APP_LOG_NAME)
    if _active_handler is not None:
        logger.removeHandler(_active_handler)
        _active_handler.close()
    logger.addHandler(handler)
    # Records must not escape to the host process's own root handlers: those would
    # format the message without this filter, which is the one thing redaction must
    # never depend on the surroundings to guarantee.
    logger.propagate = False
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    _active_handler = handler
    return handler


def shutdown_logging() -> None:
    """Detach and close the file handler (tests and runtime teardown).

    The reverse of :func:`setup_logging`: without it a second app instance in the
    same process (every test session) would keep a stale ``RotatingFileHandler``
    writing into a deleted temporary directory.
    """
    global _active_handler
    if _active_handler is not None:
        logging.getLogger(APP_LOG_NAME).removeHandler(_active_handler)
        _active_handler.close()
        _active_handler = None


logging.getLogger(APP_LOG_NAME).addHandler(logging.NullHandler())
