"""Delete the running copy of podman-audit, however it was installed."""

from __future__ import annotations

import os
import pwd
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from podman_audit.tools import PACKAGE
from podman_audit.update import LAUNCHER, NAME, PREVIOUS

VENV = ".podman-audit-venv"  # made by the launcher
STAGING = ".podman-audit-new-*"  # left over if an update was killed


class UninstallError(RuntimeError):
    """This copy cannot be deleted from here. The text is shown to the user."""


@dataclass(frozen=True)
class Removal:
    """What to do: run ``command``, or delete ``paths``."""

    command: tuple[str, ...] = ()
    paths: tuple[Path, ...] = ()


def _is_tracked(folder: Path) -> bool:
    """True if git tracks the launcher in ``folder``, or if that cannot be found out."""
    if not shutil.which("git"):
        return (folder / ".git").exists()
    status = subprocess.run(
        ["git", "-C", str(folder), "ls-files", "--error-unmatch", "--", LAUNCHER],
        capture_output=True,
        check=False,
    ).returncode
    # 1: not tracked. 128: not a repository, or one that git refuses to read.
    return status == 0 or (status != 1 and (folder / ".git").exists())


def _links(launcher: Path) -> list[Path]:
    """Links in the PATH that lead to the launcher."""
    links = []
    for entry in dict.fromkeys(os.environ.get("PATH", "").split(os.pathsep)):
        link = Path(entry) / LAUNCHER
        # os.path: it takes folders that this user may not read as "no link".
        if entry and os.path.islink(link) and os.path.realpath(link) == os.path.realpath(launcher):
            links.append(link)
    return links


def make_removal(
    prefix: Path | None = None, package: Path = PACKAGE, uid: int | None = None
) -> Removal:
    """Find out how the running copy was installed, and so how to delete it.

    Raises UninstallError if that cannot be done from here.
    """
    prefix = Path(sys.prefix) if prefix is None else prefix
    uid = os.geteuid() if uid is None else uid
    folder = package.parent
    if prefix.parts[-2:] == ("venvs", NAME):
        everyone = prefix.is_relative_to(os.environ.get("PIPX_GLOBAL_HOME", "/opt/pipx"))
        removal = Removal(("pipx", "uninstall", *(["--global"] if everyone else []), NAME))
        owned = prefix
    elif prefix.name == NAME and (prefix / "uv-receipt.toml").is_file():
        removal = Removal(("uv", "tool", "uninstall", NAME))
        owned = prefix
    elif not (folder / LAUNCHER).is_file():
        raise UninstallError("It is not clear how this copy was installed, so it was not deleted.")
    elif _is_tracked(folder):
        raise UninstallError(f"{folder} is a git checkout. Delete that folder yourself.")
    else:
        # By name: the folder may hold other things.
        names = [folder / name for name in (LAUNCHER, PACKAGE.name, VENV, PREVIOUS)]
        found = [path for path in names if path.exists() or path.is_symlink()]
        links = _links(folder / LAUNCHER)
        removal = Removal(paths=(*links, *found, *sorted(folder.glob(STAGING))))
        owned = folder / LAUNCHER
    owner = owned.stat().st_uid
    if owner != uid:
        if owner == 0:
            raise UninstallError("This copy belongs to root. Run: podman-audit --root --uninstall")
        try:
            name = pwd.getpwuid(owner).pw_name
        except KeyError:
            name = str(owner)
        raise UninstallError(f"This copy belongs to {name}. Uninstall it as {name}, without sudo.")
    if removal.command and not shutil.which(removal.command[0]):
        raise UninstallError(f"{removal.command[0]} is not in PATH, so nothing was deleted.")
    for path in removal.paths:
        if not os.access(path.parent, os.W_OK):
            raise UninstallError(f"No permission to delete {path}. Nothing was deleted.")
    return removal


def carry_out(removal: Removal) -> None:
    """Delete it. Raises UninstallError if something is left."""
    if removal.command:
        status = subprocess.run(removal.command, check=False).returncode
        if status:
            raise UninstallError(f"{removal.command[0]} failed (exit status {status}), see above.")
        return
    try:
        for path in removal.paths:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
    except OSError as error:
        raise UninstallError(f"Not everything could be deleted: {error}") from error


def _agreed() -> bool:
    if not sys.stdin.isatty():
        raise UninstallError("No terminal to ask on. Add --yes to delete without asking.")
    try:
        return input("Delete? [y/N] ").strip().lower() in {"y", "yes"}
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def uninstall(yes: bool = False) -> int:
    """Show what goes, ask unless ``yes``, and delete it. Returns the exit status."""
    try:
        removal = make_removal()
        if removal.command:
            print(f"Uninstall podman-audit. This runs:\n  {' '.join(removal.command)}")
        else:
            print("Uninstall podman-audit. This deletes:")
            for path in removal.paths:
                print(f"  {path}")
        print("Your containers and saved reports are not touched.", flush=True)
        if not yes and not _agreed():
            print("Stopped, nothing was deleted.")
            return 1
        carry_out(removal)
    except UninstallError as error:
        print(f"podman-audit: {error}", file=sys.stderr)
        return 1
    print("Deleted. If bash still looks for it at the old place, run: hash -r")
    return 0
