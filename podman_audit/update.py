"""Look for a newer release on GitHub, show what would change, and install it.

The start of the app only asks for the newest version number. The rest happens when the user asks
for it. What is shown is what gets installed: pipx is given the hash
of the archive the comparison was made with, and a copy without pipx is replaced from that archive.
"""

from __future__ import annotations

import difflib
import hashlib
import http.client
import io
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from podman_audit import GITHUB_URL, __version__
from podman_audit.tools import PACKAGE

NAME = "podman-audit-tui"
LAUNCHER = "podman-audit"  # beside the package in copies without pipx
PREVIOUS = ".podman-audit-previous"  # there, the version before the last update
LATEST = GITHUB_URL.replace("https://github.com/", "https://api.github.com/repos/")
LATEST += "/releases/latest"
TIMEOUT = 20  # seconds per request
MAX_DOWNLOAD = 20_000_000  # bytes; a release is well under 1 MB
MAX_FILE = 5_000_000
_TAG = re.compile(r"v(\d{1,4})\.(\d{1,4})\.(\d{1,4})")
_HEADING = re.compile(r"^## v(\d+)\.(\d+)\.(\d+)", re.MULTILINE)

Version = tuple[int, int, int]


class UpdateError(RuntimeError):
    """The update cannot go on. The text is shown to the user."""


@dataclass(frozen=True)
class Release:
    """A release on GitHub, downloaded but not installed."""

    version: Version
    files: Mapping[str, str]  # the program's files by path, such as "podman_audit/app.py"
    changelog: str
    data: bytes  # the source archive

    @property
    def spec(self) -> str:
        """What pipx is given: address and hash."""
        digest = hashlib.sha256(self.data).hexdigest()
        return f"{GITHUB_URL}/archive/refs/tags/v{self.name}.tar.gz#sha256={digest}"

    @property
    def name(self) -> str:
        """The version as text."""
        return ".".join(map(str, self.version))

    @property
    def page(self) -> str:
        """The release on GitHub."""
        return f"{GITHUB_URL}/releases/tag/v{self.name}"


def parse_version(tag: str) -> Version:
    """Turn ``v1.2.3`` into numbers that compare correctly."""
    match = _TAG.fullmatch(tag)
    if not match:
        raise UpdateError(f"unexpected release name on GitHub: {tag[:40]!r}")
    return int(match[1]), int(match[2]), int(match[3])


INSTALLED = parse_version(f"v{__version__}")


def _fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": NAME})  # noqa: S310 - https only
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:  # noqa: S310
            data: bytes = answer.read(MAX_DOWNLOAD + 1)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise UpdateError("no release found on GitHub") from error
        if error.code in {403, 429}:
            raise UpdateError("GitHub is limiting requests from here, try again later") from error
        raise UpdateError(f"GitHub answered {error.code} {error.reason}") from error
    except (OSError, http.client.HTTPException) as error:
        raise UpdateError(f"cannot reach GitHub: {getattr(error, 'reason', error)}") from error
    if len(data) > MAX_DOWNLOAD:
        raise UpdateError("the download is far too large, not using it")
    return data


def _is_program(path: str) -> bool:
    """True for the parts that run, as opposed to documentation and tests."""
    return path == LAUNCHER or (path.startswith(f"{PACKAGE.name}/") and ".." not in path)


def _unpack(data: bytes) -> dict[str, tuple[bytes, bool]]:
    """The regular files in a source archive, and whether they are executable."""
    files = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            for member in archive:
                path = member.name.partition("/")[2]  # without the top folder
                if not member.isreg() or not (_is_program(path) or path == "CHANGELOG.md"):
                    continue
                if member.size > MAX_FILE or not (source := archive.extractfile(member)):
                    raise UpdateError("the release archive looks wrong, not using it")
                files[path] = (source.read(), bool(member.mode & 0o100))
    except (tarfile.TarError, OSError, EOFError) as error:
        raise UpdateError(f"cannot read the release archive: {error}") from error
    if f"{PACKAGE.name}/__init__.py" not in files:
        raise UpdateError("the release archive does not contain podman-audit")
    return files


def read_archive(data: bytes) -> tuple[dict[str, str], str]:
    """The program's files and the changelog in a source archive. Nothing is written to disk."""
    texts = {path: raw.decode("utf-8", "replace") for path, (raw, _) in _unpack(data).items()}
    changelog = texts.pop("CHANGELOG.md", "")
    return texts, changelog


def newest() -> Version:
    """Ask GitHub for the version of the newest release, without downloading it."""
    try:
        tag = json.loads(_fetch(LATEST))["tag_name"]
    except (ValueError, KeyError, TypeError) as error:
        raise UpdateError("GitHub gave an unexpected answer") from error
    return parse_version(str(tag))


def latest() -> Release:
    """Download the newest release."""
    version = newest()
    data = _fetch(f"{GITHUB_URL}/archive/refs/tags/v{'.'.join(map(str, version))}.tar.gz")
    return Release(version, *read_archive(data), data)


def installed_files(package: Path = PACKAGE) -> dict[str, str]:
    """The files of the running copy."""
    paths = [
        path
        for path in package.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    ]
    launcher = package.parent / LAUNCHER
    if launcher.is_file():
        paths.append(launcher)
    return {
        str(path.relative_to(package.parent)): path.read_text("utf-8", "replace") for path in paths
    }


def changes(release: Release) -> list[str]:
    """What the release changes in the running copy, as the lines of a unified diff."""
    old = installed_files()
    new = dict(release.files)
    if LAUNCHER not in old:  # pipx makes its own
        new.pop(LAUNCHER, None)
    return diff(old, new)


def diff(old: Mapping[str, str], new: Mapping[str, str]) -> list[str]:
    """What changes from ``old`` to ``new``, as the lines of a unified diff."""
    lines: list[str] = []
    for path in sorted({*old, *new}):
        before, after = old.get(path, ""), new.get(path, "")
        if before != after:
            lines += difflib.unified_diff(
                before.splitlines(),
                after.splitlines(),
                f"installed/{path}" if path in old else "(new file)",
                f"release/{path}" if path in new else "(removed)",
                lineterm="",
            )
    return lines


def news(changelog: str, installed: Version = INSTALLED) -> str:
    """The part of the changelog that is newer than ``installed``."""
    headings = [*_HEADING.finditer(changelog)]
    newer = [
        match for match in headings if (int(match[1]), int(match[2]), int(match[3])) > installed
    ]
    if not newer:
        return ""
    rest = [match.start() for match in headings if match.start() > newer[-1].start()]
    return changelog[newer[0].start() : rest[0] if rest else None].strip()


@dataclass(frozen=True)
class Plan:
    """How the running copy is replaced: by commands, or file by file in ``folder``."""

    commands: tuple[tuple[str, ...], ...] = ()
    folder: Path | None = None


def _is_our_clone(folder: Path) -> bool:
    """True for a clone of this project. A folder with other scripts may be a clone, too."""
    if not (folder / ".git").exists() or not shutil.which("git"):
        return False
    origin = subprocess.run(
        ["git", "-C", str(folder), "remote", "get-url", "origin"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=TIMEOUT,
        check=False,
    )
    return origin.stdout.strip().removesuffix(".git").endswith(f"/{NAME}")


def is_uv_tool(prefix: Path) -> bool:
    """True for a copy installed by uv, also where UV_TOOL_DIR is a folder with another name."""
    return prefix.name == NAME and (prefix / "uv-receipt.toml").is_file()


def make_plan(
    release: Release,
    prefix: Path | None = None,
    package: Path = PACKAGE,
    uid: int | None = None,
) -> Plan:
    """Find out how the running copy was installed, and so how to replace it.

    Raises UpdateError if that cannot be done from here.
    """
    prefix = Path(sys.prefix) if prefix is None else prefix
    uid = os.geteuid() if uid is None else uid
    folder = package.parent
    if prefix.parts[-2:] == ("venvs", NAME):
        everyone = prefix.is_relative_to(os.environ.get("PIPX_GLOBAL_HOME", "/opt/pipx"))
        extra = ["--global"] if everyone else []
        plan = Plan((("pipx", "install", "--force", *extra, release.spec),))
        owned = prefix
    elif is_uv_tool(prefix):
        plan = Plan((("uv", "tool", "install", "--force", release.spec),))
        owned = prefix
    elif not (folder / LAUNCHER).is_file():
        raise UpdateError("It is not clear how this copy was installed, so it cannot be updated.")
    elif _is_our_clone(folder):
        git, tag = ("git", "-C", str(folder)), f"v{release.name}"
        plan = Plan(
            ((*git, "fetch", "--no-tags", "origin", "tag", tag), (*git, "merge", "--ff-only", tag))
        )
        owned = folder
    else:
        plan = Plan(folder=folder)
        owned = folder
    owner = owned.stat().st_uid
    if owner != uid:
        # Files of root in the user's copy, or the other way round, would break it.
        try:
            name = pwd.getpwuid(owner).pw_name
        except KeyError:
            name = str(owner)
        raise UpdateError(f"This copy belongs to {name}. Restart as {name} to update it.")
    for command in plan.commands[:1]:
        if not shutil.which(command[0]):
            raise UpdateError(f"{command[0]} is not in PATH, so the update cannot be installed.")
    return plan


def replace_files(release: Release, folder: Path) -> None:
    """Put the release in place of the program in ``folder``. All of it, or nothing.

    Only the launcher and the package are touched: the folder may hold other things. What was
    there before is kept in PREVIOUS.
    """
    program = {path: item for path, item in _unpack(release.data).items() if _is_program(path)}
    if LAUNCHER not in program:
        raise UpdateError("the release archive has no launcher")
    names = (PACKAGE.name, LAUNCHER)
    moved: list[tuple[Path, Path]] = []
    # In the same folder, so that moving is a rename and cannot fail halfway through a file.
    staging = Path(tempfile.mkdtemp(prefix=".podman-audit-new-", dir=folder))
    try:
        for path, (raw, executable) in program.items():
            target = staging / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            target.chmod(0o755 if executable else 0o644)
        kept = staging / "previous"
        kept.mkdir()
        try:
            for name in names:
                for source, target in (
                    (folder / name, kept / name),
                    (staging / name, folder / name),
                ):
                    source.rename(target)
                    moved.append((source, target))
        except OSError:
            for source, target in reversed(moved):
                target.rename(source)
            raise
        # The update is done. Failing to keep the old version does not undo it.
        previous = folder / PREVIOUS
        shutil.rmtree(previous, ignore_errors=True)
        if not previous.exists():
            kept.rename(previous)
    except OSError as error:
        raise UpdateError(f"cannot replace the files: {error}") from error
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def restart_command(args: list[str]) -> list[str] | None:
    """How to start a copy without pipx again: its launcher also installs new requirements."""
    launcher = PACKAGE.parent / LAUNCHER
    return [str(launcher), *args] if launcher.is_file() else None
