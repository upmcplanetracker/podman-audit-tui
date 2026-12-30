# Changelog

Newest first.

## v1.0.0

First release. One app and one command for three scripts that used to have their own repositories.

- App with a page per script: choose containers, tick options, run, stop, copy, save.
- `podman-audit ip`, `network` and `users` run the scripts without the app. The old command names still work.
- `podman-ip-inspector` 1.5.0 (was 1.4.1): `-c` can be repeated. With several, exit status 2 means at least one was not found.
- `podman-network-audit` 1.5.1: unchanged.
- `inspect-container-users` 1.3.0 (was 1.2.1): `-c NAME` checks only the containers you name, also ones without a Quadlet unit. `--all` adds all containers without a unit. Without either, running ones are listed in a note at the end.
