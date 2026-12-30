"""Turn the output of a run into safe text and save it to a file."""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from podman_audit import __version__
from podman_audit.privileges import Identity
from podman_audit.tools import Tool, exit_text

_SGR = re.compile(r"\x1b\[[0-9;]*m")
_ESCAPES = re.compile(
    r"\x1b\[(?![0-9;]*m)[0-?]*[ -/]*[@-~]"  # CSI sequences other than colors
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC sequences
    r"|\x1b(?!\[)."  # any other escape
)
# The second half reverses or hides text without being an escape sequence (bidirectional controls).
_CONTROL = re.compile(
    r"[\x00-\x08\x0b-\x1a\x1c-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]"
)


@dataclass(frozen=True)
class Run:
    """One finished run of a script."""

    tool: Tool
    command: str
    started: datetime
    seconds: float
    code: int
    text: str  # cleaned output, may contain color codes
    podman: str


def clean(text: str) -> str:
    """Keep text, tabs, newlines and colors; drop everything else a terminal would act on."""
    return _CONTROL.sub("", _ESCAPES.sub("", text.replace("\r\n", "\n"))).expandtabs(8)


def plain(text: str) -> str:
    """``clean`` text without colors."""
    return _SGR.sub("", text).replace("\x1b", "")


def safe_name(text: str) -> str:
    """Make ``text`` usable in a file name: spaces become ``_``, and so does anything unusual."""
    name = re.sub(r"[^\w.-]", "_", re.sub(r"\s+", "_", text.strip()))
    return name.lstrip(".-")[:100]


def file_name(name: str, started: datetime | None, computer: str = "") -> str:
    """``<name>[_<computer>]_<date>_<time>.txt``; placeholders while there is no run yet."""
    when = started.strftime("%Y-%m-%d_%H-%M-%S") if started else "<date>_<time>"
    parts = [safe_name(name) or "podman-audit", safe_name(computer), when]
    return "_".join(part for part in parts if part) + ".txt"


def render(run: Run, identity: Identity, computer: str = "") -> str:
    """The content of a saved file: a header, then the output without colors.

    The computer name is included only if asked for, as in the file name.
    """
    kind = "root" if identity.root else "rootless"
    lines = [
        f"# {run.tool.script} (podman-audit {__version__}, Podman {run.podman or 'unknown'})",
        f"# Date:    {run.started.strftime('%Y-%m-%d %H:%M:%S %z')}",
        *([f"# Host:    {computer}"] if computer else []),
        f"# User:    {identity.user.name} (uid {identity.user.uid}, {kind})",
        f"# Command: {run.command}",
        f"# Exit:    {run.code} ({exit_text(run.tool, run.code)})",
        "",
        plain(run.text).rstrip("\n"),
        "",
    ]
    return "\n".join(lines)


def save(folder: Path, name: str, content: str, identity: Identity) -> Path:
    """Write ``content`` to a new file in ``folder`` and return its path.

    Never overwrites: a second save of the same run gets ``_2``. The file is readable by its
    owner only. Written as root into the home of the user who called sudo, it goes to that user.
    """
    if not folder.is_absolute():
        raise OSError(f"{folder}: give the full path of the folder")
    if not folder.is_dir():
        raise OSError(f"{folder}: no such folder")
    stem, suffix = os.path.splitext(name)
    number = 1
    while True:
        path = folder / (name if number == 1 else f"{stem}_{number}{suffix}")
        try:
            # O_EXCL also refuses a symbolic link, dangling or not.
            handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            break
        except FileExistsError:
            number += 1
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            caller = identity.caller
            if caller and folder.stat().st_uid == caller.uid:
                os.fchown(file.fileno(), caller.uid, caller.gid)
            file.write(content)
    except OSError:
        # Do not leave half a report behind (disk full).
        if stat.S_ISREG(path.lstat().st_mode):
            path.unlink()
        raise
    return path
