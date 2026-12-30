"""Clock, percentage and time left. Time is made up here, so nothing waits."""

from __future__ import annotations

from datetime import datetime

import pytest

from podman_audit.progress import Progress, clock

NOON = datetime(2026, 12, 30, 12, 0)


def text(progress: Progress, now: float) -> str:
    return progress.render(now, NOON, 100).plain


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0, "0:00"), (42.9, "0:42"), (725, "12:05"), (3723, "1:02:03")],
)
def test_clock(seconds: float, expected: str) -> None:
    assert clock(seconds) == expected


def test_unknown_amount_of_work() -> None:
    progress = Progress(100)
    assert text(progress, 100) == "Now: starting"
    progress.update("0 0 listing containers\n", 101)
    assert progress.percent is None
    assert progress.left(200) is None
    assert text(progress, 142) == "Now: listing containers"
    assert progress.elapsed(142) == 42


def test_time_left_counts_down() -> None:
    progress = Progress(0)
    progress.update("0 10 a: reading its image\n", 5)
    assert progress.left(6) is None  # nothing to go by yet
    progress.update("1 10 b\n", 7)
    assert progress.left(9) is None  # one is not enough...
    progress.update("2 10 c\n", 9)  # two in 4 seconds
    assert progress.left(9) == 16
    assert progress.left(10) == 15
    assert progress.left(20) == 14  # c is slow, the seven after it still count
    assert progress.percent == 20
    shown = text(progress, 9)
    assert "20%  2 of 10, about 0:16 left, done around 12:00" in shown
    assert shown.endswith("\nNow: c")


def test_one_slow_piece_is_enough_after_a_while() -> None:
    progress = Progress(0)
    progress.update("0 3 a\n", 0)
    progress.update("1 3 b\n", 60)
    assert progress.left(60) == 120
    assert "about 2:00 left, done around 12:02" in text(progress, 60)


def test_never_backwards_and_never_done_too_early() -> None:
    progress = Progress(0)
    progress.update("8 10 x\n", 1)
    progress.update("8 20 more work turned up\n", 2)
    assert progress.percent == 80
    progress.update("3 20 trying again\n", 3)
    assert (progress.done, progress.activity) == (8, "trying again")
    progress.update("20 20 writing the summary\n", 30)
    assert progress.percent == 99
    assert "almost done" in text(progress, 30)


def test_bad_lines_are_ignored() -> None:
    progress = Progress(0)
    for line in ("", "1 2 half a li", "x y z\n", "-1 5 a\n", "1 2 a\nb\n"):
        progress.update(line, 1)
    assert progress.activity == ""
    progress.update("1 2 \x1b[2J\x1b]0;t\x07name\x1b[31m\n", 1)
    assert progress.activity == "name"


def test_narrow() -> None:
    progress = Progress(0)
    progress.update("1 2 a\n", 1)
    assert progress.render(1, NOON, 5).plain.count("━") == 10
