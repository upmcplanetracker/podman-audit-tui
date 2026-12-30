"""The whole app against a real Podman: the pickers, and all three scripts.

Skipped unless REAL_PODMAN=1. Creates its own containers, named pa<pid>-*, and removes them again.
IMAGE=... uses another busybox image.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from collections.abc import Iterator

import pytest
from textual.widgets import SelectionList

from podman_audit import podman
from podman_audit.app import PodmanAuditApp, Settings
from podman_audit.privileges import identify
from podman_audit.report import plain

pytestmark = pytest.mark.skipif(os.environ.get("REAL_PODMAN") != "1", reason="REAL_PODMAN=1 only")

IMAGE = os.environ.get("IMAGE", "quay.io/libpod/busybox:latest")
PREFIX = f"pa{os.getpid()}"
SOLO, POD, MEMBER = f"{PREFIX}-solo", f"{PREFIX}-pod", f"{PREFIX}-member"
UNIT = f"{PREFIX}-solo.service"


def call(*args: str, check: bool = True) -> str:
    done = subprocess.run(
        ["podman", *args], check=check, stdout=subprocess.PIPE, text=True, timeout=120
    )
    return done.stdout


@pytest.fixture
def containers() -> Iterator[None]:
    """A container of a (pretended) unit on a network of its own, and a pod with one member."""
    try:
        call("network", "create", f"{PREFIX}-net")
        label = f"PODMAN_SYSTEMD_UNIT={UNIT}"
        net = ("--network", f"{PREFIX}-net")
        call("run", "-d", "--name", SOLO, "--label", label, *net, IMAGE, "sleep", "600")
        call("pod", "create", "--name", POD, *net)
        call("run", "-d", "--pod", POD, "--name", MEMBER, IMAGE, "sleep", "600")
        yield
    finally:
        call("rm", "-f", "-t", "0", SOLO, MEMBER, check=False)
        call("pod", "rm", "-f", "-t", "0", POD, check=False)
        call("network", "rm", "-f", f"{PREFIX}-net", check=False)


async def test_snapshot(containers: None) -> None:
    snapshot = await podman.snapshot()
    assert snapshot.error == ""
    assert snapshot.version.split(".")[0] in {"5", "6"}
    assert f"{PREFIX}-net" in snapshot.networks
    found = {container.name: container for container in snapshot.containers}
    assert found[SOLO].unit == UNIT
    assert found[SOLO].running
    assert found[SOLO].networks == f"{PREFIX}-net"
    assert found[MEMBER].pod == POD
    assert not found[MEMBER].helper
    (infra,) = [item for item in snapshot.containers if item.helper and item.pod == POD]
    assert infra.networks == f"{PREFIX}-net"


async def test_every_page_runs(containers: None) -> None:
    app = PodmanAuditApp(identify(), Settings())
    async with app.run_test(size=(160, 50)) as pilot:
        async with asyncio.timeout(180):
            for number, expected in (("1", f"{SOLO} ("), ("2", f" {SOLO} "), ("3", f"- {SOLO} (")):
                await pilot.press(number)
                await pilot.pause()
                page = app.page
                pick = page.query_one("#pick", SelectionList)
                while not pick.option_count:
                    await pilot.pause(0.05)
                pick.deselect_all()
                pick.select(SOLO)
                await pilot.pause()
                await pilot.press("r")
                while page.result is None:
                    await pilot.pause(0.05)
                text = plain(page.result.text)
                assert expected in text, text
                assert MEMBER not in page.result.text
                # users: 4 where podman top cannot see the host's processes (containers in CI)
                assert page.result.code in ({0, 4} if number == "3" else {0}), page.result.text
