"""The app-level exit guards: quitting or leaving with work staged (DESIGN §9.2).

``escape`` asks before leaving a dirty table, but ``ctrl+q`` and "Connections"
(``ctrl+h``, palette) live on the app and used to discard the staging buffer without
a question — the one data-loss hole left in a tool whose promise is that staged work
cannot vanish. These tests drive the guards key by key through the Pilot.
"""

from textual.app import App
from textual.pilot import Pilot
from textual.widgets import Input, Static

from mssql_manager_tui.domain.catalog import TableSummary
from mssql_manager_tui.services.connection import ConnectionState
from mssql_manager_tui.storage import ProfileStore
from mssql_manager_tui.tui.screens import (
    CellEditorScreen,
    ConfirmScreen,
    ConnectionsScreen,
    TableEditorScreen,
)
from tests.tui.conftest import SAMPLE_TABLES, AppFactory, active_screen

SETTLE = 6


async def _settle(pilot: Pilot[None]) -> None:
    for _ in range(3):
        await pilot.pause()


async def _open(app: App[None], pilot: Pilot[None], name: str = "Country") -> TableEditorScreen:
    """Connect, push the editor for ``name`` and let the workers finish."""
    await app.connection.connect(app.connection.get_profile("catalog"))  # type: ignore[attr-defined]
    summary: TableSummary = {table.name: table.summary for table in SAMPLE_TABLES}[name]
    app.push_screen(TableEditorScreen(summary))
    for _ in range(SETTLE):
        await pilot.pause()
    return active_screen(app, TableEditorScreen)


async def _stage_one_update(app: App[None], pilot: Pilot[None]) -> None:
    """Stage a single ``Name`` edit, so the editor holds unsaved work."""
    await pilot.press("right")
    await pilot.press("enter")
    await _settle(pilot)
    editor = app.screen
    assert isinstance(editor, CellEditorScreen)
    editor.query_one("#cell-editor-input", Input).value = "Xed"
    await _settle(pilot)
    await pilot.press("enter")
    await _settle(pilot)


def _confirm_screens(app: App[None]) -> list[ConfirmScreen]:
    """The confirmation dialogs anywhere in the screen stack."""
    return [screen for screen in app.screen_stack if isinstance(screen, ConfirmScreen)]


def _confirm_message(app: App[None]) -> str:
    """The message of the topmost confirmation dialog, as the user reads it."""
    dialogs = _confirm_screens(app)
    assert dialogs, "expected a confirmation dialog on the stack"
    return str(dialogs[-1].query_one("#confirm-message", Static).render())


async def test_quit_with_staged_work_asks_first(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """``ctrl+q`` must not discard staged edits: it asks, and cancelling loses nothing."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        screen = await _open(app, pilot)
        await _stage_one_update(app, pilot)
        assert screen.changes is not None and not screen.changes.is_empty

        await pilot.press("ctrl+q")
        await _settle(pilot)

        assert len(_confirm_screens(app)) == 1
        assert "1 update" in _confirm_message(app)
        assert "Quit anyway" in _confirm_message(app)
        # Refusing means nothing happened: the connection lives, the work stays.
        assert app.connection.state is ConnectionState.CONNECTED

        # Pressing ctrl+q again while the dialog is open must not stack a second one.
        await pilot.press("ctrl+q")
        await _settle(pilot)
        assert len(_confirm_screens(app)) == 1

        await pilot.press("n")
        await _settle(pilot)
        assert not _confirm_screens(app)
        assert app.screen is screen
        assert screen.changes is not None and not screen.changes.is_empty


async def test_quit_confirmed_after_the_guard_closes_the_connection(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """Answering ``y`` quits for real: the driver handle is closed before the app ends."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        await _open(app, pilot)
        await _stage_one_update(app, pilot)

        await pilot.press("ctrl+q")
        await _settle(pilot)
        assert len(_confirm_screens(app)) == 1

        await pilot.press("y")
        for _ in range(SETTLE):
            await pilot.pause()

        assert app.connection.state is ConnectionState.DISCONNECTED
        assert app.connection.session is None


async def test_quit_with_nothing_staged_leaves_without_asking(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """A clean editor quits directly: the guard exists to protect staged work only."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        await _open(app, pilot)

        await pilot.press("ctrl+q")
        await _settle(pilot)

        assert not _confirm_screens(app)
        assert app.connection.state is ConnectionState.DISCONNECTED


async def test_go_home_with_staged_work_asks_and_cancel_keeps_the_editor(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """The palette's "Connections" route pops every screen, so it needs the same guard."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        screen = await _open(app, pilot)
        await _stage_one_update(app, pilot)

        await pilot.press("ctrl+h")
        await _settle(pilot)
        assert len(_confirm_screens(app)) == 1
        assert "1 update" in _confirm_message(app)

        await pilot.press("n")
        await _settle(pilot)
        assert not _confirm_screens(app)
        assert app.screen is screen

        # Confirmed on the second ask: the stack unwinds to the connections list.
        await pilot.press("ctrl+h")
        await _settle(pilot)
        assert len(_confirm_screens(app)) == 1
        await pilot.press("y")
        await _settle(pilot)
        # Regression: go_home used to pop *past* the connections list onto Textual's
        # empty `_default` base screen — "back to the connection list" showed nothing.
        assert isinstance(app.screen, ConnectionsScreen)
        assert all(not isinstance(screen, TableEditorScreen) for screen in app.screen_stack)


async def test_escape_from_a_dirty_editor_asks_before_leaving(
    app_factory: AppFactory, seeded_profiles: ProfileStore
) -> None:
    """The screen-level guard (``escape``), pinned beside the app-level ones: all three
    are the same promise — leaving is always allowed, never silent."""
    app = app_factory(profiles=seeded_profiles)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        screen = await _open(app, pilot)
        await _stage_one_update(app, pilot)

        await pilot.press("escape")
        await _settle(pilot)
        assert len(_confirm_screens(app)) == 1

        await pilot.press("n")
        await _settle(pilot)
        assert not _confirm_screens(app)
        assert app.screen is screen
