# Users and root: full reference

`podman-audit users` runs `inspect-container-users`. In the app it is the page **Users and root**. Short version: [instructions](../podman_audit/instructions/users.md).

## What it does

The script finds every `.container` and `.kube` Quadlet unit (Quadlet's own search paths by default, or the directories you pass), works out which container belongs to each unit, and reports three things per container:

1. **`/etc/passwd`** from the image the container is running: which accounts exist.
2. **`Config.User`** from that image: the launch-time default only. This does **not** show a privilege drop done inside the container by `setpriv`, `gosu`, `su-exec` or s6.
3. **Live user(s)** from `podman top <container> user huser` on the **running** container, both as the user inside the container and as the host user it maps to. This is the only check that tells the truth for images that start as root and drop privileges afterwards.

**Root means uid 0, not the name `root`.** User names come from the container's own `/etc/passwd`, where uid 0 can be called anything and `root` can be any uid. The script compares each process's host uid with the one container uid 0 maps to (`/proc/<pid>/uid_map`), and marks a misleading name as `app(uid 0)` or `root(not uid 0)`. Only if that map can't be read does the name decide, and the detail says so.

At the end, containers are sorted into these groups:
- Running **only** as root
- Running as root **plus** other users
- Running as **non-root**
- **Stopped** / not running
- **Unknown** / check failed

When root is seen at runtime, the script also looks through the image's entrypoint and init scripts and the container's environment for known privilege-drop setups: PUID/PGID (linuxserver.io-style s6-overlay images), or `setpriv` / `gosu` / `su-exec` / `s6-setuidgid` style drops. It reports which one it found. Symlinked scripts are followed inside the image, and a bare `Entrypoint` name (e.g. `docker-entrypoint.sh`) is looked up in the image's `PATH`. If any source can't be read, the mechanism is reported as `unknown (probe incomplete)` rather than "nothing found".

A container that started less than 2 minutes ago and shows root is tagged `started Ns ago`: root may only be startup work before a privilege drop, so re-run later.

### Safe by design

Nothing from the images is ever run. To read files from an image, the script creates a scratch container that is **never started**: networking is off, pulls are disabled, image volumes are ignored, and the entrypoint is replaced with one that doesn't exist. Files are copied out with `podman cp`, and the scratch container and its volumes are removed straight away, including on Ctrl-C. Every podman call has a timeout and gets no stdin, so it can't hang on a prompt. Control characters in anything printed (an image's `/etc/passwd`, scripts, user names) are shown as `?`, so an image can't send escape sequences to your terminal or log.

Scratch containers are labelled with the run that made them. If a run is killed hard (`kill -9`, OOM, reboot), the next run removes its leftovers and says so. Scratch containers of a run that is still going are left alone.

### How containers are matched to units

1. The `PODMAN_SYSTEMD_UNIT` label that Podman puts on containers started by systemd (read with `podman container inspect`, because `podman ps --format {{.Labels}}` is a map on Podman 5.x but a flat string on 6.x). This handles `ContainerName=` specifiers such as `%N` and template units (`foo@.container` reports every running instance).
2. If no container has that label, `ContainerName=` is tried, or Quadlet's default name `systemd-<unit>` when `ContainerName=` isn't set.

All containers of a `.kube` unit carry that label, so each one is reported. The pod's infra container and Podman's service container are left out: they run nothing of yours.

`ServiceName=` is honored in both steps. Units whose container isn't running are checked again at the end against a fresh container list, so a unit that was just restarting isn't reported as stopped. If a container's label can't be read, unmatched units go to **Unknown**.

For a running container, the image it is **actually running** is inspected, even if its tag has since been pulled to a newer image or removed. When the tag has moved on, the result is marked `image updated since start` (the container needs a restart to pick up the new image).

Each container is re-inspected right before it is checked and from then on addressed by ID. If it was restarted, stopped or removed during the audit, it is reported as `changed during audit` or `disappeared during audit -- re-run` instead of mixing data from two containers.

### Unit-file handling

Unit files are read the way systemd and Quadlet read them:
- Keys are only read from the right section (`[Container]`, `[Kube]`, `[Image]`, `[Build]`).
- If a key is set more than once, the last value wins.
- Drop-ins are applied from `<unit>.container.d/`, the dash-truncated `foo-.container.d/` / `foo-bar-.container.d/` (for `foo-bar-baz.container`), and `container.d/`. Same-named files: the more specific directory wins. Files are applied in byte order, whatever your locale.
- Lines ending in `\` are joined to the next line, and surrounding quotes are removed.
- Only whole lines starting with `#` or `;` are comments.
- With `Rootfs=` instead of `Image=` there is no image to look into, so only the live users are reported.
- `Image=foo.image` and `Image=foo.build` are followed to the image named in that `.image` or `.build` unit.
- A unit whose file or drop-in can't be read (or is a dangling symlink) goes to **Unknown** instead of being checked with partial settings. Directories that can't be scanned are reported as warnings.

## Options

| Flag | Long form | Description |
|------|-----------|-------------|
| `-q` | `--quiet` | Hide per-container detail. Shows a progress bar (only on a terminal) and prints just the summary. |
| `-l` | `--log-to-file` | Also write all per-container detail to a log file (mode `0600`) named `inspect-<UTC time>-<random>.log`, so runs never overwrite each other. The log starts with a `# Started:` line and ends with `# Run completed:` or `# RUN INCOMPLETE: ...`. The summary still prints to stdout. |
| | `--log-dir DIR` | Write the log file to `DIR`. Turns on `-l`. |
| `-p` | `--pull` | Pull images that are missing locally for units that aren't running, so their `/etc/passwd` and `Config.User` can be shown. Running containers never need this. |
| | `--fail-on-root` | Exit with status `5` if a container runs **only** as root, e.g. to get a mail from cron. `--fail-on-root=any` also counts containers that run as root plus other users (most s6-overlay images do). |
| `-a` | `--all` | Also check containers that no Quadlet unit starts (compose, by hand). Without it, running ones are listed in a note at the end. |
| | `--color`, `--no-color` | Colors on or off. Default: on if the output is a terminal and `NO_COLOR` is not set. The log file never has colors. |
| `-c` | `--container NAME` | Check only this container (exact name). Repeat for several. It need not belong to a unit. |
| `-V` | `--version` | Show the version and exit. |
| `-h` | `--help` | Show help and exit. |

Short options can be combined, e.g. `-ql`. An unknown option exits with status `2`.

## Folders

| Argument | Default | Description |
|----------|---------|-------------|
| `quadlet_dir ...` | Quadlet's search paths (see below) | One or more directories to scan recursively, in the order given. |

With no directory given, the same paths Quadlet uses are scanned, highest priority first. If a unit file name appears in more than one place, only the first one is used, just as Quadlet does.

- **rootless:** `$XDG_RUNTIME_DIR/containers/systemd`, `~/.config/containers/systemd`, `/etc/containers/systemd/users/$UID`, `/etc/containers/systemd/users`, and the same two under `/usr/share/containers/systemd` (Podman 6)
- **root:** `/run/containers/systemd`, `/etc/containers/systemd` (without `users/`), `/usr/share/containers/systemd`

## Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `QUADLET_UNIT_DIRS` | | Colon-separated directories to scan instead of the search paths, as in Quadlet itself. |
| `ICU_LOG_DIR` | `~/.local/share/inspect-container-users` | Where log files go when using `--log-to-file`. |
| `ICU_PODMAN_TIMEOUT` | `60` | Seconds allowed for each podman call. Must be a positive whole number. |
| `ICU_PULL_TIMEOUT` | `600` | Seconds allowed for each `podman pull`. Must be a positive whole number. |
| `LOG_DIR` | | **Deprecated.** Still used if `ICU_LOG_DIR` and `--log-dir` aren't set, but prints a warning. The name is too generic and clashes with other tools. |

If `HOME` is unset (some services, `env -i`), it is taken from the passwd database.

## Exit status

| Code | Meaning |
|------|---------|
| `0` | Audit finished |
| `1` | Fatal error (podman missing, bad environment value, no units found, ...) |
| `2` | Usage error |
| `3` | Audit finished, but writing to stdout or the log file failed (e.g. disk full); that output is incomplete |
| `4` | Audit finished, but at least one unit or `-c` name is under **Unknown / check failed** |
| `5` | Audit finished, and `--fail-on-root` found a container running as root |
| `129` / `130` / `141` / `143` | Interrupted by SIGHUP / SIGINT / SIGPIPE / SIGTERM |

If several apply, `3` wins over `5`, and `5` over `4`.

## From cron: only make noise if something runs only as root

```bash
out=$(podman-audit users -q --fail-on-root 2>&1) || printf '%s\n' "$out"
```

cron has a short `PATH`: use the full path, usually `~/.local/bin/podman-audit`.

## Sample output

```
Found 12 unit file(s) in: /home/user/.config/containers/systemd

===================================================================
SUMMARY
===================================================================

Running ONLY as root (1):
  - systemd-minuspod (unit: minuspod.container, image: ghcr.io/example/minuspod:latest, live: root->user, mechanism: setpriv/gosu) [root = host user]

Running as root + other users (2):
  - plex (unit: plex.container, image: lscr.io/linuxserver/plex:latest, live: abc->100910, root->user, mechanism: PUID/PGID) [root = host user]
  - sonarr (unit: sonarr.container, image: lscr.io/linuxserver/sonarr:latest, live: abc->100910, root->user, mechanism: PUID/PGID, image updated since start) [root = host user]

Running as non-root (4):
  - caddy (unit: caddy.container, live: caddy->100999)
  - syncthing (unit: syncthing.container, live: 1000->user)
  - gitea (unit: gitea.container, live: git->100999)
  - vaultwarden (unit: vaultwarden.container, live: 1000->101000)

Not running / stopped (2):
  - jellyfin (unit: jellyfin.container) (image: docker.io/jellyfin/jellyfin:latest, no container)
  - audiobookshelf (unit: audiobookshelf.container) (image: ghcr.io/advplyr/audiobookshelf:latest, state: exited)

Unknown / check failed (0):
  (none)

Done.
```

`live:` lists `container-user->host-user` pairs. In rootless Podman, container root normally maps to **your own host account**. When it does, the entry is tagged `[root = host user]`: anything that escaped that container would have your user's full privileges. `UserNS=keep-id`, or running as a non-root container user (which maps to a subordinate UID), avoids that.

## Requirements

- [Podman](https://podman.io/) 5.x or 6.x (rootless or rootful)
- Bash 4.4+
- GNU coreutils (`timeout`, `stat`, `truncate`, `mktemp`), `find`, GNU `tar`, `awk` (mawk or gawk)
- Images of running containers are always present locally. For units that aren't running, use `-p/--pull` to fetch missing images.
- Linux `/proc` (used to read a container's uid map, and to tell a finished run's scratch containers from a running one's)
