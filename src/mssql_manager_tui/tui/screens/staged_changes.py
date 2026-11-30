"""Staged-changes review dialog (FR-7.2): what Apply will run, before it runs.

The dialog is a *renderer* of :class:`~services.changes.StagedChangeSummary` — a pure
value the services layer produced — so the list can never disagree with what Apply
would execute. It writes nothing and stages nothing; ``escape`` closes it.
"""

from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

from ...services.changes import StagedChangeSummary

__all__ = ["StagedChangesScreen"]


def _count(count: int, noun: str) -> str:
    """``1 update`` / ``3 updates`` — a title that reads like a sentence, not a form."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


class StagedChangesScreen(ModalScreen[None]):
    """One row per staged change: kind, row identity and the columns it writes."""

    CSS = """
    StagedChangesScreen {
        align: center middle;
    }
    #staged-box {
        width: 90;
        max-width: 96%;
        height: 80%;
        max-height: 90%;
        padding: 0 1;
        background: $surface;
        border: round $primary;
    }
    #staged-title {
        height: 1;
        margin-bottom: 1;
    }
    #staged-table {
        height: 1fr;
    }
    #staged-hint {
        height: auto;
        color: $text-muted;
    }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "close", "Close", show=True),
    ]

    def __init__(self, summary: StagedChangeSummary) -> None:
        super().__init__()
        self._summary = summary

    def compose(self) -> ComposeResult:
        summary = self._summary
        title = (
            f"Staged changes — {_count(summary.total, 'change')} "
            f"({_count(summary.updates, 'update')}, {_count(summary.inserts, 'insert')}, "
            f"{_count(summary.deletes, 'delete')})"
        )
        with Vertical(id="staged-box"):
            yield Static(title, id="staged-title")
            yield DataTable(id="staged-table", zebra_stripes=True, cursor_type="row")
            yield Static(
                "Nothing is written until you apply. [b]escape[/b] closes.", id="staged-hint"
            )

    def on_mount(self) -> None:
        table = self.query_one("#staged-table", DataTable)
        table.add_columns("#", "Kind", "Row / columns")
        for index, line in enumerate(self._summary.lines, start=1):
            kind, _, rest = line.partition(" ")
            table.add_row(str(index), kind, rest)
        table.focus()

    def action_close(self) -> None:
        self.dismiss(None)
