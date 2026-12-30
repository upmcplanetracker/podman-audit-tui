"""``podman-audit all``: all three scripts in one go, as one report with one exit status.

Made for cron and timers: it can stay quiet when nothing is wrong, print JSON, say what changed
since the last time, and send that to ntfy or a webhook.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from podman_audit import __version__, notify
from podman_audit.facts import (
    FORMAT,
    RUNS_AS,
    Container,
    Facts,
    changes,
    copy_users,
    describe_port,
    is_facts,
    keep_unknown,
    parse,
)
from podman_audit.privileges import Identity
from podman_audit.report import clean, plain
from podman_audit.tools import BY_KEY

STATE = Path(".local/state/podman-audit/last.json")  # in the home folder
SETTLE = 5.0  # seconds before a container is looked at a second time

OK, ERROR, INCOMPLETE, ROOT, CHANGED = 0, 1, 3, 5, 6
EPILOG = """\
exit status:
  0  nothing to report
  1  error: Podman or one of the scripts failed, or the message could not be sent
  2  wrong option
  3  incomplete: something could not be checked, or was restarting
  5  --fail-on-root: a container runs as root
  6  --compare: something changed
  (if several apply: 1 before 5 before 6 before 3)

examples:
  podman-audit all                            one table with everything
  podman-audit all --compare -q               only what is new, for cron
  podman-audit all --compare --notify -q      the same, to your phone
  podman-audit all --json | jq '.containers.caddy'
"""

# What each script is asked for. The output is not used, only the findings.
_RUNS = (("ip", ["-m"]), ("network", ["-s"]), ("users", ["-q", "-a"]))
_FINISHED = {"ip": {0, 3}, "network": {0, 3, 4}, "users": {0, 4}}


class AuditError(RuntimeError):
    """The audit did not work. The text is shown to the user."""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="podman-audit all",
        description="Run all three audits and show the result in one report.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    parser.add_argument(
        "--compare",
        action="store_true",
        help="say what changed since the last run with --compare, and remember this one",
    )
    parser.add_argument(
        "--fail-on-root",
        nargs="?",
        const="only",
        choices=["only", "any"],
        metavar="any",
        help="exit 5 if a container runs only as root; =any: if any of its processes does",
    )
    parser.add_argument(
        "--notify",
        action="store_true",
        help=f"send a message unless the exit status is 0; address in ~/{notify.FILE}",
    )
    parser.add_argument(
        "--test-notify", action="store_true", help="send a test message, and nothing else"
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true", help="print nothing if the exit status is 0"
    )
    return parser


def _run_script(key: str, args: Sequence[str], findings: Path) -> None:
    """Run one script; it adds what it found to ``findings``."""
    tool = BY_KEY[key]
    env = {**os.environ, "PODMAN_AUDIT_FACTS": str(findings)}
    env.pop("PODMAN_AUDIT_PROGRESS", None)
    done = subprocess.run(
        ["bash", str(tool.path), "--no-color", *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=env,
        check=False,
    )
    if done.returncode not in _FINISHED[key]:
        lines = plain(clean(done.stderr.decode(errors="replace"))).strip().splitlines()
        raise AuditError(
            f"{tool.script} failed (exit status {done.returncode}): "
            + (lines[-1] if lines else "it did not say why")
        )


def collect(only: Sequence[str] = ()) -> Facts:
    """Run the scripts and read their findings. ``only``: just the users of these containers."""
    with tempfile.TemporaryDirectory(prefix="podman-audit-") as folder:
        findings = Path(folder) / "facts"
        findings.touch()
        if only:
            _run_script("users", ["-q", *(f"--container={name}" for name in only)], findings)
        else:
            for key, args in _RUNS:
                if sys.stderr.isatty():
                    print(f"\r\033[K{BY_KEY[key].title}…", end="", file=sys.stderr, flush=True)
                try:
                    _run_script(key, args, findings)
                finally:
                    if sys.stderr.isatty():
                        print("\r\033[K", end="", file=sys.stderr, flush=True)
        try:
            with findings.open(encoding="utf-8", errors="replace") as lines:
                return parse(lines)
        except ValueError as error:
            raise AuditError(f"the scripts and the app do not match: {error}") from error


def _more_root(old: Container, new: Container) -> bool:
    """True if there is root now where there was less of it before."""
    order = {"user": 0, "mixed": 1, "root": 2}
    before, after = old["runs_as"], new["runs_as"]
    return bool(before and after) and order[str(after)] > order[str(before)]


def confirm(old: Facts, new: Facts) -> None:
    """Look again at containers that suddenly show root, and keep the harmless answer.

    A health check or a job may run as root for a moment.
    """
    suspects = [
        name
        for name, container in new["containers"].items()
        if name in old["containers"] and _more_root(old["containers"][name], container)
    ]
    if not suspects:
        return
    time.sleep(SETTLE)
    for name, again in collect(suspects)["containers"].items():
        if again["runs_as"] and not _more_root(old["containers"][name], again):
            copy_users(again, new["containers"][name])


def load_last(path: Path) -> tuple[Facts, str] | None:
    """The findings of the last run and its time, or None if there is none that can be used."""
    try:
        data: Any = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise AuditError(f"cannot read the last report, {path}: {error}") from error
    if not isinstance(data, dict) or data.get("format") != FORMAT or not is_facts(data):
        raise AuditError(f"{path} is not a report of this version. Delete it to start over")
    return data, str(data.get("time", ""))  # type: ignore[return-value]


def save_last(path: Path, report: dict[str, Any]) -> None:
    """Replace the last report, all or nothing."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        handle, name = tempfile.mkstemp(prefix=".last-", dir=path.parent)  # mode 0600
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(report, file, indent=1)
            os.replace(name, path)
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise
    except OSError as error:
        raise AuditError(f"cannot keep this report for the next time: {error}") from error


def root_containers(facts: Facts, which: str | None) -> list[str]:
    """Containers that ``--fail-on-root`` is about."""
    kinds = {None: set[str](), "only": {"root"}, "any": {"root", "mixed"}}[which]
    return [name for name, one in facts["containers"].items() if one["runs_as"] in kinds]


def _users(container: Container) -> str:
    if container["running"] is False:
        return "not running"
    if not container["runs_as"]:
        return "unknown"
    note = " (your account)" if container["host_account"] else ""
    return RUNS_AS[container["runs_as"]] + note


def _table(rows: Sequence[Sequence[str]]) -> list[str]:
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]) - 1)]
    return [
        "  ".join([*(cell.ljust(width) for cell, width in zip(row, widths, strict=False)), row[-1]])
        for row in rows
    ]


def full_text(facts: Facts) -> list[str]:
    """One line per container."""
    rows = [("CONTAINER", "RUNS", "NETWORK", "PORTS")]
    for name, container in facts["containers"].items():
        networks = ", ".join(container["networks"]) or container["network_mode"] or "-"
        ports = container["ports"]
        listed = ", ".join(describe_port(port) for port in ports or [])
        nothing = "-" if ports is not None or container["running"] is False else "not checked"
        rows.append((name, _users(container), networks, listed or nothing))
    return _table(rows) if len(rows) > 1 else ["No containers."]


def headline(facts: Facts) -> str:
    """How many run as what."""
    count = {"root": 0, "mixed": 0, "user": 0, "stopped": 0, "unknown": 0}
    for container in facts["containers"].values():
        state = "stopped" if container["running"] is False else container["runs_as"] or "unknown"
        count[state] += 1
    words = [
        f"{count['root']} only as root",
        f"{count['mixed']} as root and others",
        f"{count['user']} not as root",
        *([f"{count['stopped']} not running"] if count["stopped"] else []),
        *([f"{count['unknown']} unknown"] if count["unknown"] else []),
    ]
    return f"{len(facts['containers'])} containers: {', '.join(words)}"


def findings_text(facts: Facts, root: Sequence[str], changed: Sequence[str]) -> list[str]:
    """What is worth a message."""
    lines = []
    if changed:
        lines += ["Changed:", *(f"- {text}" for text in changed)]
    if root:
        lines += ["Root:"]
        for name in root:
            container = facts["containers"][name]
            lines.append(f"- {name}: {_users(container)} ({', '.join(container['users'])})")
    if facts["incomplete"]:
        lines += ["Not checked, or restarting: " + ", ".join(facts["incomplete"])]
    return lines


def _status(facts: Facts, root: Sequence[str], changed: Sequence[str]) -> int:
    if root:
        return ROOT
    if changed:
        return CHANGED
    return INCOMPLETE if facts["incomplete"] else OK


def _title(status: int) -> str:
    what = {ROOT: "container runs as root", CHANGED: "containers changed"}
    host = socket.gethostname().partition(".")[0]
    return f"podman-audit on {host}: {what.get(status, 'audit incomplete')}"


def _audit(options: argparse.Namespace, identity: Identity) -> int:
    home = identity.user.home
    target = notify.load(home) if options.notify or options.test_notify else None
    if options.test_notify:
        assert target is not None  # noqa: S101 - see above
        notify.send(target, "podman-audit: test", "Messages from podman-audit arrive.")
        print(f"Test message sent to {target.server}.")
        return OK
    started = datetime.now().astimezone()
    last = load_last(home / STATE) if options.compare else None
    facts = collect()
    changed: list[str] = []
    if last:
        confirm(last[0], facts)
        changed = changes(last[0], facts)
    root = root_containers(facts, options.fail_on_root)
    status = _status(facts, root, changed)
    findings = findings_text(facts, root, changed)
    report = {
        "format": FORMAT,
        "podman_audit": __version__,
        "host": socket.gethostname(),
        "user": identity.user.name,
        "time": started.isoformat(timespec="seconds"),
        "status": status,
        **facts,
    }
    if status or not options.quiet:
        if options.json:
            compared = {"since": last[1], "changes": changed} if last else {}
            print(json.dumps({**report, **compared}, indent=2, ensure_ascii=False))
        else:
            when = started.strftime("%Y-%m-%d %H:%M")
            print(f"{when}, {identity.user.name}: {headline(facts)}")
            if not options.quiet:
                print("", *full_text(facts), sep="\n")
                print(*(f"Warning: {text}" for text in facts["warnings"]), sep="\n")
            if findings:
                print(*findings, sep="\n")
            if options.compare and not last:
                print("First run with --compare: from now on, changes are reported.")
            elif last and not changed:
                print(f"No changes since {last[1][:16].replace('T', ' ')}.")
    sys.stdout.flush()
    if status and target:
        notify.send(target, _title(status), "\n".join([headline(facts), *findings]))
    # Last, so that a change that could not be reported is reported next time.
    if options.compare:
        kept = keep_unknown(last[0], facts) if last else facts
        save_last(home / STATE, {**report, **kept})
    return status


def main(argv: Sequence[str], identity: Identity) -> int:
    """Run ``podman-audit all`` and return its exit status."""
    options = _parser().parse_args(argv)
    try:
        return _audit(options, identity)
    except AuditError as error:
        problem = str(error)
    except notify.NotifyError as error:
        print(f"podman-audit: the message was not sent: {error}", file=sys.stderr)
        return ERROR
    except KeyboardInterrupt:
        return 130
    print(f"podman-audit: {problem}", file=sys.stderr)
    if options.notify:
        try:
            title = _title(ERROR).replace("incomplete", "failed")
            notify.send(notify.load(identity.user.home), title, problem)
        except notify.NotifyError as error:
            print(f"podman-audit: the message was not sent: {error}", file=sys.stderr)
    return ERROR
