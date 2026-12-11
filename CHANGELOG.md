# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

Everything merged after the `v1.0.0` tag. The 1.0.0 notes below describe the tagged tree,
which does not contain any of it.

### Added

- Reliability: `ctrl+q` and go-home ask before discarding staged work; a redacting,
  rotating diagnostic log (`--debug`, `app.log`); `--profile NAME` connects at startup;
  `verify <profile>` is a scriptable smoke check, and `inspect` is a stable command rather
  than a developer aid.
- Release engineering: the five quality gates run on Ubuntu, macOS and Windows, and `v*`
  tags publish to PyPI through trusted publishing.
- A second provider: `postgres` (psycopg behind the `postgres` extra) — dialect,
  connection, metadata and the shared Apply pipeline — which turns
  `docs/ADDING_A_PROVIDER.md` from a design into a proven recipe. No rowversion and no
  `IDENTITY_INSERT` equivalent; both gaps are documented.
- SQL Server driver choice: `mssql-python` as a per-profile backend (`mssql-alt` extra)
  alongside `pyodbc`, and Microsoft Entra ID password authentication.
- `.xlsx` import (first worksheet, `excel` extra) through the same parser and preview as a
  clipboard paste.
- Review and selection: `ctrl+r` lists every staged change (kind, row, written columns)
  before Apply; click-drag selects a rectangle in the grid with the same selection model
  `shift+arrows` drives.
- Documentation: the i18n decision (English-only v1, DESIGN §13.4) and the interaction
  round's limitations in both READMEs.

### Removed

- The scheduled nightly live workflow (`.github/workflows/nightly-live.yml`). It failed
  intermittently on a `docker compose up --wait` race with the one-shot fixture container,
  and a red run nobody chose to trigger teaches nothing. The live suite is unchanged and
  still runs on demand against the same compose stack (`./tests/live/run-live.sh`).

### Fixed

- The column picker's footer promised `enter apply`, but `enter` pressed in its filter box
  — the field that starts focused — was swallowed by the input, so the dialog could not be
  applied from the keyboard without tabbing out first. It now applies like the quick-filter
  and lookup modals always did; the Pilot test fails without the fix.

## [1.0.0] - 2026-11-30

The first published release. A Python 3.14 Textual TUI for viewing and editing rows
of database catalog/lookup tables that have no CRUD UI — with every edit staged in
memory, the exact SQL shown before it runs, and Apply executing everything in one
transaction.

### Added

- Connections: profile management (add/edit/duplicate/delete/test), SQL and Windows
  integrated authentication, secrets in the OS keyring (never in `profiles.toml`), the
  database picker, and a `DEV`/`TEST`/`STG`/`PROD` environment badge that cannot disagree
  with the write gate.
- Table browser: schema-grouped, searchable listing with row estimates and PK/FK/trigger/
  view badges; a table estimated above 100 rows offers a filter before it opens.
- Grid and editing: paged reads with an explicit "fetch more", a frozen identity column for
  wide tables, an expanded view for long text and a hex dump for binary, live per-type cell
  validation, staged insert/update/delete keeping the pre-image, optimistic concurrency
  (rowversion when present, otherwise compare-all-originals), and Apply in one transaction
  with rollback and per-row conflict reporting.
- SQL: the `f3` panel showing the parameterized statement as sent plus a copy-ready literal
  version and the transaction-wrapped script, and generated SELECT/INSERT/UPDATE/DELETE/MERGE
  statements for a row, a filter or a whole table.
- Clipboard: copy a cell/row/column/selection as TSV/CSV/JSON through a fallback backend
  chain ending in OSC 52; paste a multi-line Excel block behind an all-or-nothing preview;
  CSV and JSON import/export through the same parser and preview.
- Safety: read-only defaulting ON for production profiles, `--read-only` locking the session
  toggle, a typed confirmation word for production and large delete batches, refusals for
  views, server-managed columns and keyless UPDATE/DELETE, and a local audit log of every
  Apply that never carries credentials.
- Robustness: connection loss as a first-class state, with a reconnect that says the staged
  work is safe and re-reads the rows.
- Discoverability: `F1` help backed by a drift-checked keybinding registry, an optional
  `keybindings.toml`, three themes, and the command palette.
- CLI and packaging: `inspect`, `--print-config-dir`, `--version`; `uv build` sdist and
  wheel; an optional PyInstaller single-file build; MIT `LICENSE`.

[Unreleased]: https://github.com/Chienwei82/sql-table-helper/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Chienwei82/sql-table-helper/releases/tag/v1.0.0