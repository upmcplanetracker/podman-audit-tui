"""What the three scripts found, as data: read it, keep it, and say what changed.

A script that finds ``PODMAN_AUDIT_FACTS`` in its environment appends lines to that file, with
tab-separated fields::

    network     NAME  DRIVER  internal|-empty-  SUBNET...
    address     NETWORK  CONTAINER  "IP, IP"
    warning     TEXT
    sockets     CONTAINER  STATUS  NETWORK_MODE          (STATUS as in podman-network-audit)
    port        CONTAINER  "80/tcp|SCOPE|ADDRESS|PUBLISHED"  (SCOPE any4 any6 v4 v6 lo dead)
    runs        CONTAINER  root|mixed|user  UNIT  USERS  MECHANISM  true|false  recent|-empty-
    runs        CONTAINER  stopped
    incomplete  CONTAINER                                 (could not be checked, or was restarting)

The names come from images and containers that nobody has to trust, so everything is cleaned here.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, TypedDict

from podman_audit.report import clean, plain

FORMAT = 1  # of the JSON; raise it when a field changes its meaning or goes away

RUNS_AS = {
    "root": "only as root",
    "mixed": "as root and others",
    "user": "not as root",
}
# Ports from here on are mostly picked at random when a program starts. Unless they are published,
# a new one is no news.
RANDOM_PORTS = 32768


class Port(TypedDict):
    """One listening port, or a published port that nothing listens on."""

    port: str  # "80/tcp"
    reach: str  # "all", "ipv4", "ipv6", "loopback" or "nothing listens"
    addresses: list[str]
    published: list[str]  # "8080", or "127.0.0.1:8080"


class Container(TypedDict):
    """Everything known about one container. ``None`` means: could not be checked."""

    running: bool | None
    unit: str
    runs_as: str | None  # "root", "mixed" or "user"
    users: list[str]  # "container user->host user"
    host_account: bool  # its root is the account that runs Podman
    mechanism: str
    network_mode: str
    networks: dict[str, list[str]]
    ports: list[Port] | None


class Network(TypedDict):
    """One Podman network."""

    driver: str
    internal: bool
    subnets: list[str]


class Facts(TypedDict):
    """All findings of one audit."""

    containers: dict[str, Container]
    networks: dict[str, Network]
    pods: dict[str, dict[str, list[str]]]  # addresses of pods, by the container that holds them
    warnings: list[str]
    incomplete: list[str]


def _container(facts: Facts, name: str) -> Container:
    return facts["containers"].setdefault(
        name,
        Container(
            running=None,
            unit="",
            runs_as=None,
            users=[],
            host_account=False,
            mechanism="",
            network_mode="",
            networks={},
            ports=None,
        ),
    )


def _add_port(ports: list[Port], text: str) -> None:
    number, scope, address, published = text.split("|")
    port = next((known for known in ports if known["port"] == number), None)
    if port is None:
        hosts = published.split(",") if published else []
        port = Port(port=number, reach="", addresses=[], published=hosts)
        ports.append(port)
    if address:
        port["addresses"].append(address)
    port["reach"] = _reach(port["reach"], scope)


def _reach(before: str, scope: str) -> str:
    """Add one more listening address to who can reach the port."""
    # A socket on [::] takes IPv4 connections as well.
    new = {"any6": "all", "v6": "ipv6", "any4": "ipv4", "v4": "ipv4", "lo": "loopback"}.get(
        scope, "nothing listens"
    )
    weak = {"", "loopback", "nothing listens"}
    if before in weak:
        return new
    if new in weak or new == before:
        return before
    return "all"


def _parse_container(facts: Facts, kind: str, fields: list[str]) -> None:
    """A line about one container."""
    match kind, fields:
        case "sockets", [name, status, mode]:
            container = _container(facts, name)
            container["network_mode"] = mode
            if status in {"dual", "v6", "v4", "loopback", "none"}:
                container["ports"] = []
                container["running"] = True
            elif status in {"stopped", "restarted", "unreadable", "denied"}:
                facts["incomplete"].append(name)
        case "port", [name, text] if (ports := _container(facts, name)["ports"]) is not None:
            _add_port(ports, text)
        case "runs", [name, "stopped"]:
            _container(facts, name)["running"] = False
        case "runs", [name, runs_as, unit, users, *rest] if runs_as in RUNS_AS:
            mechanism, host_account, recent = [*rest, "", "", ""][:3]
            container = _container(facts, name)
            container["running"] = True
            container["unit"] = "" if unit == "none" else unit
            container["users"] = users.split(", ")
            container["mechanism"] = mechanism
            container["host_account"] = host_account == "true"
            # Root right after the start may only be there to prepare things.
            if recent:
                facts["incomplete"].append(name)
            else:
                container["runs_as"] = runs_as
        case _:
            raise ValueError(f"unexpected finding: {kind!r} with {len(fields)} fields")


def parse(lines: Iterable[str]) -> Facts:
    """Read what the scripts wrote. Raises ValueError if a line makes no sense."""
    facts = Facts(containers={}, networks={}, pods={}, warnings=[], incomplete=[])
    addresses: dict[str, dict[str, list[str]]] = {}
    for line in lines:
        kind, *fields = [plain(clean(field)).strip() for field in line.rstrip("\n").split("\t")]
        match kind, fields:
            case "network", [name, driver, internal, *subnets]:
                facts["networks"][name] = Network(
                    driver=driver, internal=internal == "internal", subnets=sorted(subnets)
                )
            case "address", [network, name, ips]:
                addresses.setdefault(name, {})[network] = [ip for ip in ips.split(", ") if ip]
            case "warning", [text]:
                facts["warnings"].append(text)
            case "incomplete", [name]:
                facts["incomplete"].append(name)
            case _:
                _parse_container(facts, kind, fields)
    for name, networks in sorted(addresses.items()):
        if name in facts["containers"]:
            facts["containers"][name]["networks"] = networks
        else:
            facts["pods"][name] = networks
    facts["incomplete"] = sorted(set(facts["incomplete"]))
    facts["containers"] = dict(sorted(facts["containers"].items()))
    return facts


def describe_port(port: Port) -> str:
    """``80/tcp (published on 8080)``."""
    notes = []
    if port["published"]:
        notes.append("published on " + ", ".join(port["published"]))
    if port["reach"] == "loopback":
        notes.append("only inside the container")
    if port["reach"] == "nothing listens":
        notes.append("but nothing listens")
    return port["port"] + (f" ({', '.join(notes)})" if notes else "")


def _noteworthy(ports: list[Port]) -> dict[str, Port]:
    return {
        port["port"]: port
        for port in ports
        if port["published"] or int(port["port"].split("/")[0]) < RANDOM_PORTS
    }


def _port_changes(old: list[Port], new: list[Port]) -> list[str]:
    before, after = _noteworthy(old), _noteworthy(new)
    changes = [f"now listens on {describe_port(after[key])}" for key in after if key not in before]
    changes += [f"no longer has {describe_port(before[key])}" for key in before if key not in after]
    for key in before.keys() & after.keys():
        # Not the addresses: those change with every restart.
        if (before[key]["published"], before[key]["reach"]) != (
            after[key]["published"],
            after[key]["reach"],
        ):
            changes.append(f"{describe_port(after[key])}, before: {describe_port(before[key])}")
    return sorted(changes)


def _container_changes(old: Container, new: Container) -> list[str]:
    if new["running"] is False:
        return ["stopped"] if old["running"] else []
    changes = []
    if old["running"] is False and new["running"]:
        changes.append("runs again")
    before, after = old["runs_as"], new["runs_as"]
    if before and after and before != after:
        users = ", ".join(new["users"])
        changes.append(f"runs {RUNS_AS[after]} ({users}), before: {RUNS_AS[before]}")
    if old["ports"] is not None and new["ports"] is not None:
        changes += _port_changes(old["ports"], new["ports"])
    if old["networks"] and new["networks"]:
        joined = sorted(new["networks"].keys() - old["networks"].keys())
        left = sorted(old["networks"].keys() - new["networks"].keys())
        changes += [f"joined network {name}" for name in joined]
        changes += [f"left network {name}" for name in left]
    return changes


def summary(container: Container) -> str:
    """One container in a few words."""
    words = []
    if container["running"] is False:
        words.append("not running")
    if container["runs_as"]:
        words.append(f"runs {RUNS_AS[container['runs_as']]}")
    ports = [describe_port(port) for port in _noteworthy(container["ports"] or []).values()]
    if ports:
        words.append("ports: " + ", ".join(ports))
    return "; ".join(words) or "nothing known yet"


def changes(old: Facts, new: Facts) -> list[str]:
    """What is different, one sentence each. Addresses and random ports are left out."""
    found = []
    before, after = old["containers"], new["containers"]
    for name, container in after.items():
        if name not in before:
            found.append(f"{name}: new container ({summary(container)})")
        else:
            found += [f"{name}: {text}" for text in _container_changes(before[name], container)]
    # One that was being recreated is missing for a moment.
    gone = before.keys() - after.keys() - set(new["incomplete"])
    found += [f"{name}: container is gone" for name in sorted(gone)]
    nets, old_nets = new["networks"], old["networks"]
    for name in sorted(nets.keys() | old_nets.keys()):
        if name not in old_nets:
            found.append(f"network {name}: new ({', '.join(nets[name]['subnets']) or 'no subnet'})")
        elif name not in nets:
            found.append(f"network {name}: gone")
        elif nets[name] != old_nets[name]:
            now, before_that = _network_text(nets[name]), _network_text(old_nets[name])
            found.append(f"network {name}: {now}, before: {before_that}")
    found += [text for text in new["warnings"] if text not in old["warnings"]]
    return found


def _network_text(network: Network) -> str:
    parts = [network["driver"], *network["subnets"]]
    return " ".join([*parts, "internal"] if network["internal"] else parts)


def keep_unknown(old: Facts, new: Facts) -> Facts:
    """``new``, with what could not be checked this time taken from ``old``.

    Otherwise a change during an incomplete audit, or while a container was stopped, would never
    be reported.
    """
    # One that was being recreated may be missing altogether.
    absent = set(new["incomplete"]) - new["containers"].keys()
    containers = {name: one for name, one in old["containers"].items() if name in absent}
    for name, container in new["containers"].items():
        previous = old["containers"].get(name)
        containers[name] = _fill(container, previous) if previous else container
    return {**new, "containers": dict(sorted(containers.items()))}


def _fill(container: Container, previous: Container) -> Container:
    filled = container.copy()
    if filled["running"] is None:
        filled["running"] = previous["running"]
    if filled["ports"] is None:
        filled["ports"] = previous["ports"]
    if not filled["networks"]:
        filled["networks"] = previous["networks"]
    if filled["runs_as"] is None:
        copy_users(previous, filled)
    return filled


def copy_users(source: Container, target: Container) -> None:
    """Take over what is known about the users of a container."""
    target["runs_as"] = source["runs_as"]
    target["users"] = source["users"]
    target["mechanism"] = source["mechanism"]
    target["host_account"] = source["host_account"]


def is_facts(data: Any) -> bool:
    """True if ``data``, read from a file, is shaped like Facts."""
    try:
        for container in data["containers"].values():
            if not container.keys() >= Container.__required_keys__:
                return False
            if not all(port.keys() >= Port.__required_keys__ for port in container["ports"] or []):
                return False
        return all(
            network.keys() >= Network.__required_keys__ for network in data["networks"].values()
        ) and all(
            isinstance(data[key], kind)
            for key, kind in (("pods", dict), ("warnings", list), ("incomplete", list))
        )
    except (AttributeError, KeyError, TypeError):
        return False
