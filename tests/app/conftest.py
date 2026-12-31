"""A fake Podman, and fake scripts that print the arguments they got."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest

from podman_audit import app as app_module
from podman_audit import clipboard, update
from podman_audit.app import PodmanAuditApp, Settings
from podman_audit.privileges import Identity, User
from podman_audit.tools import Tool

HERE = Path(__file__).parent
PS = """\
1|web|running|web||eol
2|db|running|web,media||eol
3|old|exited|||eol
4|pod1-infra|running|web|pod1|eol
5|member|running||pod1|eol
6|scratch|created|||eol
7|cut|runn
"""
INSPECT = """\
1|false|web.service||eol
2|false|||eol
3|false|old.service||eol
4|true|||eol
5|false|||eol
6|false||1|eol
"""


@pytest.fixture
def stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put the fake podman first in PATH and return the folder with its answers."""
    folder = tmp_path / "stub"
    folder.mkdir()
    (folder / "ps").write_text(PS)
    (folder / "inspect").write_text(INSPECT)
    monkeypatch.setenv("STUB", str(folder))
    monkeypatch.setenv("PATH", f"{HERE / 'stub'}:{os.environ['PATH']}")
    return folder


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """An empty home folder."""
    folder = tmp_path / "home"
    folder.mkdir()
    return folder


@pytest.fixture
def identity(home: Path) -> Identity:
    """A normal user."""
    return Identity(User("anna", 1000, 1000, home), None)


@pytest.fixture
def script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Replace all three scripts by one that a test can write; by default it prints its args."""
    path = tmp_path / "script"
    path.write_text('printf "arg:%s\\n" "$@"\n')
    monkeypatch.setattr(Tool, "path", property(lambda _: path))
    return path


@pytest.fixture
def copied(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Collect what the app copies."""
    texts: list[str] = []

    def copy(text: str) -> bool:
        texts.append(text)
        return True

    monkeypatch.setattr(clipboard, "copy", copy)
    return texts


@pytest.fixture
def app(stub: Path, script: Path, copied: list[str], identity: Identity) -> PodmanAuditApp:
    """The app with everything around it faked."""
    return PodmanAuditApp(identity, Settings())


@pytest.fixture
def root_app(stub: Path, script: Path, copied: list[str], home: Path) -> PodmanAuditApp:
    """The app as root, started by a normal user."""
    caller = User("anna", 1000, 1000, home)
    return PodmanAuditApp(
        Identity(User("root", 0, 0, Path("/root")), caller), replace(Settings(), page="users")
    )


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never ask GitHub from a test: as if there was no network."""

    def fail() -> update.Version:
        raise update.UpdateError("cannot reach GitHub: test")

    monkeypatch.setattr(update, "newest", fail)


@pytest.fixture(autouse=True)
def no_real_sudo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never start sudo from a test."""
    monkeypatch.setattr(app_module.PodmanAuditApp, "_sudo_works", lambda _: True)
