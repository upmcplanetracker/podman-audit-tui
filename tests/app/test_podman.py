"""What the pickers are filled with."""

from __future__ import annotations

from pathlib import Path

import pytest

from podman_audit import podman


async def test_snapshot(stub: Path) -> None:
    snapshot = await podman.snapshot()
    assert snapshot.version == "6.2.1"
    assert snapshot.networks == ("media", "web")
    found = {container.name: container for container in snapshot.containers}
    assert [*found] == ["db", "member", "old", "pod1-infra", "web"]  # no scratch, no cut line
    assert found["pod1-infra"].helper
    assert found["web"].unit == "web.service"
    assert not found["old"].running


async def test_container_removed_in_between(stub: Path) -> None:
    (stub / "gone").touch()  # podman inspect exits non-zero but prints the others
    assert len((await podman.snapshot()).containers) == 5


async def test_errors_are_returned(
    stub: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (stub / "fail").touch()
    assert (await podman.snapshot()).error == "Error: stub failure"
    monkeypatch.setenv("PATH", str(tmp_path))
    assert "cannot run podman" in (await podman.snapshot()).error


async def test_hung_podman(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = tmp_path / "podman"
    fake.write_text("#!/bin/sh\nexec sleep 60\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setattr(podman, "TIMEOUT", 0.2)
    assert "did not answer" in (await podman.snapshot()).error
