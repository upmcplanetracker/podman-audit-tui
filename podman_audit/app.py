"""The terminal app: one page per script.

The app never interprets what a script prints. It builds the command line from the checkboxes
(``tools.py``), runs the script and shows, copies or saves its output.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import os
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from types import FrameType
from typing import ClassVar

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult, SuspendNotSupported
from textual.binding import Binding, BindingType
from textual.containers import Container, Horizontal, ScrollableContainer, Vertical, VerticalScroll
from textual.content import Content
from textual.css.query import NoMatches
from textual.dom import DOMNode
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Checkbox,
    Collapsible,
    Input,
    Label,
    Select,
    SelectionList,
    Static,
    TabbedContent,
    TabPane,
)
from textual.widgets.selection_list import Selection

from podman_audit import GITHUB_URL, __version__, clipboard, podman, report, update
from podman_audit.privileges import Identity
from podman_audit.progress import Progress, clock
from podman_audit.screens import InstructionsScreen, UpdateScreen
from podman_audit.tools import (
    BY_KEY,
    TOOLS,
    Flag,
    Tool,
    UsageError,
    Value,
    build_args,
    command_line,
    exit_text,
    expand,
)
from podman_audit.widgets import Box, Key, KeyBar, PickList, WebLink

REDRAW = 0.2  # seconds between updates of the output while a script runs
TICK = 0.5  # seconds between updates of the clock
TOAST = 3  # seconds that short answers stay

# Keys that act on the current page, and so do nothing while a window covers it
RUN_KEYS = {
    "run": ("r", "r", "Run"),
    "stop": ("x", "x", "Stop"),
    "copy_all": ("c", "c", "Copy all"),
    "save": ("s", "s", "Save"),
    "plain_view": ("p", "p", "Plain view"),
}
APP_KEYS = {
    "options": ("o", "o", "Options"),
    "refresh": ("f5", "F5", "Refresh"),
    "update": ("u", "u", "Update"),
    "instructions": ("question_mark", "?", "Instructions"),
}
PAGE_ACTIONS = {*RUN_KEYS, *APP_KEYS, "page"}


@dataclass(frozen=True)
class Settings:
    """What survives a restart as root or back. Shared by all pages."""

    page: str = TOOLS[0].key
    folder: str = ""
    computer: bool = False  # computer name in file names
    autosave: bool = False
    check: bool = True  # look for a newer release at the start

    def as_args(self) -> list[str]:
        """The same settings as command-line options."""
        args = ["--page", self.page, "--save-dir", self.folder]
        if self.computer:
            args.append("--hostname")
        if self.autosave:
            args.append("--autosave")
        if not self.check:
            args.append("--no-update-check")
        return args


@dataclass(frozen=True)
class Restart:
    """Result of the app: start again, with other rights or after an update."""

    settings: Settings
    root: bool | None = None  # None: as the same user


def computer_name() -> str:
    """This computer's name, without a domain."""
    return platform.node().split(".")[0]


@contextlib.contextmanager
def on_interrupt(handler: Callable[[int, FrameType | None], object]) -> Iterator[None]:
    """Handle Ctrl+C with ``handler`` while the app is suspended.

    Otherwise asyncio would take it as a request to end the app.
    """
    before = signal.signal(signal.SIGINT, handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


def install(release: update.Release, plan: update.Plan) -> bool:
    """Carry out a plan, showing what happens. True if all of it worked."""
    if plan.folder:
        print(f"\nReplacing podman-audit in {plan.folder} by {release.name}")
        try:
            update.replace_files(release, plan.folder)
        except update.UpdateError as error:
            print(f"Error: {error}")
            return False
        print(f"The version before is in {plan.folder / update.PREVIOUS}")
        return True
    for command in plan.commands:
        print(f"\n$ {shlex.join(command)}\n", flush=True)
        try:
            if subprocess.run(command, check=False).returncode != 0:
                return False
        except OSError as error:
            print(f"Error: cannot run {command[0]}: {error}")
            return False
    return True


class ToolPage(Container):
    """Everything for one script: containers, options, saving and output."""

    class Changed(Message):
        """A run started or ended, so other keys make sense now."""

    def __init__(self, tool: Tool, settings: Settings) -> None:
        super().__init__(id=f"page-{tool.key}")
        self.tool = tool
        self.settings = settings
        self.result: report.Run | None = None
        self.process: asyncio.subprocess.Process | None = None
        self.progress: Progress | None = None  # of the current run
        self.stopping = False
        self._version = ""
        self._raw = ""

    # ── Layout ──────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        """Lay out the page."""
        with VerticalScroll(classes="settings", can_focus=False):
            with Horizontal(classes="row about"):
                yield Static(self.tool.summary)
                yield Button("Instructions", id="instructions", compact=True)
            with Collapsible(title="Containers", id="containers"):
                with Horizontal(classes="row"):
                    yield Button("All", id="all", compact=True)
                    yield Button("None", id="none", compact=True)
                    yield Button("Refresh", id="refresh", compact=True)
                yield PickList(id="pick", compact=True)
                yield Static(self.tool.all_note, classes="note")
            with (
                Collapsible(title="Options", collapsed=False, id="options"),
                Container(id="flags"),
            ):
                for flag in self.tool.flags:
                    yield from self._compose_flag(flag)
            with Collapsible(title="Save to file", id="saving"):
                with Horizontal(classes="field"):
                    yield Label("Folder")
                    yield Input(self.settings.folder, id="folder", compact=True)
                with Horizontal(classes="field"):
                    yield Label("File name")
                    yield Input(self.tool.script, id="name", compact=True)
                yield Box(
                    f"computer name in the file name ({computer_name()})",
                    self.settings.computer,
                    id="computer",
                    compact=True,
                )
                yield Box(
                    "save every run by itself", self.settings.autosave, id="autosave", compact=True
                )
                yield Static("", id="preview", classes="note", markup=False)
        with Vertical(classes="results"):
            with Horizontal(classes="row actions"):
                yield Button("Run", id="run", variant="success", compact=True)
                yield Button("Stop", id="stop", variant="error", compact=True)
                yield Button("Copy all", id="copy_all", compact=True)
                yield Button("Save", id="save", compact=True)
                yield Button("Plain view", id="plain_view", compact=True)
                yield Static("", id="status", markup=False)
            yield Static("", id="progress", markup=False)
            yield Static("", id="command", markup=False)
            with ScrollableContainer(id="output"):
                yield Static("", id="text", markup=False, classes="wrap" if self.tool.wrap else "")

    def _compose_flag(self, flag: Flag) -> Iterator[Checkbox | Horizontal]:
        text = Content.assemble((flag.label, "bold"), f"  {flag.help}")
        box = Box(text, flag.ticked, id=f"flag-{flag.key}", compact=True)
        if flag.value is Value.NONE:
            yield box
        elif flag.value is Value.NETWORK:
            picker = Select[str]([], prompt="network", id=f"value-{flag.key}", compact=True)
            yield Horizontal(box, picker, classes="valued")
        else:
            field = Input(placeholder=flag.placeholder, id=f"value-{flag.key}", compact=True)
            yield Horizontal(box, field, classes="valued")

    def on_mount(self) -> None:
        """Show the command and file name for the initial state."""
        self.refresh_labels()

    # ── State of the widgets ────────────────────────────────

    @property
    def running(self) -> bool:
        """True while the script runs."""
        return self.progress is not None

    def chosen(self) -> list[str] | None:
        """Names of the ticked containers; None if all are ticked (or there are none)."""
        pick = self.query_one("#pick", SelectionList)
        if len(pick.selected) == pick.option_count:
            return None
        return sorted(pick.selected)

    def ticked(self) -> dict[str, str]:
        """Keys of the ticked flags with their values."""
        ticked = {}
        for flag in self.tool.flags:
            if not self.query_one(f"#flag-{flag.key}", Checkbox).value:
                continue
            value = ""
            if flag.value is Value.NETWORK:
                network = self.query_one(f"#value-{flag.key}", Select).value
                value = network if isinstance(network, str) else ""
            elif flag.value is not Value.NONE:
                value = self.query_one(f"#value-{flag.key}", Input).value
            ticked[flag.key] = value
        return ticked

    def arguments(self) -> list[str]:
        """The script's arguments. Raises UsageError if something is missing."""
        home = self.identity.person.home
        return build_args(self.tool, self.ticked(), self.chosen(), home)

    @property
    def identity(self) -> Identity:
        """Who runs the app."""
        assert isinstance(self.app, PodmanAuditApp)  # noqa: S101 - for the type checker
        return self.app.identity

    @property
    def computer(self) -> str:
        """Computer name for file names, or nothing if it was not asked for."""
        return computer_name() if self.query_one("#computer", Checkbox).value else ""

    def refresh_labels(self) -> None:
        """Update everything that is derived from the other widgets."""
        pick = self.query_one("#pick", SelectionList)
        total, count = pick.option_count, len(pick.selected)
        which = "all" if count == total else "none of" if count == 0 else f"{count} of"
        self.query_one("#containers", Collapsible).title = f"Containers: {which} {total}"
        try:
            command = f"$ {command_line(self.tool, self.arguments(), self.identity.root)}"
        except UsageError as error:
            command = f"({error})"
        self.query_one("#command", Static).update(command)
        name = report.file_name(
            self.query_one("#name", Input).value,
            self.result.started if self.result else None,
            self.computer,
        )
        self.query_one("#preview", Static).update(f"File: {self.folder / name}")

    @property
    def folder(self) -> Path:
        """Where reports are saved."""
        typed = self.query_one("#folder", Input).value.strip()
        home = self.identity.person.home
        return Path(expand(typed, home)) if typed else home

    def show_snapshot(self, snapshot: podman.Snapshot) -> None:
        """Fill the pickers, keeping what was ticked before."""
        self._version = snapshot.version
        pick = self.query_one("#pick", SelectionList)
        names = {pick.get_option_at_index(i).value for i in range(pick.option_count)}
        everything = len(pick.selected) == pick.option_count
        ticked = set(pick.selected)
        shown = [
            container
            for container in snapshot.containers
            if (container.running or not self.tool.running_only)
            and (self.tool.show_infra or not container.helper)
        ]
        with self.prevent(SelectionList.SelectedChanged, Select.Changed):
            pick.clear_options()
            pick.add_options(
                Selection(
                    self._describe(container),
                    container.name,
                    everything or container.name in ticked,
                )
                for container in shown
            )
            for flag in self.tool.flags:
                if flag.value is Value.NETWORK:
                    select = self.query_one(f"#value-{flag.key}", Select)
                    before = select.value
                    select.set_options((name, name) for name in snapshot.networks)
                    if before in snapshot.networks:
                        select.value = before
        gone = ticked - {container.name for container in shown}
        if names and gone and not everything:
            self.app.notify(f"No longer there: {', '.join(sorted(gone))}", severity="warning")
        self.refresh_labels()

    def _describe(self, container: podman.Container) -> Content:
        notes = []
        if not container.running:
            notes.append(container.state)
        if container.helper:
            notes.append("holds the pod's address")
        if container.pod:
            notes.append(f"pod {container.pod}")
        if self.tool.key == "ip":
            notes.append(container.networks or "no address of its own on a Podman network")
        if self.tool.key == "users":
            notes.append(container.unit or "no unit")
        return Content.assemble(container.name, (f"  {', '.join(notes)}", "dim"))

    # ── Events ──────────────────────────────────────────────

    @on(Button.Pressed)
    async def button(self, event: Button.Pressed) -> None:
        """Run the action of the button that was pressed."""
        event.stop()
        match event.button.id:
            case "all":
                self.query_one("#pick", SelectionList).select_all()
            case "none":
                self.query_one("#pick", SelectionList).deselect_all()
            case str(action):  # the same as the key with that name
                await self.app.run_action(action)

    @on(SelectionList.SelectedChanged)
    def picked(self) -> None:
        """Containers were ticked or unticked."""
        self.refresh_labels()

    @on(Checkbox.Changed)
    def toggled(self, event: Checkbox.Changed) -> None:
        """A flag or save setting was changed."""
        ident = event.checkbox.id or ""
        for flag in self.tool.flags:
            if ident == f"flag-{flag.key}":
                if event.value:
                    self._tick(flag.excludes, False)
                self._tick(flag.members, event.value)
            elif ident.removeprefix("flag-") in flag.members:
                self._tick([flag.key], all(self._box(key).value for key in flag.members))
        if ident in {"computer", "autosave"}:
            self.post_settings()
        self.refresh_labels()

    def _box(self, key: str) -> Checkbox:
        return self.query_one(f"#flag-{key}", Checkbox)

    def _tick(self, keys: Iterable[str], value: bool) -> None:
        """Set checkboxes that follow another one, without reacting to that in turn."""
        with self.prevent(Checkbox.Changed):
            for key in keys:
                self._box(key).value = value

    @on(Input.Changed)
    @on(Select.Changed)
    def typed(self, event: Input.Changed | Select.Changed) -> None:
        """A value was entered: tick the flag it belongs to."""
        ident = event.control.id or ""
        if ident.startswith("value-"):
            box = self.query_one(f"#flag-{ident.removeprefix('value-')}", Checkbox)
            box.value = isinstance(event.value, str) and bool(event.value.strip())
        elif ident == "folder":
            self.post_settings()
        self.refresh_labels()

    def post_settings(self) -> None:
        """Hand the save settings to the other pages."""
        app = self.app
        if isinstance(app, PodmanAuditApp):
            app.share_settings(self)

    def take_settings(self, folder: str, computer: bool, autosave: bool) -> None:
        """Take over the save settings of another page."""
        with self.prevent(Input.Changed, Checkbox.Changed):
            self.query_one("#folder", Input).value = folder
            self.query_one("#computer", Checkbox).value = computer
            self.query_one("#autosave", Checkbox).value = autosave
        self.refresh_labels()

    # ── Running ─────────────────────────────────────────────

    def start(self) -> None:
        """Run the script with the current settings."""
        try:
            args = self.arguments()
        except UsageError as error:
            self.app.notify(str(error), severity="error")
            return
        self.progress = Progress(time.monotonic())
        self.stopping = False
        self.result = None
        self.run_worker(self._run(args), exclusive=True)

    async def _run(self, args: Sequence[str]) -> None:
        self._raw = ""
        started = datetime.now().astimezone()
        begin = time.monotonic()
        output = self.query_one("#output", ScrollableContainer)
        code = -1
        handle, name = tempfile.mkstemp(prefix="podman-audit-")
        os.close(handle)
        steps = Path(name)
        env = {
            **os.environ,
            "COLUMNS": str(max(output.size.width - 4, 40)),
            "PODMAN_AUDIT_PROGRESS": name,
        }
        ticker = self.set_interval(TICK, lambda: self._show_progress(steps))
        self._show_progress(steps)
        self.query_one("#progress").display = True
        self.post_message(self.Changed())
        try:
            # A session of its own: Stop reaches the script and the podman it is waiting for,
            # and Ctrl+C in the terminal does not.
            self.process = await asyncio.create_subprocess_exec(
                "bash",
                str(self.tool.path),
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
                start_new_session=True,
            )
            if self.stopping:  # pressed before there was anything to stop
                self._signal(signal.SIGTERM)
            await self._read(self.process)
            code = await self.process.wait()
        except OSError as error:
            self._raw += f"Cannot run {self.tool.script}: {error}\n"
        finally:
            if self.process and self.process.returncode is None:
                self._signal(signal.SIGTERM)
            self.process = None
            self.progress = None
            ticker.stop()
            steps.unlink(missing_ok=True)
        self.result = report.Run(
            tool=self.tool,
            command=command_line(self.tool, args, self.identity.root),
            started=started,
            seconds=time.monotonic() - begin,
            code=code,
            text=report.clean(self._raw),
            podman=self._version,
        )
        self.query_one("#progress").display = False
        self._draw()
        # In the same queue as the scrolling to the end in _read, so that it comes after it.
        output.call_after_refresh(output.scroll_home, animate=False, immediate=True)
        self._show_result(self.result)
        self.refresh_labels()
        self.post_message(self.Changed())
        if self.query_one("#autosave", Checkbox).value and not self.stopping:
            self.save()

    async def _read(self, process: asyncio.subprocess.Process) -> None:
        """Collect the output, showing it as it comes."""
        assert process.stdout  # noqa: S101 - for the type checker
        output = self.query_one("#output", ScrollableContainer)
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        due = 0.0
        while chunk := await process.stdout.read(65536):
            self._raw += decoder.decode(chunk)
            now = time.monotonic()
            if now >= due:
                follow = output.is_vertical_scroll_end  # not if someone scrolled up to read
                self._draw()
                if follow:
                    output.scroll_end(animate=False)
                # Long output takes longer to draw: never spend most of the time on that.
                due = time.monotonic() + max(REDRAW, 5 * (time.monotonic() - now))
        self._raw += decoder.decode(b"", final=True)

    def _draw(self) -> None:
        text = Text.from_ansi(report.clean(self._raw))
        self.query_one("#text", Static).update(Content.from_rich_text(text))

    def _show_progress(self, steps: Path) -> None:
        """Update the clock, and how far the script says it is."""
        if not self.progress:
            return
        now = time.monotonic()
        with contextlib.suppress(OSError):
            self.progress.update(steps.read_text("utf-8", "replace"), now)
        doing = "Stopping, cleaning up" if self.stopping else "Running"
        self._show_status(f"{doing} {clock(self.progress.elapsed(now))}")
        line = self.query_one("#progress", Static)
        width = self.query_one("#output").size.width - 2
        line.update(self.progress.render(now, datetime.now(), width))

    def _show_status(self, text: str, style: str = "") -> None:
        status = self.query_one("#status", Static)
        status.update(text)
        status.set_classes(style)

    def _show_result(self, run: report.Run) -> None:
        lines = run.text.count("\n")
        style = "good" if run.code == 0 else "warn" if run.code > 1 else "bad"
        meaning = exit_text(run.tool, run.code)
        if self.stopping:
            meaning = "stopped, output is incomplete"
        took = f"{run.seconds:.1f}s" if run.seconds < 60 else clock(run.seconds)
        self._show_status(f"Exit {run.code}: {meaning} ({lines} lines, {took})", style)

    def _signal(self, number: signal.Signals) -> None:
        if self.process and self.process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self.process.pid, number)

    def stop(self) -> None:
        """Stop the script. It gets time to clean up; a second press kills it."""
        if self.stopping:
            self._signal(signal.SIGKILL)
            return
        self.stopping = True
        self._signal(signal.SIGTERM)
        self.post_message(self.Changed())

    # ── Using the output ────────────────────────────────────

    def copy_all(self) -> None:
        """Copy the whole output, without colors."""
        if self.result:
            self.app.copy_to_clipboard(report.plain(self.result.text))

    def save(self) -> None:
        """Save the output to a file."""
        if not self.result:
            return
        name = report.file_name(
            self.query_one("#name", Input).value, self.result.started, self.computer
        )
        content = report.render(self.result, self.identity, self.computer)
        try:
            path = report.save(self.folder, name, content, self.identity)
        except OSError as error:
            self.app.notify(f"Not saved: {error}", severity="error", timeout=10)
        else:
            self.app.notify(f"Saved: {path}", timeout=10)


class PodmanAuditApp(App[Restart]):
    """All pages, the top bar, and switching between rootless and root."""

    TITLE = "podman-audit"
    CSS_PATH = "app.tcss"
    ENABLE_COMMAND_PALETTE = False
    HORIZONTAL_BREAKPOINTS = [  # noqa: RUF012 - declared by Textual as an instance variable
        (0, "-narrow"),
        (76, "-medium"),
        (100, "-roomy"),
        (150, "-wide"),
    ]
    BINDINGS: ClassVar[list[BindingType]] = [
        *(Binding(key, action, label) for action, (key, _, label) in RUN_KEYS.items()),
        *(Binding(key, action, label) for action, (key, _, label) in APP_KEYS.items()),
        *(
            Binding(str(number), f"page('{tool.key}')", tool.title)
            for number, tool in enumerate(TOOLS, 1)
        ),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, identity: Identity, settings: Settings) -> None:
        super().__init__()
        self.identity = identity
        self.settings = replace(settings, folder=settings.folder or str(identity.person.home))
        self._names: set[str] | None = None  # containers at the last refresh
        self._answered: tuple[str, float] = ("", 0)  # last short answer, and when

    def compose(self) -> ComposeResult:
        """Lay out the top bar and the pages."""
        user = self.identity.user.name
        with Horizontal(id="bar", classes="root" if self.identity.root else ""):
            yield Static(f"podman-audit {__version__}", id="title")
            yield Static(
                f"ROOT on {computer_name()}"
                if self.identity.root
                else f"rootless: {user}@{computer_name()}",
                id="who",
                markup=False,
            )
            yield Static("", id="version", markup=False)
            if not self.identity.root:
                yield Button("Restart as root", id="switch", compact=True)
            elif self.identity.caller:
                yield Button(
                    f"Restart rootless ({self.identity.caller.name})", id="switch", compact=True
                )
            yield WebLink("GitHub ↗", GITHUB_URL, id="github")
        with TabbedContent(initial=f"tab-{self.settings.page}"):
            for tool in TOOLS:
                with TabPane(tool.title, id=f"tab-{tool.key}"):
                    yield ToolPage(tool, self.settings)
        yield KeyBar(
            [Key(*names, action) for action, names in RUN_KEYS.items()],
            [
                *(Key(*names, action) for action, names in APP_KEYS.items()),
                Key("q", "q", "Quit", "quit"),
            ],
        )

    def on_mount(self) -> None:
        """Ask Podman for the containers."""
        self.action_refresh()
        self.page.query_one("#run", Button).focus()
        self.show_state()
        if self.settings.check:
            # A daemon thread, so that a slow network delays neither the start nor quitting.
            threading.Thread(target=self._check_version, daemon=True).start()

    def _check_version(self) -> None:
        """In a thread: look for a newer release. Failing to is nobody's concern at the start."""
        try:
            version = update.newest()
        except update.UpdateError:
            return
        with contextlib.suppress(RuntimeError):  # the app has been closed meanwhile
            self.call_from_thread(self._tell_version, version)

    def _tell_version(self, newest: update.Version) -> None:
        """Say if there is a newer release, and light up the key that installs it."""
        if newest > update.INSTALLED:
            for bar in self.screen_stack[0].query(KeyBar):
                bar.mark("update", "on", True)
            name = ".".join(map(str, newest))
            self.notify(f"Version {name} is available: press u to see what is new", timeout=10)
        elif newest == update.INSTALLED:
            self.notify(f"You are on the latest version, {__version__}", timeout=5)

    @property
    def page(self) -> ToolPage:
        """The page that is shown."""
        key = self.query_one(TabbedContent).active.removeprefix("tab-")
        return self.query_one(f"#page-{key}", ToolPage)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """No page keys while a window is open over the pages."""
        blocked = action in PAGE_ACTIONS and isinstance(self.screen, ModalScreen)
        return not blocked

    async def run_action(
        self,
        action: str | tuple[str, str, tuple[object, ...]],
        default_namespace: DOMNode | None = None,
        namespaces: Mapping[str, DOMNode] | None = None,
    ) -> bool:
        """Run an action, and let its key at the bottom flash."""
        if isinstance(action, str) and self.check_action(action, ()):
            for bar in self.screen_stack[0].query(KeyBar) if self.screen_stack else ():
                bar.flash(action)
        return await super().run_action(action, default_namespace, namespaces)

    def blocked(self, action: str, page: ToolPage) -> str:
        """Why an action can do nothing right now, or nothing if it can."""
        busy = next((other for other in self.query(ToolPage) if other.running), None)
        # These two need the terminal for themselves, or replace the scripts.
        if busy and busy is not page and action in {"plain_view", "update"}:
            return f"Busy, try again when the job on {busy.tool.title} is done"
        if page.running and action in {"run", "copy_all", "save", "plain_view", "update"}:
            return "Busy, try again when the job is done"
        if not page.running and action == "stop":
            return "Nothing is running"
        if not page.result and action in {"copy_all", "save", "plain_view"}:
            return "Nothing here yet, press Run (r) first"
        return ""

    def can(self, action: str) -> bool:
        """True if an action makes sense now. Otherwise says why not, at the bottom right."""
        reason = self.blocked(action, self.page)
        now = time.monotonic()
        if reason and (reason != self._answered[0] or now - self._answered[1] > TOAST):
            self._answered = (reason, now)
            self.notify(reason, severity="warning", timeout=TOAST)
        return not reason

    @on(ToolPage.Changed)
    @on(TabbedContent.TabActivated)
    def show_state(self) -> None:
        """Gray out what makes no sense now, on the keys and on the buttons."""
        for page in self.query(ToolPage):
            for action in RUN_KEYS:
                button = page.query_one(f"#{action}", Button)
                button.set_class(bool(self.blocked(action, page)), "off")
            page.query_one("#stop", Button).label = (
                "Kill" if page.running and page.stopping else "Stop"
            )
        for bar in self.query(KeyBar):
            for action in (*RUN_KEYS, *APP_KEYS):
                bar.mark(action, "off", bool(self.blocked(action, self.page)))
            bar.mark("options", "on", self.page.query_one(".settings").display)

    def share_settings(self, source: ToolPage) -> None:
        """Use the save settings of one page on all pages."""
        folder = source.query_one("#folder", Input).value
        computer = source.query_one("#computer", Checkbox).value
        autosave = source.query_one("#autosave", Checkbox).value
        for page in self.query(ToolPage):
            if page is not source:
                page.take_settings(folder, computer, autosave)

    # ── Actions ─────────────────────────────────────────────

    def action_page(self, key: str) -> None:
        """Show a page."""
        if key in BY_KEY:
            self.query_one(TabbedContent).active = f"tab-{key}"
            # Focus left behind on the old page would bring that page back.
            self.query_one(f"#page-{key} #run", Button).focus()

    def action_run(self) -> None:
        """Run the script of the current page."""
        if self.can("run"):
            self.page.start()

    def action_stop(self) -> None:
        """Stop the script of the current page."""
        if self.can("stop"):
            self.page.stop()

    def action_options(self) -> None:
        """Give the whole page to the output, or bring the settings back."""
        settings = self.page.query_one(".settings")
        settings.display = not settings.display
        if not settings.display:
            self.page.query_one("#output").focus()
        self.show_state()

    def action_save(self) -> None:
        """Save the output of the current page."""
        if self.can("save"):
            self.page.save()

    def action_copy_all(self) -> None:
        """Copy the output of the current page."""
        if self.can("copy_all"):
            self.page.copy_all()

    def action_instructions(self) -> None:
        """Show the instructions of the current page."""
        self.push_screen(InstructionsScreen(self.page.tool))

    def action_refresh(self) -> None:
        """Read the containers and networks again."""
        self.run_worker(self._refresh(), group="refresh", exclusive=True)

    async def _refresh(self) -> None:
        # Looked up first: by the time Podman answers, a window may cover the pages.
        version = self.query_one("#version", Static)
        pages = [*self.query(ToolPage)]
        snapshot = await podman.snapshot()
        if snapshot.error:
            self.notify(f"Podman: {snapshot.error}", severity="error", timeout=15)
        else:
            version.update(f"Podman {snapshot.version}")
            self._tell_changes({item.name for item in snapshot.containers if not item.helper})
        with contextlib.suppress(NoMatches):  # the app is closing, and the pages are gone
            for page in pages:
                page.show_snapshot(snapshot)

    def _tell_changes(self, names: set[str]) -> None:
        """Say what a refresh found. Not at the start, when everything is new."""
        before, self._names = self._names, names
        if before is None:
            return
        changes = [
            f"{word}: {', '.join(sorted(changed)[:5])}{', ...' if len(changed) > 5 else ''}"
            for word, changed in (("new", names - before), ("gone", before - names))
            if changed
        ]
        found = "; ".join(changes) or "nothing new"
        self.notify(f"Refreshed: {len(names)} containers, {found}", timeout=TOAST)

    def action_update(self) -> None:
        """Look for a newer release, and install it if the user agrees."""
        if self.can("update"):
            self.push_screen(UpdateScreen(), self._install)

    def _install(self, answer: tuple[update.Release, update.Plan] | None) -> None:
        """Carry out the plan in the normal terminal, then start the new version."""
        if not answer:
            return
        release, plan = answer
        try:
            with self.suspend(), on_interrupt(lambda *_: None):
                done = install(release, plan)
                if not done:
                    print("\nThe update failed, see above. Press Enter to go back.")
                    with contextlib.suppress(EOFError):
                        input()
        except SuspendNotSupported:
            self.notify("Not possible in this terminal", severity="error")
            return
        if done:
            self.exit(Restart(self.current_settings()))
        else:
            self.notify("Not updated", severity="error")

    def current_settings(self) -> Settings:
        """What to carry over to the next start."""
        page = self.page
        return Settings(
            page.tool.key,
            str(page.folder),
            page.query_one("#computer", Checkbox).value,
            page.query_one("#autosave", Checkbox).value,
            self.settings.check,
        )

    def action_plain_view(self) -> None:
        """Print the output to the normal terminal, where its own mouse selection works."""
        result = self.page.result
        if not self.can("plain_view") or result is None:
            return
        try:
            with self.suspend(), on_interrupt(signal.default_int_handler):
                print(f"\n$ {result.command}\n\n{result.text}\x1b[0m")
                print("Select and copy with your terminal, then press Enter to go back.")
                with contextlib.suppress(EOFError, KeyboardInterrupt):
                    input()
        except SuspendNotSupported:
            self.notify("Not possible in this terminal", severity="error")

    def copy_to_clipboard(self, text: str) -> None:
        """Copy with the desktop's tool, or by asking the terminal (OSC 52)."""
        lines = text.count("\n") + (not text.endswith("\n"))
        message = f"Copied {lines} line{'s' if lines != 1 else ''}."
        if not clipboard.copy(text):
            super().copy_to_clipboard(text)
            message += " Nothing to paste? Your terminal blocks this: use Plain view (p)."
        self.notify(message)

    def open_link(self, url: str) -> None:
        """Open a link in the browser of this desktop, or copy it (over SSH, or as root)."""
        desktop = os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")
        opener = shutil.which("xdg-open")
        if desktop and opener and "SSH_CONNECTION" not in os.environ and not self.identity.root:
            subprocess.Popen(
                [opener, url],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self.notify(f"Opening {url}")
            return
        if not clipboard.copy(url):
            super().copy_to_clipboard(url)
        self.notify(f"Link copied: {url}", timeout=10)

    @on(WebLink.Opened)
    def link(self, event: WebLink.Opened) -> None:
        """A link was opened."""
        self.open_link(event.url)

    @on(Button.Pressed, "#switch")
    def switch_user(self) -> None:
        """Restart as root, or as the user who called sudo."""
        if any(page.running for page in self.query(ToolPage)):
            self.notify("Stop the running script first", severity="warning")
            return
        if not self.identity.root and not self._sudo_works():
            return
        self.exit(Restart(self.current_settings(), root=not self.identity.root))

    def _sudo_works(self) -> bool:
        """Let sudo ask for the password while the app is still there to come back to."""
        if not shutil.which("sudo"):
            self.notify("sudo is not installed", severity="error")
            return False
        try:
            with self.suspend(), on_interrupt(lambda *_: None):
                print("\npodman-audit: restarting as root, to see the containers of root.")
                ok = subprocess.run(["sudo", "--", "true"], check=False).returncode == 0
        except SuspendNotSupported:
            self.notify("Not possible in this terminal", severity="error")
            return False
        if not ok:
            self.notify("sudo refused, still rootless", severity="error")
        return ok

    async def action_quit(self) -> None:
        """Stop running scripts, so that they can clean up, then quit."""
        pages = [page for page in self.query(ToolPage) if page.running]
        if pages:
            self.notify("Stopping the running script...")
            for page in pages:
                if not page.stopping:
                    page.stop()
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(10):
                    while any(page.running for page in pages):
                        await asyncio.sleep(0.1)
        self.exit()


def run(identity: Identity, settings: Settings) -> Restart | None:
    """Show the app. Returns a request to restart, or None to quit."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("podman-audit: the app needs a terminal. See podman-audit --help", file=sys.stderr)
        raise SystemExit(1)
    return PodmanAuditApp(identity, settings).run()
