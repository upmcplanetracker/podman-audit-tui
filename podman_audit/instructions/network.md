# Listening ports

Shows what each running container listens on (TCP and UDP), whether that is reachable over IPv4, IPv6 or both, and which host ports lead to it. Nothing is installed or run inside the containers.

## How to use it

1. **Containers**: leave all ticked, or tick the ones you want.
2. **Options**: `--summary` prints only the counts.
3. Press **Run** (`r`). Then **Copy all** (`c`), **Save** (`s`) or **Plain view** (`p`).

Without the app: `podman-audit network caddy plex`

## Reading the output

| Mark | Meaning |
|---|---|
| `[D]` | Reachable over IPv4 and IPv6 |
| `[6]` / `[4]` | Reachable over IPv6 only / IPv4 only |
| `[L]` | Listens on loopback only: nothing outside the container can connect |
| `[✗]` | Listens on nothing |
| `[!]` | No permission to read its sockets |
| `[?]` | Stopped or restarted meanwhile. Run it again |
| `[H]` | Uses the host's network, not audited |
| `[=]` | Shares the network of another container in the list |

- `0.0.0.0:80->8080`: published on **every** address of the host.
- `0.0.0.0:80->127.0.0.1:8080`: published on that host address only.
- `80/tcp->8080 (no listener)`: published, but nothing in the container listens there.

## Exit status

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | A named container is not running, or Podman failed |
| 2 | Unknown option |
| 3 | Incomplete: something restarted. Run it again |
| 4 | A container could not be audited. Running it again as the same user will not help |

More detail: [full reference](https://github.com/upmcplanetracker/podman-audit-tui/blob/main/docs/network.md)
