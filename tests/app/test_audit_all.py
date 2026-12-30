"""``podman-audit all``: the report, what changed, and the message."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from podman_audit import audit_all, cli, facts, notify
from podman_audit.privileges import Identity
from podman_audit.tools import BY_KEY, Tool

WEB = [
    "network\tweb\tbridge\t\t10.89.0.0/24",
    "address\tweb\tcaddy\t10.89.0.2",
    "address\tweb\tapp\t10.89.0.3",
    "address\tweb\tpod1-infra\t10.89.0.4",
]
SOCKETS = [
    "sockets\tcaddy\tdual\tbridge",
    "port\tcaddy\t443/tcp|any6|[::]|443",
    "port\tcaddy\t2019/tcp|lo|127.0.0.1|",
    "sockets\tapp\tv4\tbridge",
    "port\tapp\t8080/tcp|any4|0.0.0.0|",
    "port\tapp\t40123/udp|any4|0.0.0.0|",
    "sockets\tmember\tshared\tpod:pod1",
]
USERS = [
    "runs\tcaddy\tuser\tcaddy.container\tcaddy->100999",
    "runs\tapp\troot\tnone\troot->eric\tnone found\ttrue\t",
    "runs\tmember\tmixed\tpod1.kube\troot->eric, abc->100910\tPUID/PGID\ttrue\t",
    "runs\told\tstopped",
]


@dataclass
class World:
    """What the three fake scripts find, and how they end."""

    folder: Path
    lines: dict[str, list[str]] = field(default_factory=dict)

    def find(self, key: str, lines: list[str], code: int = 0) -> None:
        self.lines[key] = lines
        (self.folder / f"{key}.facts").write_text("".join(f"{line}\n" for line in lines))
        (self.folder / f"{key}.code").write_text(str(code))

    def change(self, key: str, old: str, new: str) -> None:
        text = "\n".join(self.lines[key])
        assert old in text
        self.find(key, text.replace(old, new).split("\n"))

    @property
    def calls(self) -> list[str]:
        log = self.folder / "calls"
        return log.read_text().splitlines() if log.exists() else []


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    folder = tmp_path / "world"
    folder.mkdir()
    for tool in BY_KEY.values():
        (folder / tool.script).write_text(
            f"""echo "{tool.key} $*" >>"{folder}/calls"
echo "some output"; echo "last words of {tool.key}" >&2
again="{folder}/{tool.key}.again"
if [[ $* == *--container* && -e $again ]]; then cat "$again" >>"$PODMAN_AUDIT_FACTS"
else cat "{folder}/{tool.key}.facts" >>"$PODMAN_AUDIT_FACTS"; fi
exit "$(<"{folder}/{tool.key}.code")"
"""
        )
    monkeypatch.setattr(Tool, "path", property(lambda tool: folder / tool.script))
    monkeypatch.setattr(audit_all, "SETTLE", 0)
    for name in ("NOTIFY_URL", "NOTIFY_KIND", "NOTIFY_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    world = World(folder)
    world.find("ip", WEB)
    world.find("network", SOCKETS)
    world.find("users", USERS)
    return world


Run = Callable[..., tuple[int, str, str]]


@pytest.fixture
def run(world: World, identity: Identity, capsys: pytest.CaptureFixture[str]) -> Run:
    def call(*args: str) -> tuple[int, str, str]:
        code = audit_all.main(args, identity)
        return (code, *capsys.readouterr())

    return call


def state(identity: Identity) -> Any:
    return json.loads((identity.user.home / audit_all.STATE).read_text())


def test_one_line_per_container(run: Run, world: World, identity: Identity) -> None:
    code, out, err = run()
    assert (code, err) == (0, "")
    assert "4 containers: 1 only as root, 1 as root and others, 1 not as root, 1 not running" in out
    rows = [line.split("  ") for line in out.splitlines()]
    table = {row[0]: [cell.strip() for cell in row[1:] if cell.strip()] for row in rows if row[0]}
    assert table["app"] == ["only as root (your account)", "web", "8080/tcp, 40123/udp"]
    assert table["caddy"] == [
        "not as root",
        "web",
        "443/tcp (published on 443), 2019/tcp (only inside the container)",
    ]
    assert table["member"] == ["as root and others (your account)", "pod:pod1", "not checked"]
    assert table["old"] == ["not running", "-", "-"]
    assert world.calls == ["ip --no-color -m", "network --no-color -s", "users --no-color -q -a"]
    assert not (identity.user.home / audit_all.STATE).exists()


def test_json(run: Run) -> None:
    code, out, _ = run("--json")
    report = json.loads(out)
    assert code == report["status"] == 0
    assert report["format"] == 1
    assert report["user"] == "eric"
    assert report["containers"]["caddy"] == {
        "running": True,
        "unit": "caddy.container",
        "runs_as": "user",
        "users": ["caddy->100999"],
        "host_account": False,
        "mechanism": "",
        "network_mode": "bridge",
        "networks": {"web": ["10.89.0.2"]},
        "ports": [
            {"port": "443/tcp", "reach": "all", "addresses": ["[::]"], "published": ["443"]},
            {
                "port": "2019/tcp",
                "reach": "loopback",
                "addresses": ["127.0.0.1"],
                "published": [],
            },
        ],
    }
    assert report["containers"]["app"]["unit"] == ""
    assert report["pods"] == {"pod1-infra": {"web": ["10.89.0.4"]}}
    assert report["networks"]["web"]["subnets"] == ["10.89.0.0/24"]
    assert "changes" not in report


def test_fail_on_root(run: Run) -> None:
    code, out, _ = run("--fail-on-root", "-q")
    assert code == audit_all.ROOT
    assert "- app: only as root (your account) (root->eric)" in out
    assert "member" not in out
    code, out, _ = run("--fail-on-root=any", "-q")
    assert code == audit_all.ROOT
    assert "- member: as root and others" in out


def test_quiet_and_incomplete(run: Run, world: World) -> None:
    assert run("-q") == (0, "", "")
    assert run("-q", "--json") == (0, "", "")
    world.find("users", [*USERS, "incomplete\tplex"], 4)
    code, out, _ = run("-q")
    assert code == audit_all.INCOMPLETE
    assert "Not checked, or restarting: plex" in out


@pytest.mark.parametrize(("key", "code"), [("ip", 1), ("network", 1), ("users", 1), ("users", 3)])
def test_a_script_that_fails_is_an_error(run: Run, world: World, key: str, code: int) -> None:
    world.find(key, [], code)
    status, out, err = run()
    assert (status, out) == (1, "")
    assert f"failed (exit status {code}): last words of {key}" in err


def test_findings_that_make_no_sense(run: Run, world: World) -> None:
    for line in ("what\tis\tthis", "port\tnobody\t80/tcp|any4||", "", "runs\tx\tmaybe\tu\ty"):
        world.find("network", [line])
        code, _, err = run()
        assert code == 1
        assert "do not match" in err


def test_names_are_cleaned(run: Run, world: World) -> None:
    world.find("users", ["runs\tapp\troot\tnone\t\x1b[31mev\u202eil->eric\t\ttrue\t"])
    out = run("--fail-on-root")[1]
    assert "evil->eric" in out
    assert "\x1b" not in out


def test_compare(run: Run, world: World, identity: Identity) -> None:
    code, out, _ = run("--compare")
    assert code == 0
    assert "First run with --compare" in out
    path = identity.user.home / audit_all.STATE
    assert path.stat().st_mode & 0o777 == 0o600
    assert [file.name for file in path.parent.iterdir()] == [path.name]

    # Addresses and random ports change all the time.
    world.change("ip", "10.89.0.2", "10.89.0.77")
    world.change("network", "40123", "51999")
    code, out, _ = run("--compare")
    assert code == 0
    assert "No changes since 20" in out

    world.change("network", "8080/tcp|any4|0.0.0.0|", "9090/tcp|any4|0.0.0.0|127.0.0.1:9090")
    world.change("network", "2019/tcp|lo|127.0.0.1|", "2019/tcp|any4|0.0.0.0|")
    world.change("network", "443/tcp|any6|[::]|443", "443/tcp|any6|[::]|8443")
    world.change("ip", "address\tweb\tapp\t10.89.0.3", "address\tdb\tapp\t10.90.0.3")
    world.find("ip", [*world.lines["ip"], "network\tdb\tbridge\tinternal\t10.90.0.0/24"])
    world.find("users", [*USERS[1:3], "runs\tnew\troot\tnew.container\troot->eric\t\ttrue\t"])
    code, out, _ = run("--compare", "--json", "-q")
    assert code == audit_all.CHANGED
    assert json.loads(out)["changes"] == [
        "app: no longer has 8080/tcp",
        "app: now listens on 9090/tcp (published on 127.0.0.1:9090)",
        "app: joined network db",
        "app: left network web",
        "caddy: 2019/tcp, before: 2019/tcp (only inside the container)",
        "caddy: 443/tcp (published on 8443), before: 443/tcp (published on 443)",
        "new: new container (runs only as root)",
        "old: container is gone",
        "network db: new (10.90.0.0/24)",
    ]
    assert run("--compare", "-q") == (0, "", "")


def test_a_stopped_container_keeps_its_past(run: Run, world: World) -> None:
    run("--compare")
    world.find("users", [*USERS[1:], "runs\tcaddy\tstopped"])
    world.find("network", SOCKETS[3:])
    code, out, _ = run("--compare", "-q")
    assert code == audit_all.CHANGED
    assert "- caddy: stopped\n" in out
    assert run("--compare", "-q") == (0, "", "")
    world.find("network", SOCKETS)
    world.find("users", ["runs\tcaddy\troot\tcaddy.container\troot->eric\t\ttrue\t", *USERS[1:]])
    out = run("--compare", "-q")[1]
    assert "- caddy: runs again\n" in out
    assert "- caddy: runs only as root (root->eric), before: not as root\n" in out
    assert "443" not in out


def test_unknown_is_no_change(run: Run, world: World, identity: Identity) -> None:
    run("--compare")
    # caddy just restarted, app is being recreated, member cannot be read.
    world.find("network", ["sockets\tcaddy\trestarted\tbridge", *SOCKETS[6:]], 3)
    world.find(
        "users",
        [
            "runs\tcaddy\troot\tcaddy.container\troot->eric\t\ttrue\trecent",
            "incomplete\tapp",
            "incomplete\tmember",
            USERS[3],
        ],
        4,
    )
    code, out, _ = run("--compare", "-q")
    assert code == audit_all.INCOMPLETE
    assert "Not checked, or restarting: app, caddy, member" in out
    assert "Changed" not in out
    kept = state(identity)["containers"]
    assert kept["caddy"]["runs_as"] == "user"
    assert kept["caddy"]["ports"][0]["port"] == "443/tcp"
    assert kept["app"]["runs_as"] == "root"
    world.find("network", SOCKETS)
    world.find("users", USERS)
    assert run("--compare", "-q") == (0, "", "")


def test_root_for_a_moment_is_no_change(run: Run, world: World) -> None:
    run("--compare")
    rooty = "runs\tcaddy\tmixed\tcaddy.container\tcaddy->100999, root->eric\t\ttrue\t"
    world.find("users", [rooty, *USERS[1:]])
    again = world.folder / "users.again"
    again.write_text(f"{USERS[0]}\n")
    assert run("--compare", "-q") == (0, "", "")
    assert world.calls[-1] == "users --no-color -q --container=caddy"
    again.write_text(f"{rooty}\n")
    code, out, _ = run("--compare", "-q")
    assert code == audit_all.CHANGED
    assert "caddy: runs as root and others (caddy->100999, root->eric), before: not as root" in out


def test_a_warning_and_a_changed_network(run: Run, world: World) -> None:
    run("--compare")
    world.change("ip", "bridge\t\t10.89.0.0/24", "bridge\tinternal\t10.91.0.0/24")
    world.find("ip", [*world.lines["ip"], "warning\ta (x) contains b (y)"])
    out = run("--compare")[1]
    text = "- network web: bridge 10.91.0.0/24 internal, before: bridge 10.89.0.0/24"
    assert text in out
    assert "- a (x) contains b (y)" in out
    assert "Warning: a (x) contains b (y)" in out


@pytest.mark.parametrize("content", ["", "{", "[]", '{"format": 99}', '{"format": 1}', "null"])
def test_a_damaged_last_report(run: Run, identity: Identity, content: str) -> None:
    path = identity.user.home / audit_all.STATE
    path.parent.mkdir(parents=True)
    path.write_text(content)
    code, _, err = run("--compare")
    assert code == 1
    assert str(path) in err
    assert path.read_text() == content


def test_a_report_with_missing_parts() -> None:
    good = facts.parse([*WEB, *SOCKETS, *USERS])
    assert facts.is_facts(good)
    for part in ("containers", "networks", "pods", "warnings", "incomplete"):
        assert not facts.is_facts({key: value for key, value in good.items() if key != part})
    good["containers"]["caddy"]["ports"] = [{}]  # type: ignore[typeddict-item]
    assert not facts.is_facts(good)


def test_reach() -> None:
    ports = "sockets\ta\tdual\tb|port\ta\t1/tcp;v4;1.2.3.4;|port\ta\t1/tcp;v6;[fd00::1];"
    lines = [line.replace(";", "|") for line in ports.split("|")]
    (port,) = facts.parse(lines)["containers"]["a"]["ports"] or []
    assert port["reach"] == "all"
    dead = facts.parse([lines[0], "port\ta\t2/udp|dead||53,127.0.0.1:53"])
    (port,) = dead["containers"]["a"]["ports"] or []
    assert facts.describe_port(port) == "2/udp (published on 53, 127.0.0.1:53, but nothing listens)"


# --- Messages ---------------------------------------------------------------


@dataclass
class Server:
    """A web server that keeps what it is sent."""

    url: str
    got: list[tuple[dict[str, str], str]]
    answers: list[int]


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    got: list[tuple[dict[str, str], str]] = []
    answers: list[int] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            got.append((dict(self.headers.items()), body))
            code = answers.pop(0) if answers else 200
            self.send_response(code)
            if code == 302:
                self.send_header("Location", f"http://127.0.0.1:{httpd.server_port}/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_: object) -> None:
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setattr(notify, "WAIT", 0)
    monkeypatch.setenv("no_proxy", "*")
    yield Server(f"http://127.0.0.1:{httpd.server_port}/secret-topic", got, answers)
    httpd.shutdown()
    httpd.server_close()


def settings(identity: Identity, text: str) -> None:
    path = identity.user.home / notify.FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_message_only_if_there_is_something(run: Run, identity: Identity, server: Server) -> None:
    settings(identity, f"# mine\nNOTIFY_URL = '{server.url}'\nNOTIFY_TOKEN=tk_1\n")
    assert run("--notify", "-q") == (0, "", "")
    assert not server.got
    assert run("--notify", "-q", "--fail-on-root")[0] == audit_all.ROOT
    ((headers, body),) = server.got
    assert headers["Title"].endswith(": container runs as root")
    assert headers["Authorization"] == "Bearer tk_1"
    assert body.splitlines()[-1] == "- app: only as root (your account) (root->eric)"


def test_webhook(run: Run, identity: Identity, server: Server) -> None:
    settings(identity, f"NOTIFY_URL={server.url}\nNOTIFY_KIND=webhook\n")
    code, out, _ = run("--test-notify")
    assert code == 0
    assert "secret-topic" not in out
    message = json.loads(server.got[0][1])
    assert message["source"] == "podman-audit"


def test_an_unsent_change_is_reported_again(
    run: Run, world: World, identity: Identity, server: Server
) -> None:
    settings(identity, f"NOTIFY_URL={server.url}\n")
    run("--compare")
    world.change("network", "|443", "|8443")
    server.answers += [500, 500, 500]
    code, _, err = run("--compare", "--notify", "-q")
    assert code == 1
    assert "the message was not sent: HTTP 500" in err
    assert len(server.got) == 3
    server.answers += [500]
    assert run("--compare", "--notify", "-q")[0] == audit_all.CHANGED
    assert len(server.got) == 5
    assert run("--compare", "--notify", "-q")[0] == 0
    assert len(server.got) == 5


def test_a_failed_audit_is_reported_too(
    run: Run, world: World, identity: Identity, server: Server
) -> None:
    settings(identity, f"NOTIFY_URL={server.url}\n")
    world.find("ip", [], 1)
    assert run("--notify", "-q")[0] == 1
    headers, body = server.got[0]
    assert headers["Title"].endswith("audit failed")
    assert "podman-ip-inspector failed" in body


@pytest.mark.parametrize(("answer", "text"), [(302, "redirects"), (403, "refused it (HTTP 403)")])
def test_no_second_try(
    run: Run, identity: Identity, server: Server, answer: int, text: str
) -> None:
    settings(identity, f"NOTIFY_URL={server.url}\nNOTIFY_TOKEN=tk_1\n")
    server.answers.append(answer)
    code, _, err = run("--test-notify")
    assert code == 1
    assert text in err
    assert "secret-topic" not in err
    assert len(server.got) == 1


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("", "no address"),
        ("NOTIFY_URL=ftp://x/y", "must be an http"),
        ("NOTIFY_URL=https://user:pw@x/y", "must be an http"),
        ("NOTIFY_URL=https://x/y\nNOTIFY_KIND=mail", "ntfy or webhook"),
        ("NOTIFY_URL=https://x/y\nNOTIFY_TOKEN=a b", "a token can't have"),
        ("https://x/secret", "line 1: expected one of"),
        ("NOTIFY_URI=https://x/secret", "line 1: expected one of"),
    ],
)
def test_wrong_settings(
    run: Run, world: World, identity: Identity, text: str, problem: str
) -> None:
    settings(identity, text)
    code, out, err = run("--notify")
    assert (code, out) == (1, "")
    assert problem in err
    assert "secret" not in err
    assert not world.calls


def test_environment_wins(home: Path) -> None:
    target = notify.load(home, {"NOTIFY_URL": "https://ntfy.sh/topic", "NOTIFY_KIND": ""})
    assert target.kind == "ntfy"
    assert target.server == "https://ntfy.sh"
    assert "topic" not in repr(target)


def test_long_messages_are_cut_at_a_line() -> None:
    text = "\n".join(f"- line {number}" for number in range(1000))
    cut = notify.shorten(text)
    assert len(cut) <= notify.MAX_MESSAGE + 2
    assert text.startswith(cut.removesuffix("…"))


def test_from_the_command_line(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit) as end:
        cli.main(["all", "--fail-on-root", "-q"])
    assert end.value.code == audit_all.ROOT
    with pytest.raises(SystemExit) as end:
        cli.main(["all", "--fail-on-root=some"])
    assert end.value.code == 2


def test_help_names_every_exit_status(run: Run, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as end:
        run("--help")
    assert end.value.code == 0
    text = capsys.readouterr().out
    for code in (0, 1, 2, 3, 5, 6):
        assert f"\n  {code}  " in text
