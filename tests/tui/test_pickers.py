"""The three thin modals: quick filter, column picker and foreign-key lookup.

Each screen is a small decision the editor delegates — which predicate, which columns are
visible, which row a reference points at — and each was lightly covered because the
interesting part is the *wiring*: the callback that applies the answer to the grid's view
or stages the chosen key. So they are driven here the way a user reaches them (``f``,
``c``, ``enter`` on a foreign-key cell) instead of being constructed directly.
"""

from typing import TYPE_CHECKING

from textual.app import App
from textual.pilot import Pilot
from textual.widgets import Checkbox, DataTable, Input, RadioButton

from mssql_manager_tui.domain import ChangeKind
from mssql_manager_tui.domain.rows import FilterOp
from mssql_manager_tui.tui.screens import (
    ColumnPickerScreen,
    LookupPickerScreen,
    QuickFilterScreen,
    TableEditorScreen,
)
from mssql_manager_tui.tui.widgets import DataGrid
from tests.tui.conftest import active_screen
from tests.tui.test_table_editing import _open, _pending, _settle

if TYPE_CHECKING:
    from tests.tui.conftest import AppFactory, ProfileStore


def _grid(app: App[None]) -> DataGrid:
    return app.screen.query_one("#editor-grid", DataGrid)


async def _settle_workers(pilot: Pilot[None], times: int = 8) -> None:
    """Pause enough for a modal's search worker to land before asserting on the list."""
    for _ in range(times):
        await pilot.pause()


# -- quick filter -----------------------------------------------------------


async def test_quick_filter_applies_a_server_side_predicate(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """``f`` filters the *focused* column through the provider, not the loaded rows (S-8)."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        screen = await _open(app, pilot)
        assert _grid(app).row_count == 5

        await pilot.press("f")
        await _settle(pilot)
        dialog = active_screen(app, QuickFilterScreen)
        assert dialog.query_one("#filter-column", Input).value == "Code"
        dialog.query_one("#filter-term", Input).value = "FR"
        await _settle(pilot)
        await pilot.press("enter")
        await _settle(pilot)

        assert isinstance(app.screen, TableEditorScreen)
        quick = screen._view.filters[0]
        assert (quick.column, quick.text) == ("Code", "FR")
        assert quick.mode.operator is FilterOp.LIKE
        # One row survives the filter, and it is the matching one — the provider did the
        # work, so the grid never held the others to begin with.
        assert _grid(app).row_count == 1


async def test_quick_filter_reopens_prefilled_and_can_switch_to_equals(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """An existing filter is edited, not retyped; ``equals`` is a different predicate."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        screen = await _open(app, pilot)

        await pilot.press("f")
        await _settle(pilot)
        active_screen(app, QuickFilterScreen).query_one("#filter-term", Input).value = "F"
        await pilot.press("enter")
        await _settle(pilot)
        assert _grid(app).row_count == 1  # FR

        await pilot.press("f")
        await _settle(pilot)
        dialog = active_screen(app, QuickFilterScreen)
        assert dialog.query_one("#filter-term", Input).value == "F"
        assert dialog.query_one("#mode-contains", RadioButton).value is True

        dialog.query_one("#filter-term", Input).value = "FR"
        dialog.query_one("#mode-equals", RadioButton).value = True
        await _settle(pilot)
        await pilot.press("enter")
        await _settle(pilot)

        quick = screen._view.filters[0]
        assert quick.mode.operator is FilterOp.EQ
        assert _grid(app).row_count == 1


async def test_quick_filter_without_a_column_stays_open(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """An empty column name cannot be a predicate; the dialog refuses to close."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        await _open(app, pilot)

        await pilot.press("f")
        await _settle(pilot)
        dialog = active_screen(app, QuickFilterScreen)
        dialog.query_one("#filter-column", Input).value = "   "
        await _settle(pilot)
        await pilot.press("enter")
        await _settle(pilot)

        assert isinstance(app.screen, QuickFilterScreen)


async def test_quick_filter_cancel_leaves_the_view_alone(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """``escape`` returns ``None`` and the callback treats that as "no change"."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        screen = await _open(app, pilot)

        await pilot.press("f")
        await _settle(pilot)
        active_screen(app, QuickFilterScreen).query_one("#filter-term", Input).value = "ZZZ"
        await pilot.press("escape")
        await _settle(pilot)

        assert isinstance(app.screen, TableEditorScreen)
        assert screen._view.filters == ()
        assert _grid(app).row_count == 5


# -- column picker ----------------------------------------------------------


async def test_column_picker_hides_a_column_without_touching_the_data(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """Hiding is a view change: the column leaves the grid, nothing is staged (FR-3.3)."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        screen = await _open(app, pilot)

        await pilot.press("c")
        await _settle(pilot)
        dialog = active_screen(app, ColumnPickerScreen)
        assert dialog.query_one("#col-NameUpper", Checkbox).value is True
        dialog.query_one("#col-NameUpper", Checkbox).value = False
        await _settle(pilot)
        await pilot.press("enter")
        await _settle(pilot)

        assert isinstance(app.screen, TableEditorScreen)
        assert screen._view.hidden == frozenset({"NameUpper"})
        labels = [str(column.label) for column in _grid(app).columns.values()]
        assert not any("NameUpper" in label for label in labels)
        assert any("Name" in label for label in labels)
        assert screen.changes is not None
        assert screen.changes.counts[ChangeKind.UPDATE] == 0


async def test_column_picker_filter_narrows_the_list_locally(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """Typing in the picker hides non-matching checkboxes — metadata already in memory."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        await _open(app, pilot)

        await pilot.press("c")
        await _settle(pilot)
        dialog = active_screen(app, ColumnPickerScreen)
        dialog.query_one("#columns-filter", Input).value = "pop"
        await _settle(pilot)

        assert dialog.query_one("#col-Population", Checkbox).display is True
        assert dialog.query_one("#col-Name", Checkbox).display is False

        await pilot.press("escape")
        await _settle(pilot)
        assert isinstance(app.screen, TableEditorScreen)


async def test_column_picker_refuses_to_hide_every_column(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """A grid with no columns shows nothing, so the last checkbox cannot be cleared."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        screen = await _open(app, pilot)

        await pilot.press("c")
        await _settle(pilot)
        dialog = active_screen(app, ColumnPickerScreen)
        for column in screen._table.columns if screen._table else ():
            dialog.query_one(f"#col-{column.name}", Checkbox).value = False
        await _settle(pilot)
        # Enter is pressed while the filter box has the focus: that press is the one the
        # footer promises, and the guard must answer it, not swallow it.
        await pilot.press("enter")
        await _settle(pilot)

        assert isinstance(app.screen, ColumnPickerScreen)
        assert screen._view.hidden == frozenset()


# -- foreign-key lookup -----------------------------------------------------


async def test_lookup_picker_searches_and_stages_the_chosen_key(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """A foreign-key cell offers the referenced rows and stages the picked key (FR-4.4)."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        screen = await _open(app, pilot, "Order")

        await pilot.press("right")  # Id (identity) -> CountryCode (the foreign key)
        await pilot.press("enter")
        await _settle_workers(pilot)
        dialog = active_screen(app, LookupPickerScreen)
        grid = dialog.query_one("#lookup-grid", DataTable)
        assert grid.row_count == 5  # every Country

        dialog.query_one("#lookup-search", Input).value = "Fra"
        await _settle_workers(pilot)
        assert grid.row_count == 1
        assert "France" in str(grid.get_row_at(0))

        await pilot.press("enter")
        await _settle(pilot)

        assert isinstance(app.screen, TableEditorScreen)
        assert screen.changes is not None
        assert screen.changes.counts[ChangeKind.UPDATE] == 1
        assert "1 update" in _pending(app)


async def test_lookup_picker_cancel_stages_nothing(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """``escape`` in the picker leaves the buffer untouched."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        screen = await _open(app, pilot, "Order")

        await pilot.press("right")
        await pilot.press("enter")
        await _settle_workers(pilot)
        await pilot.press("escape")
        await _settle(pilot)

        assert isinstance(app.screen, TableEditorScreen)
        assert screen.changes is not None
        assert screen.changes.counts[ChangeKind.UPDATE] == 0
