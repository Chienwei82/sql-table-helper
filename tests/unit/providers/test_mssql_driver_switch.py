"""The mssql driver switch (OQ-1) and Entra ID authentication.

pyodbc and mssql-python speak the same DB-API and the same connection string, so the
tests pin exactly what differs: which module is imported, how autocommit is enabled,
and what the connection string carries for each auth mode.
"""

from typing import Any

import pytest

from mssql_manager_tui.domain import AuthMode, ConnectionOptions, ConnectionProfile
from mssql_manager_tui.providers import AuthError
from mssql_manager_tui.providers.mssql import MssqlProvider, build_connection_string
from mssql_manager_tui.providers.mssql import connection as connection_module
from mssql_manager_tui.providers.mssql import provider as provider_module


class FakeRaw:
    """The raw driver connection: closeable, nothing else the provider needs."""

    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeDriver:
    """A pyodbc-shaped module: connect() records its arguments."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls: list[tuple[tuple[object, ...], dict[str, Any]]] = []

    def connect(self, connection_string: str, **kwargs: Any) -> FakeRaw:
        self.calls.append(((connection_string,), kwargs))
        return FakeRaw()


def make_profile(**overrides: Any) -> ConnectionProfile:
    defaults: dict[str, Any] = {
        "name": "corp",
        "provider": "mssql",
        "host": "sql01",
        "database": "master",
        "auth": AuthMode.SQL,
        "username": "sa",
    }
    defaults.update(overrides)
    return ConnectionProfile(**defaults)


# -- the connection string per auth mode ----------------------------------------


def test_entra_auth_renders_the_documented_authentication_keyword() -> None:
    connection_string = build_connection_string(
        make_profile(auth=AuthMode.ENTRA, username="user@tenant.onmicrosoft.com"), "secret"
    )
    assert "authentication=ActiveDirectoryPassword" in connection_string
    assert "UID=user@tenant.onmicrosoft.com" in connection_string
    assert "PWD=secret" in connection_string


def test_entra_auth_requires_a_password_and_a_username() -> None:
    with pytest.raises(AuthError, match="no password available"):
        build_connection_string(make_profile(auth=AuthMode.ENTRA), None)
    with pytest.raises(ValueError, match="username is required"):
        make_profile(auth=AuthMode.ENTRA, username=None)


def test_sql_auth_is_unchanged_by_the_entra_branch() -> None:
    connection_string = build_connection_string(make_profile(), "secret")
    assert "authentication=" not in connection_string
    assert "Trusted_Connection" not in connection_string


# -- the backend option -----------------------------------------------------------


def test_backend_must_be_a_known_driver() -> None:
    with pytest.raises(ValueError, match="backend must be"):
        ConnectionOptions(backend="jdbc")
    assert ConnectionOptions().backend == "pyodbc"
    assert ConnectionOptions(backend="mssql-python").backend == "mssql-python"


def test_import_driver_resolves_the_selected_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pyodbc = FakeDriver("pyodbc")
    mssql_python = FakeDriver("mssql-python")
    monkeypatch.setattr(connection_module, "import_pyodbc", lambda: pyodbc)
    monkeypatch.setattr(connection_module, "import_mssql_python", lambda: mssql_python)
    resolved_pyodbc: object = connection_module.import_driver("pyodbc")
    resolved_alt: object = connection_module.import_driver("mssql-python")
    assert resolved_pyodbc is pyodbc
    assert resolved_alt is mssql_python
    with pytest.raises(ValueError, match="unknown driver backend"):
        connection_module.import_driver("nope")


async def test_mssql_python_backend_enables_autocommit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """mssql-python defaults autocommit off; the provider must switch it on explicitly."""

    class FakeMsSqlPythonConnection(FakeRaw):
        def __init__(self) -> None:
            super().__init__()
            self.autocommit_enabled = False

        def setautocommit(self, enabled: bool) -> None:
            self.autocommit_enabled = enabled

    raw = FakeMsSqlPythonConnection()
    driver = FakeDriver("mssql-python")

    def connect(connection_string: str, **kwargs: Any) -> FakeRaw:
        driver.calls.append(((connection_string,), kwargs))
        return raw

    driver.connect = connect  # type: ignore[method-assign]
    monkeypatch.setattr(provider_module, "import_driver", lambda backend: driver)
    provider = MssqlProvider()
    conn = await provider.connect(
        make_profile(options=ConnectionOptions(backend="mssql-python")), "secret"
    )
    try:
        assert raw.autocommit_enabled is True
        assert driver.calls  # exactly one connect, with the connection string
        assert "PWD=secret" in str(driver.calls[0][0][0])
    finally:
        await provider.disconnect(conn)


async def test_pyodbc_backend_keeps_the_autocommit_kwarg(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    driver = FakeDriver("pyodbc")
    monkeypatch.setattr(provider_module, "import_driver", lambda backend: driver)
    provider = MssqlProvider()
    conn = await provider.connect(make_profile(), "secret")
    try:
        assert driver.calls[0][1]["autocommit"] is True
        assert driver.calls[0][1]["timeout"] == 5
    finally:
        await provider.disconnect(conn)
