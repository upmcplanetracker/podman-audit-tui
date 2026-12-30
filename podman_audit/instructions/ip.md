# IP addresses

Lists your Podman networks, their subnets, and the IPv4/IPv6 addresses of the containers on them. Warns about duplicate and overlapping subnets.

## How to use it

1. **Containers**: leave all ticked for a full list, or tick the ones you want.
2. **Options**: `--map` gives a tree instead of a table, `--usage` adds how many IPv4 addresses are in use. `--all-extra` turns on the driver, gateway, DNS, internal and MAC columns at once.
3. Press **Run** (`r`). Then **Copy all** (`c`), **Save** (`s`) or **Plain view** (`p`).

Without the app: `podman-audit ip -m -u -c plex -c sonarr`

## Good to know

- Only **running** containers on a Podman network have an address to show. Those using pasta, slirp4netns or the host's network do not.
- A **pod** is listed once, as its infra container (`...-infra`). That container holds the address all members share.
- `-` as subnet means Podman manages no addresses there, for example macvlan with DHCP.
- **Usage** counts IPv4 only. If the network has an `--ip-range`, only that range counts.

## Exit status

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | Error: Podman failed or timed out, or a tool is missing |
| 2 | A network or container you named was not found |
| 3 | Incomplete: a container was restarting. Run it again |

More detail: [full reference](https://github.com/upmcplanetracker/podman-audit-tui/blob/main/docs/ip.md)
