# Security

## Reporting a vulnerability

Use GitHub's private vulnerability reporting: **Security → Report a vulnerability** on this repository. Please don't open a public issue.

## What it does and doesn't do

- **Read-only.** It never changes, starts or stops your containers. The users page creates a scratch container to read files from an image; it is never started and is removed right away. `--pull` downloads images.
- **Rootless by default.** Root only through sudo, when you press the button or use `--root`. sudo asks for the password itself; the app never sees it.
- **Root runs what is in your home.** After `pipx install`, the program lives in `~/.local/share/pipx`. Anything that can write there could change what root runs later. That is true for every pipx program you run with sudo. For root use on a shared machine, install it as root instead: `sudo pipx install --global git+https://github.com/upmcplanetracker/podman-audit-tui`.
- **Output is cleaned.** Names and files come from images you may not trust. Escape sequences other than colors, and characters that reverse text, are removed before anything is shown, copied or saved.
- **Reports can be sensitive.** They list users, addresses and open ports. Files are created with mode 0600 and never overwrite or follow a link.
- **No network, except for updates and messages you set up.** `podman-audit all --notify` sends container names, users and ports to the address in your settings file, and nowhere else. The app contacts GitHub when it starts, for the newest version number (`--no-update-check` turns that off), and when you press `u`. It sends nothing about you or your containers. It installs only after you confirm, and only the exact download it showed you (checked by SHA-256). That proves it is the release on GitHub, not that the release is good: read the difference.

## Supply chain

One direct dependency, [Textual](https://github.com/Textualize/textual). CI installs hash-pinned packages and pins actions by commit. Trivy scans every pull request and once a week; Dependabot checks weekly and waits 7 days before it proposes a new release.
