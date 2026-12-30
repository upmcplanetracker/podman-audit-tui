"""The windows that open over the pages: instructions, and updating."""

from __future__ import annotations

import asyncio
import contextlib
import subprocess
from typing import ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Button, Markdown, Static

from podman_audit import GITHUB_URL, __version__, report, update
from podman_audit.tools import Tool
from podman_audit.widgets import WebLink

HELP_TIMEOUT = 10


class InstructionsScreen(ModalScreen[None]):
    """The short instructions of one script, followed by its own ``--help``."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape,q", "dismiss", "Close")]

    def __init__(self, tool: Tool) -> None:
        super().__init__()
        self.tool = tool

    def compose(self) -> ComposeResult:
        """Lay out the text and the buttons."""
        url = f"{GITHUB_URL}/blob/main/podman_audit/instructions/{self.tool.key}.md"
        with Vertical():
            with VerticalScroll():
                yield Markdown(self.tool.instructions.read_text("utf-8"), open_links=False)
                yield Static("", id="help", markup=False)
            with Horizontal(classes="row"):
                yield Button("Close (Esc)", id="close", compact=True)
                yield WebLink("Read on GitHub", url)

    async def on_mount(self) -> None:
        """Add the script's help; it is read from the script so that it cannot go stale."""
        self.query_one(VerticalScroll).focus()
        process = await asyncio.create_subprocess_exec(
            "bash",
            str(self.tool.path),
            "--help",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        with contextlib.suppress(TimeoutError):
            out, _ = await asyncio.wait_for(process.communicate(), HELP_TIMEOUT)
            self.query_one("#help", Static).update(
                f"── {self.tool.script} --help ──\n\n{report.plain(report.clean(out.decode()))}"
            )

    @on(Button.Pressed, "#close")
    def close(self) -> None:
        """Close the instructions."""
        self.dismiss()

    @on(Markdown.LinkClicked)
    def link(self, event: Markdown.LinkClicked) -> None:
        """Open links in the text the same way as the others."""
        if event.href.startswith("https://"):
            self.post_message(WebLink.Opened(event.href))


def color_diff(lines: list[str]) -> Content:
    """The lines of a unified diff in the usual colors."""
    styles = {"+": "$text-success", "-": "$text-error", "@": "$text-accent"}
    parts = []
    for line in lines:
        text = f"{report.plain(report.clean(line))}\n"
        style = "bold" if line.startswith(("--- ", "+++ ")) else styles.get(line[:1], "")
        parts.append((text, style) if style else text)
    return Content.assemble(*parts)


class UpdateScreen(ModalScreen[tuple[update.Release, update.Plan] | None]):
    """Compare this copy with the newest release. Returns what to install, and how."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape,q", "dismiss", "Close")]

    def __init__(self) -> None:
        super().__init__()
        self.answer: tuple[update.Release, update.Plan] | None = None

    def compose(self) -> ComposeResult:
        """Lay out the text and the buttons."""
        with Vertical():
            yield Static("Asking GitHub for the newest release...", id="headline", markup=False)
            with VerticalScroll():
                yield Static("", id="news", markup=False)
                yield Static("", id="diff", markup=False)
            with Horizontal(classes="row"):
                yield Button(
                    "Update and restart",
                    id="install",
                    variant="success",
                    compact=True,
                    disabled=True,
                )
                yield Button("Close (Esc)", id="close", compact=True)
                yield WebLink("Releases on GitHub", f"{GITHUB_URL}/releases")

    def on_mount(self) -> None:
        """Start looking."""
        self.query_one(VerticalScroll).focus()
        self.run_worker(self._look())

    async def _look(self) -> None:
        headline = self.query_one("#headline", Static)
        try:
            release = await asyncio.to_thread(update.latest)
        except update.UpdateError as error:
            headline.update(f"Could not check for updates: {error}")
            return
        lines = update.changes(release)
        if release.version < update.INSTALLED:
            headline.update(f"You have {__version__}. The newest release is {release.name}, older.")
            return
        newer = release.version > update.INSTALLED
        if not lines and not newer:
            headline.update(f"Up to date: {__version__} is the newest release.")
            return
        text = f"Update available: {__version__} → {release.name}"
        if not newer:
            # No button: pipx may skip a release that is installed already.
            text = (
                f"{__version__} is the newest release, but your copy differs from it.\n"
                f"To get the original back, uninstall {update.NAME} and install it again."
            )
        added = sum(line.startswith("+") and not line.startswith("+++ ") for line in lines)
        removed = sum(line.startswith("-") and not line.startswith("--- ") for line in lines)
        news = report.clean(update.news(release.changelog))
        self.query_one("#news", Static).update(news)
        self.query_one("#diff", Static).update(
            Content.assemble(
                (f"\nChanges to your files: +{added} -{removed} lines\n\n", "bold"),
                color_diff(lines),
            )
        )
        if newer:
            text += self._offer(release)
        headline.update(text)

    def _offer(self, release: update.Release) -> str:
        """Enable the button, or return why this copy cannot be updated from here."""
        try:
            self.answer = (release, update.make_plan(release))
        except (update.UpdateError, OSError, subprocess.TimeoutExpired) as error:
            return f"\n{error}"
        button = self.query_one("#install", Button)
        button.disabled = False
        button.focus()
        return ""

    @on(Button.Pressed, "#install")
    def install(self) -> None:
        """Hand the plan to the app, which can leave the screen to carry it out."""
        self.dismiss(self.answer)

    @on(Button.Pressed, "#close")
    def close(self) -> None:
        """Close without installing."""
        self.dismiss(None)
