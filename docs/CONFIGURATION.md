# Configuration

Everything is in the app, or on the command line. Only the messages of [`podman-audit all`](all.md) have a settings file.

## Command line

```
podman-audit [--root] [--page ip|network|users] [--save-dir DIR] [--hostname] [--autosave] [--no-update-check]
podman-audit [--root] ip|network|users [options of that script]
podman-audit [--root] all [--compare] [--fail-on-root[=any]] [--json] [--notify] [-q]
podman-audit [--root] --uninstall [--yes]
```

| Option | What it does |
|---|---|
| `--root` | Run as root, through sudo. Shows the containers of root instead of yours |
| `--page` | Page to start on |
| `--save-dir DIR` | Folder for saved reports (default: your home folder) |
| `--hostname` | Computer name in file names |
| `--autosave` | Save every run by itself |
| `--no-update-check` | Do not look for a new version at the start |
| `--uninstall` | Delete podman-audit (see [Uninstalling](#uninstalling)). `--yes` skips the question |

To make your choices permanent, use an alias: `alias pa='podman-audit --save-dir ~/reports --hostname'`.

## Keys

| Key | Action | Key | Action |
|---|---|---|---|
| `r` | Run | `o` | Show or hide the options (lit while shown) |
| `x` | Stop. A second time: kill | `F5` | Read the container list again |
| `c` | Copy all | `u` | Look for an update |
| `s` | Save | `?` | Instructions |
| `p` | Plain view | `q` | Quit |
| `1` `2` `3` | Switch page | `Tab`, `Space`, `Enter` | Move, tick, press |

A gray key can do nothing right now; press it to see why. During a run that goes for Run, Copy all, Save, Plain view and Update.

## While it runs

The line above the output shows how much is done, the time left and when it should finish, and below that what the script is doing. The time left assumes that the remaining containers take as long as the average so far, so it gets better along the way. It appears once there is something to go by. Each page can run its own job at the same time.

## Updating

At every start the app asks GitHub, in the background, for the number of the newest release. If it is newer than yours, it says so and `Update` lights up; if you have the latest, it says that for 5 seconds. Without a network nothing happens. `--no-update-check` turns this off; running a script directly (`podman-audit ip`) never checks.

`u` asks GitHub for the newest **release** and shows its changelog and the difference to your installed files. Nothing is installed until you press **Update and restart**. The installer gets the checksum of the download you just looked at, and refuses anything else. If it fails, the version you have stays.

The app finds out by itself where it is and how it got there:

| Installed with | What **Update** does |
|---|---|
| pipx, uv | Installs the release with the same tool |
| By hand, in any folder | Replaces `podman-audit` and `podman_audit/` in that folder, and nothing else. The version before is kept in `.podman-audit-previous` |
| `git clone` | Fast-forwards the clone to the release. Fails, without changing anything, if you have commits of your own |

It has to run as the user the copy belongs to: if the app runs as root, restart rootless first.

## Uninstalling

`podman-audit --uninstall` shows what it is going to do and asks first. Without a terminal it needs `--yes`.

| Installed with | What it does |
|---|---|
| pipx, uv | `pipx uninstall podman-audit-tui`, or the same with uv. This also removes the three old command names |
| By hand, in any folder | Deletes `podman-audit`, `podman_audit/` and `.podman-audit-*` there, and links to it in your PATH. Other files in the folder stay |
| `git clone` | Nothing. Delete the folder yourself |

A copy that belongs to root, such as one in `/usr/local/bin`: `podman-audit --root --uninstall`.

Saved reports, `~/.config/podman-audit`, `~/.local/state/podman-audit`, containers, and the packages from apt or dnf stay. If bash still looks for it at the old place, run `hash -r`.

Before v1.3.0 there is no `--uninstall`: use the command from the table, or delete those files.

## Without pipx: any folder, also on your PATH

`podman-audit` and `podman_audit/` side by side are all it takes. For example, directly in `~/bin`:

```bash
sudo apt install python3-venv jq bsdextrautils perl
curl -L https://github.com/upmcplanetracker/podman-audit-tui/archive/refs/tags/v1.4.1.tar.gz |
  tar xz -C ~/bin --strip-components=1 --wildcards '*/podman-audit' '*/podman_audit'
podman-audit
```

Or keep the folder elsewhere and link to it: `ln -s ~/apps/podman-audit-tui/podman-audit ~/bin/`.

If the shell says `command not found`, the folder is not on your PATH, or the shell has not noticed yet: run `exec bash -l`, or log out and back in.

The first start installs Textual into `.podman-audit-venv` in the same folder, which takes a moment and needs the network. The folder can be moved. To remove it all: `podman-audit --uninstall`. If you also installed it with pipx, the one that comes first in your PATH runs: `type -a podman-audit`.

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

If pipx notes that a command "was already on your PATH" somewhere else, such as `/usr/local/bin`, an old copy is still there and may run instead of the new one. `type -a podman-ip-inspector` lists them all; remove the old ones (in `/usr/local/bin` with sudo).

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

A release is what `u` finds, so after merging: raise the version (also in the download command above), then `gh release create vX.Y.Z`.

The app sets `PODMAN_AUDIT_PROGRESS` to a file, and the scripts write `DONE TOTAL ACTIVITY` to it at every step. Without the variable they write nothing.

In the same way, `podman-audit all` sets `PODMAN_AUDIT_FACTS`, and the scripts write their findings there. The format is at the top of `podman_audit/facts.py`.

Flags are listed in `podman_audit/tools.py`; the app draws the checkboxes from that list, and a test compares it with each script's `--help`. After changing dependencies, run the `uv pip compile` commands at the top of `requirements.txt` and `requirements-dev.txt`.
