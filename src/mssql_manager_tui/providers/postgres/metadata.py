"""PostgreSQL catalog introspection via ``pg_catalog`` / ``information_schema``.

Each mapper takes already-fetched plain-dict rows (as produced by
``connection.fetch_all``) and returns pure domain models. Separating row mapping from
SQL text keeps the mapping unit-testable without a server and the queries in one place.

Two PostgreSQL facts drive the shape of the mappers:

* ``information_schema.columns`` reports lengths **in characters** (no bytes/Unicode
  halving like SQL Server's ``sys.columns``), and identity columns are flagged with
  ``is_identity`` plus ``identity_generation``;
* there is no rowversion type and no temporal tables, so those columns of the domain
  model are always their defaults here.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from ...domain.catalog import (
    CheckConstraint,
    Column,
    Database,
    ForeignKey,
    IncomingForeignKey,
    PrimaryKey,
    ReferentialAction,
    Table,
    TableKind,
    TableSummary,
    Trigger,
    UniqueConstraint,
)
from ...domain.identifiers import TableRef
from ..errors import MetadataError

__all__ = [
    "build_table",
    "check_constraints",
    "column_from_row",
    "database_rows_sql",
    "databases_from_rows",
    "foreign_keys",
    "incoming_foreign_keys",
    "object_kind",
    "referential_action",
    "table_rows_sql",
    "table_summaries",
    "triggers_from_rows",
    "unique_and_primary_keys",
]

#: ``pg_constraint.confdeltype``/``confupdtype`` codes → domain enum.
#: 'a' = NO ACTION, 'r' = RESTRICT, 'c' = CASCADE, 'n' = SET NULL, 'd' = SET DEFAULT.
#: RESTRICT has no domain member of its own; NO ACTION is the closest safe reading.
REFERENTIAL_ACTIONS: dict[str, ReferentialAction] = {
    "a": ReferentialAction.NO_ACTION,
    "r": ReferentialAction.NO_ACTION,
    "c": ReferentialAction.CASCADE,
    "n": ReferentialAction.SET_NULL,
    "d": ReferentialAction.SET_DEFAULT,
}

#: ``pg_class.relkind`` values we expose.
_KIND_BY_RELKIND = {"r": TableKind.BASE_TABLE, "v": TableKind.VIEW}

#: ``pg_trigger.tgtype`` event bits (a trigger may carry several).
_TRIGGER_INSERT = 4
_TRIGGER_DELETE = 8
_TRIGGER_UPDATE = 16
_TRIGGER_INSTEAD_OF = 32

Row = Mapping[str, Any]


def _as_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, (str, bytes, bytearray)):
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    number = _as_int(value)
    return bool(number)


def _as_str(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode("utf-8", "replace")
    return str(value)


def database_rows_sql() -> str:
    """SQL listing connectable, non-template databases and marking the current one."""
    return """
SELECT d.datname AS database_name,
       current_database() AS current_database
  FROM pg_database AS d
 WHERE d.datistemplate = false
   AND d.datallowconn = true
 ORDER BY d.datname
"""


def table_rows_sql(schema: str | None = None) -> str:
    """SQL listing base tables and views with row estimate, PK flag and trigger flag.

    ``c.reltuples`` is the planner's estimate (no scan); it is negative for views.
    When ``schema`` is given, a single ``%s`` parameter is expected first.
    """
    where = "n.nspname NOT IN ('pg_catalog', 'information_schema')"
    if schema is not None:
        where += "\n   AND n.nspname = %s"
    return f"""
SELECT n.nspname AS schema_name,
       c.relname AS table_name,
       c.relkind AS object_kind,
       c.reltuples::bigint AS approximate_rows,
       EXISTS (SELECT 1
                 FROM pg_index AS i
                WHERE i.indrelid = c.oid
                  AND i.indisprimary) AS has_primary_key,
       EXISTS (SELECT 1
                 FROM pg_trigger AS t
                WHERE t.tgrelid = c.oid
                  AND NOT t.tgisinternal) AS has_triggers,
       EXISTS (SELECT 1
                 FROM pg_constraint AS con
                WHERE con.conrelid = c.oid
                  AND con.contype = 'f') AS has_foreign_keys
  FROM pg_class AS c
  JOIN pg_namespace AS n ON n.oid = c.relnamespace
 WHERE {where}
   AND c.relkind IN ('r', 'v')
 ORDER BY n.nspname, c.relname
"""


COLUMNS_SQL = """
SELECT c.column_name,
       c.ordinal_position,
       c.data_type,
       c.character_maximum_length AS max_length,
       c.numeric_precision AS precision,
       c.numeric_scale AS scale,
       c.is_nullable = 'YES' AS is_nullable,
       c.is_identity = 'YES' AS is_identity,
       c.identity_generation,
       c.identity_start AS seed_value,
       c.identity_increment AS increment_value,
       c.column_default AS default_definition,
       c.is_generated = 'ALWAYS' AS is_computed,
       c.generation_expression AS computed_definition,
       c.collation_name
  FROM information_schema.columns AS c
 WHERE c.table_schema = %s
   AND c.table_name = %s
 ORDER BY c.ordinal_position
"""

KEYS_SQL = """
SELECT i.indisprimary AS is_primary_key,
       con.conname AS constraint_name,
       k.ord,
       a.attname AS column_name
  FROM pg_index AS i
  CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord) ON true
  JOIN pg_attribute AS a
    ON a.attrelid = i.indrelid AND a.attnum = k.attnum
  LEFT JOIN pg_constraint AS con ON con.conindid = i.indexrelid
 WHERE i.indrelid = to_regclass(%s)
   AND (i.indisprimary OR i.indisunique)
   AND NOT i.indisexclusion
 ORDER BY i.indisprimary DESC, con.conname, k.ord
"""

FOREIGN_KEYS_SQL = """
SELECT con.conname AS constraint_name,
       src.attname AS column_name,
       refn.nspname AS referenced_schema,
       refc.relname AS referenced_table,
       tgt.attname AS referenced_column,
       con.confdeltype AS on_delete,
       con.confupdtype AS on_update
  FROM pg_constraint AS con
  JOIN pg_class AS src ON src.oid = con.conrelid
  CROSS JOIN LATERAL unnest(con.conkey, con.confkey)
       WITH ORDINALITY AS k(src_attnum, tgt_attnum, ord) ON true
  JOIN pg_attribute AS srca
    ON srca.attrelid = con.conrelid AND srca.attnum = k.src_attnum
  JOIN pg_class AS refc ON refc.oid = con.confrelid
  JOIN pg_namespace AS refn ON refn.oid = refc.relnamespace
  JOIN pg_attribute AS tgt
    ON tgt.attrelid = con.confrelid AND tgt.attnum = k.tgt_attnum
 WHERE con.contype = 'f'
   AND con.conrelid = to_regclass(%s)
 ORDER BY con.conname, k.ord
"""

INCOMING_FOREIGN_KEYS_SQL = """
SELECT con.conname AS constraint_name,
       refn.nspname AS referencing_schema,
       refc.relname AS referencing_table,
       tgt.attname AS column_name,
       src.attname AS referenced_column,
       con.confdeltype AS on_delete,
       con.confupdtype AS on_update
  FROM pg_constraint AS con
  JOIN pg_class AS refc ON refc.oid = con.conrelid
  JOIN pg_namespace AS refn ON refn.oid = refc.relnamespace
  CROSS JOIN LATERAL unnest(con.conkey, con.confkey)
       WITH ORDINALITY AS k(src_attnum, tgt_attnum, ord) ON true
  JOIN pg_attribute AS tgt
    ON tgt.attrelid = con.conrelid AND tgt.attnum = k.src_attnum
  JOIN pg_class AS src ON src.oid = con.confrelid
  JOIN pg_attribute AS srca
    ON srca.attrelid = con.confrelid AND srca.attnum = k.tgt_attnum
 WHERE con.contype = 'f'
   AND con.confrelid = to_regclass(%s)
 ORDER BY refn.nspname, refc.relname, con.conname, k.ord
"""

CHECK_CONSTRAINTS_SQL = """
SELECT con.conname AS constraint_name,
       pg_get_constraintdef(con.oid) AS definition
  FROM pg_constraint AS con
 WHERE con.contype = 'c'
   AND con.conrelid = to_regclass(%s)
 ORDER BY con.conname
"""

TRIGGERS_SQL = """
SELECT t.tgname AS trigger_name,
       t.tgtype,
       t.tgenabled
  FROM pg_trigger AS t
 WHERE t.tgrelid = to_regclass(%s)
   AND NOT t.tgisinternal
 ORDER BY t.tgname
"""


def referential_action(raw: object) -> ReferentialAction:
    """Map a ``pg_constraint`` action code onto the domain enum."""
    return REFERENTIAL_ACTIONS.get((_as_str(raw) or "a").strip(), ReferentialAction.NO_ACTION)


def object_kind(raw: object) -> TableKind | None:
    """Map a ``pg_class.relkind`` code to a domain kind, ``None`` for unsupported types."""
    return _KIND_BY_RELKIND.get((_as_str(raw) or "").strip())


def column_from_row(
    row: Row, *, is_primary_key: bool = False, is_foreign_key: bool = False
) -> Column:
    """Map one ``information_schema.columns`` row onto a :class:`Column`.

    ``character_maximum_length`` is already a character count, so it is used as-is
    (the SQL Server byte-halving has no equivalent here). Identity seed/increment
    arrive as text defaults and are parsed only for identity columns.
    """
    is_computed = _as_bool(row.get("is_computed"))
    is_identity = _as_bool(row.get("is_identity"))
    return Column(
        name=_as_str(row.get("column_name")) or "",
        ordinal=_as_int(row.get("ordinal_position")) or 0,
        data_type=_as_str(row.get("data_type")) or "",
        max_length=_as_int(row.get("max_length")),
        precision=_as_int(row.get("precision")),
        scale=_as_int(row.get("scale")),
        nullable=_as_bool(row.get("is_nullable")),
        default_definition=_as_str(row.get("default_definition")),
        is_identity=is_identity,
        identity_seed=_as_int(row.get("seed_value")) if is_identity else None,
        identity_increment=_as_int(row.get("increment_value")) if is_identity else None,
        is_computed=is_computed,
        computed_definition=_as_str(row.get("computed_definition")),
        is_rowversion=False,  # PostgreSQL has no rowversion type
        is_primary_key=is_primary_key,
        collation=_as_str(row.get("collation_name")),
        is_foreign_key=is_foreign_key,
        # PostgreSQL generated columns are always physically stored.
        computed_persisted=True if is_computed and row.get("computed_definition") else None,
        generated_always_type=0,  # no temporal tables in PostgreSQL
    )


def databases_from_rows(rows: Iterable[Row]) -> list[Database]:
    """Map ``pg_database`` rows onto :class:`Database` objects, marking the current one."""
    materialized = list(rows)
    current = _as_str(materialized[0].get("current_database")) if materialized else None
    databases: list[Database] = []
    for row in materialized:
        name = _as_str(row.get("database_name")) or ""
        databases.append(Database(name=name, is_current=name == current))
    return databases


def table_summaries(rows: Iterable[Row]) -> list[TableSummary]:
    """Map ``pg_class`` rows onto table summaries."""
    summaries: list[TableSummary] = []
    for row in rows:
        kind = _KIND_BY_RELKIND.get((_as_str(row.get("object_kind")) or "").strip())
        if kind is None:
            continue
        # reltuples is -1 for views and can be stale-negative after heavy churn;
        # a negative estimate is reported as unknown rather than as a count.
        row_count = _as_int(row.get("approximate_rows"))
        summaries.append(
            TableSummary(
                schema=_as_str(row.get("schema_name")) or "",
                name=_as_str(row.get("table_name")) or "",
                kind=kind,
                has_primary_key=_as_bool(row.get("has_primary_key")),
                approximate_row_count=row_count
                if row_count is not None and row_count >= 0
                else None,
                has_triggers=_as_bool(row.get("has_triggers")),
                has_foreign_keys=_as_bool(row.get("has_foreign_keys")),
            )
        )
    return summaries


def unique_and_primary_keys(
    rows: Iterable[Row],
) -> tuple[PrimaryKey | None, tuple[UniqueConstraint, ...]]:
    """Map ``pg_index`` rows onto the primary key and UNIQUE constraints."""
    pk_columns: list[str] = []
    pk_name: str | None = None
    uniques: dict[str, list[str]] = {}
    for row in rows:
        column = _as_str(row.get("column_name"))
        if not column:
            continue
        name = _as_str(row.get("constraint_name")) or ""
        if _as_bool(row.get("is_primary_key")):
            pk_name = name or pk_name
            pk_columns.append(column)
        elif name:
            uniques.setdefault(name, []).append(column)
    primary_key = PrimaryKey(pk_name, tuple(pk_columns)) if pk_columns else None
    unique_constraints = tuple(
        UniqueConstraint(name, tuple(columns)) for name, columns in uniques.items() if columns
    )
    return primary_key, unique_constraints


def foreign_keys(rows: Iterable[Row]) -> tuple[ForeignKey, ...]:
    """Map ``pg_constraint`` rows (outgoing edges) onto domain foreign keys."""
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = _as_str(row.get("constraint_name"))
        column = _as_str(row.get("column_name"))
        referenced_column = _as_str(row.get("referenced_column"))
        if not name or not column or not referenced_column:
            continue
        entry = grouped.setdefault(
            name,
            {
                "columns": [],
                "referenced_columns": [],
                "referenced_schema": _as_str(row.get("referenced_schema")) or "public",
                "referenced_table": _as_str(row.get("referenced_table")) or "",
                "on_delete": referential_action(row.get("on_delete")),
                "on_update": referential_action(row.get("on_update")),
            },
        )
        entry["columns"].append(column)
        entry["referenced_columns"].append(referenced_column)

    result: list[ForeignKey] = []
    for name in sorted(grouped):
        entry = grouped[name]
        if not entry["referenced_table"]:
            continue
        result.append(
            ForeignKey(
                name=name,
                columns=tuple(entry["columns"]),
                referenced_schema=entry["referenced_schema"],
                referenced_table=entry["referenced_table"],
                referenced_columns=tuple(entry["referenced_columns"]),
                on_delete=entry["on_delete"],
                on_update=entry["on_update"],
            )
        )
    return tuple(result)


def incoming_foreign_keys(rows: Iterable[Row]) -> tuple[IncomingForeignKey, ...]:
    """Map ``pg_constraint`` rows on the *referenced* side onto incoming edges."""
    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in rows:
        name = _as_str(row.get("constraint_name"))
        schema = _as_str(row.get("referencing_schema"))
        table = _as_str(row.get("referencing_table"))
        column = _as_str(row.get("column_name"))
        referenced_column = _as_str(row.get("referenced_column"))
        if not name or not schema or not table or not column or not referenced_column:
            continue
        key = (schema, table, name)
        entry = grouped.setdefault(
            key,
            {
                "columns": [],
                "referenced_columns": [],
                "on_delete": referential_action(row.get("on_delete")),
                "on_update": referential_action(row.get("on_update")),
            },
        )
        entry["columns"].append(column)
        entry["referenced_columns"].append(referenced_column)

    result = [
        IncomingForeignKey(
            name=name,
            schema=schema,
            table=table,
            columns=tuple(entry["columns"]),
            referenced_columns=tuple(entry["referenced_columns"]),
            on_delete=entry["on_delete"],
            on_update=entry["on_update"],
        )
        for (schema, table, name), entry in sorted(grouped.items())
    ]
    return tuple(result)


def check_constraints(rows: Iterable[Row]) -> tuple[CheckConstraint, ...]:
    """Map ``pg_constraint`` CHECK rows onto domain check constraints."""
    constraints = [
        CheckConstraint(
            name=_as_str(row.get("constraint_name")) or "",
            definition=_as_str(row.get("definition")) or "",
        )
        for row in rows
        if _as_str(row.get("constraint_name")) and _as_str(row.get("definition"))
    ]
    return tuple(constraints)


def triggers_from_rows(rows: Iterable[Row]) -> tuple[Trigger, ...]:
    """Map ``pg_trigger`` rows onto domain triggers.

    ``tgtype`` is a bitmask: 4=INSERT, 8=DELETE, 16=UPDATE, 32=INSTEAD OF. The domain
    firing vocabulary is AFTER/FOR/INSTEAD OF, so BEFORE (and the row-level FOR) both
    read as ``FOR`` — the distinction the UI shows is when the trigger fires relative
    to the statement, not its row/statement granularity.
    """
    triggers: list[Trigger] = []
    for row in rows:
        name = _as_str(row.get("trigger_name"))
        if not name:
            continue
        tgtype = _as_int(row.get("tgtype")) or 0
        events = tuple(
            event
            for bit, event in (
                (_TRIGGER_INSERT, "INSERT"),
                (_TRIGGER_DELETE, "DELETE"),
                (_TRIGGER_UPDATE, "UPDATE"),
            )
            if tgtype & bit
        )
        if not events:
            continue
        firing = "INSTEAD OF" if tgtype & _TRIGGER_INSTEAD_OF else "FOR"
        enabled = (_as_str(row.get("tgenabled")) or "O") != "D"
        triggers.append(Trigger(name, events, firing, enabled))
    return tuple(triggers)


def build_table(
    *,
    schema: str,
    name: str,
    kind: TableKind,
    column_rows: Sequence[Row],
    key_rows: Sequence[Row] = (),
    fk_rows: Sequence[Row] = (),
    incoming_fk_rows: Sequence[Row] = (),
    check_rows: Sequence[Row] = (),
    trigger_rows: Sequence[Row] = (),
    approximate_row_count: int | None = None,
) -> Table:
    """Assemble a full :class:`Table` from already-fetched catalog rows.

    Column flags (``is_primary_key`` / ``is_foreign_key``) are cross-filled from the key
    and foreign-key rows so the UI and the SQL builder can rely on them. PostgreSQL has
    no temporal tables, so the temporal fields keep their defaults.
    """
    primary_key, unique_constraints = unique_and_primary_keys(key_rows)
    foreign_keys_out = foreign_keys(fk_rows)
    incoming = incoming_foreign_keys(incoming_fk_rows)

    pk_columns = set(primary_key.columns) if primary_key else set()
    fk_columns = {column for fk in foreign_keys_out for column in fk.columns}
    columns = tuple(
        column_from_row(
            row,
            is_primary_key=(_as_str(row.get("column_name")) or "") in pk_columns,
            is_foreign_key=(_as_str(row.get("column_name")) or "") in fk_columns,
        )
        for row in column_rows
    )
    if not columns:
        raise MetadataError(
            f"no columns found for {TableRef(schema=schema, name=name)} — "
            "does the object exist and does the login have permission to read the catalog?"
        )

    return Table(
        schema=schema,
        name=name,
        kind=kind,
        columns=columns,
        primary_key=primary_key,
        foreign_keys=foreign_keys_out,
        unique_constraints=unique_constraints,
        check_constraints=check_constraints(check_rows),
        triggers=triggers_from_rows(trigger_rows),
        approximate_row_count=approximate_row_count,
        incoming_foreign_keys=incoming,
    )
