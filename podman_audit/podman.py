"""What the app itself asks Podman: containers and networks for the pickers, and the version.

Only fields that look the same in Podman 5 and 6 are used. Labels are read with
``container inspect``: in ``podman ps`` templates they are a map in 5.x and a string in 6.x.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

TIMEOUT = 30.0  # seconds per call
_PS = "{{.ID}}|{{.Names}}|{{.State}}|{{.Networks}}|{{.PodName}}|eol"
_SCRATCH = "io.github.upmcplanetracker.inspect-container-users.scratch"
_INSPECT = (
    "{{.ID}}|{{or .IsInfra .IsService}}|"
    '{{index .Config.Labels "PODMAN_SYSTEMD_UNIT"}}|'
    f'{{{{index .Config.Labels "{_SCRATCH}"}}}}|eol'
)
_FULL_PS = 6
_FULL_INSPECT = 5


class PodmanError(RuntimeError):
    """Podman is missing, failed or did not answer. The text is shown to the user."""


@dataclass(frozen=True)
class Container:
    """A container as the pickers show it."""

    name: str
    state: str
    networks: str
    pod: str
    unit: str = ""
    helper: bool = False  # a pod's infra or service container

    @property
    def running(self) -> bool:
        """True if the container is running."""
        return self.state == "running"


@dataclass(frozen=True)
class Snapshot:
    """Everything the pickers need, or the reason there is nothing."""

    containers: tuple[Container, ...] = ()
    networks: tuple[str, ...] = ()
    version: str = ""
    error: str = ""


async def _podman(*args: str, partial: bool = False) -> str:
    """Run podman and return its output. ``partial``: output counts even if podman failed."""
    try:
        process = await asyncio.create_subprocess_exec(
            "podman",
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as error:
        raise PodmanError(f"cannot run podman: {error.strerror}") from error
    try:
        out, err = await asyncio.wait_for(process.communicate(), TIMEOUT)
    except (TimeoutError, asyncio.CancelledError) as error:
        if process.returncode is None:
            process.kill()
        await process.wait()
        if isinstance(error, asyncio.CancelledError):
            raise
        raise PodmanError(f"podman did not answer within {TIMEOUT:.0f} seconds") from error
    if process.returncode and not partial:
        lines = err.decode(errors="replace").strip().splitlines()
        raise PodmanError(lines[-1] if lines else f"podman {args[0]} failed")
    return out.decode(errors="replace")


def parse_containers(ps: str, inspect: str) -> tuple[Container, ...]:
    """Combine ``podman ps`` and ``podman container inspect`` output, sorted by name.

    Lines without the end marker were cut off and are skipped, and so are the containers that
    ``inspect-container-users`` creates (and never starts) to read files from an image.
    """
    details: dict[str, tuple[bool, str]] = {}
    scratch = set()
    for line in inspect.splitlines():
        fields = line.split("|")
        if len(fields) == _FULL_INSPECT and fields[-1] == "eol":
            details[fields[0]] = (fields[1] == "true", fields[2])
            if fields[3]:
                scratch.add(fields[0])
    containers = []
    for line in ps.splitlines():
        fields = line.split("|")
        if len(fields) != _FULL_PS or fields[-1] != "eol":
            continue
        ident, name, state, networks, pod, _ = fields
        if ident in scratch:
            continue
        helper, unit = details.get(ident, (False, ""))
        containers.append(Container(name, state.lower(), networks, pod, unit, helper))
    return tuple(sorted(containers, key=lambda container: container.name.lower()))


async def _containers() -> tuple[Container, ...]:
    ps = await _podman("ps", "-a", "--no-trunc", "--format", _PS)
    idents: Sequence[str] = [line.split("|")[0] for line in ps.splitlines() if "|" in line]
    # A container removed in between makes podman fail, but the others are still printed.
    inspect = ""
    if idents:
        inspect = await _podman("container", "inspect", "--format", _INSPECT, *idents, partial=True)
    return parse_containers(ps, inspect)


async def _networks() -> tuple[str, ...]:
    return tuple(sorted((await _podman("network", "ls", "-q")).split()))


async def _version() -> str:
    return (await _podman("version", "--format", "{{.Client.Version}}")).strip()


async def snapshot() -> Snapshot:
    """Ask Podman for everything at once. Never raises: errors end up in the result."""
    try:
        version, containers, networks = await asyncio.gather(_version(), _containers(), _networks())
    except PodmanError as error:
        return Snapshot(error=str(error))
    return Snapshot(containers, networks, version)
