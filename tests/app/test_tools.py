"""Flags, command lines and exit codes."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from podman_audit.tools import (
    BY_KEY,
    TOOLS,
    Tool,
    UsageError,
    Value,
    build_args,
    command_line,
    exit_text,
)

HOME = Path("/home/eric")
NOT_IN_APP = {"-h", "--help", "-V", "--version", "-c", "--container"}  # Instructions; the picker


def script_help(tool: Tool) -> str:
    done = subprocess.run(["bash", tool.path, "--help"], capture_output=True, text=True, check=True)
    return done.stdout


@pytest.mark.parametrize("tool", TOOLS, ids=lambda tool: tool.key)
def test_every_flag_of_the_script_has_a_checkbox(tool: Tool) -> None:
    options = script_help(tool).split("Options:", 1)[1].split("\n\n", 1)[0]
    declared = {
        flag
        for line in options.splitlines()
        # The option column only: descriptions mention other options.
        for flag in re.findall(
            r"(?<![\w-])--?[a-zA-Z][\w-]*(?:=any)?", re.split(r"(?<=\S)  +", line)[0]
        )
        if line.startswith("  -") or line.startswith("      --")
    }
    shown = {part for flag in tool.flags for part in re.split(r"[ ,]+", flag.label)}
    assert declared - NOT_IN_APP <= shown
    assert {part for part in shown if part.startswith("-")} <= declared


@pytest.mark.parametrize("tool", TOOLS, ids=lambda tool: tool.key)
def test_exit_codes_match_the_script(tool: Tool) -> None:
    text = script_help(tool).split("Exit status:", 1)[1].split("Examples:")[0]
    codes = {int(code) for code in re.findall(r"(?:^|\s{2,})(\d)  ", text)}
    assert codes == set(tool.exit_codes)


@pytest.mark.parametrize("tool", TOOLS, ids=lambda tool: tool.key)
def test_flags_are_consistent(tool: Tool) -> None:
    keys = {flag.key for flag in tool.flags}
    assert len(keys) == len(tool.flags)
    assert all(other in keys for flag in tool.flags for other in flag.excludes + flag.members)
    assert tool.instructions.is_file()


def test_build_args() -> None:
    ip, network, users = TOOLS
    assert build_args(ip, {}, None, HOME) == []
    assert build_args(ip, {"map": "", "network": "web"}, ["a", "b"], HOME) == [
        *("-m", "-n", "web", "-c", "a", "-c", "b"),
    ]
    assert build_args(network, {"summary": ""}, ["a", "b"], HOME) == ["-s", "--", "a", "b"]
    assert build_args(
        users, {"quiet": "", "log-dir": "~/my logs", "dirs": "~/units '/srv/a b'"}, ["x"], HOME
    ) == [
        *("-q", "--log-dir", "/home/eric/my logs", "-c", "x"),
        *("--", "/home/eric/units", "/srv/a b"),
    ]


def test_all_extra_replaces_its_five() -> None:
    five = dict.fromkeys(("driver", "gateway", "dns", "internal", "mac"), "")
    assert build_args(TOOLS[0], {**five, "all-extra": "", "map": ""}, None, HOME) == ["-m", "-a"]


def test_build_args_refuses_incomplete_choices() -> None:
    ip, _, users = TOOLS
    with pytest.raises(UsageError, match="at least one container"):
        build_args(ip, {}, [], HOME)
    with pytest.raises(UsageError, match="--log-dir is ticked but has no value"):
        build_args(users, {"log-dir": " "}, None, HOME)
    with pytest.raises(UsageError, match="No closing quotation"):
        build_args(users, {"dirs": "'open"}, None, HOME)


def test_command_line_can_be_pasted() -> None:
    line = command_line(BY_KEY["users"], ["--log-dir", "/a b"], root=True)
    assert line == "podman-audit --root users --log-dir '/a b'"


def test_exit_text() -> None:
    ip = BY_KEY["ip"]
    assert exit_text(ip, 0) == "success"
    assert exit_text(ip, 143) == exit_text(ip, -9) == "stopped"
    assert exit_text(ip, 77) == "unknown exit status"


def test_value_flags_are_the_known_ones() -> None:
    values = {flag.key: flag.value for tool in TOOLS for flag in tool.flags}
    assert {key for key, value in values.items() if value is not Value.NONE} == {
        *("network", "log-dir", "dirs"),
    }
