"""ODBC connection-string construction and driver import for Microsoft SQL Server.

The only place allowed to build a full connection string; ``sanitize_connection_string()``
is the only function whose output may reach a log or a user-facing message (DESIGN §8.2).
"""

import asyncio
import datetime
import struct
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from typing import Any, Protocol, TypeVar, cast

from ...domain.connection import AuthMode, ConnectionProfile
from ..errors import AuthError, ConnectError
from .errors import map_pyodbc_error

#: Result type of a driver call dispatched to the worker thread.
_T = TypeVar("_T")

__all__ = [
    "PyodbcModule",
    "build_connection_string",
    "import_driver",
    "import_mssql_python",
    "import_pyodbc",
    "sanitize_connection_string",
]


class PyodbcModule(Protocol):
    """Structural subset of the ``pyodbc`` module we use (keeps tests driver-free)."""

    def connect(self, connection_string: str, **kwargs: Any) -> Any: ...

    def Cursor(self) -> Any: ...

    def Error(self) -> type[BaseException]: ...


def import_pyodbc() -> PyodbcModule:
    """Import ``pyodbc`` lazily, translating a missing driver stack into ``ConnectError``."""
    try:
        import pyodbc  # type: ignore[import-not-found]  # no stubs on some hosts
    except ImportError as exc:  # pragma: no cover - depends on host setup
        raise ConnectError(
            "the 'pyodbc' driver could not be loaded; install unixODBC and the "
            "'ODBC Driver 18 for SQL Server' driver, then retry"
        ) from exc
    module: PyodbcModule = pyodbc
    return module


def import_mssql_python() -> PyodbcModule:
    """Import ``mssql_python`` lazily (the ``mssql-alt`` extra, OQ-1).

    The module is DB-API 2.0 and accepts the same ODBC connection string, so it
    satisfies the same structural protocol as pyodbc.
    """
    try:
        import mssql_python  # type: ignore[import-not-found]  # optional extra
    except ImportError as exc:  # pragma: no cover - depends on host setup
        raise ConnectError(
            "the 'mssql-python' driver could not be loaded; install the 'mssql-alt' "
            "extra (pip install 'mssql-manager-tui[mssql-alt]') and retry"
        ) from exc
    module: PyodbcModule = mssql_python
    return module


def import_driver(backend: str) -> PyodbcModule:
    """Resolve the driver module for a profile's ``backend`` option.

    Raises:
        ConnectError: the selected driver is not installed (the message names the
            extra to install).
        ValueError: an unknown backend name — a profile that cannot possibly work
            should say so before a connection is attempted.
    """
    if backend == "mssql-python":
        return import_mssql_python()
    if backend == "pyodbc":
        return import_pyodbc()
    raise ValueError(f"unknown driver backend {backend!r}")


#: Keys whose value must never reach a log or a user-facing message.
_SECRET_KEYS = frozenset({"PWD", "PASSWORD", "UID", "USER", "USER ID"})


def _quote(value: str) -> str:
    """Brace-quote an ODBC value containing ``;``, ``{`` or ``}``.

    A brace inside the value has to be doubled: the ODBC grammar closes the value at the
    *first* unescaped ``}``, so a password ``p}w`` would otherwise be sent as ``p`` with
    ``w}`` parsed as a bogus keyword — the driver would authenticate with the wrong
    password rather than fail loudly.
    """
    if any(char in value for char in ";{}"):
        return "{" + value.replace("}", "}}").replace("{", "{{") + "}"
    return value


def _split_chunks(connection_string: str) -> list[str]:
    """Split on ``;`` while keeping ``{...}`` values whole.

    Splitting naively is what made :func:`sanitize_connection_string` leak: ``PWD=a;b}``
    became ``PWD=a`` (masked) plus a bare ``b}`` chunk, and a chunk with no ``=`` looks
    like a flag rather than a secret.
    """
    chunks: list[str] = []
    current: list[str] = []
    depth = 0
    for char in connection_string:
        if char == "{":
            depth += 1
        elif char == "}" and depth:
            depth -= 1
        elif char == ";" and depth == 0:
            chunks.append("".join(current))
            current = []
            continue
        current.append(char)
    chunks.append("".join(current))
    return chunks


def build_connection_string(profile: ConnectionProfile, password: str | None = None) -> str:
    """Build the ODBC connection string for a profile.

    Raises:
        AuthError: SQL authentication without a password (caller must prompt or fail).
        ValueError: a password was supplied for an integrated-auth profile.
    """
    options = profile.options
    parts = [
        f"DRIVER={_quote(options.driver)}",
        f"SERVER={_quote(f'{profile.host},{profile.port}')}",
    ]
    if profile.database:
        parts.append(f"DATABASE={_quote(profile.database)}")

    if profile.auth is AuthMode.INTEGRATED:
        if password is not None:
            raise ValueError("integrated authentication does not use a password")
        parts.append("Trusted_Connection=yes")
    else:
        if not password:
            raise AuthError(
                f"no password available for profile {profile.name!r}; "
                "prompt for it or store it in the OS keyring"
            )
        parts.append(f"UID={_quote(profile.username or '')}")
        parts.append(f"PWD={_quote(password)}")
        if profile.auth is AuthMode.ENTRA:
            # Entra ID password authentication: the driver does the Azure AD token
            # exchange; the connection string shape is the documented one.
            parts.append("authentication=ActiveDirectoryPassword")

    parts.append("Encrypt=yes" if options.encrypt else "Encrypt=no")
    parts.append(
        "TrustServerCertificate=yes"
        if options.trust_server_certificate
        else "TrustServerCertificate=no"
    )
    parts.append(f"Connection Timeout={options.connect_timeout_s}")
    if options.application_intent:
        parts.append(f"ApplicationIntent={options.application_intent}")
    return ";".join(parts)


def sanitize_connection_string(connection_string: str) -> str:
    """Return a log/UI-safe rendering with the password masked.

    Every chunk without an ``=`` is dropped rather than passed through: an unparseable
    chunk is exactly where a braced secret's tail used to survive (``PWD=a;b}`` split
    naively leaves ``b}``, which has no ``=`` and so looked like a harmless flag).
    """
    parts: list[str] = []
    for chunk in _split_chunks(connection_string):
        key, separator, _ = chunk.partition("=")
        if not separator:
            continue
        parts.append(f"{key}=***" if key.strip().upper() in _SECRET_KEYS else chunk)
    return ";".join(parts)


#: ODBC type code the driver reports for ``datetimeoffset`` (SQL_SS_TIMESTAMPOFFSET).
SQL_SS_TIMESTAMPOFFSET = -155

#: ``datetimeoffset`` arrives as an 18-byte struct: six little-endian ``uint16`` fields for
#: year, month, day, hour, minute and second; a ``uint32`` of nanoseconds; and a signed
#: 16-bit UTC offset in minutes.
_DATETIMEOFFSET_FORMAT = "<6Hih"

#: Size in bytes of the struct above, used to reject truncated values.
_DATETIMEOFFSET_SIZE = struct.calcsize(_DATETIMEOFFSET_FORMAT)


def decode_datetimeoffset(raw: object) -> datetime.datetime | None:
    """Convert a raw ``datetimeoffset`` struct into an aware ``datetime``.

    pyodbc raises "ODBC SQL type -155 is not yet supported" for this type unless a
    converter is registered, which made every read of a table containing a
    ``datetimeoffset`` column fail outright. The type keeps its offset as ``tzinfo``
    rather than being flattened to UTC, so a round-trip preserves what was stored.
    """
    if raw is None:
        return None
    # pyodbc hands this over as a buffer, not as str or int.
    data = bytes(cast("bytes", raw))
    # Compare against the struct's real size, not against a character of the format string.
    if len(data) < _DATETIMEOFFSET_SIZE:
        raise ValueError(f"truncated datetimeoffset value ({len(data)} bytes)")
    year, month, day, hour, minute, second, nanos, offset_minutes = struct.unpack_from(
        _DATETIMEOFFSET_FORMAT, data, 0
    )
    offset = datetime.timedelta(minutes=offset_minutes)
    # datetime's tzinfo only spans -24h..+24h; clamp beyond that rather than fail.
    if not -datetime.timedelta(hours=24) <= offset < datetime.timedelta(hours=24):
        offset = datetime.timedelta(minutes=max(-1439, min(1439, offset_minutes)))
    return datetime.datetime(
        year,
        month,
        day,
        hour,
        minute,
        second,
        nanos // 1000,
        tzinfo=datetime.timezone(offset),
    )


def register_output_converters(connection: Any) -> None:
    """Teach a raw connection how to read the types pyodbc leaves unhandled."""
    with suppress(Exception):
        connection.add_output_converter(SQL_SS_TIMESTAMPOFFSET, decode_datetimeoffset)


class SingleThreadRunner:
    """Serializes driver calls onto one dedicated thread (DESIGN §5.1).

    pyodbc connections are not thread-safe; the design mandates a single worker thread
    per connection. The executor is closed on :meth:`close`.
    """

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="mssql-manager-tui-mssql"
        )

    async def run(self, func: Any, /, *args: Any, **kwargs: Any) -> Any:
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(self._executor, lambda: func(*args, **kwargs))
        except BaseException as exc:
            raise map_pyodbc_error(exc) from exc

    async def close(self) -> None:
        # shutdown(wait=True) blocks until in-flight driver calls finish; keep it
        # off the event loop so other coroutines are not stalled behind it.
        await asyncio.to_thread(self._executor.shutdown, wait=True)


def execute(cursor: Any, sql: str, params: Sequence[object] | None = None) -> None:
    """Run ``sql`` on ``cursor``, passing parameters only when there are any.

    pyodbc 5.3 counts an explicit ``None`` as a single NULL parameter rather than as
    "no parameters": ``cursor.execute(sql, None)`` raises "The SQL contains 0 parameter
    markers, but 1 parameters were supplied" against a parameterless statement. So the
    second argument has to be omitted entirely, not set to ``None``. An empty sequence
    is omitted too, so callers need not special-case it.
    """
    if not params:
        cursor.execute(sql)
    else:
        cursor.execute(sql, tuple(params))


def fetch_all(
    cursor: Any, sql: str, params: Sequence[object] | None = None
) -> list[dict[str, Any]]:
    """Execute a query and return rows as plain dicts (no driver types leak out).

    A statement that returns no result set (DDL, or DML used only for its effect) has
    an empty ``description``, and calling ``fetchall`` on it raises "No results. Previous
    SQL was not a query."; such statements yield an empty list instead.
    """
    execute(cursor, sql, params)
    description = cursor.description or ()
    if not description:
        return []
    columns = [str(item[0]) for item in description]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]
