"""Tests for the PostgreSQL dialect: quoting, literals, statement shapes, errors."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from mssql_manager_tui.domain.rows import FilterOp
from mssql_manager_tui.providers.dialect import Condition
from mssql_manager_tui.providers.postgres import PostgresDialect
from mssql_manager_tui.providers.postgres.dialect import escape_like

DIALECT = PostgresDialect()


# -- identifiers and placeholders -------------------------------------------


def test_identifiers_are_double_quoted() -> None:
    assert DIALECT.quote_ident("Country") == '"Country"'
    assert DIALECT.quote_ident('Weird "Name') == '"Weird ""Name"'
    assert DIALECT.quote_qualified("public", "Country") == '"public"."Country"'
    assert DIALECT.quote_qualified(None, "Country") == '"Country"'


def test_empty_and_nul_identifiers_are_refused() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        DIALECT.quote_ident("")
    with pytest.raises(ValueError, match="NUL"):
        DIALECT.quote_ident("a\x00b")


def test_placeholders_are_positional_percent_s() -> None:
    assert DIALECT.placeholder(0) == "%s"
    assert DIALECT.placeholder(12) == "%s"
    with pytest.raises(ValueError, match="must be >= 0"):
        DIALECT.placeholder(-1)


# -- literals ----------------------------------------------------------------


def test_literals_cover_the_value_domain() -> None:
    assert DIALECT.literal(None) == "NULL"
    assert DIALECT.literal(True) == "TRUE"
    assert DIALECT.literal(False) == "FALSE"
    assert DIALECT.literal(42) == "42"
    assert DIALECT.literal(1.5) == "1.5"
    assert DIALECT.literal(Decimal("3.140")) == "3.140"
    assert DIALECT.literal("O'Brien") == "'O''Brien'"
    assert DIALECT.literal("back\\slash") == "'back\\slash'"
    assert DIALECT.literal(b"\x00\x01") == "'\\x0001'::bytea"
    assert DIALECT.literal(date(2026, 11, 30)) == "'2026-11-30'"
    assert DIALECT.literal(datetime(2026, 11, 30, 13, 45)) == "'2026-11-30 13:45:00'"
    assert DIALECT.literal(UUID(int=0)) == "'00000000-0000-0000-0000-000000000000'"


def test_literals_refuse_what_postgres_cannot_parse() -> None:
    with pytest.raises(ValueError, match="bigint"):
        DIALECT.literal(2**63)
    with pytest.raises(ValueError, match="NUL"):
        DIALECT.literal("a\x00b")
    with pytest.raises(ValueError, match="NaN"):
        DIALECT.literal(float("nan"))
    with pytest.raises(TypeError, match="unsupported literal type"):
        DIALECT.literal(object())


# -- LIKE escaping ----------------------------------------------------------


def test_like_escaping_uses_backslashes() -> None:
    assert escape_like("100%") == "100\\%"
    assert escape_like("a_b") == "a\\_b"
    assert escape_like("back\\slash") == "back\\\\slash"
    # Single pass: the escapes introduced are not re-escaped.
    assert escape_like("%_\\") == "\\%\\_\\\\"


# -- statement shapes ---------------------------------------------------------


def test_insert_with_returning() -> None:
    sql = DIALECT.insert_sql("public", "Country", ["Code", "Name"], ["%s", "%s"], ["Code"])
    assert sql == 'INSERT INTO "public"."Country" ("Code", "Name") RETURNING "Code" VALUES (%s, %s)'


def test_update_and_delete_require_conditions() -> None:
    condition = Condition("Code", "%s")
    update = DIALECT.update_sql("public", "Country", [("Name", "%s")], [condition])
    assert update == 'UPDATE "public"."Country" SET "Name" = %s WHERE "Code" = %s'
    delete = DIALECT.delete_sql("public", "Country", [condition])
    assert delete == 'DELETE FROM "public"."Country" WHERE "Code" = %s'
    with pytest.raises(ValueError, match="never update unscoped"):
        DIALECT.update_sql("public", "Country", [("Name", "%s")], [])
    with pytest.raises(ValueError, match="never delete unscoped"):
        DIALECT.delete_sql("public", "Country", [])


def test_null_conditions_use_is_null() -> None:
    condition = Condition("Name", "%s", is_null=True)
    sql = DIALECT.delete_sql("public", "Country", [condition])
    assert sql == 'DELETE FROM "public"."Country" WHERE "Name" IS NULL'


def test_select_rows_orders_before_limit() -> None:
    sql = DIALECT.select_rows_sql("public", "Country", ["Code"], [], [("Code", False)], 100, 200)
    assert sql == 'SELECT "Code" FROM "public"."Country" ORDER BY "Code" LIMIT 100 OFFSET 200'


def test_merge_is_an_upsert_with_on_conflict() -> None:
    sql = DIALECT.merge_sql(
        "public", "Country", ["Code"], ["Code", "Name"], [("'DE'", "'Germany'")]
    )
    assert 'ON CONFLICT ("Code") DO UPDATE SET "Name" = EXCLUDED."Name"' in sql
    key_only = DIALECT.merge_sql("public", "Country", ["Code"], ["Code"], [("'DE'",)])
    assert key_only.endswith('ON CONFLICT ("Code") DO NOTHING')


def test_identity_insert_is_empty_because_postgres_has_no_toggle() -> None:
    assert DIALECT.identity_insert_sql("public", "Country", enabled=True) == ""
    assert DIALECT.identity_insert_sql("public", "Country", enabled=False) == ""


def test_script_wraps_in_begin_commit() -> None:
    from mssql_manager_tui.providers.dialect import SqlScript

    script = DIALECT.script_sql(SqlScript(body=("UPDATE t SET a = 1", "DELETE FROM t")))
    assert script == "BEGIN;\nUPDATE t SET a = 1;\nDELETE FROM t;\nCOMMIT;"
    assert DIALECT.script_sql(SqlScript(body=())) == ""


def test_keyset_predicate_repeats_earlier_keys() -> None:
    keyset = (("a", "%s"), ("a", "%s"), ("b", "%s"))
    sql = DIALECT.keyset_predicate_sql(keyset, 2)
    assert sql == '("a" > %s OR "a" = %s AND "b" > %s)'
    assert DIALECT.keyset_marker_order(["a", "b"]) == (0, 0, 1)


def test_predicate_sql_renders_operators() -> None:
    assert DIALECT.predicate_sql("Name", FilterOp.IS_NULL) == '"Name" IS NULL'
    assert DIALECT.predicate_sql("Name", FilterOp.EQ, "%s") == '"Name" = %s'
    with pytest.raises(ValueError, match="requires a placeholder"):
        DIALECT.predicate_sql("Name", FilterOp.EQ)


# -- error classification -----------------------------------------------------


def test_inspect_error_classifies_constraint_wordings() -> None:
    facts = DIALECT.inspect_error('duplicate key value violates unique constraint "Country_pkey"')
    assert facts.kind == "unique"
    assert facts.constraint == "Country_pkey"
    fk = DIALECT.inspect_error(
        'insert or update on table "City" violates foreign key constraint "City_Country_fkey"'
    )
    assert fk.kind == "fk"
    conversion = DIALECT.inspect_error('invalid input syntax for type integer: "x"')
    assert conversion.kind == "conversion"
    plain = DIALECT.inspect_error("some unrelated failure")
    assert plain.kind == "error"
