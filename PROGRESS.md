# PROGRESS — mssql-manager-tui

Milestone status. **Update this file at the end of every milestone** and commit it with
the milestone's work (see DESIGN.md §15 for the workflow).

Legend: ✅ done · 🔶 partial · ⛔ not started · 🚧 in progress

---

## Current state

**Roadmap round 2026-11-30 (branches `feat/reliability-round` → `feat/roadmap-b-c-d-e`):
Pistas B and C are done; D and E are next.**

- **B — release & CI infrastructure.** The five gates run on Ubuntu, macOS and Windows
  (the clipboard tests inject their tool lookup; the two POSIX file-mode tests skip
  themselves on win32; the SVG snapshots run on Linux only because they bake in font
  rendering). `./tests/live/run-live.sh` runs the live suite against the same compose
  stack a developer uses, on demand — the scheduled `nightly-live.yml` job was removed on
  2026-12-11: it failed intermittently on a `docker compose up --wait` race with the
  one-shot fixture container, and a solo maintainer gets more from a live run they
  started than from a red badge nobody chose to trigger.
  `publish.yml` publishes to PyPI from `v*` tags via trusted publishing,
  and `CHANGELOG.md` (Keep a Changelog) carries the 1.0.0 notes.
- **C — the PostgreSQL provider**, the second `DatabaseProvider` and the proof that
  `docs/ADDING_A_PROVIDER.md` is a recipe rather than a design:
  `providers/postgres/` = dialect (`%s` placeholders, `"` quoting, backslash LIKE
  escaping, `INSERT … ON CONFLICT` upsert, `RETURNING`), connection (psycopg behind the
  `postgres` extra, lazy import, single worker thread, autocommit), metadata
  (`pg_catalog`/`information_schema` queries + pure mappers — identity columns,
  generated columns, FK/trigger/check introspection) and provider (the shared
  `sqlgen` pipeline: one-transaction Apply, 0-row conflict detection, rollback).
  37 new tests (dialect + provider with a fake psycopg + registry); the profile
  editor's Provider field already accepted `postgres`, so no UI change was needed.
  Known gaps documented in the README: no rowversion (compare-all concurrency) and no
  IDENTITY_INSERT equivalent.
- **D — the driver/auth/import round.** The mssql provider takes a per-profile driver
  backend (`pyodbc` default, `mssql-python` via the new `mssql-alt` extra — the same
  connection string and DB-API, `setautocommit(True)` for the DDBC driver, `.sqlstate`
  read from the exception when the driver exposes it). `AuthMode.ENTRA` renders
  `authentication=ActiveDirectoryPassword` with username+password (keyring-backed like
  SQL auth). `.xlsx` import reads the first worksheet through openpyxl (new `excel`
  extra, lazy import, `TransferError` naming the extra when absent) and feeds the same
  TSV parser — a file and a paste produce the same plan. 16 new tests.
- **E — the interaction round.** Mouse-drag selection in the grid (the same
  `_selection_anchor` + cursor state `shift+arrow` drives, mapped through the grid's own
  `hover_coordinate` — no duplicated pixel math); a staged-changes review dialog on
  `ctrl+r` rendering `services.changes.summarize_changes` (pure counts + one line per
  change, so the list and Apply cannot disagree); and the i18n decision documented in
  DESIGN §13.4 (English-only v1, with the extraction path the layering already allows).
  The round also covered the three thin modals that had the lowest coverage
  (`tests/tui/test_pickers.py`, nine Pilot tests: quick filter's predicate and pre-filled
  re-open, the column picker's local filter and hide-everything guard, the lookup picker's
  server-side search and cancel), and **found one defect doing it**:
  `ColumnPickerScreen` advertised `enter apply` in its footer but `enter` inside the
  filter box — the field that starts focused — was swallowed by `Input`. Fixed with the
  same `on_input_submitted` the quick-filter and lookup modals already had; the test was
  verified to fail without the fix. 1 new SVG snapshot (`test_staged_changes_review`) so
  the new dialog has a visual contract like every other screen; the keybinding registry
  gained `review_changes` (the drift test enforces the docs follow).


**Then the CI matrix turned out to be red on Windows — and it had never been green.** B's
note claimed "the clipboard tests inject their tool lookup; the two POSIX file-mode tests
skip themselves on win32". Neither was true. Five `tests/tui/test_clipboard.py` tests
failed because **`clip.exe` exists on a Windows runner**: the copy really landed in the
runner's clipboard, `CopyOutcome` reported the platform backend, and the asserted OSC 52
leg never ran — a test that passed on Linux only because no tool was installed there (and
that quietly wrote to the host clipboard when one was). Three storage tests failed because
Windows ignores `0600` and reports `0666`. Fixed by making the suite hermetic instead of
lucky: an autouse fixture in `tests/tui/conftest.py` removes the native backends and
pyperclip from the chain (the native ones are covered by `tests/unit/test_clipboard_io.py`
with an injected runner), and the shared `posix_modes` marker in `tests/conftest.py` skips
the mode assertions. The settings test was split, so its round-trip half still runs on
Windows. Windows went from **8 failed** to green; Ubuntu was green before and after.

**Milestone 8 complete** — hardening & release: the safety layer (per-profile read-only
defaulting ON for production, the environment badge, the Apply confirmation with counts
and affected tables, the typed production word, the local audit log), robustness for
huge/wide/long/binary tables and connection loss, the `F1` help screen with a configurable
keymap, documentation, and packaging.

**Then: a code review round that fixed ten defects** (commit `7a4ab49`). Five were P0 —
all reproduced by executing the code, each with a regression test verified to fail without
the fix. The most serious: a NULL optimistic-concurrency guard allocated a bound parameter
it never rendered, so the *first* Apply of any row with a nullable unchanged column on a
table without a rowversion would have been rejected by the driver. It was invisible
because the provider tests bind against a fake cursor and `tests/live/` has no
`execute_changes` test. Two of the five were pinned by tests asserting the buggy
behaviour, and `build_merge`/`build_table_insert` had no tests at all. The five P1 items
fixed: generated SQL ignored staged edits; a filled-in new row displayed `NULL`;
`fetch_more` dropped the active filter; `_new_rows` was a second source of truth that
drifted from the change buffer; and SQL Server error wording and `LIKE` escaping lived
inside `services/` instead of on `SqlDialect`.

**Then two more defects and a round of refactors** (branch `refactor/decompose-table-editor`).
The eleventh bug came out of the review itself: `execute_changes` re-derived the
`SET IDENTITY_INSERT` decision that `build_script` already made, without the "does this
table even have an IDENTITY column" check — so for a natural-key lookup table the SQL
panel showed a script that ran and Apply then raised "Table does not have the identity
property". Both now call one `needs_identity_insert`. Refactors: the overlay repaints only
the row a stage changed (60,000 → 60 cell writes per keystroke on a 1000x60 grid); the
app's service bundle is built once instead of per property access; `clipboard.py` split
into conversion and planning; and the editor screen's clipboard half moved into a mixin
(1672 → 1345 lines). Also fixed: `profiles.toml`/`settings.toml` were saved through a
*fixed* `.tmp` sibling, so two app instances corrupted each other's writes — reproduced
before fixing, now `storage.atomic_write` with a per-writer scratch name.

**Then a second code review round that fixed eleven defects.** Every one was confirmed by
executing the code, not by reading it, and each has a regression test verified to fail
without the fix. Four were only reachable in production:

| # | Defect | Why it survived |
|---|---|---|
| 1 | `sanitize_connection_string` leaked the tail of a brace-quoted password into logs (`PWD=a;b}` → `a` masked, `b}` passed through verbatim) | the test password had no `;` |
| 2 | `_quote` did not double `{`/`}`, so a password containing `}` was truncated at the driver | only `;` was exercised |
| 3 | the keyset-paging predicate was `(a, b) > (@p0, @p1)` — PostgreSQL syntax. T-SQL has no row-value comparison, so **every page after the first failed** on a composite-key table | the single-key case is valid by accident (`(x) > (@p0)` is only parenthesization); confirmed live as `[42000] An expression of non-boolean type` (Msg 4145) |
| 4 | `text`/`ntext`/`image` were capped at 16 and 8 *characters*: `sys.columns.max_length` for those is the 16-byte **pointer**, not a length | `text` appeared in the tests only as an unknown-type passthrough |

The rest: `IDENTITY_INSERT` was left **ON** for the session when an Apply rolled back on
a concurrency conflict (it is a session setting, so `ROLLBACK` does not undo it — and SQL
Server allows it for one session at a time, blocking every other session's inserts);
`_int_limits` read `precision` as *bits* when SQL Server reports *decimal digits*, capping
`int` at -512…511; `build_merge` raised a bare `KeyError` where its sibling
`build_table_insert` fills the gap with `NULL`; a NUL byte in a pasted block was replaced
with a newline, splitting one cell into two rows; a whitespace-only trailing line was
imported as an extra row; the audit log's credential guard matched bare words, so a
catalog table called `dbo.UserPasswordPolicy` or `dbo.Secret` **lost its compliance
record** while the write still committed; the audit file was `chmod`ed *after* the write,
so it was world-readable for the duration; `stage_value`/`fill_new_row` re-implemented S-3
as `is_identity` alone, staging into computed/rowversion columns and failing the whole
Apply instead of the one cell; and `ChangeService.rebind()` accepted refreshed metadata
whose key column had been renamed, deferring a `ValueError` to Apply time.

Two design changes came out of it. The read-only rule is now **one** predicate
(`ChangeService._refuses`) instead of three drifting copies, and the keyset predicate
states its own **marker order** (`keyset_marker_order`) so the rendered SQL and the bound
values cannot disagree about the parameter count — the same "one decision, one function"
rule that `needs_identity_insert` already followed.

Two findings were **not** fixed, on purpose: CSV export does not neutralise spreadsheet
formula injection (escaping would corrupt the data the tool exists to move faithfully, so
it is now documented as a limitation in both READMEs), and `money`/`smallmoney` get no
scale check (the server rounds rather than erroring).

**Then a product round** (branch `feat/manager-rename-crud-first-and-large-table-prompt`).

- **The distribution is renamed `sql-table-swiss-knife` → `sql-table-manager`**
  (console scripts `sql-table-manager` + `stm`; import package `mssql_manager_tui`,
  `MSSQL_MANAGER_*` env vars and the GitHub URLs deliberately unchanged). A tested
  one-time migration copies the old config directory forward — a *copy*, never a move,
  and an existing file under the new name wins; OS-keyring secrets are keyed on the
  service name and are **not** carried over, which both READMEs state as a limitation.
- **The editor is CRUD-first.** The footer teaches edit / new row / delete / undo /
  copy / paste / `ctrl+s` (labelled **Commit changes**), the staging bar states what is
  staged and that nothing is written yet, and the advanced keys (inspector, SQL panel,
  generate, import/export, columns, filter, sort, reload) moved to the command palette —
  which now also lists palette-only actions (`y`/`b`/`p`/`i`/`o`/`m`/redo) it previously
  could not reach at all. The confirmation gate and the structural
  no-write-before-`ctrl+s` guarantee are untouched.
- **A table estimated above 100 rows offers a filter before it opens**
  (`needs_filter_prompt`, pure, threshold overridable as `filter_prompt_threshold` in
  `settings.toml`): the choice modal opens the table as-is or routes through the quick
  filter, and a chosen filter applies to the *first* fetch.
- **CI**: `.github/workflows/ci.yml` runs the five gates on push/PR. **Live suite**: the
  missing `execute_changes` case for a nullable unchanged column (the P0 that a fake
  cursor could not catch) is now in `tests/live/`.

Gates on this round, run on the working tree: `ruff check` clean, `ruff format --check`
160 files, `mypy` no issues in 142 files, `lint-imports` 1 kept / 0 broken, `pytest`
**1115 passed, 85 skipped, 0 failed**, live suite **86 passed** against a real SQL Server
2022 container, and the 24 regenerated SVG snapshots reviewed as *rendered text* (title,
CRUD footer, "Commit changes …", help rows) before being accepted.

**Then: the "reliability round"** — closing the gap between what the design promises and
what the code does, and two defects the gap was hiding:

- **Leaving was not always guarded (DESIGN §9.2 promised it was).** `escape` asked
  before leaving a dirty table, but `ctrl+q` and the palette's "Connections" discarded
  the staging buffer without a word — the one data-loss hole in a tool whose promise is
  that staged work cannot vanish. Both now ask through the same `ConfirmScreen`
  (`tests/tui/test_quit_guard.py`, five Pilot tests; three verified to fail without
  the fix). The guard is structural: an app-level `_UnsavedWork` protocol asks every
  screen it is about to discard, so a future screen with staging opts in by
  implementing one method.
- **The go-home defect the new test uncovered.** Textual's screen stack starts on its
  own empty `_default` screen, and `action_go_home` popped "while more than one
  remains" — past `ConnectionsScreen` and onto a blank screen. The route had never
  been tested at all; popping now stops *at the connections screen*.
- **The diagnostic log exists now** (`infra/logging.py`, DESIGN §8.2/§12 — promised
  since M1, confirmed absent in the M8 review). A rotating `app.log` (1 MiB × 5,
  `0600` at creation, `0700` directory), one `RedactingFilter` on the only handler:
  pattern masking of `PWD=`/`password=`/`UID=`/`Trusted_Connection=` pairs *including
  ODBC brace-quoted values* (the shape whose tail leaked in review round 2), plus a
  literal mask for the live session's password applied first and shape-blind. The
  logger namespace does not propagate to host handlers — redaction must not depend
  on the surroundings — and an import-time `NullHandler` keeps raw stderr out of it.
  Wiring: connect/disconnect/test lifecycle in `services/connection.py`, worker
  failures in `AppScreen.run_task`. `--debug` raises the level; a broken log location
  is a stderr warning, never a startup failure. Twelve unit tests plant known secrets
  through every shape the messages can take (S-sec-3/4).
- **The CLI closes DESIGN §13.3.** `--profile NAME` connects at startup through the
  exact flow `enter` drives — unknown names warn and start normally (three Pilot
  tests). `verify <profile>` is the scriptable smoke check: connect → one `ok:`
  line → exit 0, or `error:` → exit 1. `inspect` is promoted from "temporary M2
  command" to a documented, stable metadata dumper.
- **Docs caught up with the code.** DESIGN §9.2's keybinding table (stale since M3:
  `ctrl+k`, `q`) is replaced by a pointer to the F1 registry and its drift test;
  §8.2/§12 marked implemented (with the decisions that shaped them); §13.3 rewritten
  to the real CLI. Both READMEs: the `ctrl+q` row now says what it does, `lint-imports`
  joins the gate list, the `inspect` "temporary" limitation is gone. AGENTS.md's
  `infra/` row carries the log.

| Milestone | Scope | Status |
|---|---|---|
| M1 | Project skeleton & quality gates | ✅ |
| M2 | Provider abstraction & SQL Server read path | ✅ |
| M3 | Connection manager & table picker | ✅ |
| M4 | Read-only grid & inspector | ✅ |
| M5 | Edit & stage changes | ✅ |
| M6 | The SQL panel (FR-5) | ✅ |
| M7 | Clipboard | ✅ |
| M8 | Hardening & release | ✅ |

**Quality gates at the time of writing** (all five run on the working tree, not inherited):

| Gate | Result |
|---|---|
| `ruff check .` | ✅ clean |
| `ruff format --check .` | ✅ 178 files already formatted |
| `mypy` (strict, `src` + `tests`) | ✅ no issues in 159 source files |
| `lint-imports` (layering contract) | ✅ 1 kept, 0 broken |
| `pytest` | ✅ **1206 passed, 86 deselected** (the live suite) + 25 snapshots |
| live suite (SQL Server 2022) | ✅ 81 passed on the previous round — not re-run against a container this round |
| `uv build` | ✅ sdist + wheel; the wheel installs and both entry points run (previous round) |
| Coverage | **88%** (statements + branches), measured on the interaction round |

The coverage is deliberately uneven, and the gaps are the honest part of the picture:
`services/`, `domain/`, `storage/` and `providers/` sit in the high 80s/90s because that is
where a bug is expensive. The three thin modals were the documented weak spot — 24–39%
before the interaction round, because nobody had driven their wiring — and are now
`lookup_picker` 80%, `quick_filter` 98%, `column_picker` 98%, with the new
`staged_changes` at 100%. `table_editor.py` (78%) still carries the long tail of
interaction branches, and the 0% on `__main__.py` is the two-line module shim. The full
report is `uv run pytest --cov=mssql_manager_tui --cov-report=term-missing`.

---

## M1 — Project skeleton & quality gates ✅

- uv-managed `pyproject.toml` (`requires-python = ">=3.14"`), src layout, console entry
  points `mssql-manager-tui` and `stm`.
- ruff + mypy strict + pytest/pytest-asyncio configured.
- Runnable Textual app: title banner, version, quit binding.
- Domain dataclasses + identifier validation with unit tests.
- Provider protocol (`DatabaseProvider`, `SqlDialect`), `FakeProvider`, provider registry.
- Profile store (TOML, no secrets) and SecretStore (keyring + in-memory fallback).
- T-SQL dialect with quoting, literals, INSERT/UPDATE/DELETE and paging SQL.

## M2 — SQL Server metadata & connection layer ✅

### Connection profiles (`storage/`)
- `ProfileStore` — TOML file under the platformdirs config dir (override with
  `MSSQL_MANAGER_CONFIG_DIR`), atomic write, mode `0600`, sorted by name, `get`/`upsert`/
  `delete`/round-trip.
- **No passwords in the file, ever.** A `password`/`pwd`/`secret_ref`-adjacent secret key
  in the TOML is rejected loudly at load time; only `secret_ref` (a keyring account name)
  is persisted. Covered by `tests/unit/storage/test_profiles.py`.
- `SecretStore` protocol + `KeyringSecretStore` (service `mssql-manager-tui`) and
  `EphemeralSecretStore` fallback when no OS keyring backend works
  (`keyring.backends.fail.Keyring`, priority 0). `default_secret_store()` picks one;
  `resolve_password()` tries the store first, then prompts, then gives up.
- **SQL auth and Windows integrated auth** are both supported (`AuthMode.SQL` /
  `AuthMode.INTEGRATED`); **TrustServerCertificate**, `Encrypt`, connect timeout, driver
  name and application intent are per-profile options.

### Connection layer (`providers/mssql/`)
- `build_connection_string()` — the only function that builds a full ODBC string; braces
  values containing `;{}`, honours every option, rejects a password for integrated auth
  and a missing password for SQL auth (`AuthError`).
- `sanitize_connection_string()` and `sanitize_driver_message()` — the only sanctioned
  ways to render a connection string / driver message; passwords and UIDs are masked.
- `SingleThreadRunner` — one dedicated worker thread per connection (pyodbc connections
  are not thread-safe, DESIGN §5.1), with driver-error translation at the boundary.
- `errors.py` — `map_pyodbc_error()`: login failures → `AuthError`, timeouts/08xxx →
  `ConnectError`, integrity violations (SQLSTATE `23xxx` or vendor 515/547/2601/2627/
  2714) → `QueryError` with the constraint name extracted, missing objects →
  `MetadataError`. Passwords never appear in a mapped message.
- `connect` / `test_connection` / `disconnect` on the provider.

### Metadata (`providers/mssql/metadata.py` + `provider.py`)
`get_table_metadata()` reads the catalog through **`sys.*`** views and captures:

| Captured | Source |
|---|---|
| exact type with length / precision / scale | `sys.types`, `sys.columns` |
| nullability, collation | `sys.columns` |
| identity seed + increment | `sys.identity_columns` |
| computed definition + persisted flag | `sys.computed_columns` |
| rowversion columns | `sys.columns` (`is_rowversion`, `timestamp` → `rowversion`) |
| defaults | `sys.default_constraints` |
| PK and UNIQUE columns (ordered) | `sys.indexes`, `sys.index_columns` |
| FKs **outgoing** with referential actions | `sys.foreign_keys`, `sys.foreign_key_columns` |
| FKs **incoming** (referenced *by* other tables) | same views, `referenced_object_id` side |
| check constraint definitions | `sys.check_constraints` |
| triggers: AFTER/INSTEAD OF, INSERT/UPDATE/DELETE, enabled/disabled | `sys.triggers`, `sys.trigger_events` |
| **system-versioned (temporal) tables** and history-table pairing | `sys.tables.temporal_type` |
| approximate row counts (no scan) | `sys.dm_db_partition_stats` |
| tables with no primary key | implied by an absent PK; surfaced via `Table.primary_key is None`, `identity_columns == ()`, `updatable is False` |

Unicode `max_length` is reported in bytes by SQL Server and is halved for `nchar`/
`nvarchar`/`ntext`; `-1` (`MAX`) is reported as "no length".

### Listing
- `list_databases()` — online, writable user databases, current one flagged.
- `list_tables()` — schema, name, kind (table/view), PK flag, approximate row count,
  has-triggers, optionally filtered by schema.
- `fetch_rows()` — one page, ordered by the table's identity columns, `has_more` via
  `limit + 1` fetch.

### Registry
- `mssql` is a built-in provider, resolved lazily through `BUILTIN_PROVIDERS` so importing
  the registry never imports the driver.

### CLI (temporary, for verification)
```
mssql-manager-tui inspect <profile> <schema.table>   # metadata as Rich tables
mssql-manager-tui inspect <profile> x --list         # table listing
mssql-manager-tui inspect <profile> x --databases    # database listing
```
`inspect` is explicitly a developer aid for M2 and is expected to be reworked or removed
once the TUI inspector (M4) exists.

### Tests
| File | What it covers |
|---|---|
| `tests/unit/storage/test_profiles.py` | TOML round-trip, 0600 mode, secret-key rejection, validation |
| `tests/unit/storage/test_secrets.py` | keyring wrapper, ephemeral fallback, password resolution |
| `tests/providers/test_mssql_metadata.py` | the `sys.*` row → domain mappers, in detail |
| `tests/providers/test_mssql_sqltext.py` | guardrails: the required `sys.*` views are in use |
| `tests/providers/test_mssql_connection.py` | connection string, sanitizing, error mapping |
| `tests/providers/test_mssql_provider.py` | full provider path against a **fake pyodbc driver** |
| `tests/unit/test_cli.py` | `inspect` argument parsing and Rich rendering |
| `tests/live/test_mssql_live.py` | **live** smoke: connect, list, metadata |
| `tests/live/test_mssql_conn_read_live.py` | **live** connection errors, TLS, filters, paging |
| `tests/live/test_mssql_metadata_edge_live.py` | **live** awkward names, types, temporal pairing |
| `tests/live/test_mssql_writes_live.py` | **live** `execute_changes`: DML, rollback, conflicts, triggers |

The live suite is marked `live` and is **skipped** unless
`MSSQL_MANAGER_TEST_DB_URL` points at a reachable server:

```bash
cd tests/live && docker compose up -d
export MSSQL_MANAGER_TEST_DB_URL="mssql://sa:MssqlManager%212022_Test@localhost:1433/MssqlManagerSample"
uv run pytest -m live
```

`tests/live/run-live.sh` does the whole thing, including the ODBC client. The host needs
neither `libodbc` nor the Microsoft driver: the runner image carries both, so the suite
works on a machine where installing system packages is not an option.

```bash
./tests/live/run-live.sh          # 81 live tests against a real SQL Server 2022
docker compose -f tests/live/docker-compose.yml down -v   # tear down
```

> **Closed.** The gap noted earlier — no `execute_changes` test — is now covered by
> `tests/live/test_mssql_writes_live.py`. Building it found **four defects that a
> 955-test green suite could not see**, all of them on the write path:
>
> 1. **Named placeholders were never translated for the driver.** The dialect emits `@p0`
>    (the preview legend needs readable names) but ODBC only recognises `?`. Every write
>    and every filtered read failed with *"The SQL contains 0 parameter markers, but N
>    parameters were supplied"*. Fixed by `providers/mssql/provider.py:to_positional`,
>    applied at the driver boundary so the preview keeps its labels.
> 2. **`sys.columns.is_rowversion` does not exist.** Selected on every metadata read, so
>    all of them failed with `42S22 Invalid column name`. The flag is now derived from the
>    type name, which is where it actually lives.
> 3. **`sys.identity_columns.seed_value` is unreadable through pyodbc.** It arrives as ODBC
>    type -16 and raises *"ODBC SQL type -16 is not yet supported"*, breaking metadata for
>    every table. Cast to `bigint` — faithful, since seed and step are integers.
> 4. **`decode_datetimeoffset` raised `NameError`.** `cast` was used but never imported, so
>    the branch was dead until a live read hit a `datetimeoffset` column.
>
> A fifth came from the fixture itself: `get_table_metadata` built the `OBJECT_ID`
> argument with an f-string, so a table named `Weird ]Name` became `[Lookups].[Weird ]Name]`.
> `OBJECT_ID` parses brackets, so it resolved to nothing and reported a table that exists
> as missing. It now quotes through the dialect.

---

---

## M3 — Main UI structure ✅

### New layer: `services/`

The TUI never touches a provider or a driver; it goes through two services that own the
session (DESIGN §2).

- `services/connection.py` — `ConnectionService`: profile CRUD, `test_connection`,
  `connect`, `disconnect`, and the observable state the UI renders
  (`state`, `session`, `last_error`, `is_busy`). One connection exists per session:
  connecting again closes the previous one first. Passwords are read from the
  `SecretStore` on demand and never persisted here (S-sec-1).
  `duplicate_profile()` copies a profile under a new name **and a new secret reference**,
  so a copy never shares the original credential slot.
- `services/catalog.py` — `CatalogService`: databases, tables/views and table metadata,
  cached per database and dropped on reconnect. The pure helpers
  `filter_summaries()` (FR-2.1) and `group_by_schema()` (FR-2.2) do the searching and
  grouping in memory, which is why typing in the picker never waits on the server.
- `storage/settings.py` — `Settings`/`SettingsStore` for `settings.toml`
  (DESIGN §13.2): atomic write, mode 0600, unknown keys ignored, typed values validated,
  a malformed file reported instead of silently ignored.

### Screens

| Screen | What it does |
|---|---|
| `ConnectionsScreen` | profile list with add / edit / duplicate / delete / test / connect, and an empty state that explains itself |
| `ProfileEditScreen` (modal) | the full profile form; the password field is write-only and goes straight to the keyring |
| `DatabasePickerScreen` (modal) | FR-1.4: lists the server's databases, with a live filter; connects first if needed |
| `ConfirmScreen` (modal) | yes/no guard before a destructive action |
| `TableBrowserScreen` | search-as-you-type over a schema-grouped tree, `f5` collapses the groups |
| `TableEditorScreen` | M3 placeholder: object identity, badges and the metadata read; the grid lands in M4 |

All of them share `AppScreen`, which supplies the chrome (header / status line / key
hints), the navigation helpers and — most importantly — the async contract:

- **Every DB call runs in a Textual worker.** `run_task()` / `load_tables()` schedule a
  coroutine, flip the status line to a spinner *before* the first `await`, and turn any
  exception into a status-line error **and** a toast. The UI never blocks on a driver.
- **Generation guard.** Each screen bumps a generation counter when its subject changes;
  a worker result from an older generation is dropped instead of flashing stale data
  (FR-3.9).
- **Four explicit states.** `loading` (spinner) / `ready` / `error` / `disconnected`, kept
  in sync between the header classes and the status line (DESIGN §9.3).

### Layout & chrome

- `AppHeader` — title on the left, connection identity and state on the right
  (`● connected · localhost:1433/CatalogDB`, `◐ connecting…`, `✖ connection error`).
- `StatusLine` — spinner plus the last outcome, styled with the theme's error/warning
  roles.
- `KeyHints` — a **context-sensitive** footer: the hints are recomputed from the screen's
  state (empty profile list → "n new profile"; connected → "b change database"), so the
  footer never advertises something that does not apply.

### Table picker badges (FR-2.3)

| Glyph | Meaning | Role in the palette |
|---|---|---|
| `🔑` | has a primary key | `$pk` |
| `🔗` | has foreign keys | `$fk` |
| `⚡` | has triggers | `$warning` |
| `⚠` | **no** primary key → read-only rows (S-4) | `$warning` |
| `👁` | view → read-only | `$nullable` |

The glyph carries the meaning and the colour only reinforces it, so the rows read
correctly in all three themes and for any colour-vision difference (FR-3.7).

### Theming (FR-3.7)

`tui/theme.py` defines three built-in themes — `default-dark`, `light`,
`high-contrast` — each declaring the **same semantic palette**: `pk`, `fk`, `identity`,
`computed`, `nullable`, `error`, `warning`, `pending`. Widgets reference roles
(`$pk`, `$muted`), never literal colours. `ctrl+t` cycles the themes, the command palette
lists them individually, and the choice is written to `settings.toml` and restored on the
next start. A broken settings file falls back to the default with a warning toast instead
of blocking startup.

### Command palette (Ctrl+P)

`tui/commands.py` plugs into Textual's palette with two content sources:

- **the active screen's actions**, derived from its `BINDINGS` — so the palette, the
  footer and the keyboard can never drift apart;
- **app-wide actions** — switch theme (×3), help, disconnect, go to connections, quit.

Textual's own fuzzy matcher ranks the hits, and coroutine actions are scheduled on the
message pump instead of being silently dropped.

### Domain change

`TableSummary` gained `has_foreign_keys` (the `🔗` badge needs it): the mssql listing
query now also checks `sys.foreign_keys`, and `Table.summary` propagates the trigger flag
and the row estimate so the fake and real providers agree.

### Tests

| File | What it covers |
|---|---|
| `tests/unit/storage/test_settings.py` | defaults, validation, atomic 0600 write, forward compatibility |
| `tests/unit/services/test_connection.py` | profile CRUD, connect/disconnect, session state, secret handling, error mapping |
| `tests/unit/services/test_catalog.py` | listing + caching, plus the pure filter/group helpers |
| `tests/unit/tui/test_badges.py` | badge rules and glyph-only rendering (no palette) |
| `tests/unit/tui/test_theme.py` | the three themes, the shared semantic palette, persistence |
| `tests/tui/test_connections.py` | Pilot: list, test, connect, duplicate, delete+confirm, profile form |
| `tests/tui/test_table_browser.py` | Pilot: grouping, badges, filtering, navigation, F5, offline path |
| `tests/tui/test_themes_and_palette.py` | Pilot: theme cycling + persistence, Ctrl+P content |
| `tests/tui/test_snapshots.py` | **13 SVG snapshots** of every main screen, in all three themes |
| `tests/tui/conftest.py` | fully injected app factory (temp stores, `FakeProvider`, sample catalog) |

Every TUI test runs against `FakeProvider` with temporary profile/settings stores and an
in-memory secret store: no database, no keyring, no touching the developer's config.

## M4 — Read-only grid & inspector ✅

### Data service (`services/data.py`)

- `DataService.fetch()` returns an immutable `RowWindow` (rows + limit + `has_more` +
  total), never a bare page: the grid, the header and the status bar all read the same
  object, so "rows 1-1000 • more?" can never disagree with what is on screen.
- Default page size 1000 (S-8/OQ-7), `fetch_more()` appends the next page reusing the
  current sort, and asking for more when there is none is a no-op, not an error.
- Deterministic order: the identity columns (PK, else a single-column NOT NULL UNIQUE per
  OQ-5) ascending; a keyless table falls back to its first column and is read-only anyway.
- `status_text()` renders the FR-3.8 wording (`rows 1-5`, `• more?`, `of N`).

### Inspector model (`services/inspector.py`)

Pure functions over the metadata model — no I/O, no Textual — so every decision the panel
makes is unit-testable (NFR-5):

- `build_warnings(table)` → severity-ordered `Warning` list (`ERROR` > `WARNING` > `INFO`),
  deterministic in (severity, code):
  - **Triggers**: `INSTEAD OF` is an *error* ("your INSERT/UPDATE/DELETE may not do what
    you expect"), `AFTER`/`FOR` is a warning naming the events, **disabled triggers are
    listed but `dimmed`** and say they will not fire;
  - **No primary key**: an error when no UNIQUE key can stand in ("row identity is
    ambiguous; updates/deletes are blocked until you confirm them", S-4), a warning when a
    single-column NOT NULL UNIQUE does;
  - **Temporal**: system-versioned tables warn that rows are versioned into their history
    table; a history table is informational;
  - **Server-managed columns**: computed and rowversion columns are listed by name;
  - **Collations**: columns with an explicit collation are a warning (they can reject
    values on write);
  - **CHECK constraints**: shown with their expression, explicitly *not* evaluated by the
    app;
  - **Incoming FKs**: "referenced by N tables — deleting rows may fail or cascade to N
    tables", with both referential actions listed per FK; two FKs from the same table count
    once;
  - **Large tables** above 50 000 rows get the S-8 advisory.
- `column_badges()` / `header_label()` — `🔑` PK (with the ordinal in a composite key), `🔗`
  FK → target table.column, `#` identity, `ƒ` computed, `⏱` rowversion, `∅` nullable /
  `✱` required, `D` default, `U` unique, `✓` check, `🔒` read-only in headers.
- `format_data_type()` renders the *exact* type: `nvarchar`/`nchar` lengths are halved
  (sys reports bytes), `decimal(p,s)`, `float(p)`, `char/varchar/binary(n)`.
- `table_summary_rows()` and `column_detail()` — the two fact lists (FR-6.1/FR-6.2).
- `InspectorService` holds only *which table* and *which column is focused*; everything else
  is re-derived on demand, so a reload can never leave a stale detail on screen, and an
  unknown column name degrades to "no detail" instead of raising.

### Live cell validation (`services/validation.py`)

Ready for M5's editor, tested now as pure functions:

- Parses the types the milestone names — `int`/`bigint`/`smallint`/`tinyint` (with the
  declared range), `decimal`/`numeric`/`money`/`float`, `bit` (0/1/true/false), `date`,
  `datetime*`, `time`, `uniqueidentifier` (real GUID parse), `binary`/`varbinary` — and
  passes unknown types through as text rather than refusing to type.
- NULL is rejected on NOT NULL columns with "is NOT NULL — NULL is rejected", accepted (and
  announced) on nullable ones.
- Counters while typing: `3/100 characters`, `6/10 digits, 2/2 scale`; exceeding the length,
  the precision or the scale **blocks** staging with an explicit message.
- Server-managed columns refuse edits outright ("read-only (S-3)").
- UNIQUE, CHECK and FK risks are reported as warnings/notes ending in
  *"will be verified by the database"* — the app never pretends to know the answer.

### TUI (`tui/widgets/data_grid.py`, `tui/widgets/inspector.py`, `tui/screens/table_editor.py`)

- **Split view**: `DataGrid` on the left, `InspectorPanel` on the right; `F2` collapses and
  re-expands the panel and the footer hint follows the state.
- **Grid**: frozen header row, virtualized scrolling, cell cursor; headers carry
  name + badges + compact type; `NULL` renders as upper-case `NULL`, binary as `0x…` with a
  byte count; keyless tables render dimmed (`-readonly`); `CellState` (unchanged / modified /
  new / deleted / invalid / read-only) with its glyph map is in place for M5.
- **Inspector panel**: four sections (TABLE SUMMARY, WARNINGS, COLUMN LIST, COLUMN DETAIL)
  rendered as one Rich `Text`; severities map to semantic theme roles (`$error`, `$warning`,
  `$muted`), never literal colours; disabled triggers render dim.
- **The two halves are one surface**: moving the grid cursor re-focuses the inspector's
  column, so the detail always describes the cell under the cursor (FR-6.3).
- **Warning strip above the grid** keeps a collapsed panel honest: `⛔ 2 critical · ⚠ 3
  cautions — see the inspector (F2)`.
- `enter` on a cell explains itself (read-only reason, or "cell editing lands in Milestone 5")
  rather than doing nothing silently.

### Tests

| File | What it covers |
|---|---|
| `tests/unit/services/test_inspector.py` | **56 tests** over the warning generator: every kind, severities, ordering, disabled triggers, no-PK (error vs warning), temporal, collations, CHECK, incoming-FK cascade counts/notes, badges, exact type formatting, detail rows, summary rows, cell formatting |
| `tests/unit/services/test_inspector_service.py` | focused-column state, stale-column tolerance, replacing the table clears everything |
| `tests/unit/services/test_validation.py` | **42 tests**: parsing per type, invalid input messages, NULL rules, length/precision/scale counters and blockers, read-only columns, "verified by the database" risks |
| `tests/unit/services/test_data.py` | page size, identity ordering, fetch-more append/no-op, status wording |
| `tests/tui/test_table_editor.py` | **20 Pilot tests**: split view, F2 + hints, the four inspector sections, detail follows the cursor, warning strip, header badges/types, cell rendering, read-only explanation, paging |
| `tests/tui/test_snapshots.py` | 4 new snapshots (split view, read-only table, collapsed inspector, `INSTEAD OF` view) — 16 total |

Every TUI test runs against `FakeProvider` with temporary profile/settings stores and an
in-memory secret store: no database, no keyring, no touching the developer's config.

## Known gaps at the end of M4 — status as of 2026-11-30

> **Mostly closed.** This list was written when M4 shipped; M5–M8 and the later rounds
> answered most of it. Each item now says where it landed. A stale gap left in the record
> is the same defect as a stale snapshot (AGENTS.md), so the closed lines are kept —
> struck through, with the outcome — rather than deleted.

- ~~`tests/live/` has no `execute_changes` test~~ → **closed.** The nullable-unchanged-column
  case with `compare_original_values=True` — the P0 a fake cursor could not catch — is in
  `tests/live/test_mssql_writes_live.py`, and `./tests/live/run-live.sh` runs the suite
  on demand (the scheduled nightly was removed on 2026-12-11).
- ~~The live suite has not been executed against a real server~~ → **closed.** 81–86 live
  tests ran against SQL Server 2022 in a container (`./tests/live/run-live.sh`), and that
  run found seven defects; see the M2 note above and `memory-bank/liveMssqlFindings.md`.
- **The TUI has not been exercised against a real SQL Server.** **Open** — and still the
  biggest untested path. The TUI suite is `FakeProvider` + Pilot + snapshots; the manual
  pass (connect → pick a database → browse → open → read the inspector → edit → Apply) is
  outstanding.
- ~~`execute_changes()` raises `NotImplementedError`~~ → **closed** in M6.
- ~~`fetch_rows()` ignores `FetchSpec.filters` and `sort`~~ → **closed** in M5/M8: the
  quick filter, the column sort and the large-table prompt all send server-side
  predicates and ordering.
- ~~The grid is read-only~~ → **closed** in M5.
- ~~`services/changes.py`, `preview.py` and `clipboard.py` do not exist yet~~ → all three
  exist and are covered (`test_changes_service.py`, `test_sqlpreview.py`,
  `test_clipboard.py`).
- ~~User theme *files* are not supported~~ → **not a gap but a decision**: DESIGN §9.4
  records that this Textual version swaps `Theme` objects at runtime, not theme files.
- ~~`infra/logging.py` is not written yet~~ → **closed** in the reliability round (A2).
- ~~`import-linter` is not wired into CI yet~~ → **closed** in M8; it is the fifth gate in
  `.github/workflows/ci.yml`, running the same command a developer runs.
- **`execute_changes` still talks to the driver directly.** The decisions inside it are
  pure and tested (`needs_identity_insert`, `is_concurrency_conflict`), but the
  transaction control flow is only reachable through a fake driver. An `ApplySession`
  protocol (`execute`/`commit`/`rollback`) would make it testable without one. **Open.**
- **`table_editor.py` is 1053 lines** (down from 1672 when M4 shipped and 1345 after the
  clipboard mixin landed). The SQL panel, Apply/audit and the view state are the remaining
  candidates. **Open.**


## M6 — The SQL panel ✅

The app's thesis is "edit catalog tables *without writing SQL*"; this milestone is where you
can still *see* the SQL, exactly as it would run (FR-5).

### The panel (`F3`, `tui/widgets/sql_panel.py`)

- **Statements in apply order**, one row per pending change plus a "whole script" row.
- **Three renderings, one key (`v`)** — parameterized (with a parameter legend), literal
  (values inlined and escaped) and script (the transaction envelope). The **script is the
  default** because it is the rendering that is safe to run by hand.
- **Syntax highlighting** via Rich `Syntax`, with the theme picked from the active Textual
  theme so it stays readable on all three (`tui/widgets/sql_panel.py:syntax_theme`).
- **Copy (`y`)** — whole script, or the selected statement. In parameterized mode the copy
  carries the parameter legend, because `@p0` on its own is not pasteable. "Copy script"
  always copies the *runnable* script, whatever is displayed: a fragment of a transaction
  looks runnable and is not.
- **Dry-run.** The panel's header says `preview only — nothing is executed from here`, and it
  is enforced structurally: the module has no I/O at all. A Pilot test asserts the fake
  provider's `executed` list is unchanged after generating SQL.

### "Generate SQL for…" (`g`, `tui/screens/sql_action.py`)

`SELECT` / `INSERT` / `UPDATE` / `DELETE` for the focused row, `MERGE` (upsert by PK) and
`INSERT script for all rows in this table/filter` — the last one being how you move a catalog
table between environments: one batched multi-row `INSERT` instead of hundreds of statements.

Only actions that can produce a *correct* statement are offered, and **the reason for every
omission is shown** (no key → no UPDATE/DELETE; no primary key → no MERGE; no rows loaded).

### Escaping, centralized and tested

`SqlDialect.literal()` is the single seam where a Python value becomes SQL text (S-6), and
this milestone hardened it for the inputs that break naive implementations. The batched
INSERT/MERGE and the script envelope are new dialect methods, so a second DBMS gets them
behind the same seam.

`tests/unit/test_dialect_escaping.py` (58 tests) covers: doubled quotes (asserted by
**round-trip**, not by counting quotes), newlines/CR/tab/control characters, unicode, NUL
(**refused** — the server would truncate it), binary as `0x…`, `bigint` boundaries
(out-of-range **refused**), `Decimal` in exponent form, NaN/Infinity, leap days and year 1,
tz-aware datetimes, and `datetime`-vs-`date` isinstance ordering.

### Tests

- `tests/unit/test_dialect_escaping.py` — 58 tests, the escaping battery above.
- `tests/unit/services/test_sqlpreview.py` — 27 tests: the three renderings carry the same
  values, the script is all-or-nothing, `IDENTITY_INSERT` is only emitted when it is *legal*,
  and every generated action either produces a statement or refuses with a reason.
- `tests/tui/test_sql_panel.py` — 14 Pilot tests: F3, the mode cycle, each rendering's actual
  text, the three copy targets, the action picker, and the dry-run property.

## Known gaps left behind by M6 — status as of 2026-11-30

> **Closed (2026-10-02).** Applied statements now remain visible as "ran (success)" with
> timing (FR-5.5). `AppliedRun` in `services/sqlpreview.py` carries the *same* `SqlEntry`
> objects the panel showed before the run — captured while the staging area still existed,
> the same way the audit record is — plus the `identity_insert` flag, which the empty
> staging area could no longer answer afterwards. Pending changes still take priority; the
> run reappears when staging is empty again.

- ~~**No snapshot for the panel.**~~ → **closed** in M8: the snapshot set was regenerated
  deliberately and the panel is rendered by the editor snapshots.
- ~~**`clipboard.py` (M7) still does not exist.**~~ → **closed** in M7
  (`services/clipboard.py`, `infra/clipboard.py`, `tests/unit/services/test_clipboard.py`).
- ~~**Applied statements do not linger as "ran (success)".**~~ → **closed** (2026-10-02);
  `AppliedRun` keeps the run visible with its timing (the blockquote above).
- ~~`import-linter` is not wired into CI yet.~~ → **closed** in M8; it is a gate.

## M7 — Copy & paste ✅

Copy a cell, a row, a column or a selected rectangle; paste an Excel block with a preview
that tells you what it will do **before** anything is staged; import and export CSV/JSON
through the same pipeline.

### The clipboard chain (`infra/clipboard.py`)

- **pyperclip** → **platform tool** (`pbcopy`, `wl-copy`/`xclip`/`xsel`, `clip.exe`) →
  **OSC 52** (Textual's `copy_to_clipboard`). Native first because a system clipboard is
  where the user looks next; OSC 52 last because it is the only one that works over SSH and
  inside tmux. The outcome names the mechanism that took the text, and a failed copy is
  reported rather than assumed.
- **Reading is opt-in** (`clipboard_read_fallback`): OSC 52 cannot read, and pulling from
  someone's clipboard is more invasive than pushing to it.

### The pure core (`services/clipboard.py`)

Everything the feature *decides* is a plain function over plain values, so "what will this
paste do?" is answerable without a terminal and cannot drift from what the dialog shows.

- `parse_block` — delimiter family detected from the payload (tab → TSV, comma/quote → CSV,
  `[` → JSON, else one cell), BOM and CRLF normalized, **RFC 4180 quoting** so a cell may
  contain tabs and newlines, ragged rows padded, header rows detected from the table's own
  column names.
- `normalize_text` — the locale layer: the `NULL` token (configurable, optionally literal),
  `1.234,56 → 1234.56` for `de`, `31.01.2026 → 2026-01-31` for `dmy`, all *before* the
  validation that decides acceptability.
- `plan_paste` — column mapping (by header name, else positional from the anchor, skipping
  identity/computed columns — S-3), per-cell conversion through the **same**
  `validate_input` the cell editor uses, and the **UPDATE vs INSERT split** per row: a row
  carrying the primary key updates the matching row, anything else inserts.
- `encode_block` — TSV/CSV/JSON out, with the configured NULL representation; copy and paste
  round-trip through the same quoting.

### Paste Preview (`tui/screens/paste_preview.py`)

Four sections, one screen: the column mapping and what stays untouched, the converted value
next to the pasted text, the UPDATE/INSERT split, and every per-cell error. A plan with one
bad cell is **refused** — there is no "stage the valid rows" button, because a half-pasted
block is the failure this milestone exists to prevent. Big blocks are planned in a worker
thread, so a 5000-row paste cannot freeze the UI.

### Import / export (`services/transfer.py`)

A file is a paste whose source you chose: the same parser, the same converter, the same
preview. CSV is written with a UTF-8 BOM (Excel reads UTF-8 CSV only with one; TSV/JSON get
none, where it would corrupt the first column name).

### Tests

| File | What it covers |
|---|---|
| `tests/unit/services/test_clipboard.py` | **65 tests**: format detection, BOM/CRLF, quoted tabs/newlines, ragged rows, header-vs-data, JSON shapes, malformed JSON, encoding round-trips, NULL token, `de`/`dmy`/`mdy` conversion, mode choice, fill/fill-broadcast, UPDATE-vs-INSERT, positional identity skipping, per-cell errors, the row limit |
| `tests/unit/services/test_paste_staging.py` | **6 tests**: a confirmed plan stages updates and inserts; one bad cell stages nothing; a keyless row is skipped with a warning; nothing reaches the database (S-1) |
| `tests/unit/test_clipboard_io.py` | **18 tests**: backend order, each fallback, the SSH case, the per-platform command table, read-fallback gating, the OSC 52 bytes |
| `tests/unit/services/test_transfer.py` | **18 tests**: export shapes, the NULL representation shared with the clipboard, BOM rules, an Excel-written CSV planning like a paste, missing/binary files |
| `tests/tui/test_clipboard.py` | **20 Pilot tests**: bracketed paste → preview → stage, the preview's wording, cancel, cell/multiline paste, a refused paste, copy scopes, the format cycle and its persistence, export to file, import through the preview, a 500-row paste |

## Known gaps left behind by M7 — status as of 2026-11-30

- ~~**Selection is keyboard-only.**~~ → **closed** in the interaction round (E): click-drag
  selects a rectangle through the same `_selection_anchor` + cursor model `shift+arrows`
  drives. The drag stops at the grid's edge — a terminal limitation, stated in both
  READMEs.
- **No live pass.** **Open**: the clipboard flows are covered by unit tests and Pilot tests
  against `FakeProvider`; nothing has been driven against a real terminal, a real clipboard
  or a real SQL Server. In particular, the OSC 52 path is asserted on the bytes it emits,
  not on a terminal accepting them.
- ~~**`infra/logging.py`** (redacting filter) and **`import-linter`** are still open.~~ →
  **closed**: `infra/logging.py` in the reliability round (A2), `import-linter` in M8.

## M8 — Hardening & release ✅

The milestone whose deliverable is *boringness*: a tool that writes to somebody's database
should be predictable, refuse the dangerous thing by default, and leave a record.

### Safety (`services/safety.py`, `tui/widgets/header.py`)

- **Read-only per profile**, defaulting **ON for `production`**. `ConnectionProfile` gained
  `environment: Environment` and `read_only: bool | None`; omitting the flag means "follow
  the environment". `SafetyPolicy.for_profile()` resolves the posture at connect time.
- **The session toggle (`f5`)** and the process-wide `--read-only`, which *locks* the
  toggle rather than merely setting it.
- **The environment badge** (`EnvBadge`): a big coloured pill in the header — red `PROD`,
  amber `STAGING`, blue `TEST`, green `DEV` — plus `RO` when read-only. Worded, not just
  coloured, because "which database" and "may I write" are different questions.
  The badge reads the **same `SafetyPolicy`** that gates the write, so the two cannot
  disagree; `test_the_badge_cannot_disagree_with_the_write_gate` pins it (it caught a real
  bug during this milestone, where the badge showed `DEV` while the gate fired as `PROD`).
- **The Apply confirmation** (`tui/screens/apply_confirm.py`): the counts by kind, the
  **affected tables**, the transaction guarantee, and a **typed confirmation word** for
  production and for large delete batches. `y`/`enter` both re-check the word, so the
  prompt cannot be shortcut with an accelerator.
- **Refusals**: read-only sessions, views, server-managed columns, and `UPDATE`/`DELETE`
  on a table with **no primary or unique key** — overridable with
  `allow_keyless_writes = true` in `settings.toml` (wired through in this milestone;
  the refusal message pointed at a key that did not exist yet).
- **The audit log** (`storage/audit.py`): one JSON line per Apply — committed, *rolled
  back* or *refused* — with the UTC timestamp, profile, environment, server, database,
  table, counts, the **literal** statements, outcome and duration. **No passwords, ever**,
  enforced by `assert_no_credentials()` on the way in and on the way out.

### Robustness (`services/cellview.py`, `tui/screens/cell_view.py`)

- **Cell typing as a pure function**: `cell_view()` decides plain / long-text / binary and
  how to expand it, unit tested without a widget. Long text and multi-line values open a
  read-only, hard-wrapped **expand view**; binary values show a hex preview in the cell and
  a full hex dump expanded.
- **Wide tables**: horizontal scrolling with the identity column **frozen**.
- **Connection loss** is a first-class state: a reconnect prompt that says the staged work
  is safe, and a reconnect that invalidates the dead catalog cache and re-reads the rows.
- **Bug found and fixed here**: `_apply_metadata` replaced the staging buffer on every
  reload, so *both* `r` and the reconnect silently discarded the user's pending edits.
  `ChangeService.rebind()` now re-points the buffer at the refreshed metadata, and refuses
  when the table's identity has actually changed (so edits can never land on another
  table's rows). Two tests were added and verified to fail without the fix.

### Help & keybindings (`tui/keybindings.py`, `tui/keymap.py`, `tui/screens/help.py`)

- **One registry** of every documented action, its keys and its description.
- **A drift check** against the real screens' `BINDINGS`: rebinding a key in a screen
  without updating the documentation fails the test suite.
- **A configurable keymap** (`keybindings.toml`, `MSSQL_MANAGER_KEYBINDINGS` override): an
  unknown action name, a non-string value or malformed TOML is reported as a warning and
  the defaults are kept — an optional preferences file must never stop the app.
- **`F1` / `?`** opens the help screen from anywhere.

### Documentation & packaging

- `README.md` rewritten: screenshots, the safety model, the awkward-data section, install,
  known limitations.
- `docs/screenshots/*.svg` — **exported from the snapshot suite**, so the README images
  cannot drift from the code without a test failing.
- `docs/ARCHITECTURE.md` — layering, the safety model, the concurrency story, the testing
  strategy; the layering is now an **executable contract** via `import-linter` (which was
  an open M7 item and is now configured and passing).
- `docs/ADDING_A_PROVIDER.md` — the "how to add a new DBMS" guide, PostgreSQL as the
  worked example, with a checklist.
- `pyproject.toml` is publish-ready: license, classifiers, URLs, `[project.optional-dependencies]`
  (`clipboard`, `standalone`).
- `LICENSE` (MIT) added — `license-files` pointed at a file that did not exist.
- `scripts/build_standalone.py` — the optional single-file PyInstaller build, which fails
  with a clear message when the extra is not installed.
- `--print-config-dir` added so documentation and scripts stop guessing where the files are.
- **Dead code removed**: `transfer.looks_like_json` / `describe_export` / `json_preview`
  had no callers; `keymap_path` moved next to the other path helpers in `storage/paths.py`.

### Tests

| File | What it covers |
|---|---|
| `tests/unit/services/test_safety.py` | the write posture as pure functions: every refusal, the typed-confirmation rule, the affected-table listing |
| `tests/unit/storage/test_audit.py` | entry validation, the no-credentials assertion, append/rotation, reading back |
| `tests/unit/services/test_cellview.py` | cell typing: truncation, the binary threshold, the hex dump, the expand decision |
| `tests/unit/tui/test_keybindings.py` | the registry, the **drift check against real widgets**, keymap parsing, the first-run template |
| `tests/unit/storage/test_paths.py` | config file locations and their env overrides |
| `tests/tui/test_safety_ui.py` | the badge, read-only enforcement in the UI, the Apply gate, the typed word |
| `tests/tui/test_help.py` | the F1 screen and the keymap override taking effect |
| `tests/tui/test_robustness.py` | cell expansion, connection loss, reconnect, and the reload-preserves-staging fix |

The SVG snapshot set was **regenerated** — the stale-snapshot gap carried from M6 is
closed, and the new M8 screens (help, both Apply confirmations, the expand view, the
reconnect prompt, the read-only session, the wide table) are covered by it.
