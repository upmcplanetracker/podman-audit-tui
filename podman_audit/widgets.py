"""Small widgets the pages are built from."""

from __future__ import annotations

from typing import ClassVar

from rich.segment import Segment
from textual.binding import Binding, BindingType
from textual.content import Content
from textual.message import Message
from textual.strip import Strip
from textual.style import Style
from textual.widgets import Checkbox, SelectionList, Static
from textual.widgets.option_list import OptionDoesNotExist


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
