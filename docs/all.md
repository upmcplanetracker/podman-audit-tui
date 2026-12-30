# Everything at once: `podman-audit all`

Runs all three scripts on all containers and puts the result in one report with one exit status. Made for cron and timers; there is no page for it in the app.

```
$ podman-audit all
2026-12-30 07:05, eric: 4 containers: 1 only as root, 1 as root and others, 1 not as root, 1 not running

CONTAINER  RUNS                               NETWORK  PORTS
backup     not running                        -        -
caddy      not as root                        web      443/tcp (published on 443), 2019/tcp (only inside the container)
minuspod   only as root (your account)        web      8000/tcp (published on 8000)
plex       as root and others (your account)  host     not checked
```

"Your account" means that root in the container is the account that runs Podman. Rootless and root's containers are separate, as everywhere: `podman-audit --root all` for the other half.

## Options

| Option | What it does |
|---|---|
| `--compare` | Say what changed since the last run with `--compare`, and remember this one |
| `--fail-on-root` | Exit 5 if a container runs **only** as root. `--fail-on-root=any`: also as root plus other users |
| `--json` | Print JSON instead of text |
| `--notify` | Send a message to ntfy or a webhook, unless the exit status is 0 |
| `--test-notify` | Send a test message, and nothing else |
| `-q`, `--quiet` | Print nothing if the exit status is 0 |

| Exit status | Meaning |
|---|---|
| `0` | Nothing to report |
| `1` | Podman or one of the scripts failed, or the message could not be sent |
| `2` | Wrong option |
| `3` | Incomplete: a container could not be checked, or was restarting |
| `5` | `--fail-on-root` found one |
| `6` | `--compare` found a change |

If several apply: 1 before 5 before 6 before 3.

## What counts as a change

New, stopped and missing containers. Containers that start or stop running as root. Listening and published ports. Networks, their subnets, and who is on them. Overlapping subnets.

Left out, because they change by themselves:

- IP addresses of containers.
- Ports from 32768 up, unless they are published.
- Root during a health check: a container that suddenly shows root is looked at again after 5 seconds.
- Whatever could not be checked this time. It is compared again at the next run.

The last report is in `~/.local/state/podman-audit/last.json`, readable by you only. Delete it to start over. It is replaced only after the message was sent, so a change is not lost if the server is down.

## Every day, with a message

1. `~/.config/podman-audit/notify.conf`, then `chmod 600` it:

   ```
   NOTIFY_URL=https://ntfy.sh/your-secret-topic
   # NOTIFY_TOKEN=tk_...      if the topic needs one
   # NOTIFY_KIND=webhook      a JSON POST with title, message and source, instead of ntfy
   ```

   For `--root`, that is `/root/.config/podman-audit/notify.conf`. Variables of the same name in the environment win.

2. `podman-audit all --test-notify`

3. `crontab -e`, with the full path (`command -v podman-audit`):

   ```
   17 7 * * * $HOME/.local/bin/podman-audit all --compare --notify -q
   ```

The message holds container names, users and ports. On a public server like ntfy.sh, anyone who knows the topic can read it.

Without `--notify`, cron mails what is printed, and `-q` keeps it quiet on normal days.

## JSON

```bash
podman-audit all --json | jq -r '.containers | to_entries[] | select(.value.runs_as == "root") | .key'
```

| Field | Content |
|---|---|
| `format` | `1`. Goes up if a field changes its meaning or disappears |
| `host`, `user`, `time`, `status` | Where, who, when, and the exit status |
| `containers.NAME` | `running`, `unit`, `runs_as` (`root`, `mixed`, `user`), `users`, `host_account`, `mechanism`, `network_mode`, `networks` with addresses, `ports` with `reach`, `addresses` and `published` |
| `networks.NAME` | `driver`, `internal`, `subnets` |
| `pods` | Addresses of pods, by the infra container that holds them |
| `warnings`, `incomplete` | Overlapping subnets; containers that were not checked completely |
| `since`, `changes` | With `--compare` |

`null` means: could not be checked.
