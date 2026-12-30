"""The app, driven headless with a fake podman and fake scripts."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import Button, Checkbox, Input, Select, SelectionList, Static, TabbedContent

from podman_audit import GITHUB_URL, clipboard, update
from podman_audit.app import (
    PodmanAuditApp,
    Restart,
    ToolPage,
    computer_name,
    install,
)
from podman_audit.screens import InstructionsScreen, UpdateScreen
from podman_audit.tools import TOOLS
from podman_audit.widgets import Key

SIZE = (120, 45)
AppPilot = Pilot[Restart]


async def until(pilot: AppPilot, condition: Callable[[], bool]) -> None:
    """Wait for something that happens in the background."""
    async with asyncio.timeout(10):
        while not condition():
            await pilot.pause(0.02)
    await pilot.pause()


async def ready(pilot: AppPilot) -> ToolPage:
    """Wait for the containers and return the current page."""
    app = pilot.app
    assert isinstance(app, PodmanAuditApp)
    pick = app.page.query_one("#pick", SelectionList)
    await until(pilot, lambda: pick.option_count > 0)
    return app.page


async def run(pilot: AppPilot, page: ToolPage) -> str:
    """Press Run, wait for the end and return the output."""
    await pilot.click(page.query_one("#run", Button))
    await until(pilot, lambda: page.result is not None)
    assert page.result
    return page.result.text


def said(app: PodmanAuditApp) -> list[str]:
    """The messages at the bottom right."""
    return [note.message for note in app._notifications]


def key(app: PodmanAuditApp, action: str) -> Key:
    """A key in the bar at the bottom."""
    return next(key for key in app.query(Key) if key.action == action)


def shown(page: ToolPage, ident: str) -> str:
    return str(page.query_one(ident, Static).render())


async def test_all_containers_by_default(app: PodmanAuditApp) -> None:
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        pick = page.query_one("#pick", SelectionList)
        assert sorted(pick.selected) == ["db", "member", "pod1-infra", "web"]
        assert await run(pilot, page) == "arg:--color\n"  # no filter
        assert "Exit 0: success" in shown(page, "#status")


async def test_pages_list_the_containers_that_fit(app: PodmanAuditApp) -> None:
    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot)
        names = {
            page.tool.key: sorted(page.query_one("#pick", SelectionList).selected)
            for page in app.query(ToolPage)
        }
    assert names["network"] == ["db", "member", "web"]
    assert names["users"] == ["db", "member", "old", "web"]


async def test_none_some_all(app: PodmanAuditApp) -> None:
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        page.query_one("#containers").collapsed = False  # type: ignore[attr-defined]
        await pilot.pause()
        await pilot.click("#page-ip #none")
        assert "Tick at least one container" in shown(page, "#command")
        await pilot.click("#page-ip #run")
        await pilot.pause()
        assert page.result is None  # refused
        await pilot.pause(0.5)  # a second click right away would count as a double click
        page.query_one("#pick", SelectionList).select("web")
        await pilot.pause()
        assert "Containers: 1 of 4" in page.query_one("#containers").title  # type: ignore[attr-defined]
        assert await run(pilot, page) == "arg:--color\narg:-c\narg:web\n"
        await pilot.click("#page-ip #all")
        assert page.chosen() is None


async def test_refresh_keeps_the_choice(app: PodmanAuditApp, stub: Path) -> None:
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        pick = page.query_one("#pick", SelectionList)
        pick.deselect("db")
        ps = (stub / "ps").read_text()
        (stub / "ps").write_text(ps.replace("1|web|", "9|new|"))
        await pilot.press("f5")
        await until(pilot, lambda: pick.option_count == 4 and "new" not in pick.selected)
        await until(pilot, lambda: page.chosen() == ["member", "pod1-infra"])
        pick.select_all()
        (stub / "ps").write_text(ps)
        await pilot.press("f5")
        await until(pilot, lambda: "web" in pick.selected)
        assert page.chosen() is None  # everything stays everything


async def test_flags(app: PodmanAuditApp) -> None:
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        await pilot.click("#page-ip #flag-map")
        await pilot.click("#page-ip #flag-no-color")
        assert not page.query_one("#flag-color", Checkbox).value  # one or the other
        page.query_one("#value-network", Select).value = "media"
        await pilot.pause()
        assert page.query_one("#flag-network", Checkbox).value  # ticked by choosing
        assert shown(page, "#command") == "$ podman-audit ip -m --no-color -n media"
        await pilot.press("3")
        await pilot.pause()
        page = app.page
        page.query_one("#value-log-dir", Input).value = "~/logs"
        await pilot.pause()
        assert f"--log-dir {app.identity.user.home}/logs" in shown(page, "#command")
        page.query_one("#value-log-dir", Input).value = ""
        await pilot.pause()
        assert "--log-dir" not in shown(page, "#command")


async def test_every_flag_is_on_its_page(app: PodmanAuditApp) -> None:
    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot)
        assert [page.tool for page in app.query(ToolPage)] == [*TOOLS]
        for page in app.query(ToolPage):
            for flag in page.tool.flags:
                assert page.query_one(f"#flag-{flag.key}", Checkbox).value is flag.ticked


async def test_unticked_boxes_are_empty(app: PodmanAuditApp) -> None:
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        box = page.query_one("#flag-map", Checkbox)
        assert "X" not in str(box.render()).split("-m")[0]
        box.value = True
        assert "X" in str(box.render()).split("-m")[0]


async def test_save(app: PodmanAuditApp, home: Path, tmp_path: Path) -> None:
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        await run(pilot, page)
        await pilot.press("s")
        (saved,) = home.iterdir()
        assert re.fullmatch(r"podman-ip-inspector_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d\.txt", saved.name)
        assert "arg:--color" in saved.read_text()

        other = tmp_path / "my reports"
        other.mkdir()
        page.query_one("#folder", Input).value = str(other)
        page.query_one("#name", Input).value = "my report"
        page.query_one("#computer", Checkbox).value = True
        await pilot.pause()
        page.save()
        (saved,) = other.iterdir()
        assert saved.name.startswith(f"my_report_{computer_name()}_")
        assert " " not in saved.name
        # The settings hold for the other pages, except the name.
        users = app.query_one("#page-users", ToolPage)
        assert users.folder == other
        assert users.computer == computer_name()
        assert users.query_one("#name", Input).value == "inspect-container-users"


async def test_autosave_and_missing_folder(app: PodmanAuditApp, home: Path) -> None:
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        page.query_one("#autosave", Checkbox).value = True
        await run(pilot, page)
        assert len([*home.iterdir()]) == 1
        page.query_one("#folder", Input).value = "/does/not/exist"
        page.save()
        await pilot.pause()
        assert any("no such folder" in note.message for note in app._notifications)


async def test_copy_all_has_no_colors(app: PodmanAuditApp, script: Path, copied: list[str]) -> None:
    script.write_text(r"printf '\033[32mgreen\033[0m\033]52;c;eA==\007\n'")
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        await run(pilot, page)
        await pilot.press("c")
        assert copied == ["green\n"]


async def test_mouse_selection_can_be_copied(app: PodmanAuditApp, copied: list[str]) -> None:
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        await run(pilot, page)
        await pilot.mouse_down("#page-ip #text", offset=(0, 0))
        await pilot.hover("#page-ip #text", offset=(3, 0))
        await pilot.mouse_up("#page-ip #text", offset=(3, 0))
        await pilot.press("ctrl+c")
        assert len(copied) == 1
        assert copied[0].startswith("arg")


async def test_long_lines(app: PodmanAuditApp, script: Path, copied: list[str]) -> None:
    line = " ".join(f"word{number}" for number in range(60))
    script.write_text(f"echo '{line}'\n")
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        await run(pilot, page)
        assert page.query_one("#text").size.height <= 2  # tables scroll sideways
        await pilot.press("3")
        await pilot.pause()
        page = await ready(pilot)
        await run(pilot, page)
        assert page.query_one("#text").size.height > 3  # text wraps
        await pilot.press("c")
        assert copied == [f"{line}\n"]  # but is copied as it was


async def test_stop(app: PodmanAuditApp, script: Path, tmp_path: Path) -> None:
    script.write_text(
        f"trap 'echo cleaned > {tmp_path}/cleaned; exit 143' TERM\necho begin\nsleep 30 & wait\n"
    )
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        page.query_one("#autosave", Checkbox).value = True
        await pilot.press("r")
        await until(pilot, lambda: "begin" in shown(page, "#text"))
        assert page.query_one("#run", Button).has_class("off")
        await pilot.click("#page-ip #stop")
        await until(pilot, lambda: page.result is not None)
        assert "stopped, output is incomplete" in shown(page, "#status")
        assert (tmp_path / "cleaned").exists()
        assert not page.query_one("#run", Button).has_class("off")
        assert str(page.query_one("#stop", Button).label) == "Stop"
        assert not [*app.identity.user.home.iterdir()]  # half a report is not autosaved


async def test_quit_stops_the_script(app: PodmanAuditApp, script: Path, tmp_path: Path) -> None:
    script.write_text(
        f"trap 'touch {tmp_path}/cleaned; exit 1' TERM\necho begin\nsleep 30 & wait\n"
    )
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        await pilot.press("r")
        await until(pilot, lambda: "begin" in shown(page, "#text"))
        await pilot.press("q")
        await until(pilot, (tmp_path / "cleaned").exists)


async def test_failure_is_explained(app: PodmanAuditApp, script: Path) -> None:
    script.write_text("echo 'ERROR: x' >&2; exit 2")
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        assert "ERROR: x" in await run(pilot, page)  # stderr is part of the output
        assert "Exit 2: a network or container was not found" in shown(page, "#status")


async def test_podman_failure_is_shown(app: PodmanAuditApp, stub: Path) -> None:
    (stub / "fail").touch()
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: any("stub failure" in n.message for n in app._notifications))


async def test_instructions(app: PodmanAuditApp) -> None:
    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot)
        await pilot.press("question_mark")
        assert isinstance(app.screen, InstructionsScreen)
        await pilot.press("r", "2")  # page keys do nothing here
        assert app.query_one(TabbedContent).active == "tab-ip"
        await until(pilot, lambda: "--help" in str(app.screen.query_one("#help", Static).render()))
        await pilot.press("escape")
        assert not isinstance(app.screen, InstructionsScreen)


async def test_instructions_opened_before_podman_answers(app: PodmanAuditApp) -> None:
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("question_mark")
        assert isinstance(app.screen, InstructionsScreen)
        pick = app.screen_stack[0].query_one("#page-ip #pick", SelectionList)
        await until(pilot, lambda: pick.option_count == 4)
        await pilot.press("escape")


async def test_closed_before_podman_answers(app: PodmanAuditApp) -> None:
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("q")


@pytest.mark.parametrize("width", [80, 120, 200])
async def test_github_link_is_at_the_top_right(
    app: PodmanAuditApp, copied: list[str], width: int
) -> None:
    async with app.run_test(size=(width, 30)) as pilot:
        await ready(pilot)
        link = app.query_one("#github")
        assert link.region.y == 0
        assert width - 2 <= link.region.right <= width
        await pilot.click("#github")
        await pilot.pause()
        assert copied in ([GITHUB_URL], [])  # copied, or opened on a desktop


async def test_restart_as_root_and_back(app: PodmanAuditApp, home: Path) -> None:
    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot)
        await pilot.press("2")
        await pilot.click("#switch")
        await pilot.pause()
    assert app.return_value
    assert app.return_value.root
    assert app.return_value.settings.as_args() == ["--page", "network", "--save-dir", str(home)]


async def test_root_is_obvious_and_can_go_back(root_app: PodmanAuditApp, home: Path) -> None:
    async with root_app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        assert root_app.query_one("#bar").has_class("root")
        assert page.folder == home  # not /root
        assert "--root" in shown(page, "#command")
        await pilot.click("#switch")
        await pilot.pause()
    assert root_app.return_value
    assert not root_app.return_value.root


async def test_no_restart_while_running(app: PodmanAuditApp, script: Path) -> None:
    script.write_text("echo begin; sleep 30")
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        await pilot.press("r")
        await until(pilot, lambda: "begin" in shown(page, "#text"))
        await pilot.click("#switch")
        await pilot.pause()
        assert app.return_value is None
        page.stop()
        await until(pilot, lambda: not page.running)


BLOCK = "echo begin; while [ ! -e {} ]; do sleep 0.05; done; echo end"


async def test_busy(app: PodmanAuditApp, script: Path, tmp_path: Path, copied: list[str]) -> None:
    script.write_text(BLOCK.format(tmp_path / "go"))
    blocked = ("run", "copy_all", "save", "plain_view", "update")
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        assert key(app, "stop").has_class("off")
        assert key(app, "save").has_class("off")  # nothing to save yet
        assert not key(app, "run").has_class("off")
        await pilot.press("x", "s")
        await pilot.pause()
        assert said(app) == ["Nothing is running", "Nothing here yet, press Run (r) first"]

        await pilot.press("r")
        await until(pilot, lambda: "begin" in shown(page, "#text"))
        assert not key(app, "stop").has_class("off")
        for action in blocked:
            assert key(app, action).has_class("off"), action
            app._answered = ("", 0)
            await pilot.press(key(app, action).key)
            await pilot.pause()
            assert said(app)[-1] == "Busy, try again when the job is done", action
        assert app.screen is app.screen_stack[0]
        count = len(said(app))
        await pilot.click("#page-ip #save")  # the buttons answer too, but not twice in a row
        assert len(said(app)) == count
        app._answered = ("", 0)
        await pilot.click("#page-ip #copy_all")
        await pilot.pause()
        assert len(said(app)) == count + 1
        assert copied == []

        # Another page can run its own job, but nothing may take the terminal away from this one.
        await pilot.press("2")
        await pilot.pause()
        assert not key(app, "run").has_class("off")
        await pilot.press("p")
        await pilot.pause()
        assert said(app)[-1] == "Busy, try again when the job on IP addresses is done"
        await pilot.press("1")

        (tmp_path / "go").touch()
        await until(pilot, lambda: page.result is not None)
        for action in blocked:
            assert not key(app, action).has_class("off"), action
        assert key(app, "stop").has_class("off")


async def test_clock_and_progress(app: PodmanAuditApp, script: Path, tmp_path: Path) -> None:
    step = 'echo "3 10 web: reading its image" > "$PODMAN_AUDIT_PROGRESS"\n'
    script.write_text(step + BLOCK.format(tmp_path / "go"))
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        line = page.query_one("#progress", Static)
        assert not line.display
        await pilot.press("r")
        await until(pilot, lambda: "30%  3 of 10" in shown(page, "#progress"))
        assert line.display
        assert "Now: web: reading its image" in shown(page, "#progress")
        await until(pilot, lambda: shown(page, "#status") == "Running 0:01")
        assert page.query_one("#output").size.height > 5
        (tmp_path / "go").touch()
        await until(pilot, lambda: page.result is not None)
        assert not line.display
        assert "Exit 0" in shown(page, "#status")


async def test_progress_file_is_removed(app: PodmanAuditApp, script: Path) -> None:
    script.write_text('echo "$PODMAN_AUDIT_PROGRESS"\n')
    async with app.run_test(size=SIZE) as pilot:
        path = Path((await run(pilot, await ready(pilot))).strip())
        assert path.name.startswith("podman-audit-")
        assert not path.exists()


async def test_long_output_ends_at_the_top(app: PodmanAuditApp, script: Path) -> None:
    script.write_text("for i in 1 2 3 4; do seq 100; sleep 0.3; done\n")
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        output = page.query_one("#output")
        await pilot.press("r")
        await until(pilot, lambda: output.scroll_y > 50)  # follows while running
        await until(pilot, lambda: page.result is not None)
        await pilot.pause(0.3)
        assert output.scroll_y == 0


async def test_keys_flash(app: PodmanAuditApp) -> None:
    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot)
        await pilot.press("f5")
        assert key(app, "refresh").has_class("flash")
        await until(pilot, lambda: not key(app, "refresh").has_class("flash"))
        await pilot.click(key(app, "refresh"))  # a click is the same as the key
        await until(pilot, lambda: key(app, "refresh").has_class("flash"))


async def test_options_key_shows_the_state(app: PodmanAuditApp) -> None:
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)
        assert key(app, "options").has_class("on")
        await pilot.press("o")
        assert not page.query_one(".settings").display
        assert not key(app, "options").has_class("on")
        await pilot.press("2")  # every page has its own
        await pilot.pause()
        assert key(app, "options").has_class("on")


async def test_refresh_says_what_it_found(app: PodmanAuditApp, stub: Path) -> None:
    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot)
        assert said(app) == []  # not at the start
        await pilot.press("f5")
        await until(pilot, lambda: bool(said(app)))
        assert said(app)[-1] == "Refreshed: 4 containers, nothing new"
        (stub / "ps").write_text((stub / "ps").read_text().replace("1|web|", "9|new|"))
        await pilot.press("f5")
        await until(pilot, lambda: len(said(app)) > 1)
        assert said(app)[-1] == "Refreshed: 4 containers, new: new; gone: web"


async def test_all_extra_follows_its_five(app: PodmanAuditApp) -> None:
    five = ("driver", "gateway", "dns", "internal", "mac")
    async with app.run_test(size=SIZE) as pilot:
        page = await ready(pilot)

        def boxes() -> list[bool]:
            return [page.query_one(f"#flag-{name}", Checkbox).value for name in five]

        await pilot.click("#page-ip #flag-all-extra")
        await pilot.pause()
        assert boxes() == [True] * 5
        assert shown(page, "#command") == "$ podman-audit ip -a --color"
        await pilot.click("#page-ip #flag-dns")
        await pilot.pause()
        assert not page.query_one("#flag-all-extra", Checkbox).value
        assert boxes() == [True, True, False, True, True]
        assert shown(page, "#command") == "$ podman-audit ip -d -g --internal --mac --color"
        await pilot.click("#page-ip #flag-dns")
        await pilot.pause()
        assert page.query_one("#flag-all-extra", Checkbox).value
        await pilot.click("#page-ip #flag-all-extra")
        await pilot.pause()
        assert boxes() == [False] * 5


def offer(monkeypatch: pytest.MonkeyPatch, version: tuple[int, int, int], **files: str) -> None:
    """Pretend that GitHub has this release."""
    text = f"## v{'.'.join(map(str, version))}\n\nNews here.\n"
    release = update.Release(version, {**update.installed_files(), **files}, text, b"")
    monkeypatch.setattr(update, "latest", lambda: release)
    monkeypatch.setattr(update, "make_plan", lambda _: update.Plan((("true",),)))


async def headline(app: PodmanAuditApp, pilot: AppPilot) -> str:
    """Open the update window and return its first line once GitHub has answered."""
    await pilot.press("u")
    await pilot.pause()
    assert isinstance(app.screen, UpdateScreen)
    line = app.screen.query_one("#headline", Static)
    await until(pilot, lambda: "Asking" not in str(line.render()))
    return str(line.render())


async def test_update(app: PodmanAuditApp, monkeypatch: pytest.MonkeyPatch) -> None:
    offer(monkeypatch, (99, 0, 0), extra="added line\n")
    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot)
        assert "→ 99.0.0" in await headline(app, pilot)
        assert "News here." in str(app.screen.query_one("#news", Static).render())
        assert "+added line" in str(app.screen.query_one("#diff", Static).render())
        await pilot.click("#install")
        await until(pilot, lambda: bool(said(app)))
        assert said(app) == ["Not possible in this terminal"]  # there is none in a test


async def test_update_when_there_is_none(
    app: PodmanAuditApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot)
        offer(monkeypatch, update.INSTALLED)
        assert "Up to date" in await headline(app, pilot)
        assert app.screen.query_one("#install", Button).disabled
        await pilot.press("escape")
        offer(monkeypatch, update.INSTALLED, extra="x\n")
        assert "differs" in await headline(app, pilot)
        assert app.screen.query_one("#install", Button).disabled
        await pilot.press("escape")
        offer(monkeypatch, (0, 1, 0))
        assert "older" in await headline(app, pilot)
        await pilot.press("escape")

        def fail() -> update.Release:
            raise update.UpdateError("cannot reach GitHub: test")

        monkeypatch.setattr(update, "latest", fail)
        assert "cannot reach GitHub: test" in await headline(app, pilot)


async def test_update_that_cannot_be_installed(
    app: PodmanAuditApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    offer(monkeypatch, (99, 0, 0))

    def fail(_: update.Release) -> update.Plan:
        raise update.UpdateError("This copy belongs to eric.")

    monkeypatch.setattr(update, "make_plan", fail)
    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot)
        assert "belongs to eric" in await headline(app, pilot)
        assert app.screen.query_one("#install", Button).disabled


async def test_new_version_at_the_start(
    app: PodmanAuditApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(update, "newest", lambda: (99, 0, 0))
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: bool(said(app)))
        assert said(app) == ["Version 99.0.0 is available: press u to see what is new"]
        assert key(app, "update").has_class("on")


async def test_latest_version_at_the_start(
    app: PodmanAuditApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(update, "newest", lambda: update.INSTALLED)
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: bool(said(app)))
        (note,) = app._notifications
        assert note.message.startswith("You are on the latest version, ")
        assert note.timeout == 5
        assert not key(app, "update").has_class("on")


@pytest.mark.parametrize("case", ["newer than the release", "no network", "turned off"])
async def test_quiet_start(app: PodmanAuditApp, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    if case == "newer than the release":
        monkeypatch.setattr(update, "newest", lambda: (0, 1, 0))
    if case == "turned off":
        monkeypatch.setattr(update, "newest", lambda: (99, 0, 0))
        app.settings = replace(app.settings, check=False)
        assert app.settings.as_args()[-1] == "--no-update-check"
    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot)
        await pilot.pause(0.3)
        assert said(app) == []
        assert not key(app, "update").has_class("on")


def test_install_runs_the_plan(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    release = update.Release((99, 0, 0), {}, "", b"")
    assert install(release, update.Plan((("echo", "a b"), ("true",))))
    assert "$ echo 'a b'\n" in capfd.readouterr().out
    marker = tmp_path / "marker"
    assert not install(release, update.Plan((("false",), ("touch", str(marker)))))
    assert not marker.exists()  # stops at the first failure
    assert not install(release, update.Plan((("does-not-exist",),)))
    assert not install(release, update.Plan(folder=tmp_path))
    assert "Error: cannot read the release archive" in capfd.readouterr().out


def test_clipboard_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    assert clipboard.tool({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}) == ["wl-copy"]
    assert clipboard.tool({"DISPLAY": ":0"}) == ["xclip", "-selection", "clipboard"]
    assert clipboard.tool({}) is None
