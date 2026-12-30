"""The three scripts: their flags, exit codes and how to build their command lines.

Adding a flag to a script means adding one ``Flag`` here; the app draws its checkbox from it.
``tests/test_tools.py`` compares this list with each script's ``--help``.
"""

from __future__ import annotations

import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent


class UsageError(ValueError):
    """The chosen options cannot be turned into a command. The text is shown to the user."""


class Value(Enum):
    """What a flag needs besides its checkbox."""

    NONE = "none"
    NETWORK = "network"  # one of the current networks
    FOLDER = "folder"  # one folder
    FOLDERS = "folders"  # positional folders, quoted like in a shell


@dataclass(frozen=True)
class Flag:
    """One command-line flag, shown as one checkbox."""

    key: str
    label: str
    help: str
    arg: str = ""  # what is passed; empty for positional values
    value: Value = Value.NONE
    placeholder: str = ""
    excludes: tuple[str, ...] = ()  # flags that are unticked when this one is ticked
    members: tuple[str, ...] = ()  # flags this one stands for: they are ticked together
    ticked: bool = False  # state when the app starts


@dataclass(frozen=True)
class Tool:
    """One script and its page."""

    key: str
    title: str
    script: str
    summary: str
    flags: tuple[Flag, ...]
    exit_codes: Mapping[int, str]
    container_flag: str = "-c"  # empty: container names are positional
    running_only: bool = True
    show_infra: bool = False  # list the infra containers of pods
    all_note: str = ""
    wrap: bool = False  # wrap long lines (text) instead of scrolling sideways (tables)

    @property
    def path(self) -> Path:
        """The script itself."""
        return PACKAGE / "scripts" / self.script

    @property
    def instructions(self) -> Path:
        """The short instructions shown in the app."""
        return PACKAGE / "instructions" / f"{self.key}.md"


COLOR = (
    Flag("color", "--color", "colors", "--color", excludes=("no-color",), ticked=True),
    Flag("no-color", "--no-color", "no colors", "--no-color", excludes=("color",)),
)

EXTRA = ("driver", "gateway", "dns", "internal", "mac")

TOOLS: tuple[Tool, ...] = (
    Tool(
        key="ip",
        title="IP addresses",
        script="podman-ip-inspector",
        summary="Networks, their subnets and the addresses of containers.",
        flags=(
            Flag("map", "-m, --map", "tree instead of table", "-m"),
            Flag("usage", "-u, --usage", "IPv4 usage", "-u"),
            Flag("driver", "-d, --driver", "driver column", "-d"),
            Flag("gateway", "-g, --gateway", "gateway column", "-g"),
            Flag("dns", "--dns", "DNS column", "--dns"),
            Flag("internal", "--internal", "internal column", "--internal"),
            Flag("mac", "--mac", "MAC addresses", "--mac"),
            Flag("all-extra", "-a, --all-extra", "all five columns", "-a", members=EXTRA),
            *COLOR,
            Flag("network", "-n, --network", "only this network", "-n", Value.NETWORK),
        ),
        exit_codes={
            0: "success",
            1: "error: Podman failed or timed out, or something is missing",
            2: "a network or container was not found",
            3: "incomplete: a container was restarting, run it again",
        },
        show_infra=True,
        all_note="All ticked: networks without containers are listed too.",
    ),
    Tool(
        key="network",
        title="Listening ports",
        script="podman-network-audit",
        summary="What running containers listen on, and their published ports.",
        flags=(Flag("summary", "-s, --summary", "counts only", "-s"), *COLOR),
        exit_codes={
            0: "success",
            1: "error: a container is not running, or Podman failed",
            2: "unknown option",
            3: "incomplete: a container was restarting, run it again",
            4: "a container could not be audited (no permission)",
        },
        container_flag="",
        all_note="All ticked: every container running at that moment.",
    ),
    Tool(
        key="users",
        title="Users and root",
        script="inspect-container-users",
        summary="The users your containers really run as, and which are root.",
        flags=(
            Flag("quiet", "-q, --quiet", "summary only", "-q"),
            Flag("log", "-l, --log-to-file", "own log file", "-l"),
            Flag("pull", "-p, --pull", "pull missing images", "-p"),
            Flag("all", "-a, --all", "also without a unit", "-a", ticked=True),
            *COLOR,
            Flag(
                "fail-root",
                "--fail-on-root",
                "exit 5: only root",
                "--fail-on-root",
                excludes=("fail-any",),
            ),
            Flag(
                "fail-any",
                "--fail-on-root=any",
                "exit 5: any root",
                "--fail-on-root=any",
                excludes=("fail-root",),
            ),
            Flag(
                "log-dir",
                "--log-dir",
                "folder for -l",
                "--log-dir",
                Value.FOLDER,
                "~/.local/share/inspect-container-users",
            ),
            Flag(
                "dirs",
                "quadlet_dir ...",
                "only units in",
                value=Value.FOLDERS,
                placeholder="default: Quadlet's own folders",
            ),
        ),
        exit_codes={
            0: "audit finished",
            1: "error: Podman failed, or no unit files found",
            2: "wrong option",
            3: "the output or log could not be written completely",
            4: "finished, but something is under Unknown / check failed",
            5: "finished, and a container runs as root",
        },
        running_only=False,
        all_note="All ticked: Quadlet units without a container are listed too.",
        wrap=True,
    ),
)

BY_KEY: Mapping[str, Tool] = {tool.key: tool for tool in TOOLS}


def expand(folder: str, home: Path) -> str:
    """Replace a leading ``~`` by ``home``. Not ``expanduser``: under sudo that is /root."""
    if folder == "~" or folder.startswith("~/"):
        return str(home) + folder[1:]
    return folder


def _folders(flag: Flag, value: str, home: Path) -> list[str]:
    try:
        return [expand(part, home) for part in shlex.split(value)]
    except ValueError as error:  # an open quote
        raise UsageError(f"{flag.label}: {error}") from error


def build_args(
    tool: Tool, ticked: Mapping[str, str], containers: Sequence[str] | None, home: Path
) -> list[str]:
    """Turn the state of a page into the script's arguments.

    ``ticked`` maps the keys of ticked flags to their value ("" for plain flags).
    ``containers`` is None for "all", which passes no filter.
    """
    args: list[str] = []
    positional: list[str] = []
    implied = {key for flag in tool.flags if flag.key in ticked for key in flag.members}
    for flag in tool.flags:
        if flag.key not in ticked or flag.key in implied:
            continue
        value = ticked[flag.key].strip()
        if flag.value is Value.NONE:
            args.append(flag.arg)
        elif not value:
            raise UsageError(f"{flag.label} is ticked but has no value")
        elif flag.value is Value.FOLDERS:
            positional += _folders(flag, value, home)
        else:
            args += [flag.arg, expand(value, home) if flag.value is Value.FOLDER else value]
    if containers == []:
        raise UsageError("Tick at least one container")
    for name in containers or ():
        if tool.container_flag:
            args += [tool.container_flag, name]
        else:
            positional.append(name)
    return [*args, "--", *positional] if positional else args


def command_line(tool: Tool, args: Sequence[str], root: bool) -> str:
    """The same run as a shell command, to show and copy."""
    return shlex.join(["podman-audit", *(["--root"] if root else []), tool.key, *args])


def exit_text(tool: Tool, code: int) -> str:
    """Explain an exit status."""
    if code < 0:
        return "stopped"
    return tool.exit_codes.get(code, "stopped" if code > 128 else "unknown exit status")
