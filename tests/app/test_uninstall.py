"""Deleting the running copy. Nothing here touches a real installation."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from podman_audit import cli, uninstall
from podman_audit.uninstall import Removal, UninstallError, make_removal


def place(folder: Path) -> Path:
    """Put a copy in a folder that holds other things too. Returns the package."""
    package = folder / "podman_audit"
    for name in ("podman_audit", ".podman-audit-venv", ".podman-audit-previous"):
        (folder / name).mkdir(parents=True)
        (folder / name / "x").write_text("x")
    (folder / "podman-audit").write_text("launcher")
    (folder / "podman-ip-inspector_2026-12-30_07-05-09.txt").write_text("report")
    (folder / "other-script").write_text("mine")
    return package


def names(folder: Path) -> set[str]:
    return {path.name for path in folder.iterdir()}


KEPT = {"other-script", "podman-ip-inspector_2026-12-30_07-05-09.txt"}


def test_pipx_and_uv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pipx = tmp_path / "pipx/venvs/podman-audit-tui"
    uv = tmp_path / "any/podman-audit-tui"
    pipx.mkdir(parents=True)
    uv.mkdir(parents=True)
    (uv / "uv-receipt.toml").touch()
    monkeypatch.setattr("shutil.which", lambda name: name)
    assert make_removal(pipx).command == ("pipx", "uninstall", "podman-audit-tui")
    assert make_removal(uv).command == ("uv", "tool", "uninstall", "podman-audit-tui")
    monkeypatch.setenv("PIPX_GLOBAL_HOME", str(tmp_path / "pipx"))
    assert make_removal(pipx).command == ("pipx", "uninstall", "--global", "podman-audit-tui")
    with pytest.raises(UninstallError, match="belongs to"):
        make_removal(pipx, uid=os.geteuid() + 1)
    monkeypatch.setattr("shutil.which", lambda _: None)
    with pytest.raises(UninstallError, match="not in PATH"):
        make_removal(pipx)


def test_copy_in_a_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder, links = tmp_path / "bin", tmp_path / "links"
    package = place(folder)
    links.mkdir()
    (links / "podman-audit").symlink_to(folder / "podman-audit")
    monkeypatch.setenv("PATH", f"{links}:{folder}:{os.environ['PATH']}")
    removal = make_removal(folder / ".podman-audit-venv", package)
    assert not removal.command
    uninstall.carry_out(removal)
    assert names(folder) == KEPT
    assert names(links) == set()


def test_unreadable_folder_in_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    package = place(tmp_path)
    lstat = os.lstat

    def refuse(path: str | Path) -> os.stat_result:
        if str(path).startswith("/secret"):
            raise PermissionError(13, "Permission denied")
        return lstat(path)

    monkeypatch.setattr(os, "lstat", refuse)
    monkeypatch.setenv("PATH", f"/secret:{os.environ['PATH']}")
    assert make_removal(tmp_path, package).paths


def test_linked_package_folder(tmp_path: Path) -> None:
    package = place(tmp_path / "bin")
    package.rename(tmp_path / "elsewhere")
    package.symlink_to(tmp_path / "elsewhere")
    uninstall.carry_out(make_removal(tmp_path, package))
    assert names(tmp_path / "bin") == KEPT
    assert (tmp_path / "elsewhere/x").exists()  # only the link went


def test_git(tmp_path: Path) -> None:
    package = place(tmp_path)
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    # Somebody's own repository, where this copy just lies around.
    assert make_removal(tmp_path, package).paths
    subprocess.run(["git", "-C", tmp_path, "add", "podman-audit"], check=True)
    with pytest.raises(UninstallError, match="git checkout"):
        make_removal(tmp_path, package)
    (tmp_path / "podman-audit").unlink()
    with pytest.raises(UninstallError, match="not clear how"):
        make_removal(tmp_path, package)


def test_questions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    marker = tmp_path / "marker"
    marker.touch()
    monkeypatch.setattr(uninstall, "make_removal", lambda: Removal(paths=(marker,)))
    monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)
    assert uninstall.uninstall() == 1
    assert "--yes" in capsys.readouterr().err
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _: "")
    assert uninstall.uninstall() == 1
    assert marker.exists()
    monkeypatch.setattr("builtins.input", lambda _: "Yes")
    assert uninstall.uninstall() == 0
    assert not marker.exists()
    monkeypatch.setattr(uninstall, "make_removal", lambda: Removal(command=("false",)))
    assert uninstall.uninstall(yes=True) == 1
    assert "false failed" in capsys.readouterr().err


def test_command_line(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = []
    monkeypatch.setattr(uninstall, "uninstall", lambda yes: asked.append(yes) or 0)
    for args in (["--uninstall"], ["--uninstall", "-y"]):
        with pytest.raises(SystemExit) as stop:
            cli.main(args)
        assert stop.value.code == 0
    assert asked == [False, True]
    for args in (["--uninstall", "ip"], ["--yes"]):
        with pytest.raises(SystemExit) as stop:
            cli.main(args)
        assert stop.value.code == 2
