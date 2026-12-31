# podman-audit-tui

A terminal app that answers three questions about your Podman containers: which **IP addresses** do they have, what do they **listen on**, and which of them **run as root**? Works with Podman 5 and 6, rootless or root.

![IP addresses: networks, containers and their addresses](docs/screenshot.svg)

![Users and root: which containers run as root](docs/screenshot-users.svg)

<details>
<summary>Listening ports</summary>

![Listening ports: what each container listens on, and its published ports](docs/screenshot-ports.svg)

</details>

The pictures show made-up containers.

> [!WARNING]
> **AI warning:** this project was built heavily with Claude (Anthropic). Read it before you run it.

Hobby project, not for sale. No thanks needed.

It replaces three separate scripts, now archived. They are all in here and still work on their own: [podman-ip-inspector](https://github.com/upmcplanetracker/podman-ip-inspector), [Podman-Container-Network-Auditor](https://github.com/upmcplanetracker/Podman-Container-Network-Auditor) and [inspect-rootless-podman-container-users](https://github.com/upmcplanetracker/inspect-rootless-podman-container-users).

## Install

```bash
sudo apt install pipx jq bsdextrautils perl     # Fedora: sudo dnf install pipx jq util-linux perl
pipx install git+https://github.com/upmcplanetracker/podman-audit-tui
pipx ensurepath
exec bash -l                                    # reload the shell
```

**`podman-audit: command not found`?** You may need to reload the shell before it sees the new PATH: run `exec bash -l`, or log out and back in.

No pipx? [Put it in any folder](docs/CONFIGURATION.md#without-pipx-any-folder-also-on-your-path), also directly on your PATH. To update, press `u` in the app: it shows what changes before it installs anything. Needs Python 3.12 or newer.

To remove it: `podman-audit --uninstall`. It shows what it deletes and asks first.

## Use

```bash
podman-audit                      # the app
podman-audit ip -m -u             # or one script, without the app
podman-audit network caddy plex
podman-audit users -q
podman-audit all --compare        # everything in one report, and what changed since last time
```

In the app: tick containers and options, press `r` to run (`x` stops), then `c` to copy, `s` to save or `p` for a plain view to select from. While it runs you see what it is working on and how long it will take. `?` shows instructions. It runs as you; **Restart as root** goes through sudo, and **Restart rootless** goes back.

## Docs

- Instructions: [IP addresses](podman_audit/instructions/ip.md), [Listening ports](podman_audit/instructions/network.md), [Users and root](podman_audit/instructions/users.md)
- [Configuration](docs/CONFIGURATION.md): keys, saving, copying, updating, root, use without pipx, moving from the old scripts
- Full references: [ip](docs/ip.md), [network](docs/network.md), [users](docs/users.md)
- [Everything at once](docs/all.md): for cron, with a message to ntfy or a webhook, or as JSON
- [Security](SECURITY.md), [Changelog](CHANGELOG.md)

MIT licensed.
