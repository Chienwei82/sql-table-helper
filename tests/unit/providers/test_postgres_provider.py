"""Tests for the PostgreSQL provider: connect, fetch, metadata and Apply.

A fake psycopg module stands in for the driver, so the whole provider — including
transaction handling and rollback — is tested without a server. The fake connection
scripts responses per statement (rows for SELECTs, rowcounts for DML).
"""

from __future__ import annotations

from typing import Any

import pytest

from mssql_manager_tui.domain import (
    AuthMode,
    ChangeKind,
    ConnectionOptions,
    ConnectionProfile,
    PendingChange,
    PrimaryKey,
    Table,
    TableKind,
)
from mssql_manager_tui.domain.catalog import Column
from mssql_manager_tui.domain.identifiers import TableRef
from mssql_manager_tui.domain.rows import FetchSpec
from mssql_manager_tui.providers import (
    AuthError,
    ConnectError,
    ExecuteResult,
    MetadataError,
    ProviderError,
    QueryError,
)
from mssql_manager_tui.providers.postgres import PostgresProvider
from mssql_manager_tui.providers.postgres import provider as provider_module
from mssql_manager_tui.providers.postgres.connection import build_connection_kwargs
from mssql_manager_tui.providers.postgres.errors import map_psycopg_error

#: Scripted fake-cursor responses: SQL text → (description, rowcount, rows).
Script = dict[str, tuple[tuple[tuple[str, ...], ...] | None, int, list[tuple[object, ...]]]]


class FakePgError(Exception):
    """A psycopg-shaped exception: the SQLSTATE lives on the instance."""

    def __init__(self, message: str, sqlstate: str | None = None) -> None:
        super().__init__(message)
        self.sqlstate = sqlstate


class FakeCursor:
    def __init__(self, connection: FakeConnection) -> None:
        self._connection = connection
        self.description: tuple[tuple[str, ...], ...] | None = None
        self.rowcount = -1
        self._rows: list[tuple[object, ...]] = []

    def execute(self, sql: str, params: tuple[object, ...] | None = None) -> None:
        self._connection.executed.append((sql, params))
        script = self._connection.script
        if script is not None and sql in script:
            self.description, self.rowcount, self._rows = script[sql]
        elif "information_schema.columns" in sql:
            self.description = (("column_name",), ("data_type",))
            self._rows = [("Code", "character varying")]
        elif "pg_index" in sql:
            self.description = (
                ("is_primary_key",),
                ("constraint_name",),
                ("column_name",),
            )
            self._rows = [(True, "Country_pkey", "Code")]
        else:
            self.description = None
            self.rowcount = 1

    def fetchall(self) -> list[tuple[object, ...]]:
        return self._rows

    def close(self) -> None:
        pass


class FakeConnection:
    def __init__(self, script: Script | None) -> None:
        self.executed: list[tuple[str, tuple[object, ...] | None]] = []
        self.script = script
        self.closed = False

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def close(self) -> None:
        self.closed = True


class FakePsycopg:
    Error = FakePgError

    def __init__(self, script: Script | None = None):
        self.script = script
        self.connect_kwargs: dict[str, Any] | None = None
        self.connection: FakeConnection | None = None

    def connect(self, **kwargs: Any) -> FakeConnection:
        self.connect_kwargs = kwargs
        self.connection = FakeConnection(self.script)
        return self.connection


def make_profile(**overrides: Any) -> ConnectionProfile:
    defaults: dict[str, Any] = {
        "name": "pg",
        "provider": "postgres",
        "host": "localhost",
        "port": 5432,
        "database": "catalog",
        "auth": AuthMode.SQL,
        "username": "postgres",
    }
    defaults.update(overrides)
    return ConnectionProfile(**defaults)


def make_table() -> Table:
    return Table(
        schema="public",
        name="Country",
        kind=TableKind.BASE_TABLE,
        columns=(
            Column("Code", 1, "character varying", 2, None, None, False, None, False),
            Column("Name", 2, "character varying", 100, None, None, True, None, False),
        ),
        primary_key=PrimaryKey("Country_pkey", ("Code",)),
    )


def install(monkeypatch: pytest.MonkeyPatch, script: Script | None = None) -> FakePsycopg:
    fake = FakePsycopg(script)
    monkeypatch.setattr(provider_module, "import_psycopg", lambda: fake)
    return fake


# -- connection kwargs --------------------------------------------------------


def test_connection_kwargs_carry_credentials_and_sslmode() -> None:
    kwargs = build_connection_kwargs(make_profile(), "secret")
    assert kwargs["host"] == "localhost"
    assert kwargs["port"] == 5432
    assert kwargs["dbname"] == "catalog"
    assert kwargs["user"] == "postgres"
    assert kwargs["password"] == "secret"
    assert kwargs["sslmode"] == "require"
    assert kwargs["autocommit"] is True


def test_connection_kwargs_refuse_missing_or_misplaced_passwords() -> None:
    with pytest.raises(AuthError, match="no password available"):
        build_connection_kwargs(make_profile(), None)
    with pytest.raises(ValueError, match="integrated authentication"):
        build_connection_kwargs(make_profile(auth=AuthMode.INTEGRATED), "secret")


def test_ssl_can_be_disabled() -> None:
    kwargs = build_connection_kwargs(
        make_profile(options=ConnectionOptions(encrypt=False)), "secret"
    )
    assert kwargs["sslmode"] == "disable"


# -- error mapping -------------------------------------------------------------


def test_sqlstates_map_to_the_provider_hierarchy() -> None:
    assert isinstance(map_psycopg_error(FakePgError("x", "28P01")), AuthError)
    assert isinstance(map_psycopg_error(FakePgError("x", "08006")), ConnectError)
    assert isinstance(map_psycopg_error(FakePgError("x", "42P01")), MetadataError)
    assert isinstance(map_psycopg_error(FakePgError("x", "23505")), QueryError)
    assert isinstance(map_psycopg_error(FakePgError("x", "23503")), QueryError)
    # Non-driver exceptions keep their class name in the message rather than being
    # silently dropped; AppError instances pass through untouched.
    wrapped = map_psycopg_error(ValueError("boom"))
    assert isinstance(wrapped, ProviderError)
    assert "ValueError" in str(wrapped)


# -- connect / disconnect -------------------------------------------------------


async def test_connect_and_disconnect_drive_the_fake_driver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = install(monkeypatch)
    provider = PostgresProvider()
    conn = await provider.connect(make_profile(), "secret")
    assert conn.provider_name == "postgres"
    assert conn.server == "localhost:5432"
    assert fake.connect_kwargs is not None and fake.connect_kwargs["password"] == "secret"
    await provider.disconnect(conn)
    assert fake.connection is not None and fake.connection.closed


async def test_a_connection_from_another_provider_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install(monkeypatch)
    provider = PostgresProvider()

    class Foreign:
        provider_name = "mssql"
        server = "x"
        database = "y"

    with pytest.raises(MetadataError, match="belongs to 'mssql'"):
        await provider.list_databases(Foreign())


# -- fetch_rows ------------------------------------------------------------------


async def test_fetch_rows_over_fetches_one_and_reports_has_more(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script: Script = {
        'SELECT "Code", "Name" FROM "public"."Country" ORDER BY "Code" LIMIT 3 OFFSET 0': (
            (("Code",), ("Name",)),
            0,
            [("DE", "Germany"), ("ES", "Spain"), ("FR", "France")],
        )
    }
    install(monkeypatch, script)
    provider = PostgresProvider()
    conn = await provider.connect(make_profile(), "secret")
    page = await provider.fetch_rows(conn, make_table(), FetchSpec(limit=2))
    assert len(page.rows) == 2
    assert page.has_more is True
    assert page.rows[0]["Code"] == "DE"


# -- execute_changes ---------------------------------------------------------------


def make_change(kind: ChangeKind) -> PendingChange:
    before = {"Code": "DE", "Name": "Germany"}
    after = {"Code": "DE", "Name": "Deutschland"}
    return PendingChange(
        kind=kind,
        table=TableRef(schema="public", name="Country"),
        key=(("Code", "DE"),),
        before=before,
        after=after,
    )


async def test_apply_commits_inside_one_transaction(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch)
    provider = PostgresProvider()
    conn = await provider.connect(make_profile(), "secret")
    result = await provider.execute_changes(conn, make_table(), [make_change(ChangeKind.UPDATE)])
    assert isinstance(result, ExecuteResult)
    assert result.committed is True
    assert result.failed_index is None
    executed = [sql for sql, _ in provider._handle(conn).raw.executed]
    assert executed[0] == "BEGIN"
    assert executed[-1] == "COMMIT"
    assert any(sql.startswith('UPDATE "public"."Country"') for sql in executed)


async def test_apply_rolls_back_on_a_zero_row_update(monkeypatch: pytest.MonkeyPatch) -> None:
    script: Script = {
        'UPDATE "public"."Country" SET "Name" = %s WHERE "Code" = %s': (None, 0, []),
    }
    install(monkeypatch, script)
    provider = PostgresProvider()
    conn = await provider.connect(make_profile(), "secret")
    result = await provider.execute_changes(conn, make_table(), [make_change(ChangeKind.UPDATE)])
    assert result.committed is False
    assert result.has_conflicts
    assert result.failed_index == 0
    executed = [sql for sql, _ in provider._handle(conn).raw.executed]
    assert executed[-1] == "ROLLBACK"


async def test_apply_rolls_back_on_a_driver_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class FailingCursor(FakeCursor):
        def execute(self, sql: str, params: tuple[object, ...] | None = None) -> None:
            if sql.startswith("UPDATE"):
                raise FakePgError('duplicate key value violates unique constraint "x"', "23505")
            super().execute(sql, params)

    class FailingConnection(FakeConnection):
        def cursor(self) -> FailingCursor:
            return FailingCursor(self)

    fake = FakePsycopg()
    monkeypatch.setattr(provider_module, "import_psycopg", lambda: fake)
    original_connect = fake.connect

    def connect(**kwargs: Any) -> FailingConnection:
        original_connect(**kwargs)
        assert fake.connection is not None
        connection = FailingConnection(fake.script)
        fake.connection = connection
        return connection

    fake.connect = connect  # type: ignore[method-assign]
    provider = PostgresProvider()
    conn = await provider.connect(make_profile(), "secret")
    result = await provider.execute_changes(conn, make_table(), [make_change(ChangeKind.UPDATE)])
    assert result.committed is False
    assert result.error is not None and "duplicate key" in result.error
    executed = [sql for sql, _ in provider._handle(conn).raw.executed]
    assert executed[-1] == "ROLLBACK"


async def test_apply_refuses_a_table_without_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch)
    provider = PostgresProvider()
    conn = await provider.connect(make_profile(), "secret")
    keyless = Table(
        schema="public",
        name="Log",
        kind=TableKind.BASE_TABLE,
        columns=(Column("Message", 1, "text", None, None, None, True, None, False),),
    )
    with pytest.raises(QueryError, match="read-only"):
        await provider.execute_changes(conn, keyless, [make_change(ChangeKind.UPDATE)])


# -- metadata ------------------------------------------------------------------------


async def test_metadata_builds_a_table_from_catalog_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    script: Script = {
        'SELECT "Code", "Name" FROM "public"."Country" ORDER BY "Code" LIMIT 3 OFFSET 0': (
            (("Code",), ("Name",)),
            0,
            [("DE", "Germany")],
        )
    }
    install(monkeypatch, script)
    provider = PostgresProvider()
    conn = await provider.connect(make_profile(), "secret")
    table = await provider.get_table_metadata(conn, "public", "Country")
    assert table.name == "Country"
    assert table.kind is TableKind.BASE_TABLE
    assert [column.name for column in table.columns] == ["Code"]
    assert table.identity_columns == ("Code",)
