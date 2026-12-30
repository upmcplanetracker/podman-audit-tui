"""How far a running script is: a clock, a percentage and an estimate of the time left.

The scripts write ``DONE TOTAL ACTIVITY`` to a file that the app names in ``PODMAN_AUDIT_PROGRESS``.
TOTAL is 0 while the amount of work is not known. This module only does the arithmetic, so that it
can be tested without waiting.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from textual.content import Content

from podman_audit.report import clean, plain

_LINE = re.compile(r"(\d{1,6}) (\d{1,6}) (.*)\n")
_MIN_BAR = 10


def clock(seconds: float) -> str:
    """``0:42``, ``12:05`` or ``1:02:03``."""
    minutes, second = divmod(int(seconds), 60)
    hours, minute = divmod(minutes, 60)
    return f"{hours}:{minute:02}:{second:02}" if hours else f"{minute}:{second:02}"


class Progress:
    """The state of one run. Times are ``time.monotonic()`` values."""

    def __init__(self, now: float) -> None:
        self.started = now
        self.done = 0
        self.total = 0
        self.activity = ""
        self._known = now  # when the amount of work became known
        self._last = now  # when the last piece of work was finished
        self._percent = 0

    def update(self, text: str, now: float) -> None:
        """Take over what the script wrote. Half a line is ignored; the next look gets it."""
        match = _LINE.fullmatch(text)
        if not match:
            return
        done, total = int(match[1]), int(match[2])
        self.activity = plain(clean(match[3])).strip()[:200]
        if not total:
            return
        if not self.total:
            self._known = self._last = now
        self.total = total
        if done > self.done:
            self.done = min(done, total)
            self._last = now
        # Not 100 while running, and never backwards if work turned up on the way.
        self._percent = max(self._percent, min(99, 100 * self.done // total))

    @property
    def percent(self) -> int | None:
        """Share of the work that is done, or None if unknown."""
        return self._percent if self.total else None

    def elapsed(self, now: float) -> float:
        """Seconds since the start."""
        return now - self.started

    def left(self, now: float) -> float | None:
        """Estimated seconds left, or None while there is too little to go by.

        Every piece of work is assumed to take as long as the average so far.
        """
        worked = now - self._known
        if not self.done or worked < 3 or (self.done < 2 and worked < 10):
            return None
        average = (self._last - self._known) / self.done
        waiting = max(self.total - self.done - 1, 0) * average
        current = max(average - (now - self._last), 0) if self.done < self.total else 0
        return waiting + current

    def render(self, now: float, wall: datetime, width: int) -> Content:
        """Two lines: how far it is, and what it is doing. ``wall`` is the time of day."""
        activity = self.activity or "starting"
        if self.percent is None:
            return Content.assemble(("Now: ", "dim"), activity)
        text = f" {self.percent}%  {self.done} of {self.total}"
        left = self.left(now)
        if left is not None:
            if left < 1:
                text += ", almost done"
            else:
                end = wall + timedelta(seconds=left)
                text += f", about {clock(left)} left, done around {end:%H:%M}"
        size = max(width - len(text) - 1, _MIN_BAR)
        filled = size * self.percent // 100
        return Content.assemble(
            ("━" * filled, "$success"),
            ("━" * (size - filled), "$foreground 20%"),
            text,
            "\n",
            ("Now: ", "dim"),
            activity,
        )
