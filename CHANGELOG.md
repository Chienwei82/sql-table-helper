# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.0] - 2026-11-30

The first published release. A Python 3.14 Textual TUI for viewing and editing rows
of database catalog/lookup tables that have no CRUD UI — with every edit staged in
memory, the exact SQL shown before it runs, and Apply executing everything in one
transaction.

### Added

- Connections: profile management (add/edit/duplicate/delete/test), SQL, integrated and
  Microsoft Entra ID password authentication, secrets in the OS keyring (never in
  `profiles.toml`), database picker, and a `DEV`/`TEST`/`STG`/`PROD` environment badge
  that cannot disagree with the write gate. The mssql provider takes a per-profile
  driver backend: `pyodbc` (default) or `mssql-python` (the `mssql-alt` extra, no system
  driver manager).
- Table browser: paged, sortable, filterable grid (keyset paging on deep pages),
  read-only posture for production profiles and views, and row identity via PK or a
  single-column UNIQUE — keyless tables are read-only by default.
- Editing: cell editor with per-type validation, clipboard paste with a full preview
  (UPDATE/INSERT split, per-cell errors, all-or-nothing staging), staged-changes SQL
  panel, optimistic concurrency (rowversion or compare-all-originals), Apply in one
  transaction with rollback and per-row conflict reporting.
- Import/export: CSV, TSV, JSON and `.xlsx` (first worksheet, `excel` extra) import
  through the same parser and preview as a clipboard paste; export writes the same
  encoding the clipboard uses.
- SQL generation for copying: SELECT/INSERT/UPDATE/MERGE scripts for rows, filters and
  whole tables, wrapped in a transaction envelope.
- Safety: typed-word confirmation for production Apply, delete confirmation above a
  threshold, audit log of applied statements (never credentials), and a redacting
  rotating diagnostic log (`--debug`).
- Providers: a `DatabaseProvider`/`SqlDialect` plugin seam with the built-in
  `mssql` (pyodbc) and `postgres` (psycopg) providers.
- CLI: `inspect`, `verify <profile>`, `--profile NAME` autostart, `--print-config-dir`,
  `--version`.
- Packaging: published to PyPI from `v*` tags via trusted publishing; CI runs the five
  quality gates on Ubuntu, macOS and Windows; a nightly workflow runs the live suite
  against a real SQL Server.

[Unreleased]: https://github.com/Chienwei82/sql-table-helper/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Chienwei82/sql-table-helper/releases/tag/v1.0.0