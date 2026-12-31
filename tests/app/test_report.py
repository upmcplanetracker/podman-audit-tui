"""Cleaning output, file names and saving."""

from __future__ import annotations

import os
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest

from podman_audit import __version__
from podman_audit.privileges import Identity, User
from podman_audit.report import Run, clean, file_name, plain, render, safe_name, save
from podman_audit.tools import BY_KEY

WHEN = datetime(2026, 12, 30, 7, 5, 9, tzinfo=UTC)


def run(text: str = "\x1b[33mweb\x1b[0m up\n") -> Run:
    return Run(BY_KEY["ip"], "podman-audit ip", WHEN, 1.0, 0, text, "6.2.1")


def test_clean_keeps_colors_only() -> None:
    text = "\x1b[33mweb\x1b[0m\x1b[2J\x1b]52;c;AAAA\x07\x1b]0;t\x1b\\ a\tb\r\nc\x07\x9b1m\x1bc"
    assert clean(text) == "\x1b[33mweb\x1b[0m a   b\nc1m".replace(
        " a   b", " a" + " " * (8 - len("\x1b[33mweb\x1b[0m a") % 8) + "b"
    )
    assert "\x1b" not in plain(clean(text))
    assert plain("\x1b[1;32mok\x1b[0m") == "ok"


def test_clean_drops_characters_that_reverse_text() -> None:
    assert clean("root\u202etoor\u2066x\u2069\u200f é ✗ →") == "roottoorx é ✗ →"


def test_docs_download_the_current_version() -> None:
    docs = Path(__file__).parents[2] / "docs/CONFIGURATION.md"
    assert f"/archive/refs/tags/v{__version__}.tar.gz" in docs.read_text("utf-8")


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("my podman  report", "my_podman_report"),
        (" a\tb\u00a0c ", "a_b_c"),
        ("../../etc/passwd", "_.._etc_passwd"),
        (".hidden", "hidden"),
        ("--flag", "flag"),
        ("naïve:name?", "naïve_name_"),
        ("x" * 300, "x" * 100),
    ],
)
def test_safe_name(typed: str, expected: str) -> None:
    assert safe_name(typed) == expected


def test_file_name() -> None:
    assert file_name("podman-ip-inspector", WHEN) == "podman-ip-inspector_2026-12-30_07-05-09.txt"
    assert file_name("a b", WHEN, "my pc") == "a_b_my_pc_2026-12-30_07-05-09.txt"
    assert file_name("  ", WHEN) == "podman-audit_2026-12-30_07-05-09.txt"
    assert file_name("a", None) == "a_<date>_<time>.txt"


def test_render(identity: Identity) -> None:
    text = render(run(), identity)
    assert "# Date:    2026-12-30 07:05:09 +0000\n" in text
    assert "# User:    anna (uid 1000, rootless)\n" in text
    assert "# Exit:    0 (success)\n" in text
    assert text.endswith("\n\nweb up\n")
    assert "Host:" not in text  # not asked for
    assert "# Host:    server1\n" in render(run(), identity, "server1")


def test_save_never_overwrites(tmp_path: Path, identity: Identity) -> None:
    first = save(tmp_path, "r.txt", "one", identity)
    second = save(tmp_path, "r.txt", "two", identity)
    assert (first.name, second.name) == ("r.txt", "r_2.txt")
    assert (first.read_text(), second.read_text()) == ("one", "two")
    assert stat.S_IMODE(first.stat().st_mode) == 0o600


def test_save_does_not_follow_a_link(tmp_path: Path, identity: Identity) -> None:
    (tmp_path / "r.txt").symlink_to(tmp_path / "elsewhere")
    assert save(tmp_path, "r.txt", "x", identity).name == "r_2.txt"
    assert not (tmp_path / "elsewhere").exists()


def test_save_needs_an_existing_folder(tmp_path: Path, identity: Identity) -> None:
    with pytest.raises(OSError, match="no such folder"):
        save(tmp_path / "missing", "r.txt", "x", identity)
    with pytest.raises(OSError, match="full path"):
        save(Path("relative"), "r.txt", "x", identity)


def test_failed_save_leaves_nothing(
    tmp_path: Path, identity: Identity, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Full:
        def __init__(self, handle: int, *_: object, **__: object) -> None:
            self.handle = handle

        def __enter__(self) -> Full:
            return self

        def __exit__(self, *_: object) -> None:
            os.close(self.handle)

        def write(self, _: str) -> None:
            raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fdopen", Full)
    with pytest.raises(OSError, match="No space"):
        save(tmp_path, "r.txt", "x", identity)
    assert not list(tmp_path.glob("*.txt"))


@pytest.mark.skipif(os.geteuid() != 0, reason="needs root")
def test_saved_as_root_belongs_to_the_caller(tmp_path: Path) -> None:
    identity = Identity(User("root", 0, 0, Path("/root")), User("someone", 12345, 12345, tmp_path))
    other = save(tmp_path, "root-owned-folder.txt", "x", identity)
    assert other.stat().st_uid == 0
    os.chown(tmp_path, 12345, 12345)
    mine = save(tmp_path, "home.txt", "x", identity)
    assert (mine.stat().st_uid, mine.stat().st_gid) == (12345, 12345)
