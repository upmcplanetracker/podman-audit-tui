#!/usr/bin/env bash
#
# Offline tests for podman-ip-inspector: a stub `podman` serves canned
# `network ls`, `network inspect` and `ps` output and simulates failures.
#
# Usage: tests/run-tests.sh [SCRIPT]

set -uo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd) || exit 1
SCRIPT=${1:-$ROOT/podman_audit/scripts/podman-ip-inspector}
WORK=$(mktemp -d) || exit 1
trap 'rm -rf "$WORK"' EXIT
export STUB="$WORK/stub"
mkdir -p "$WORK/bin" "$STUB"

passes=0 failures=0
pass() { passes=$((passes + 1)); }
fail() { failures=$((failures + 1)); printf 'FAIL: %s\n%s\n' "$1" "${2:-}" | sed '2,$s/^/    /'; }

# ── Stub podman ───────────────────────────────────────────────
# Files in $STUB: net.json, ps.txt, and optionally ps2.txt (served from the
# second `ps` call on), rc-<subcommand> (exit status), hang (sleep forever),
# exists-rc (`container exists` status), info.txt (`container inspect` output).
# Every call is appended to calls.
cat >"$WORK/bin/podman" <<'EOF'
#!/usr/bin/env bash
echo "$*" >>"$STUB/calls"
[[ -e $STUB/hang ]] && exec sleep 60
if [[ -e $STUB/rc-$1-$2 ]]; then echo "Error: stub failure in $1 $2" >&2; exit "$(<"$STUB/rc-$1-$2")"; fi
case "$1 $2" in
    "network ls") jq -r '.[].name' "$STUB/ls.json" 2>/dev/null || jq -r '.[].name' "$STUB/net.json" ;;
    "network inspect") cat "$STUB/net.json" ;;
    "ps --no-trunc")
        if [[ -e $STUB/ps2.txt && $(grep -c '^ps ' "$STUB/calls") -gt 1 ]]; then cat "$STUB/ps2.txt"; else cat "$STUB/ps.txt"; fi ;;
    "container exists") exit "$(cat "$STUB/exists-rc" 2>/dev/null || echo 1)" ;;
    "container inspect")
        if [[ $* == *Status* ]]; then cat "$STUB/info.txt" 2>/dev/null || echo "${!#} exited bridge"; else echo pod1-infra; fi ;;
    *) exit 125 ;;
esac
EOF
chmod +x "$WORK/bin/podman"

# Two networks: web (bridge, two containers), lan (macvlan without subnets).
reset() {
    rm -rf "$STUB"; mkdir -p "$STUB"
    cat >"$STUB/net.json" <<'EOF'
[{"name":"lan","driver":"macvlan","containers":{"id3":{"name":"cam","interfaces":{"eth0":{"mac_address":"aa:bb:cc:dd:ee:ff"}}}}},
 {"name":"web","driver":"bridge","dns_enabled":true,
  "subnets":[{"subnet":"10.89.0.0/24","gateway":"10.89.0.1"}],
  "containers":{
   "id1":{"name":"nginx","interfaces":{"eth0":{"subnets":[{"ipnet":"10.89.0.2/24"}],"mac_address":"aa:bb:cc:dd:ee:01"}}},
   "id2":{"name":"app","interfaces":{"eth1":{"subnets":[{"ipnet":"10.89.0.3/24"}]}}}}}]
EOF
    printf '%s\n' 'id1|nginx|web' 'id2|app|web' 'id3|cam|lan' 'id4|podmember|' >"$STUB/ps.txt"
}

# run ARGS... — sets OUT, ERR, RC.
run() {
    OUT=$(PATH="$WORK/bin:$PATH" timeout 40 "$SCRIPT" "$@" 2>"$WORK/err"); RC=$?
    ERR=$(<"$WORK/err")
}
rc() { if [[ $RC == "$1" ]]; then pass; else fail "$2: exit $RC, expected $1" "$OUT$ERR"; fi; }
has() { if grep -Eq -- "$2" <<<"$1"; then pass; else fail "$3: no match for: $2" "$1"; fi; }
hasnt() { if grep -Eq -- "$2" <<<"$1"; then fail "$3: unexpected: $2" "$1"; else pass; fi; }
empty() { if [[ -z $1 ]]; then pass; else fail "$2: expected no output" "$1"; fi; }

# ── Normal output ─────────────────────────────────────────────
reset; run
rc 0 "table"
has "$OUT" '^web +10\.89\.0\.0/24 +nginx \(10\.89\.0\.2\)$' "table row"
has "$OUT" '^lan +- +cam \(No IP\)$' "network without subnets keeps its columns"
has "$OUT" '^Displayed: 3 container entries \(from 2 total networks\)$' "count"
empty "$ERR" "no stderr on success"
run -a
has "$OUT" '^lan +macvlan +- +no +no +- +cam ' "all columns filled"
run -m -u
rc 0 "tree"
has "$OUT" '── nginx 10\.89\.0\.2$' "tree row"
has "$OUT" '^web: 10\.89\.0\.0/24 +Used: 2/253 +Free: 251$' "usage"
run --color
rc 0 "color"
has "$OUT" $'\033\\[33mweb' "color codes"
run -c nginx; rc 0 "container filter"
run -c nope; rc 2 "no match"; empty "$OUT" "no match prints nothing on stdout"
run -n nope; rc 2 "unknown network"

# ── Several -c ────────────────────────────────────────────────
reset; run -c nginx --container cam -m -u
rc 0 "two containers"
has "$OUT" '── nginx 10' "first container listed"; has "$OUT" '── cam \(No IP\)' "second container listed"
hasnt "$OUT" ' app ' "a container that was not named is left out"
has "$OUT" "container='nginx, cam'" "both names shown as the filter"; empty "$ERR" "nothing to explain"
run -c nginx -c nginx; rc 0 "same name twice"; has "$OUT" '^Displayed: 1 container' "listed once"
run -c nginx -c nope -c nada
rc 2 "one of several names not found"; has "$OUT" 'nginx \(10\.89\.0\.2\)' "the ones found are still shown"
has "$ERR" "no container named 'nope'" "first miss explained"; has "$ERR" "no container named 'nada'" "second miss explained"
hasnt "$ERR" "named 'nginx'" "a container that was found is not explained"
run -c nope -c nada; rc 2 "no name found"; empty "$OUT" "no report without a match"
has "$ERR" "container='nope, nada'" "all names in the message"

# ── --ip-range, pods, IDs ─────────────────────────────────────
reset; jq '.[1].subnets[0].lease_range = {start_ip: "10.89.0.1", end_ip: "10.89.0.2"}' "$STUB/net.json" >"$STUB/n" && mv "$STUB/n" "$STUB/net.json"
run -u; rc 0 "ip-range"
has "$OUT" '^web: 10\.89\.0\.0/24 +Used: 1/1 +Free: 0 +\(IP range 10\.89\.0\.1-10\.89\.0\.2; 1 more outside it\)$' "a full --ip-range is not shown as nearly empty"
jq '.[1].subnets[0].lease_range = {start_ip: "10.89.0.250", end_ip: "10.89.0.255"}' "$STUB/net.json" >"$STUB/n" && mv "$STUB/n" "$STUB/net.json"
run -u; has "$OUT" 'Used: 0/5 +Free: 5 ' "the broadcast address is never assignable"
reset; echo 0 >"$STUB/exists-rc"; echo 'podmember running container:id1' >"$STUB/info.txt"
run -c podmember; rc 2 "pod member"
has "$ERR" "shares the network of 'pod1-infra'.*-c pod1-infra" "the hint names the container that has the address"
echo 'nginx running bridge' >"$STUB/info.txt"
run -c id1; rc 2 "container ID"
has "$ERR" "is the ID of container 'nginx'; use -c nginx" "an ID is not called 'not running'"
rm "$STUB/info.txt"; run -c old; has "$ERR" "'old' exists \(state: exited, network mode: bridge\)" "stopped container"

# ── Overlapping subnets ───────────────────────────────────────
# subnets NAME=CIDR... — replace the networks by empty ones with these subnets.
subnets() {
    reset; : >"$STUB/ps.txt"
    printf '%s\n' "$@" | jq -Rn '[inputs | split("=") | {name: .[0], driver: "bridge", containers: {}, subnets: [{subnet: .[1]}]}]' >"$STUB/net.json"
}
subnets big=10.89.0.0/16 small=10.89.7.0/24 other=10.90.0.0/16
run; rc 0 "overlap"
has "$OUT" '^   - big \(10\.89\.0\.0/16\) contains small \(10\.89\.7\.0/24\)$' "a /16 containing a /24"
hasnt "$OUT" 'contains other|other .*contains' "neighbouring networks do not overlap"
subnets a=10.89.4.0/22 b=10.89.7.128/25 c=10.89.8.0/24
run -n c; has "$OUT" 'a \(10\.89\.4\.0/22\) contains b ' "prefix inside a byte; -n still compares all"; hasnt "$OUT" 'c \(' "just outside"
subnets a=fd00:1:2::/48 b=fd00:1:2:3::/64 c=fd00:1:3::/64 d=::/0
run; has "$OUT" 'a \(fd00:1:2::/48\) contains b \(fd00:1:2:3::/64\)' "IPv6"; hasnt "$OUT" 'a .*contains c' "IPv6 neighbours"
has "$OUT" 'd \(::/0\) contains c' "prefix length 0"
subnets a=10.89.0.0/24 b=10.89.0.0/24
run; has "$OUT" 'Duplicate subnets'; hasnt "$OUT" 'Overlapping' "identical subnets are reported once"
subnets a=0.0.0.0/0 b=fd00::/8 c=banana d=10.0.0.0
run; rc 0 "malformed subnets do not break the check"; hasnt "$OUT" 'contains' "families are not mixed"
reset; run; hasnt "$OUT" 'WARNING' "no warning without a conflict"
run --version; rc 0 "--version"; has "$OUT" '^podman-ip-inspector [0-9]+\.[0-9]+\.[0-9]+$' "version"

# ── Containers in motion ──────────────────────────────────────
reset; echo 'id9|plex|web' >>"$STUB/ps.txt"
run; rc 3 "running container missing from network data"
has "$ERR" 'plex on web' "missing container named"
has "$OUT" 'nginx' "the rest is still listed"
run -c plex; rc 3 "-c on a container mid-restart is incomplete, not 'no match'"
run -c nginx; rc 0 "a filter ignores unrelated missing containers"
run -c nginx -c plex; rc 3 "found + mid-restart is incomplete"; has "$OUT" 'nginx' "found one is shown"
hasnt "$ERR" "named 'plex'" "a container mid-restart is not called missing"
run -c plex -c nope; rc 3 "mid-restart + unknown is incomplete"
run -n lan; rc 0 "a network filter ignores other networks"
reset; cp "$STUB/ps.txt" "$STUB/ps2.txt"; echo 'id9|plex|web' >>"$STUB/ps.txt"
run; rc 0 "a retry resolves a transient mismatch"

# ── Bad or failing podman ─────────────────────────────────────
reset; jq 'map(del(.containers))' "$STUB/net.json" >"$STUB/n" && mv "$STUB/n" "$STUB/net.json"
run; rc 1 "podman < 5 refused"; has "$ERR" 'podman 5\.0 or newer' "old podman explained"; empty "$OUT" "no false 'nothing attached'"
reset; jq '.' "$STUB/net.json" >"$STUB/ls.json"; jq '.[:1]' "$STUB/ls.json" >"$STUB/net.json"
run; rc 1 "fewer networks than requested"
reset; cp "$STUB/net.json" "$STUB/ls.json"; : >"$STUB/net.json"
run; rc 1 "empty inspect output"
reset; cp "$STUB/net.json" "$STUB/ls.json"; head -c 200 "$STUB/ls.json" >"$STUB/net.json"
run; rc 1 "truncated JSON"
reset; jq '.[1].containers.id1.interfaces.eth0.subnets[0].ipnet = 5' "$STUB/net.json" >"$STUB/n" && mv "$STUB/n" "$STUB/net.json"
run -m -u; rc 1 "unexpected value type is exit 1, not jq's own status"; empty "$OUT" "no half report"
for call in network-ls network-inspect ps---no-trunc; do
    reset; echo 125 >"$STUB/rc-$call"
    run; rc 1 "$call failure"; empty "$OUT" "$call failure prints no report"
    has "$ERR" 'Error: stub failure' "$call: podman's error is shown"
done
reset; echo 125 >"$STUB/exists-rc"
run -c nope; rc 1 "'container exists' error is not 'no match'"; hasnt "$ERR" 'no container named' "no false claim"
reset; : >"$STUB/hang"
PODMAN_IP_INSPECTOR_TIMEOUT=1 run; rc 1 "hung podman times out"; has "$ERR" 'did not answer within 1s' "timeout explained"
if [[ $(wc -l <"$STUB/calls") == 1 ]]; then pass; else fail "a timeout is not retried"; fi
reset; PODMAN_IP_INSPECTOR_TIMEOUT=0 run; rc 1 "timeout 0 rejected"

# ── Output streams ────────────────────────────────────────────
reset; echo 125 >"$STUB/rc-network-ls"
{ echo "earlier log line" >&2; PATH="$WORK/bin:$PATH" "$SCRIPT" >/dev/null; } 2>"$WORK/log"
has "$(<"$WORK/log")" '^earlier log line$' "a stderr log file is not truncated"
if [[ -w /dev/full ]]; then
    reset; PATH="$WORK/bin:$PATH" "$SCRIPT" >/dev/full 2>/dev/null; RC=$?
    rc 1 "failed stdout write"
fi
if command -v perl >/dev/null; then
    reset; printf '#!/bin/sh\nexit 9\n' >"$WORK/bin/perl"; chmod +x "$WORK/bin/perl"
    run --color; rc 0 "perl failure"; has "$OUT" 'nginx' "perl failure falls back to plain output"
    rm "$WORK/bin/perl"
fi

# ── Findings for `podman-audit all` ───────────────────────────
reset
jq '. + [{"name":"big","driver":"bridge","internal":true,"containers":{},"subnets":[{"subnet":"10.89.0.0/16"},{"subnet":"fd00::/64"}]}]' \
    "$STUB/net.json" >"$STUB/n" && mv "$STUB/n" "$STUB/net.json"
run -m; plain=$OUT
: >"$WORK/facts"; export PODMAN_AUDIT_FACTS="$WORK/facts"
run -m -c nginx; rc 0 "findings: exit status as without"
facts=$(sed 's/\t/|/g' "$WORK/facts")
has "$facts" '^network\|web\|bridge\|\|10\.89\.0\.0/24$' "findings: network"
has "$facts" '^network\|big\|bridge\|internal\|10\.89\.0\.0/16\|fd00::/64$' "findings: internal, two subnets"
has "$facts" '^network\|lan\|macvlan\|$' "findings: network without subnet"
has "$facts" '^address\|web\|app\|10\.89\.0\.3$' "findings: filters do not apply"
has "$facts" '^address\|lan\|cam\|$' "findings: container without an address"
has "$facts" '^warning\|big \(10\.89\.0\.0/16\) contains web' "findings: overlap"
run -m
if [[ "$OUT" == "$plain" ]]; then pass; else fail "findings: same output" "$OUT"; fi
echo 'id9|plex|web' >>"$STUB/ps.txt"; : >"$WORK/facts"
run -m; rc 3 "findings: incomplete"
has "$(sed 's/\t/|/g' "$WORK/facts")" '^incomplete\|plex$' "findings: names the missing container"
export PODMAN_AUDIT_FACTS="$WORK/none/facts"
reset; run -m; rc 1 "findings that cannot be written are an error"
unset PODMAN_AUDIT_FACTS

echo "$passes passed, $failures failed"
((failures == 0))
