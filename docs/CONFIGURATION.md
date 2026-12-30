# Configuration

There is no config file. Everything is in the app, or on the command line.

## Command line

```
podman-audit [--root] [--page ip|network|users] [--save-dir DIR] [--hostname] [--autosave]
podman-audit [--root] ip|network|users [options of that script]
```

| Option | What it does |
|---|---|
| `--root` | Run as root, through sudo. Shows the containers of root instead of yours |
| `--page` | Page to start on |
| `--save-dir DIR` | Folder for saved reports (default: your home folder) |
| `--hostname` | Computer name in file names |
| `--autosave` | Save every run by itself |

To make your choices permanent, use an alias: `alias pa='podman-audit --save-dir ~/reports --hostname'`.

## Keys

| Key | Action | Key | Action |
|---|---|---|---|
| `r` | Run | `1` `2` `3` | Switch page |
| `s` | Save | `o` | Hide or show the options, for more output |
| `c` | Copy all | `F5` | Read the container list again |
| `p` | Plain view | `?` | Instructions |
| `Tab`, `Space`, `Enter` | Move, tick, press | `q` | Quit |

## Choosing containers

Open **Containers** on a page, then use **All**, **None**, or tick them one by one. With all ticked, no filter is passed to the script, so containers that start in the meantime are included too. The line starting with `$` shows the matching command; you can paste it into a shell or a cron job.

## Saved files

`<name>[_<computer>]_<date>_<time>.txt`, for example `podman-ip-inspector_pihole1_2026-12-30_07-05-09.txt`.

- Date and time are those of the run, in local time. They are also in the first lines of the file, with the user, the command and the exit status.
- Spaces and special characters in the name become `_`. The folder must exist, and may contain spaces.
- Files are never overwritten: saving the same run twice adds `_2`.
- Files are readable by you only (mode 0600). As root through sudo, reports still go to **your** home and belong to you.
- The computer name is left out of the content too, unless you tick it.

`--log-to-file` on the users page is something else: the script's own, more detailed log.

## Copying

1. **Copy all** (`c`), or drag over the text and press `Ctrl+C`.
2. If nothing arrives: **Plain view** (`p`) prints the output outside the app, where your terminal's own selection and scrollback work. Enter goes back.

On a desktop, copying uses `wl-copy`, `xclip` or `xsel`. Over SSH, or as root on Wayland, the app asks the terminal instead (OSC 52). Kitty, WezTerm, Alacritty, foot, iTerm2 and Windows Terminal allow that; GNOME-style terminals usually don't, and none of them says so. Inside tmux, add `set -s set-clipboard on` to `~/.tmux.conf`.

Links open with `Ctrl+click` in most terminals. A plain click opens them on a desktop, and copies them over SSH.

## Root and rootless

Podman keeps the containers of root and of each user apart. The app shows those of the user it runs as, named at the top. **Restart as root** asks for your password through sudo (sudo-rs works too) and starts over with root's containers; the bar turns red. **Restart rootless** goes back.

`sudo podman-audit` does not work on most systems, because sudo doesn't look in `~/.local/bin`. Use `podman-audit --root`.

## Environment variables

The scripts read their own, also when run from the app: `PODMAN_IP_INSPECTOR_TIMEOUT` ([ip](ip.md)), `PODMAN_AUDIT_TIMEOUT` ([network](network.md)), `ICU_PODMAN_TIMEOUT`, `ICU_PULL_TIMEOUT`, `ICU_LOG_DIR`, `QUADLET_UNIT_DIRS` ([users](users.md)). sudo drops them.

## Moving from the old scripts

The old commands (`podman-ip-inspector`, `podman-network-audit`, `inspect-container-users`) come with this package and take the same options, so cron jobs keep working. Remove the old copies first, because pipx does not replace files it did not put there:

```bash
rm -f ~/.local/bin/{podman-ip-inspector,podman-network-audit,inspect-container-users}
```

New in the scripts: `-c` can be repeated in `podman-ip-inspector`, and `inspect-container-users` has `-c` and `--all`.

The scripts also run without Python: copy one from [`podman_audit/scripts`](../podman_audit/scripts).

## Development

```bash
pip install -e '.[dev]'
ruff check . && ruff format --check . && mypy && pytest
shellcheck -S warning -x podman_audit/scripts/* tests/*/*.sh tests/*/stub/podman
for t in ip network users; do bash tests/$t/run-tests.sh; done          # fake podman
for t in ip network users; do bash tests/$t/real-podman.sh; done        # your podman, cleans up
REAL_PODMAN=1 pytest tests/app/test_real_podman.py                      # the app, your podman
```

Flags are listed in `podman_audit/tools.py`; the app draws the checkboxes from that list, and a test compares it with each script's `--help`. After changing dependencies, run the `uv pip compile` commands at the top of `requirements.txt` and `requirements-dev.txt`.
