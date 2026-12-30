"""Small widgets the pages are built from."""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar

from rich.segment import Segment
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Container, Horizontal
from textual.content import Content
from textual.message import Message
from textual.strip import Strip
from textual.style import Style
from textual.timer import Timer
from textual.widgets import Checkbox, SelectionList, Static
from textual.widgets.option_list import OptionDoesNotExist

FLASH = 0.3  # seconds


class Box(Checkbox):
    """A checkbox that is empty when it is off.

    Textual draws the X in both states and only changes its color.
    """

    @property
    def BUTTON_INNER(self) -> str:  # type: ignore[override]
        """The mark between the sides of the box."""
        return "X" if self.value else " "


class PickList(SelectionList[str]):
    """A list of names with checkboxes, empty when they are off like ``Box``."""

    def render_line(self, y: int) -> Strip:
        """Draw one line."""
        strip = super().render_line(y)
        try:
            selection = self.get_option_at_index(self.scroll_offset.y + y)
        except OptionDoesNotExist:
            return strip
        if selection.value in self.selected:
            return strip
        left, mark, *rest = strip
        return Strip([left, Segment(" ", mark.style), *rest])


class WebLink(Static, can_focus=True):
    """A link. Terminals that know OSC 8 open it themselves (usually with Ctrl+click)."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("enter", "open", "Open link", show=False)]

    class Opened(Message):
        """The link was clicked, or Enter was pressed on it."""

        def __init__(self, url: str) -> None:
            super().__init__()
            self.url = url

    def __init__(self, text: str, url: str, *, id: str | None = None) -> None:
        super().__init__(Content.styled(text, Style(link=url)), id=id)
        self.url = url
        self.tooltip = url

    def on_click(self) -> None:
        """Open the link."""
        self.action_open()

    def action_open(self) -> None:
        """Tell the app to open the link."""
        self.post_message(self.Opened(self.url))


class Key(Static):
    """One key in the bar at the bottom. A click does the same as the key."""

    ALLOW_SELECT = False

    def __init__(self, key: str, display: str, label: str, action: str) -> None:
        self._plain = Content(f"{display} {label}")
        self._normal = Content.assemble((display, "bold $footer-key-foreground"), f" {label}")
        super().__init__(self._normal)
        self.key = key
        self.action = action
        self._flash: Timer | None = None

    def on_click(self) -> None:
        """Press the key."""
        self.app.simulate_key(self.key)

    def flash(self) -> None:
        """Light up for a moment."""
        if self._flash:
            self._flash.stop()
        self.add_class("flash")
        self.update(self._plain)  # the letter's own color would not show on the flash
        self._flash = self.set_timer(FLASH, self._calm)

    def _calm(self) -> None:
        self.remove_class("flash")
        self.update(self._normal)


class KeyBar(Container):
    """The keys at the bottom, one row or two.

    Unlike Textual's Footer it shows what a key would do right now: gray if nothing, lit while
    the thing it toggles is on, and a flash when it is pressed.
    """

    def __init__(self, *rows: Iterable[Key]) -> None:
        super().__init__()
        self._rows = [[*row] for row in rows]

    def compose(self) -> ComposeResult:
        """Lay out the rows."""
        for row in self._rows:
            yield Horizontal(*row)

    def flash(self, action: str) -> None:
        """Show that a key was pressed."""
        for key in self.query(Key):
            if key.action == action:
                key.flash()

    def mark(self, action: str, name: str, on: bool) -> None:
        """Set or remove the class ``name`` ("off" or "on") of a key."""
        for key in self.query(Key):
            if key.action == action:
                key.set_class(on, name)
