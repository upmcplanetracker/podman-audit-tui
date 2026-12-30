"""Who is running this, and the commands that restart it as root or as the normal user.

The app always starts as the calling user. It becomes root only through sudo (or sudo-rs),
which asks for the password itself; this program never sees it.
"""

from __future__ import annotations

import os
import pwd
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class User:
    """A local account."""

    name: str
    uid: int
    gid: int
    home: Path


@dataclass(frozen=True)
class Identity:
    """The effective user, and the one who called sudo (None if nobody did)."""

    user: User
    caller: User | None

    @property
    def root(self) -> bool:
        """True if running with root rights."""
        return self.user.uid == 0

    @property
    def person(self) -> User:
        """The human: whoever called sudo, else the current user. Reports go to their home."""
        return self.caller or self.user


def _account(uid: int) -> User | None:
    try:
        entry = pwd.getpwuid(uid)
    except KeyError:
        return None
    return User(entry.pw_name, entry.pw_uid, entry.pw_gid, Path(entry.pw_dir))


def identify(env: Mapping[str, str] | None = None, euid: int | None = None) -> Identity:
    """Find out who is running this. ``SUDO_UID`` counts only when running as root."""
    env = os.environ if env is None else env
    euid = os.geteuid() if euid is None else euid
    user = _account(euid) or User(str(euid), euid, os.getegid(), Path(env.get("HOME", "/")))
    caller = None
    sudo_uid = env.get("SUDO_UID", "")
    if euid == 0 and sudo_uid.isdecimal() and int(sudo_uid) != 0:
        caller = _account(int(sudo_uid))
    return Identity(user, caller)


def self_command(args: Sequence[str]) -> list[str]:
    """Command that runs podman-audit with ``args`` as the current user."""
    # -P: do not import from the current folder, which matters most as root.
    return [sys.executable, "-P", "-m", "podman_audit", *args]


def root_command(args: Sequence[str]) -> list[str]:
    """Command that runs podman-audit with ``args`` as root."""
    # -B: leave no files of root in the user's copy, where a later update could not remove them.
    python, *rest = self_command(args)
    return ["sudo", "--", python, "-B", *rest]


def user_command(user: User, args: Sequence[str]) -> list[str]:
    """Command that runs podman-audit with ``args`` as ``user``, from root.

    Rootless Podman needs the user's runtime folder, and sudo does not set it.
    """
    runtime = Path(f"/run/user/{user.uid}")
    env = []
    if runtime.is_dir():
        env.append(f"XDG_RUNTIME_DIR={runtime}")
        if (runtime / "bus").exists():
            env.append(f"DBUS_SESSION_BUS_ADDRESS=unix:path={runtime}/bus")
    return ["sudo", "-H", "-u", user.name, "--", "env", *env, *self_command(args)]
