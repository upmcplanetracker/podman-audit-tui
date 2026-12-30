# IP addresses: full reference

`podman-audit ip` runs `podman-ip-inspector`. In the app it is the page **IP addresses**. Short version: [instructions](../podman_audit/instructions/ip.md).

```
📡  adsb.network (10.89.0.0/24, fd52:317c:ee6:631::/64)
   ├── airspy 10.89.0.2, fd52:317c:ee6:631::2
   └── litellm 10.89.0.5

📡  llm.network (10.89.1.0/24)
   └── litellm 10.89.1.7
```

## Requirements

- Podman 5.0 or newer (older versions don't report containers in `podman network inspect`; the script refuses to run on them)
- `jq` 1.6 or newer, `timeout` (coreutils)
- `column` (table view): `bsdextrautils` on Debian/Ubuntu, `util-linux` on Fedora
- `perl` (optional, for color)

## Options

| Option | What it does |
|---|---|
| `-n`, `--network NAME` | Only this network |
| `-c`, `--container NAME` | Only this container, on every network it is attached to. Repeat for several |
| `-m`, `--map` | Tree instead of a table |
| `-u`, `--usage` | Add an IPv4 usage summary (used / assignable) per network |
| `-d`, `-g`, `--dns`, `--internal`, `--mac` | Add the driver, gateway, DNS, internal or MAC column |
| `-a`, `--all-extra` | All five of them |
| `--color`, `--no-color` | Force colors on or off |

`PODMAN_IP_INSPECTOR_TIMEOUT` sets the seconds allowed per podman call (default 30).

## Exit status

| Code | Meaning |
|---|---|
| `0` | Success |
| `1` | Error: a podman query failed or timed out, a bad option, a missing dependency |
| `2` | A `-n` or `-c` name was not found. With several `-c`, the others are still shown |
| `3` | Incomplete: a running container was missing from Podman's network data. Run it again |

So `podman-audit ip -c plex >/dev/null` works as a check in scripts.

## Notes

- **Only running containers on a Podman network are listed.** Stopped containers, and those using pasta / slirp4netns (the rootless default when no network is given) or `host` networking, aren't attached to a Podman network, so there's nothing to inspect. If a `-c NAME` finds nothing, a hint on stderr says whether the container exists and its state / network mode.
- **A pod is listed once,** under its infra container (`<pod-id>-infra`), which holds the one address all members share. The same goes for `--network container:NAME`. `-c MEMBER` finds nothing, but the hint names the container to use instead.
- **Output is a point-in-time snapshot,** checked against `podman ps`. If a network or container changes mid-run (e.g. a Quadlet or compose restart), the query is repeated up to 3 times; a running container still missing after that is named on stderr and the exit status is `3`. Re-run.
- **`-` as subnet** means Podman manages no addresses on that network (e.g. macvlan with DHCP), so its containers show `No IP`.
- **Usage summary** counts IPv4 only, one line per IPv4 subnet; only addresses inside that subnet count. "Assignable" excludes the network, broadcast (except `/31` and `/32`), and gateway addresses. For a network created with `--ip-range`, only that range counts, because Podman hands out no other address; containers with a static address outside it are mentioned separately.
- **Subnet warnings** cover identical subnets and overlapping ones (e.g. a `/16` that contains another network's `/24`), IPv4 and IPv6. Podman refuses to create overlapping bridge networks, but not macvlan or ipvlan ones, or networks whose config file was written by hand. All networks are compared, also with `-n` or `-c`. Your LAN and other host routes are not. The exit status doesn't change.
- **Color** is on when output is a terminal, unless `NO_COLOR` is set or `TERM=dumb`.
