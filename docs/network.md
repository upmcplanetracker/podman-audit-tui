# Listening ports: full reference

`podman-audit network` runs `podman-network-audit`. In the app it is the page **Listening ports**. Short version: [instructions](../podman_audit/instructions/network.md).

It reads the socket tables of each running container's network namespace (`/proc/<pid>/net/tcp`, `tcp6`, `udp`, `udp6`). Nothing is installed or run inside the containers. It works with bash 4+, Podman 5+, coreutils or busybox (`od`, `sort`, `timeout`) and any POSIX `awk`, on little- and big-endian hosts.

## Understanding the Output

Each container gets a status:

| Status | Meaning |
|--------|---------|
| `[D]` | **Dual-stack**: reachable over both IPv4 and IPv6 |
| `[6]` | **IPv6-only**: reachable over IPv6 only |
| `[4]` | **IPv4-only**: reachable over IPv4 only |
| `[L]` | **Loopback-only**: listening, but only on `127.0.0.1` / `::1`, so nothing outside the container can connect |
| `[✗]` | **No listeners**: running but not listening (usually an outbound-only client) |
| `[!]` | **Access denied**: the container's socket tables in `/proc` could not be read |
| `[?]` | **Incomplete**: the container stopped or restarted during the audit, or its socket tables could not be read completely. Re-run |
| `[H]` | **Host network**: uses the host's network stack, so it is not audited separately |
| `[=]` | **Shared**: shares a network namespace (a pod, or `--network container:`) with another listed container, which is audited instead |

How addresses are classified:

*   `0.0.0.0` or a specific IPv4 address (such as the container's own IP) counts as IPv4.
*   A specific IPv6 address counts as IPv6.
*   `[::]` counts as **both** IPv4 and IPv6. With the Linux default (`net.ipv6.bindv6only=0`) a socket bound to `[::]` also accepts IPv4 connections. An application that sets `IPV6_V6ONLY` on such a socket is reported as dual-stack even though it is IPv6-only; `/proc` does not expose that flag.
*   A UDP socket without a fixed peer counts as a listener, because `/proc` does not tell a server from a client that is waiting for answers. A high random UDP port (32768 and up) on an otherwise idle container is usually a client.
*   `127.0.0.0/8` and `::1` are loopback and never make a container IPv4 or IPv6 capable.
*   An IPv4-mapped address (`::ffff:a.b.c.d`) counts as IPv4.

Each row shows:

*   **Container name**
*   **Network mode** - bridge, pasta, host, `pod:<name>`, `container:<name>`, ...
*   **Listeners** - `address:port`, with `/udp` for UDP sockets and `->hostport` when the port is published. Loopback listeners are shown in gray.

Published ports:

| Shown as | Meaning |
|----------|---------|
| `0.0.0.0:80->8080` | Published on **every** address of the host |
| `0.0.0.0:80->127.0.0.1:8080` | Published on that host address only (here: only the host itself can connect) |
| `80/tcp->8080 (no listener)` | Published, but nothing in the container listens on it: a stale `PublishPort=`, a changed port in the application, or a service that died. A container that has only just started may not listen yet; re-run |

Dead ports don't change the exit code.

## What it doesn't do

*   **External network scanning**: it checks the container's socket state, not whether the host or the network actually lets traffic through.
*   **Host-side reachability**: with rootless networking (pasta, rootlessport), Podman can forward IPv6 connections on the host to a container that only listens on IPv4. A `[4]` container can therefore still be reachable over IPv6 from outside; the status describes what the application inside listens on.
*   **Other protocols**: only TCP and UDP. A container that listens on SCTP (`-p 80:80/sctp`) or raw sockets alone is shown as `[✗]`; its published SCTP ports are not judged.
*   **Configuration changes**: it is a read-only auditing tool.
*   **Remote Podman**: with `CONTAINER_HOST`, `CONTAINER_CONNECTION`, `--remote` or `podman-remote`, container PIDs belong to another machine, so the script refuses to run. Run it on the host that runs the containers.

## Options

| Option | Description |
|--------|-------------|
| `-s`, `--summary` | Print only the summary counts |
| `--color` | Always use colors |
| `--no-color` | Never use colors (the `NO_COLOR` variable is also honoured) |
| `-h`, `--help` | Show help |
| `-V`, `--version` | Show the version |

| Exit code | Meaning |
|-----------|---------|
| `0` | Success |
| `1` | A named container is not running, Podman failed or timed out, a required tool is missing or failed, or the report could not be written (disk full, closed stdout) |
| `2` | Unknown option |
| `3` | Audit incomplete: a container stopped or restarted mid-run, or a socket table could not be read completely (`[?]` rows, or a warning on stderr). Re-run |
| `4` | At least one container could not be audited: access denied (`[!]` rows). Re-running as the same user will not help |

When several apply, `1` wins over `3`, and `3` over `4`.

| Environment variable | Effect |
|----------------------|--------|
| `NO_COLOR` | Disable colors (unless `--color` is given) |
| `COLUMNS` | Wrap width when output is not a terminal; ignored unless it is a positive integer |
| `PODMAN` | Podman executable to call (default `podman`) |
| `PODMAN_AUDIT_PROC` | procfs root to read sockets from (default `/proc`); must exist |
| `PODMAN_AUDIT_TIMEOUT` | Seconds allowed per podman call (default `30`); a call that takes longer ends the audit with exit code `1` |
| `PODMAN_AUDIT_BYTE_ORDER` | `little` or `big`; skips byte-order detection |

## Sample Output

Example from a mixed set of containers:

    Container     Network    Listeners (-> published host port)
    -----------------------------------------------------------------
    [D] adguard       bridge     0.0.0.0:53/udp->53 [::]:53/udp->53 [::]:3000->3000
    [6] ente-museum   bridge     [fd00:88::12]:8080->8085
    [4] grocy         bridge     0.0.0.0:80->9283 443/tcp->9284 (no listener) 127.0.0.1:9000
    [H] homeassistant host       (host network - see the host's own sockets)
    [D] immich-server pod:immich [::]:2283->2283
    [=] immich-redis  pod:immich (shares network with immich-server)
    [✗] kometa        bridge     No listeners
    [L] planewatch    bridge     127.0.0.1:12346
    [4] postgres      bridge     10.88.0.7:5432
    [D] uptime-kuma   pasta      [::]:3001->127.0.0.1:3001

    === Summary ===
    Dual-Stack:     3
    IPv6-Only:      1
    IPv4-Only:      2
    Loopback-Only:  1
    No Listeners:   1
    Access Denied:  0
    Incomplete:     0  (stopped, restarted or unreadable during the audit; re-run)
    Host Network:   1  (not audited)
    Shared Netns:   1  (counted once, under the container they share with)
    Dead Ports:     1  (published on the host, but nothing listens in the container)

    IPv6 Capable:   66% (4 of 6 containers with reachable listeners)

The **IPv6 Capable** percentage is the share of containers with externally reachable listeners (`[D]`, `[6]` and `[4]`) that can be reached over IPv6. Loopback-only, non-listening, host-network, shared, unreadable and incomplete containers are left out of it.

## Examples

### IPv6 readiness

    podman-audit network --summary | grep "IPv6 Capable"

### Watch one container

    watch -n 5 --color 'podman-audit network --color my-container'

### Write a report from cron

    # Colors are turned off automatically when the output is not a terminal.
    # The report is written in one go at the end, and the exit code is non-zero
    # if it is incomplete or the write fails, so this keeps the previous report
    # unless the new one is complete:
    podman-audit network > audit-report.txt.new && mv audit-report.txt.new audit-report.txt

## Troubleshooting

### "No running containers found" / "Only pod infra containers are running"

*   Make sure you have running containers: `podman ps`
*   Use `podman-audit --root network` for rootful containers, or run as the user that owns rootless ones
*   Infra containers only hold a pod's network. If nothing else runs, the pod's own containers have exited: `podman ps -a --pod`

### "no running container named ..."

*   Names must match exactly (no wildcards or regular expressions). Check `podman ps --format '{{.Names}}'`.

### `[!]` Access denied / exit code 4

*   The container's `/proc/<pid>/net` tables could not be read. This can happen when `/proc` is mounted with `hidepid` (the PID is then invisible, and Podman confirms the container is still running), or when auditing another user's rootless containers. Run the script as the user that owns the containers, or with `--root` for rootful ones.

### `[?]` Incomplete / exit code 3

*   The container stopped, restarted (new PID or a reused PID, detected from the process start time) or its socket tables could not be read completely while the script ran. Containers that stopped between `podman ps` and `podman inspect` are reported on stderr. Re-run the script; if a container keeps showing `[?]` with "could not read every socket table", check `/proc/<pid>/net/{tcp,tcp6,udp,udp6}` by hand.

### "podman is connected to a remote service"

*   Podman is talking to a remote service (or, with "'podman info' failed", could not say whether it is), so the reported PIDs do not exist on this machine. Unset `CONTAINER_HOST` / `CONTAINER_CONNECTION`, or run the script on the container host.

### Missing colors

*   Colors are off when output is piped, with `--no-color`, or when `NO_COLOR` is set. Use `--color` to force them.
