"""Base screen: header, status line, key hints, and the async-work contract.

Every screen composes the same three chrome widgets and inherits the same rules for
talking to the database:

* **Workers, never the event loop (FR-10).** :meth:`AppScreen.run_task` schedules a
  coroutine as a Textual worker, shows the status-line spinner immediately, and turns
  any exception into an error toast. The UI keeps repainting while a query runs.
* **Four explicit states (DESIGN §9.3).** ``loading`` / ``ready`` / ``error`` /
  ``disconnected`` — the status line and header classes are updated together so the
  two can never disagree.
* **Generation guard.** Each screen bumps :attr:`AppScreen.generation` when its
  subject changes; a worker result whose generation is stale is dropped instead of
  flashing the wrong table (FR-3.9).
"""

import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar, cast

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen, Screen
from textual.widget import Widget
from textual.widgets import Footer

from ...services.connection import ConnectionService
from ..commands import ScreenCommand
from ..widgets import AppHeader, KeyHint, KeyHints, StatusLine

if TYPE_CHECKING:  # pragma: no cover - import cycle broken at runtime
    from ..app import AppServices, MssqlManagerApp

__all__ = ["AppScreen", "ModalScreenBase", "WorkResult", "app_services", "owning_app"]

T = TypeVar("T")

#: Worker failures land here as well as on screen (DESIGN §12): the toast vanishes
#: with the session, the log line does not. The message is the sanitized exception
#: text — the same one the user sees (S-sec-4) — plus the traceback at DEBUG level
#: for field diagnosis.
logger = logging.getLogger(f"{__package__}.screen")

#: Result type of a modal screen (what ``dismiss`` hands back).
ModalResult = TypeVar("ModalResult")


def app_services(node: Widget) -> AppServices:
    """The service bundle of the app owning ``node``.

    Modal screens do not inherit :class:`AppScreen`, so they call this instead of
    duplicating the lookup. The cast documents the one dynamic step: the services
    hang off our own :class:`~tui.app.MssqlManagerApp`.
    """
    return cast("MssqlManagerApp", node.app).services


def owning_app(node: Widget) -> MssqlManagerApp:
    """The :class:`~tui.app.MssqlManagerApp` owning ``node``.

    Screens need the app's own extras (settings, the clipboard chain), which ``Screen.app``
    is typed as the base ``App``; this one cast documents the expectation instead of
    scattering ``# type: ignore`` comments.
    """
    return cast("MssqlManagerApp", node.app)


#: Signature of the callback a worker hands its result to.
WorkResult = Callable[[T], None]


class AppScreen(Screen[None]):
    """Screen with the standard header/status/hints chrome and worker plumbing."""

    #: Worker group name; workers with the same group are exclusive per screen.
    WORKER_GROUP: ClassVar[str] = "db"

    #: Actions a screen keeps out of the footer (``show=False``) but still wants the
    #: command palette to offer. The footer is a curation — a screen that lists thirty
    #: keys teaches none of them — but hiding an action from the footer must never make
    #: it unreachable, so anything listed here is enumerated by ``ctrl+p``. Screens add
    #: their occasional/advanced actions here and keep the common CRUD keys visible.
    PALETTE_ACTIONS: ClassVar[frozenset[str]] = frozenset()

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self._generation = 0

    # -- stale-result guard --------------------------------------------------

    @property
    def generation(self) -> int:
        """Bumped whenever the subject of in-flight workers changes."""
        return self._generation

    def bump_generation(self) -> int:
        """Invalidate in-flight worker results and return the new generation."""
        self._generation += 1
        return self._generation

    def compose_chrome(self, title: str, *body: Widget, footer: bool = True) -> ComposeResult:
        """Compose the standard chrome around a screen body.

        Args:
            title: Screen title shown in the app header.
            body: The screen-specific widgets.
            footer: Whether to add Textual's own key-hint footer below ours.
        """
        yield AppHeader()
        with Vertical(id="screen-body"):
            yield from body
        yield StatusLine()
        yield KeyHints()
        if footer:
            yield Footer()

    # -- chrome --------------------------------------------------------------

    @property
    def status(self) -> StatusLine:
        """The screen's status line (spinner + last message)."""
        return self.query_one(StatusLine)

    @property
    def hints(self) -> KeyHints:
        """The screen's context-sensitive key hints."""
        return self.query_one(KeyHints)

    @property
    def header(self) -> AppHeader:
        """The screen's app header."""
        return self.query_one(AppHeader)

    @property
    def services(self) -> AppServices:
        """The session services, read from the owning app."""
        return app_services(self)

    @property
    def connection(self) -> ConnectionService:
        """The app-wide connection service."""
        return self.services.connection

    def set_hints(self, hints: tuple[KeyHint, ...]) -> None:
        """Publish the hints valid for the screen's current state."""
        self.hints.set_hints(hints)

    def refresh_hints(self) -> None:
        """Recompute the key hints for the screen's current state."""
        self.set_hints(self.hints_for())

    def hints_for(self) -> tuple[KeyHint, ...]:
        """Hints for the current state; overridden by the concrete screens."""
        return ()

    def command_actions(self) -> list[ScreenCommand]:
        """Palette entries for this screen, derived from its key bindings.

        Generating them from ``BINDINGS`` means the palette, the footer and the
        keyboard can never disagree about what a screen offers: adding a binding is
        enough to make the action discoverable. A binding hidden from the footer
        (``show=False``) is still enumerated when its action is listed in
        :attr:`PALETTE_ACTIONS`, so curating the footer never strands an action.
        """
        actions: list[ScreenCommand] = []
        seen: set[str] = set()
        for key, binding in self._bindings:
            name = binding.description or binding.action.replace("_", " ")
            palette_only = binding.action in self.PALETTE_ACTIONS
            if binding.action in seen or not (binding.show or palette_only):
                continue
            seen.add(binding.action)
            actions.append(
                ScreenCommand(
                    key=key,
                    name=name,
                    category=type(self).__name__.removesuffix("Screen").lower(),
                    help=binding.tooltip or f"{name} ({key})",
                    callback=self._binding_callback(binding.action),
                )
            )
        return actions

    def _binding_callback(self, action: str) -> Callable[[], None]:
        """Return a synchronous callback that runs ``action`` on this screen.

        ``Screen.run_action`` is a coroutine, but the palette calls plain callbacks, so
        it is scheduled on the message pump (``call_next`` awaits coroutines).
        """

        def run() -> None:
            self.call_next(self.run_action, action)

        return run

    # -- navigation ---------------------------------------------------------

    def push(
        self,
        screen: Screen[Any],
        callback: Callable[[Any], None] | None = None,
    ) -> None:
        """Push a screen on top of this one and optionally take its result.

        Wraps ``App.push_screen`` so screens never reach for the global app object
        to navigate, and so every push goes through one place.
        """
        if callback is None:
            self.app.push_screen(screen)
        else:
            self.app.push_screen(screen, callback)

    def pop(self) -> None:
        """Return to the previous screen."""
        self.app.pop_screen()

    # -- error reporting ----------------------------------------------------

    def report_error(self, message: str, *, title: str = "Error") -> None:
        """Show an error in the status line *and* as a dismissible toast (DESIGN §12)."""
        self.status.show_message(message, level="error")
        self.notify(message, title=title, severity="error", timeout=8)

    def report_warning(self, message: str, *, title: str = "Warning") -> None:
        """Show a warning in the status line and as a toast."""
        self.status.show_message(message, level="warning")
        self.notify(message, title=title, severity="warning", timeout=6)

    def report_info(self, message: str, *, title: str = "") -> None:
        """Show a neutral message in the status line and as a toast."""
        self.status.show_message(message)
        self.notify(message, title=title, severity="information", timeout=4)

    # -- async work ---------------------------------------------------------

    def run_task(
        self,
        work: Callable[[], Awaitable[T]],
        *,
        busy_message: str,
        on_result: Callable[[T], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
        group: str | None = None,
    ) -> None:
        """Run a coroutine in a Textual worker with loading + error handling.

        The spinner appears before the first ``await`` inside the worker, so the user
        sees progress immediately (NFR-2: within 100 ms). Failures go to
        :meth:`report_error` unless the caller handles them itself.
        """
        generation = self._generation

        async def runner() -> None:
            self.status.show_busy(busy_message)
            try:
                result = await work()
            except Exception as exc:  # user-facing error, never a crash (DESIGN §12)
                if generation != self._generation:
                    return  # stale: a newer operation owns the UI now
                logger.warning("worker '%s' failed: %s: %s", busy_message, type(exc).__name__, exc)
                logger.debug("worker '%s' traceback", busy_message, exc_info=exc)
                if on_error is not None:
                    on_error(exc)
                else:
                    self.report_error(str(exc))
            else:
                if generation == self._generation and on_result is not None:
                    on_result(result)

        self.run_worker(runner(), name=busy_message, group=group or self.WORKER_GROUP)

    def on_unmount(self) -> None:
        """Drop every worker this screen started so nothing writes to a dead UI."""
        for worker in list(self.workers):
            worker.cancel()

    def set_header(self, title: str) -> None:
        """Set the header title, keeping the connection summary in sync."""
        self.header.show_connection(title, self.connection.state, self._session_detail())
        self._sync_badge()

    def _sync_badge(self) -> None:
        """Show the environment pill for the live session, hidden when disconnected.

        The badge is driven by the *session*, not by the screen: "PROD" has to be true
        everywhere at once, and a screen that forgot to show it would be the one place
        the user assumed they were safe.

        The environment itself comes from :class:`SafetyPolicy` rather than from the
        session object, because the policy is what actually gates the writes. A badge
        that could read ``DEV`` while the typed-confirmation rule fired as ``PROD``
        would be worse than no badge at all — it would be confidently wrong.
        """
        safety = self.services.safety
        environment = safety.environment if self.connection.session is not None else None
        self.header.show_environment(environment, read_only=safety.read_only)

    def refresh_header(self) -> None:
        """Re-render the header and hints from the current service state."""
        self.set_header(self._screen_title())

    def _session_detail(self) -> str:
        session = self.connection.session
        return session.label if session else ""

    def _screen_title(self) -> str:
        """Header title for this screen; overridden by the concrete screens."""
        return type(self).__name__


#: Shared chrome for simple centred modals (align, box, spinner-free worker wrapper).
#:
#: Textual collects ``DEFAULT_CSS`` from every base in the MRO, so a concrete
#: :class:`ModalScreenBase` subclass only declares its own box id and sizing; the
#: ``align: center middle`` rule lives here once. ``SCOPED_CSS`` stays ``True`` (the
#: Textual default): each class's ``DEFAULT_CSS`` is fetched with its own scope, so
#: the base rule applies to the base's own node type and the subclass rule to the
#: subclass node — both rules end up in the stylesheet either way.
_MODAL_BASE_CSS = """
ModalScreenBase {
    align: center middle;
}
"""


class ModalScreenBase(ModalScreen[ModalResult]):
    """Modal base: shared alignment and a generation-less worker helper.

    ``AppScreen.run_task`` keeps a generation counter for screens with a
    swappable subject; these modals have none, so :meth:`run_modal_task` is the
    same contract (busy message first, errors to a callback or a toast) without
    inventing generations that can never go stale.
    """

    DEFAULT_CSS = _MODAL_BASE_CSS

    def run_modal_task(
        self,
        work: Callable[[], Awaitable[T]],
        *,
        busy_message: str = "",
        on_result: Callable[[T], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
        group: str = "modal",
        name: str = "",
    ) -> None:
        """Run ``work`` in a worker, turning exceptions into a toast or callback.

        Args:
            work: Zero-argument coroutine factory, awaited inside the worker.
            busy_message: Shown via :meth:`notify` while the worker runs (modals
                have no status line to spin, so the toast is the progress signal).
            on_result: Called with the result on success.
            on_error: Called with the exception on failure; ``None`` shows a toast.
            group: Worker group, so overlapping workers can be cancelled together.
            name: Worker name; defaults to ``busy_message``.
        """

        async def runner() -> None:
            if busy_message:
                self.notify(busy_message, title="Working", timeout=10)
            try:
                result = await work()
            except Exception as exc:  # user-facing error, never a crash (DESIGN §12)
                if on_error is not None:
                    on_error(exc)
                else:
                    self.notify(str(exc), title="Error", severity="error", timeout=6)
            else:
                if on_result is not None:
                    on_result(result)

        self.run_worker(runner(), name=name or busy_message or "modal-task", group=group)
