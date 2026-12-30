"""Finding, comparing and installing a release. Nothing here uses the network."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import tarfile
from pathlib import Path

import pytest

from podman_audit import GITHUB_URL, update
from podman_audit.update import Release, UpdateError

NEWEST = update.newest  # the real one: conftest.py replaces it
CHANGELOG = "# Changelog\n\n## v1.3.0\n\nthree\n\n## v1.2.0\n\ntwo\n\n## v1.1.0\n\none\n"
FILES = {
    "podman-audit": "launcher\n",
    "podman_audit/__init__.py": "new\n",
    "podman_audit/scripts/x": "a\nb\n",
}


def archive(files: dict[str, str]) -> bytes:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as target:
        for name, text in files.items():
            info = tarfile.TarInfo(f"podman-audit-tui-1.3.0/{name}")
            info.size = len(text)
            info.mode = 0o755 if name == "podman-audit" else 0o600
            target.addfile(info, io.BytesIO(text.encode()))
        link = tarfile.TarInfo("podman-audit-tui-1.3.0/podman_audit/link")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        target.addfile(link)
    return data.getvalue()


GOOD = archive(
    {
        **FILES,
        "CHANGELOG.md": CHANGELOG,
        "README.md": "not part of the program",
        "podman_audit/../../escape": "x",
    }
)


def test_versions_compare_as_numbers() -> None:
    assert update.parse_version("v1.10.0") > update.parse_version("v1.9.3")
    for tag in ("1.0.0", "v1.0", "v1.0.0-rc1", "../v1.0.0", "v1.0.0\n"):
        with pytest.raises(UpdateError, match="unexpected release name"):
            update.parse_version(tag)


def test_latest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update, "newest", NEWEST)
    asked = []

    def fetch(url: str) -> bytes:
        asked.append(url)
        return json.dumps({"tag_name": "v1.3.0"}).encode() if url == update.LATEST else GOOD

    monkeypatch.setattr(update, "_fetch", fetch)
    release = update.latest()
    address = f"{GITHUB_URL}/archive/refs/tags/v1.3.0.tar.gz"
    assert asked == [
        "https://api.github.com/repos/upmcplanetracker/podman-audit-tui/releases/latest",
        address,
    ]
    assert release.files == FILES  # no README, no link
    assert release.name == "1.3.0"
    # What gets installed is what was compared.
    assert release.spec == f"{address}#sha256={hashlib.sha256(GOOD).hexdigest()}"


@pytest.mark.parametrize("answer", [b"", b"[]", b"{}", b"<html>"])
def test_odd_answers(monkeypatch: pytest.MonkeyPatch, answer: bytes) -> None:
    monkeypatch.setattr(update, "newest", NEWEST)
    monkeypatch.setattr(update, "_fetch", lambda _: answer)
    with pytest.raises(UpdateError, match="unexpected answer"):
        update.latest()


@pytest.mark.parametrize("data", [b"", b"junk", GOOD[:200], archive({"README.md": "x"})])
def test_odd_archives(data: bytes) -> None:
    with pytest.raises(UpdateError, match="release archive"):
        update.read_archive(data)


def test_no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update, "newest", NEWEST)
    monkeypatch.setattr(update, "LATEST", "https://127.0.0.1:1/")
    for name in ("https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(UpdateError, match="cannot reach GitHub"):
        update.latest()


def test_diff() -> None:
    assert update.diff(FILES, FILES) == []
    old = {**FILES, "a_old": "x\n", "podman_audit/scripts/x": "a\n"}
    lines = update.diff(old, FILES)
    assert lines[:2] == ["--- installed/a_old", "+++ (removed)"]
    assert "--- installed/podman_audit/scripts/x" in lines
    assert lines[-1] == "+b"
    assert update.diff({}, {"n": "x\n"})[:2] == ["--- (new file)", "+++ release/n"]


def test_installed_files() -> None:
    files = update.installed_files()
    wanted = ("app.py", "app.tcss", "scripts/podman-ip-inspector", "instructions/ip.md")
    assert {"podman-audit", *(f"podman_audit/{name}" for name in wanted)} <= {*files}
    assert not [name for name in files if name.endswith(".pyc")]


def test_news() -> None:
    assert update.news(CHANGELOG, (1, 1, 0)) == "## v1.3.0\n\nthree\n\n## v1.2.0\n\ntwo"
    assert update.news(CHANGELOG, (1, 3, 0)) == ""
    assert update.news(CHANGELOG, (0, 9, 0)).endswith("one")


def test_changelog_has_the_current_version() -> None:
    text = (Path(__file__).parents[2] / "CHANGELOG.md").read_text()
    heading = f"## v{'.'.join(map(str, update.INSTALLED))}"
    assert text.split("\n## ")[1].splitlines()[0] == heading.removeprefix("## ")


RELEASE = Release((1, 3, 0), FILES, CHANGELOG, GOOD)


def test_plan_for_pipx_and_uv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    pipx = tmp_path / "pipx/venvs/podman-audit-tui"
    uv = tmp_path / "any/podman-audit-tui"  # UV_TOOL_DIR can be any folder
    for folder in (pipx, uv):
        folder.mkdir(parents=True)
    (uv / "uv-receipt.toml").touch()
    spec = RELEASE.spec
    assert update.make_plan(RELEASE, pipx).commands == (("pipx", "install", "--force", spec),)
    assert update.make_plan(RELEASE, uv).commands == (("uv", "tool", "install", "--force", spec),)
    monkeypatch.setenv("PIPX_GLOBAL_HOME", str(tmp_path / "pipx"))
    assert update.make_plan(RELEASE, pipx).commands[0][3] == "--global"
    with pytest.raises(UpdateError, match="belongs to"):
        update.make_plan(RELEASE, pipx, uid=os.geteuid() + 1)
    monkeypatch.setattr("shutil.which", lambda _: None)
    with pytest.raises(UpdateError, match="not in PATH"):
        update.make_plan(RELEASE, pipx)


def place(folder: Path) -> Path:
    """Put an old copy in a folder that holds other things too. Returns the package."""
    package = folder / "podman_audit"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("old\n")
    (package / "gone.py").write_text("old\n")
    (folder / "podman-audit").write_text("old launcher\n")
    (folder / "other-script").write_text("mine\n")
    return package


def test_plan_for_a_copy(tmp_path: Path) -> None:
    package = place(tmp_path)
    assert update.make_plan(RELEASE, tmp_path, package) == update.Plan(folder=tmp_path)
    with pytest.raises(UpdateError, match="belongs to"):
        update.make_plan(RELEASE, tmp_path, package, uid=os.geteuid() + 1)
    # A folder of scripts that is somebody's own repository is not a clone of this one.
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    assert update.make_plan(RELEASE, tmp_path, package).folder == tmp_path
    origin = ("git", "-C", tmp_path, "remote", "add", "origin")
    subprocess.run([*origin, f"{GITHUB_URL}.git"], check=True)
    plan = update.make_plan(RELEASE, tmp_path, package)
    assert plan.folder is None
    assert [command[3] for command in plan.commands] == ["fetch", "merge"]
    assert plan.commands[1][-2:] == ("--ff-only", "v1.3.0")
    (tmp_path / "podman-audit").unlink()
    with pytest.raises(UpdateError, match="not clear how"):
        update.make_plan(RELEASE, tmp_path, package)


def contents(folder: Path) -> dict[str, str]:
    return {
        str(path.relative_to(folder)): path.read_text()
        for path in folder.rglob("*")
        if path.is_file()
    }


def test_replace_files(tmp_path: Path) -> None:
    place(tmp_path)
    update.replace_files(RELEASE, tmp_path)
    after = contents(tmp_path)
    old = {name: after.pop(name) for name in [*after] if name.startswith(update.PREVIOUS)}
    assert after == {**FILES, "other-script": "mine\n"}  # gone.py is gone
    assert (tmp_path / "podman-audit").stat().st_mode & 0o777 == 0o755
    assert old[f"{update.PREVIOUS}/podman-audit"] == "old launcher\n"
    assert old[f"{update.PREVIOUS}/podman_audit/gone.py"] == "old\n"
    update.replace_files(RELEASE, tmp_path)  # now there is a previous version already
    after = contents(tmp_path)
    assert after[f"{update.PREVIOUS}/podman-audit"] == "launcher\n"
    assert f"{update.PREVIOUS}/podman_audit/gone.py" not in after


def test_failed_replacement_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    place(tmp_path)
    before = contents(tmp_path)
    rename = Path.rename
    calls = []

    def fail(self: Path, target: Path) -> Path:
        calls.append(self)
        if len(calls) == 4:  # both old parts are away, one new part is in place
            raise OSError(28, "No space left on device")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(UpdateError, match="No space left"):
        update.replace_files(RELEASE, tmp_path)
    assert contents(tmp_path) == before
    bare = Release((1, 3, 0), {}, "", archive({"podman_audit/__init__.py": "x"}))
    with pytest.raises(UpdateError, match="no launcher"):
        update.replace_files(bare, tmp_path)
    assert contents(tmp_path) == before
