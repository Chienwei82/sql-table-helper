"""The staged-changes review dialog (ctrl+r) and mouse-drag selection (roadmap E).

Both features share one property worth testing: they are *the same selection/staging
state* the keyboard and the Apply path use, entered through a different input. The
tests drive the real handlers with real event objects — no pixel math is duplicated
anywhere, the grid's own ``hover_coordinate`` is the mapping.
"""

from typing import TYPE_CHECKING

from textual.coordinate import Coordinate
from textual.events import MouseDown, MouseMove, MouseUp
from textual.widgets import DataTable

from mssql_manager_tui.domain import ChangeKind
from mssql_manager_tui.tui.screens import StagedChangesScreen, TableEditorScreen
from tests.tui.test_table_editing import _open, _settle, _stage_name

if TYPE_CHECKING:
    from tests.tui.conftest import AppFactory, ProfileStore


def _mouse(button: int = 1) -> MouseDown:
    return MouseDown(
        widget=None,
        x=0,
        y=0,
        delta_x=0,
        delta_y=0,
        button=button,
        shift=False,
        meta=False,
        ctrl=False,
    )


async def test_review_lists_what_apply_will_run(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """FR-7.2: ctrl+r lists the staged UPDATE with its row and columns, escape closes."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        screen = await _open(app, pilot)
        await _stage_name(app, pilot, "Xed")

        await pilot.press("ctrl+r")
        await _settle(pilot)
        review = app.screen
        assert isinstance(review, StagedChangesScreen)
        table = review.query_one("#staged-table", DataTable)
        assert table.row_count == 1
        title = str(review.query_one("#staged-title").render())
        assert title == "Staged changes — 1 change (1 update, 0 inserts, 0 deletes)"
        # The row line names the kind and the columns Apply will write.
        row = table.get_row_at(0)
        assert row[1] == "UPDATE"
        assert "Name" in str(row[2])

        await pilot.press("escape")
        await _settle(pilot)
        assert isinstance(app.screen, TableEditorScreen)
        assert screen.changes is not None
        assert screen.changes.counts[ChangeKind.UPDATE] == 1


async def test_review_of_an_empty_buffer_says_so(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """Nothing staged → a status message, not an empty dialog."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        await _open(app, pilot)
        await pilot.press("ctrl+r")
        await _settle(pilot)
        assert not isinstance(app.screen, StagedChangesScreen)
        assert "nothing staged" in str(app.screen.query_one("#status-message").render())


async def test_mouse_drag_creates_the_same_selection_as_shift_arrows(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """A drag sets anchor + cursor: the one selection model copy/paste already read."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        screen = await _open(app, pilot)
        grid = screen.grid
        assert grid.is_valid_coordinate(Coordinate(0, 1))
        assert grid.is_valid_coordinate(Coordinate(2, 1))

        # Press on (0, 1), drag to (2, 1), release — real event objects, real handlers.
        grid.hover_coordinate = Coordinate(0, 1)
        screen.on_mouse_down(_mouse())
        assert screen._selection_anchor == Coordinate(0, 1)
        assert screen._dragging_selection is True

        grid.hover_coordinate = Coordinate(2, 1)
        screen.on_mouse_move(
            MouseMove(
                widget=None,
                x=0,
                y=0,
                delta_x=0,
                delta_y=2,
                button=1,
                shift=False,
                meta=False,
                ctrl=False,
            )
        )
        screen.on_mouse_up(
            MouseUp(
                widget=None,
                x=0,
                y=0,
                delta_x=0,
                delta_y=2,
                button=1,
                shift=False,
                meta=False,
                ctrl=False,
            )
        )
        assert screen._dragging_selection is False
        # The anchor survived the release (like shift+arrow), and the rectangle is
        # exactly what a shift+down x2 would have produced.
        assert screen.selection() == (0, 1, 2, 1)
