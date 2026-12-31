# tasks.md: podman-audit-tui

- [x] plan.md: name, keep three scripts, one front end
- [x] Scripts: `-c` (ip: repeatable, users: new), `--all` (users); offline tests
- [x] App: pages, checkboxes, container picker, run/stop, copy, plain view, save
- [x] Restart as root / rootless, tested with sudo-rs
- [x] Instructions per page, references, README, CONFIGURATION, SECURITY, CHANGELOG
- [x] CI, Trivy (PR + weekly), Dependabot (weekly)
- [x] Real Podman 5.8.6 and 6.2.1, rootless
- [x] PR to `main`; CI green on GitHub
- [x] v1.0.0 released
- [x] Point the READMEs of the three old repos here, then archive them

## v1.1.0

- [x] `--all-extra` and its five columns follow each other
- [x] Clock, percentage, time left and current step while a script runs
- [x] Colors in `inspect-container-users`
- [x] Key bar: Stop, flash, gray when not possible with a reason, Options lit
- [x] F5 reports what it found
- [x] Update from inside the app, with the difference shown first
- [x] Page names separated
- [x] Runs from any folder without pipx, and updates itself there
- [x] Merge, then release v1.1.0

## v1.3.0

- [x] `--uninstall` for pipx, uv and copies in a folder; tried with real installs of each
- [x] Merge, then release v1.3.0

## v1.3.1

- [x] Pipes into `grep -q` that could fail at random, `cp -R` (ShellCheck 0.12)
- [x] Merge, then release v1.3.1

## v1.3.2

- [x] Audit: docs, uv in a folder of your own, characters that reverse text
- [x] Merged; not released on its own, part of v1.4.0

## v1.4.0

- [x] `podman-audit all`: one report, one exit status
- [x] `--compare`, `--json`, `--notify`
- [x] Merge, then release v1.4.0

## README pictures

- [x] New pictures from v1.4.0 with made-up containers: all three pages
- [x] Docs compared with `--help` of the app and the scripts
- [x] PR (docs only, no release)
