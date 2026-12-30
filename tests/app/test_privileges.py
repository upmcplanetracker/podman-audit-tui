"""Who runs the app, and the commands that switch."""

from __future__ import annotations

import os
import pwd
import sys
from pathlib import Path

import pytest

from podman_audit import cli
from podman_audit.app import Restart, Settings
from podman_audit.privileges import User, identify, root_command, user_command
from podman_audit.tools import PACKAGE

SELF = [sys.executable, "-P", "-m", "podman_audit"]
NOBODY = pwd.getpwnam("nobody")


def test_identify_a_normal_user() -> None:
    # SUDO_UID of an outer sudo means nothing without root rights.
    identity = identify({"SUDO_UID": "0"}, euid=NOBODY.pw_uid)
    assert not identity.root
    assert identity.caller is None
    assert identity.person.name == "nobody"


@pytest.mark.parametrize("sudo_uid", ["", "0", "x", "-1", "4294967000"])
def test_identify_root_without_a_caller(sudo_uid: str) -> None:
    identity = identify({"SUDO_UID": sudo_uid}, euid=0)
    assert identity.root
    assert identity.caller is None


def test_identify_root_through_sudo() -> None:
    identity = identify({"SUDO_UID": str(NOBODY.pw_uid)}, euid=0)
    assert identity.root
    assert identity.caller
    assert identity.person.name == "nobody"


def test_commands() -> None:
    assert root_command(["--page", "ip"]) == [
        "sudo",
        "--",
        SELF[0],
        "-B",
        *SELF[1:],
        "--page",
        "ip",
    ]
    missing = User("eric", 987654, 987654, Path("/home/eric"))
    assert user_command(missing, ["x"]) == ["sudo", "-H", "-u", "eric", "--", "env", *SELF, "x"]


def test_cli_replaces_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def execvp(_: str, args: list[str]) -> None:
        calls.append(args)
        raise SystemExit(0)

    monkeypatch.setattr(os, "execvp", execvp)
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    for argv in (["ip", "-m", "--help"], ["--root", "users", "-q"], ["network", "--", "a"]):
        with pytest.raises(SystemExit):
            cli.main(argv)
    script, root, dashes = calls
    assert script[0] == "bash"
    assert script[1].endswith("scripts/podman-ip-inspector")
    assert script[2:] == ["-m", "--help"]
    assert root == ["sudo", "--", SELF[0], "-B", *SELF[1:], "--root", "users", "-q"]
    assert dashes[-1] == "a"


def test_restart_after_an_update(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def execvp(_: str, args: list[str]) -> None:
        calls.append(args)
        raise SystemExit(0)

    monkeypatch.setattr(os, "execvp", execvp)
    answer = Restart(Settings("users", "/reports", computer=True))
    monkeypatch.setattr("podman_audit.app.run", lambda *_: answer)
    options = ["--page", "users", "--save-dir", "/reports", "--hostname"]
    with pytest.raises(SystemExit):
        cli.main([])
    assert calls.pop() == [str(PACKAGE.parent / "podman-audit"), *options]
    monkeypatch.setattr("podman_audit.update.restart_command", lambda _: None)  # with pipx
    with pytest.raises(SystemExit):
        cli.main([])
    assert calls.pop() == [*SELF, *options]


def test_cli_without_a_terminal(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as error:
        cli.main([])
    assert error.value.code == 1
    assert "needs a terminal" in capsys.readouterr().err
