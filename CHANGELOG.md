# Changelog

Newest first.

## v1.4.1

- The tests and examples use made-up names. The app works as before.

## v1.4.0

- **`podman-audit all`**: all three audits in one report with one exit status, for cron and timers. [How to use it](docs/all.md).
  - `--compare` says what changed since the last time: containers, ports, networks, and who runs as root.
  - `--notify` sends that to ntfy or a webhook; `-q` prints nothing on normal days.
  - `--fail-on-root` and `--json`.
- `podman-ip-inspector` 1.6.0, `podman-network-audit` 1.6.0 and `inspect-container-users` 1.5.0 can hand their findings to `podman-audit all`. Their own output is the same as before.

## v1.3.2

- `u` also works for a copy that uv keeps in a folder of your own (`UV_TOOL_DIR`). `--uninstall` already did.
- Characters that make a terminal show text in reverse are removed from the output, like escape sequences.
- The download command in the docs fetched v1.1.0. A test now keeps it at the current version.

## v1.3.1

- `inspect-container-users` 1.4.1: a container with a very long process list could be reported as "podman top matched no process to a host user" although its processes were matched.

## v1.3.0

- `podman-audit --uninstall` deletes the app, however it was installed. It shows what goes and asks first.

## v1.2.0

- The app looks for a newer release when it starts, says so, and lights up `Update`. Nothing is downloaded or installed by itself. `--no-update-check` turns it off.

## v1.1.1

- README: reload the shell after installing if `podman-audit` is not found, and how to find old copies of the scripts.
- Copies without pipx say the same after their first start, if they are not on the PATH.

## v1.1.0

**App**

- While a script runs: a clock, a progress bar with percentage, the time left, when it should be done, and what it is working on.
- `u` updates the app: it shows what is new and the difference to your files, then installs the release and restarts.
- Works without pipx: put `podman-audit` and `podman_audit/` in any folder, also one on your PATH. `u` finds out where it is and updates that copy.
- `x` stops a run. The keys at the bottom are in the same order as the buttons, and flash when pressed.
- Keys and buttons that make no sense right now are gray, and say why when pressed ("Busy, try again when the job is done").
- `Options` is lit while the options are shown.
- Refresh (`F5`) says what it found: how many containers, and which are new or gone.
- IP addresses: `--all-extra` and its five columns tick each other.
- Page names are easier to tell apart.
- Fixed: after a long run the output could stay at the end instead of the beginning.

**Scripts**

- `inspect-container-users` 1.4.0: `--color` and `--no-color`. Colors are on by default on a terminal, off in pipes and logs. The progress bar of `-q` shows the current step, and counts containers without a unit.
- `podman-ip-inspector` 1.5.1, `podman-network-audit` 1.5.2: tell the app how far they are. No change on the command line.

## v1.0.0

First release. One app and one command for three scripts that used to have their own repositories.

- App with a page per script: choose containers, tick options, run, stop, copy, save.
- `podman-audit ip`, `network` and `users` run the scripts without the app. The old command names still work.
- `podman-ip-inspector` 1.5.0 (was 1.4.1): `-c` can be repeated. With several, exit status 2 means at least one was not found.
- `podman-network-audit` 1.5.1: unchanged.
- `inspect-container-users` 1.3.0 (was 1.2.1): `-c NAME` checks only the containers you name, also ones without a Quadlet unit. `--all` adds all containers without a unit. Without either, running ones are listed in a note at the end.
