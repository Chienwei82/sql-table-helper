"""PostgreSQL dialect implementation (the psycopg ``%s`` placeholder family)."""

import math
import re
from collections.abc import Sequence
from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID

from ...domain.rows import FilterOp
from ..dialect import Condition, ErrorFacts, SqlScript

__all__ = ["PostgresDialect"]


#: ``… constraint "Country_pkey"`` — the name is the most actionable part of the message.
_CONSTRAINT_RE = re.compile(r'constraint\s+"([^"]+)"', re.IGNORECASE)
#: ``… column "Name" …`` — points at the offending column.
_COLUMN_RE = re.compile(r'column\s+"([^"]+)"', re.IGNORECASE)

#: Vendor wording → (kind, hint). PostgreSQL phrases constraint failures
#: consistently, so the table is small and stable.
_KIND_HINTS: tuple[tuple[str, str, str], ...] = (
    ("violates foreign key constraint", "fk", "referenced row is missing or still in use"),
    ("violates not-null constraint", "not-null", "the column does not accept NULL"),
    ("violates unique constraint", "unique", "another row already has this value"),
    ("duplicate key value", "unique", "another row already has this value"),
    ("value too long", "truncation", "the value is too long"),
    ("invalid input syntax", "conversion", "the value is not valid for the column type"),
    ("violates check constraint", "check", "a CHECK constraint rejected the value"),
)

#: ``bigint`` range — the widest integer PostgreSQL parses.
_BIGINT_MIN = -(2**63)
_BIGINT_MAX = 2**63 - 1


def _check_row_widths(rows: Sequence[Sequence[str]], width: int) -> None:
    """Every rendered row must carry exactly one value per column.

    A batched INSERT is the one place where a mis-rendered value would not fail on its
    own — it would land in the neighbouring column. Checking the width here means a
    batch is either entirely well-formed or refused, never quietly misaligned.
    """
    for row in rows:
        if len(row) != width:
            raise ValueError(f"every row must have {width} values, got {len(row)}")


class PostgresDialect:
    """Statement generation for PostgreSQL."""

    name: str = "postgres"

    def quote_ident(self, ident: str) -> str:
        if not ident:
            raise ValueError("identifier must not be empty")
        if "\x00" in ident:
            raise ValueError("identifier must not contain NUL characters")
        return '"' + ident.replace('"', '""') + '"'

    def quote_qualified(self, schema: str | None, name: str) -> str:
        quoted_name = self.quote_ident(name)
        if schema is None:
            return quoted_name
        return f"{self.quote_ident(schema)}.{quoted_name}"

    def placeholder(self, index: int) -> str:
        if index < 0:
            raise ValueError(f"placeholder index must be >= 0, got {index}")
        # psycopg binds positionally: every marker is ``%s`` and the driver reads the
        # values in order. The index is validated to keep the contract explicit.
        return "%s"

    def escape_like(self, text: str) -> str:
        return escape_like(text)

    def inspect_error(self, message: str) -> ErrorFacts:
        constraint = _CONSTRAINT_RE.search(message)
        column = _COLUMN_RE.search(message)
        lowered = message.lower()
        kind, hint = "error", ""
        for needle, name, explanation in _KIND_HINTS:
            if needle in lowered:
                kind, hint = name, explanation
                break
        return ErrorFacts(
            kind=kind,
            hint=hint,
            constraint=constraint.group(1) if constraint is not None else None,
            column=column.group(1) if column is not None else None,
        )

    def literal(self, value: object) -> str:
        """Render a copy-ready PostgreSQL literal (display only — execution uses parameters).

        This is the *only* place a Python value becomes SQL text (S-6):

        * ``None`` → ``NULL``, ``bool`` → ``TRUE``/``FALSE`` (checked before ``int``);
        * ``str`` → ``'…'`` with ``'`` doubled (standard-conforming strings, so a
          backslash is literal and needs no ``E''`` prefix);
        * ``int`` beyond ``bigint`` is refused rather than rendered;
        * ``bytes`` → ``'\\x…'::bytea``, ``Decimal`` → plain digits, ``float`` via
          ``repr`` (finite only), dates/times → ISO-8601, ``UUID`` → its text form.
        """
        if value is None:
            return "NULL"
        # bool before int: bool is a subclass of int.
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        if isinstance(value, int):
            if not _BIGINT_MIN <= value <= _BIGINT_MAX:
                raise ValueError(
                    f"integer {value} does not fit a PostgreSQL bigint "
                    f"({_BIGINT_MIN}..{_BIGINT_MAX}) and cannot be a literal"
                )
            return str(value)
        if isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError("NaN/Infinity cannot be rendered as a SQL literal")
            return repr(value)
        if isinstance(value, Decimal):
            if not value.is_finite():
                raise ValueError("non-finite Decimal cannot be rendered as a SQL literal")
            return format(value, "f")
        if isinstance(value, str):
            if "\x00" in value:
                # A NUL cannot survive a PostgreSQL text literal.
                raise ValueError("string contains a NUL character and cannot be a literal")
            return "'" + value.replace("'", "''") + "'"
        if isinstance(value, bytes | bytearray | memoryview):
            return "'\\x" + bytes(value).hex() + "'::bytea"
        # datetime is a subclass of date — check it first.
        if isinstance(value, datetime):
            return "'" + value.isoformat(sep=" ") + "'"
        if isinstance(value, date):
            return "'" + value.isoformat() + "'"
        if isinstance(value, time):
            return "'" + value.isoformat() + "'"
        if isinstance(value, UUID):
            return f"'{value}'"
        raise TypeError(f"unsupported literal type: {type(value).__name__}")

    def insert_sql(
        self,
        schema: str,
        table: str,
        columns: Sequence[str],
        values: Sequence[str],
        output_columns: Sequence[str] = (),
    ) -> str:
        if not columns:
            raise ValueError("INSERT needs at least one column")
        if len(columns) != len(values):
            raise ValueError("INSERT columns and values must have the same length")
        column_sql = ", ".join(self.quote_ident(column) for column in columns)
        returning_sql = ""
        if output_columns:
            rendered = ", ".join(self.quote_ident(column) for column in output_columns)
            returning_sql = f" RETURNING {rendered}"
        value_sql = ", ".join(values)
        qualified = self.quote_qualified(schema, table)
        return f"INSERT INTO {qualified} ({column_sql}){returning_sql} VALUES ({value_sql})"

    def update_sql(
        self,
        schema: str,
        table: str,
        assignments: Sequence[tuple[str, str]],
        conditions: Sequence[Condition],
    ) -> str:
        if not assignments:
            raise ValueError("UPDATE needs at least one assignment")
        if not conditions:
            raise ValueError("UPDATE requires WHERE conditions (never update unscoped)")
        set_sql = ", ".join(
            f"{self.quote_ident(column)} = {rendered}" for column, rendered in assignments
        )
        qualified = self.quote_qualified(schema, table)
        return f"UPDATE {qualified} SET {set_sql} WHERE {self._conditions(conditions)}"

    def delete_sql(
        self,
        schema: str,
        table: str,
        conditions: Sequence[Condition],
    ) -> str:
        if not conditions:
            raise ValueError("DELETE requires WHERE conditions (never delete unscoped)")
        qualified = self.quote_qualified(schema, table)
        return f"DELETE FROM {qualified} WHERE {self._conditions(conditions)}"

    def select_by_key_sql(
        self,
        schema: str,
        table: str,
        columns: Sequence[str],
        conditions: Sequence[Condition],
    ) -> str:
        if not columns:
            raise ValueError("SELECT needs at least one column")
        if not conditions:
            raise ValueError("SELECT by key needs at least one condition")
        column_sql = ", ".join(self.quote_ident(column) for column in columns)
        qualified = self.quote_qualified(schema, table)
        return f"SELECT {column_sql} FROM {qualified} WHERE {self._conditions(conditions)}"

    def insert_rows_sql(
        self,
        schema: str,
        table: str,
        columns: Sequence[str],
        rows: Sequence[Sequence[str]],
    ) -> str:
        """A single multi-row INSERT — how a table's catalog data is moved as one batch."""
        if not columns:
            raise ValueError("INSERT needs at least one column")
        if not rows:
            return ""
        _check_row_widths(rows, len(columns))
        column_sql = ", ".join(self.quote_ident(column) for column in columns)
        qualified = self.quote_qualified(schema, table)
        values_sql = ",\n    ".join("(" + ", ".join(row) + ")" for row in rows)
        return f"INSERT INTO {qualified} ({column_sql})\nVALUES\n    {values_sql}"

    def merge_sql(
        self,
        schema: str,
        table: str,
        key_columns: Sequence[str],
        columns: Sequence[str],
        rows: Sequence[Sequence[str]],
    ) -> str:
        """An ``INSERT … ON CONFLICT`` upsert — PostgreSQL's MERGE equivalent.

        With only key columns to write there is nothing to UPDATE, so the conflict
        action is ``DO NOTHING`` (an upsert whose update half would be empty).
        """
        if not columns:
            raise ValueError("MERGE needs at least one column")
        if not rows:
            return ""
        if not key_columns:
            raise ValueError("MERGE needs at least one key column")
        unknown = [name for name in key_columns if name not in columns]
        if unknown:
            raise ValueError(f"MERGE key columns must be written too: {unknown}")
        _check_row_widths(rows, len(columns))
        qualified = self.quote_qualified(schema, table)
        column_sql = ", ".join(self.quote_ident(name) for name in columns)
        values_sql = ",\n    ".join("(" + ", ".join(row) + ")" for row in rows)
        conflict = ", ".join(self.quote_ident(name) for name in key_columns)
        updates = [name for name in columns if name not in key_columns]
        action = (
            "DO UPDATE SET "
            + ", ".join(
                f"{self.quote_ident(name)} = EXCLUDED.{self.quote_ident(name)}" for name in updates
            )
            if updates
            else "DO NOTHING"
        )
        return (
            f"INSERT INTO {qualified} ({column_sql})\nVALUES\n    {values_sql}\n"
            f"ON CONFLICT ({conflict}) {action}"
        )

    def identity_insert_sql(self, schema: str, table: str, *, enabled: bool) -> str:
        # PostgreSQL has no IDENTITY_INSERT toggle: an explicit value for a GENERATED
        # ALWAYS AS IDENTITY column needs OVERRIDING SYSTEM VALUE in the INSERT itself,
        # which is a per-statement clause rather than a session setting. The provider
        # therefore never brackets statements with this (empty string).
        return ""

    def script_sql(self, script: SqlScript) -> str:
        """Wrap statements in ``BEGIN`` / ``COMMIT``.

        The all-or-nothing envelope FR-5.3 asks for: a statement that fails aborts the
        transaction, and the caller rolls it back. ``identity_insert`` is always ``None``
        for this dialect (see :meth:`identity_insert_sql`).
        """
        if not script.body:
            return ""
        lines = ["BEGIN;"]
        for statement in script.body:
            lines.append(f"{statement.rstrip().rstrip(';')};")
        lines.append("COMMIT;")
        return "\n".join(lines)

    def predicate_sql(self, column: str, op: FilterOp, placeholder: str | None = None) -> str:
        quoted = self.quote_ident(column)
        if not op.needs_value:
            return f"{quoted} {op.value}"
        if placeholder is None:
            raise ValueError(f"filter operator {op.value!r} requires a placeholder")
        return f"{quoted} {op.value} {placeholder}"

    def select_rows_sql(
        self,
        schema: str,
        table: str,
        columns: Sequence[str],
        predicates: Sequence[str],
        orders: Sequence[tuple[str, bool]],
        limit: int,
        offset: int,
    ) -> str:
        if not columns:
            raise ValueError("SELECT needs at least one column")
        if limit < 1:
            raise ValueError(f"limit must be >= 1, got {limit}")
        if offset < 0:
            raise ValueError(f"offset must be >= 0, got {offset}")
        column_sql = ", ".join(self.quote_ident(column) for column in columns)
        qualified = self.quote_qualified(schema, table)
        sql = f"SELECT {column_sql} FROM {qualified}"
        if predicates:
            sql += " WHERE " + " AND ".join(predicates)
        # PostgreSQL requires ORDER BY before LIMIT/OFFSET for a defined order.
        order_sql = ", ".join(
            f"{self.quote_ident(column)}{' DESC' if descending else ''}"
            for column, descending in orders
        )
        sql += f" ORDER BY {order_sql or '(SELECT NULL)'}"
        sql += f" LIMIT {limit} OFFSET {offset}"
        return sql

    def keyset_marker_order(self, key_columns: Sequence[str]) -> tuple[int, ...]:
        """Which key column each parameter marker of the keyset predicate binds, in order.

        The lexicographic expansion repeats earlier keys, so a driver binding
        positionally needs one value *per marker*, not one per key.
        """
        return tuple(key for index in range(len(key_columns)) for key in range(index + 1))

    def keyset_predicate_sql(self, keyset: Sequence[tuple[str, str]], key_count: int) -> str:
        """Rows strictly after ``keyset``, as the portable lexicographic expansion.

        ``keyset`` is one ``(column, marker)`` pair per *marker*, in the order
        :meth:`keyset_marker_order` produced — so it is longer than ``key_count`` keys.
        """
        if not keyset or not 1 <= key_count <= len(keyset):
            raise ValueError("keyset predicate needs matching key columns and markers")
        rendered: list[str] = []
        consumed = 0
        for key_index in range(key_count):
            clause = [
                *(self._key_equality(keyset[consumed + earlier]) for earlier in range(key_index)),
                self._key_inequality(keyset[consumed + key_index]),
            ]
            consumed += key_index + 1
            rendered.append(" AND ".join(clause))
        return "(" + " OR ".join(rendered) + ")"

    def _key_equality(self, keyset: tuple[str, str]) -> str:
        column, marker = keyset
        return f"{self.quote_ident(column)} = {marker}"

    def _key_inequality(self, keyset: tuple[str, str]) -> str:
        column, marker = keyset
        return f"{self.quote_ident(column)} > {marker}"

    def begin_transaction(self) -> str:
        return "BEGIN"

    def commit_transaction(self) -> str:
        return "COMMIT"

    def rollback_transaction(self) -> str:
        return "ROLLBACK"

    def _conditions(self, conditions: Sequence[Condition]) -> str:
        return " AND ".join(
            f"{self.quote_ident(condition.column)} IS NULL"
            if condition.is_null
            else f"{self.quote_ident(condition.column)} = {condition.rendered}"
            for condition in conditions
        )


def escape_like(text: str) -> str:
    """Escape LIKE wildcards so a typed ``%`` matches a literal percent sign.

    PostgreSQL's default LIKE escape character is the backslash, so ``%`` becomes
    ``\\%`` and a literal backslash itself must be doubled first. Built in a single
    pass so the escapes this function introduces are not re-escaped.
    """
    return "".join("\\" + char if char in ("%", "_", "\\") else char for char in text)
