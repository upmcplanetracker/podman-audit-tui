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

## 6. v1.1.0: feedback while it works

- **Progress** comes from the scripts, not from guessing: they write `DONE TOTAL ACTIVITY` to a file named by the app. A file instead of a pipe, because `podman` can leave helpers behind that would keep a pipe open. `progress.py` turns it into percentage and time left.
- **Every key answers.** Keys that make no sense now stay pressable but gray, and say why. A key bar of our own replaces Textual's footer, which cannot show that.
- **Updates** come from GitHub releases, not from `main`. The app compares the downloaded release with the installed files, then gives pipx the address with the SHA-256 of that same download.
- **Any folder.** The launcher `podman-audit` resolves its own location, keeps a private venv beside it and starts the package next to it. An update of such a copy renames the old files away and the new ones in, all or nothing, and touches only these two names, because the folder may be someone's `~/bin`.
- **Colors** in the users script are added to finished lines, so the text without them is the same as before (tested).

## 7. v1.3.0: uninstall

- **`--uninstall` undoes the way it was installed**: pipx or uv remove what they put there; in a folder only the launcher, the package and `.podman-audit-*` go, by name, plus links to the launcher in the PATH. A git checkout is left to its owner.
- It lists what goes and asks. Without a terminal it needs `--yes`.

## 8. v1.4.0: `podman-audit all`

- **Findings come from the scripts as data**, not from reading their output: they append tab-separated lines to a file named in `PODMAN_AUDIT_FACTS`, the same way as the progress. No new flags, and the output stays as it is (tested).
- **A change must mean something.** Addresses, random ports and root during a health check are left out, and what could not be checked keeps its last known state. An alert that cries wolf gets turned off.
- **Remember last.** The report for the next comparison is written after the message was sent.
- Settings of the messages are the same three as in the Firewalla scripts.
