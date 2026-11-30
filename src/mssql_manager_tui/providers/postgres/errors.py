"""Translation of ``psycopg`` errors into the provider error hierarchy (DESIGN §5.2).

psycopg reports the SQLSTATE on the exception itself (``exc.sqlstate``), which is a
much cleaner signal than pyodbc's embedded-in-text codes — so the mapping is a table
of SQLSTATEs rather than message parsing. The message is still sanitized and
whitespace-collapsed before it reaches the UI or the log (S-sec-4).
"""

import re

from ...infra.errors import AppError
from ..errors import AuthError, ConnectError, MetadataError, ProviderError, QueryError

__all__ = ["map_psycopg_error", "sanitize_driver_message"]

#: SQLSTATEs that mean "credentials rejected".
_AUTH_SQLSTATES = frozenset({"28P01", "28000"})

#: SQLSTATE class 08 — connection exception (server unreachable, link failure).
_CONNECTION_CLASS = "08"

#: SQLSTATE class 23 — integrity constraint violation.
_CONSTRAINT_CLASS = "23"

#: Constraint SQLSTATEs mapped to friendlier wording.
_CONSTRAINT_HINTS: dict[str, str] = {
    "23505": "another row already has this value",
    "23503": "referenced row is missing or still in use",
    "23502": "the column does not accept NULL",
    "23514": "a CHECK constraint rejected the value",
}

#: SQLSTATEs that mean the object is not there (or not visible).
_MISSING_SQLSTATES = frozenset({"42P01", "42P07", "42703", "3D000"})

#: Fragments that must never reach a log or the UI, stripped defensively. psycopg
#: messages do not echo the connection kwargs, but a driver that ever starts to is
#: caught here rather than trusted.
_REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)password\s*=\s*[^\s;]+"), "password=***"),
)


def sanitize_driver_message(message: str) -> str:
    """Collapse whitespace and strip any connection-string secret from a message."""
    cleaned = message
    for pattern, replacement in _REDACTIONS:
        cleaned = pattern.sub(replacement, cleaned)
    return " ".join(cleaned.split())


def _sqlstate(exc: BaseException) -> str | None:
    """The SQLSTATE psycopg attached to the exception, if any."""
    value = getattr(exc, "sqlstate", None)
    return value if isinstance(value, str) and value else None


def map_psycopg_error(exc: BaseException) -> AppError:
    """Map any exception raised by the driver to an ``AppError`` subtype.

    ``AppError`` instances pass through unchanged; anything else is wrapped with its
    class name preserved in the message, so a programming error stays readable in the
    status line instead of vanishing.
    """
    if isinstance(exc, AppError):
        return exc
    sqlstate = _sqlstate(exc)
    message = sanitize_driver_message(str(exc))
    detail = f"{exc.__class__.__name__}: {message}"

    if sqlstate in _AUTH_SQLSTATES:
        return AuthError("password authentication failed — check username and password")
    if sqlstate is not None and sqlstate.startswith(_CONNECTION_CLASS):
        return ConnectError(f"cannot reach the server ({sqlstate}): {message}")
    if sqlstate in _MISSING_SQLSTATES:
        return MetadataError(f"object not found: {message}")
    if sqlstate is not None and sqlstate.startswith(_CONSTRAINT_CLASS):
        hint = _CONSTRAINT_HINTS.get(sqlstate, "constraint violation")
        return QueryError(f"{hint}: {message}", sqlstate=sqlstate)
    if isinstance(exc, (OSError, TimeoutError)):
        return ConnectError(detail)
    return ProviderError(detail)
