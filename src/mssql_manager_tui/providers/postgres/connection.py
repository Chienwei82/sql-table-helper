"""psycopg connection construction and the single-worker-thread runner (DESIGN §5.1).

psycopg connections are driven from one dedicated thread, exactly like the pyodbc
ones: the driver is not thread-safe, and a single worker per connection keeps every
call ordered. Driver errors are translated at the boundary (``map_psycopg_error``) so
nothing above this module sees a psycopg exception (DESIGN §5.2).
"""

import asyncio
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol, TypeVar

from ...domain.connection import AuthMode, ConnectionProfile
from ..errors import AuthError, ConnectError
from .errors import map_psycopg_error

_T = TypeVar("_T")

__all__ = [
    "PsycopgModule",
    "SingleThreadRunner",
    "build_connection_kwargs",
    "execute",
    "fetch_all",
    "import_psycopg",
]


class PsycopgModule(Protocol):
    """Structural subset of the ``psycopg`` module we use (keeps tests driver-free)."""

    def connect(self, **kwargs: Any) -> Any: ...

    def Error(self) -> type[BaseException]: ...


def import_psycopg() -> PsycopgModule:
    """Import ``psycopg`` lazily, translating a missing driver into ``ConnectError``."""
    try:
        import psycopg  # type: ignore[import-not-found]  # optional extra
    except ImportError as exc:  # pragma: no cover - depends on host setup
        raise ConnectError(
            "the 'psycopg' driver could not be loaded; install the 'postgres' extra "
            "(pip install 'mssql-manager-tui[postgres]') and retry"
        ) from exc
    module: PsycopgModule = psycopg
    return module


def build_connection_kwargs(
    profile: ConnectionProfile, password: str | None = None
) -> dict[str, Any]:
    """Build the keyword arguments for ``psycopg.connect``.

    Raises:
        AuthError: SQL authentication without a password (caller must prompt or fail).
        ValueError: a password was supplied for an integrated-auth profile.
    """
    options = profile.options
    kwargs: dict[str, Any] = {
        "host": profile.host,
        "port": profile.port,
        "connect_timeout": options.connect_timeout_s,
        # autocommit=True is required, not cosmetic: psycopg defaults to a transaction
        # per session, which leaves reads holding open snapshots and a failed Apply
        # leaking the transaction. With it on, the BEGIN/COMMIT/ROLLBACK statements in
        # execute_changes are the only transactions that exist.
        "autocommit": True,
    }
    if profile.database:
        kwargs["dbname"] = profile.database
    if profile.auth is AuthMode.INTEGRATED:
        if password is not None:
            raise ValueError("integrated authentication does not use a password")
    else:
        if not password:
            raise AuthError(
                f"no password available for profile {profile.name!r}; "
                "prompt for it or store it in the OS keyring"
            )
        kwargs["user"] = profile.username or ""
        kwargs["password"] = password
    # ``require`` encrypts without verifying the server certificate — the same posture
    # as Encrypt=yes without TrustServerCertificate on the ODBC side.
    kwargs["sslmode"] = "require" if options.encrypt else "disable"
    return kwargs


class SingleThreadRunner:
    """Serializes driver calls onto one dedicated thread (DESIGN §5.1).

    The executor is closed on :meth:`close`.
    """

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="mssql-manager-tui-postgres"
        )

    async def run(self, func: Any, /, *args: Any, **kwargs: Any) -> Any:
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(self._executor, lambda: func(*args, **kwargs))
        except BaseException as exc:
            raise map_psycopg_error(exc) from exc

    async def close(self) -> None:
        # shutdown(wait=True) blocks until in-flight driver calls finish; keep it
        # off the event loop so other coroutines are not stalled behind it.
        await asyncio.to_thread(self._executor.shutdown, wait=True)


def execute(cursor: Any, sql: str, params: Sequence[object] | None = None) -> None:
    """Run ``sql`` on ``cursor``, passing parameters only when there are any."""
    if not params:
        cursor.execute(sql)
    else:
        cursor.execute(sql, tuple(params))


def fetch_all(
    cursor: Any, sql: str, params: Sequence[object] | None = None
) -> list[dict[str, Any]]:
    """Execute a query and return rows as plain dicts (no driver types leak out).

    A statement that returns no result set (DDL, or DML used only for its effect) has
    an empty ``description``; such statements yield an empty list instead.
    """
    execute(cursor, sql, params)
    description = cursor.description or ()
    if not description:
        return []
    columns = [str(item[0]) for item in description]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]
