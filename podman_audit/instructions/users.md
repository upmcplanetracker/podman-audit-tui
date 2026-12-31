# Users and root

Finds your Quadlet units (`.container` and `.kube`) and shows which users their containers **really** run as, inside the container and on the host. `Config.User` of an image does not tell: many images start as root and drop privileges later.

## How to use it

1. **Containers**: leave all ticked to check everything, including units that have no container right now. Or tick the ones you want.
2. **Options**:
   - `--quiet`: only the summary. Good for a first look; the full detail is long.
   - `--all`: also check containers that no Quadlet unit starts (compose, by hand).
   - `--color`: red is root, green is not, yellow is both.
   - `--pull`: download missing images of stopped units, to look inside them.
   - `--log-to-file`, `--log-dir`: the script's own detailed log, besides what you save here.
   - `--fail-on-root`: only changes the exit status, for use in scripts.
   - `quadlet_dir`: look for units in these folders only.
3. Press **Run** (`r`). A full run takes a while, because every image is looked into. The line above the output shows how far it is.

Without the app: `podman-audit users -q`

## Reading the summary

- **Running ONLY as root**: worth a look first.
- **Running as root + other users**: typical for images with an init (s6, PUID/PGID).
- `live: root->anna`: root inside the container is `anna` on the host.
- `[root = host user]`: container root is your own account.
- `started Ns ago`: root may only be startup work. Run it again later.

Nothing from an image is ever run. Files are read through a container that is created but never started, and removed right away. **Stop** cleans up too.

## Exit status

| Code | Meaning |
|---|---|
| 0 | Finished |
| 1 | Error: Podman failed, or no unit files were found |
| 2 | Wrong option |
| 3 | Output or log could not be written completely |
| 4 | Finished, but something is under "Unknown / check failed" |
| 5 | Finished, and `--fail-on-root` found root |

More detail: [full reference](https://github.com/upmcplanetracker/podman-audit-tui/blob/main/docs/users.md)
