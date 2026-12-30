# plan.md: podman-audit-tui

One terminal app and one command for three separate scripts:

| Page / subcommand | Script | Old repo (archived) |
|---|---|---|
| IP addresses / `ip` | `podman-ip-inspector` | podman-ip-inspector |
| Listening ports / `network` | `podman-network-audit` | Podman-Container-Network-Auditor |
| Users and root / `users` | `inspect-container-users` | inspect-rootless-podman-container-users |

## 1. Decision: keep three scripts, add one front end

Merging them into one big script was considered and rejected:

- They share almost no logic: one reads `podman network inspect`, one reads `/proc`, one parses Quadlet units and images.
- They carry 512 offline tests, plus tests against real Podman 5 and 6. A merge would put all of that at risk and make nothing easier to use.
- Exit codes differ per script, and cron jobs may rely on them.

So: a Python package (`podman_audit`) ships the scripts unchanged in behaviour. The app (Textual, as in blocktop) only builds a command line, runs the script and shows its output. The CLI hands over to the same scripts.

## 2. Script changes (only what container selection needs)

- `podman-ip-inspector`: `-c` can be given several times. Exit 2 if any named container was not found; what was found is still printed.
- `inspect-container-users`: new `-c/--container NAME`, repeatable. A named container is checked whether or not a Quadlet unit started it. Without `-c`, running containers that no unit starts are named in a note instead of being skipped silently.
- `podman-network-audit`: already takes names. Unchanged.

## 3. App

- One page per script. Per page: container picker (All / None / some, collapsible), one checkbox per flag, save settings, output.
- All ticked = no filter, so units without a container and networks without containers stay in the report.
- Copy: drag + Ctrl+C, a Copy all button, and a plain view outside the app for terminals without clipboard support.
- Save: `<name>[_<computer>]_<YYYY-MM-DD>_<HH-MM-SS>.txt`, whitespace becomes `_`, home folder by default, mode 0600, never overwrites.
- Runs as the user. "Restart as root" goes through sudo; "Restart rootless" goes back to the user who called sudo.
- GitHub link at the top right; instructions per page, bundled and on GitHub.

## 4. Compatibility

- Podman 5.x and 6.x. No `ps --format '{{.Labels}}'` (a map in 5, a string in 6): labels come from `container inspect`.
- Python 3.12 or newer (Ubuntu 24.04 and later), sudo or sudo-rs.

## 5. CI (every PR)

- ShellCheck, ruff, mypy, pytest (oldest and newest Python), offline script tests.
- Real Podman 5 and 6, root and rootless.
- Trivy (vulnerable dependencies, secrets), also weekly.
- Dependabot for Python packages and actions.
