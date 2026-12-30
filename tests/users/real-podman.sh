#!/usr/bin/env bash
#
# inspect-container-users against a real Podman. The other tests use a fake podman,
# so they cannot notice that a new Podman release changed its output.
#
#   tests/users/real-podman.sh          (IMAGE=... to use another busybox image)
#
# Rootless, this needs a systemd user session: without a cgroup of its own,
# `podman top` lists foreign processes as the container's.
#
# Creates its own containers (Quadlet is imitated through the label it sets), named systemd-rp<pid>-*, and removes them again.
# shellcheck disable=SC2046  # word splitting of container IDs is wanted

set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGE="${IMAGE:-quay.io/libpod/busybox:latest}"
PODMAN_MAJOR="$(podman version --format '{{.Client.Version}}' | cut -d. -f1)"
P="rp$$"        # prefix of everything created here
FAIL=0
UNITS="$(mktemp -d)"
# The Podman image used in CI turns cgroups off, but `podman top` needs them.
printf '[containers]\ncgroups = "enabled"\n' > "$UNITS/containers.conf"
export CONTAINERS_CONF_OVERRIDE="$UNITS/containers.conf"

cleanup() {
    podman kube down "$UNITS/pod.yaml" >/dev/null 2>&1
    podman rm -f -t 0 $(podman ps -aq --filter "name=^systemd-$P-") >/dev/null 2>&1
    rm -rf "$UNITS"
}
trap cleanup EXIT

# check DESCRIPTION COMMAND... - run COMMAND and report whether it succeeded.
check() {
    local desc="$1"; shift
    if "$@"; then echo "  ok   $desc"; else echo "  FAIL $desc"; FAIL=1; fi
}
has() { grep -qE -- "$1" <<< "$OUT"; }          # regex in the tool's output
setup() { "$@" >/dev/null || { echo "setup failed: $*"; exit 1; }; }

run() { OUT="$("$HERE/../../podman_audit/scripts/inspect-container-users" "$@" "$UNITS" 2>&1)"; RC=$?; }
# unit NAME PODMAN-ARG... - write a unit and start the container Quadlet would.
unit() {
    local name="$P-$1"; shift
    printf '[Container]\nImage=%s\n' "$IMAGE" > "$UNITS/$name.container"
    setup podman run -d --name "systemd-$name" --label "PODMAN_SYSTEMD_UNIT=$name.service" \
        --network none "$@" "$IMAGE" sleep 600
}
# bucket TITLE - the lines of the summary below TITLE.
bucket() { awk -v t="$1" 'index($0, t " (") == 1 { f = 1; next } /^$/ { f = 0 } f' <<< "$OUT"; }
in_bucket() { grep -qF -- "$2" < <(bucket "$1"); }

unit root
unit user --user 12345:12345
# The user names in a container are whatever its /etc/passwd says.
printf 'app:x:0:0::/:/bin/sh\nroot:x:12345:12345::/:/bin/sh\n' > "$UNITS/passwd"
unit renamed -v "$UNITS/passwd:/etc/passwd:ro" --security-opt label=disable
unit decoy -v "$UNITS/passwd:/etc/passwd:ro" --security-opt label=disable --user 12345:12345
unit gone
setup podman rm -f -t 0 "systemd-$P-gone"

# What the service of a .kube unit runs.
cat > "$UNITS/pod.yaml" <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: $P-pod
spec:
  containers:
  - {name: web, image: "$IMAGE", command: [sleep, "600"]}
  - {name: side, image: "$IMAGE", command: [sleep, "600"], securityContext: {runAsUser: 12345}}
EOF
printf '[Kube]\nYaml=pod.yaml\n' > "$UNITS/$P-stack.kube"
PODMAN_SYSTEMD_UNIT="$P-stack.service" setup podman kube play --replace --service-container=true "$UNITS/pod.yaml"

# A unit with Rootfs= instead of Image=.
mkdir "$UNITS/rootfs"
podman export "$(podman create --name "systemd-$P-export" "$IMAGE" true)" | tar -xf - -C "$UNITS/rootfs" --exclude='dev/*'
printf '[Container]\nRootfs=%s\n' "$UNITS/rootfs" > "$UNITS/$P-tree.container"
setup podman run -d --name "systemd-$P-tree" --label "PODMAN_SYSTEMD_UNIT=$P-tree.service" --network none \
    --security-opt label=disable --rootfs "$UNITS/rootfs" sleep 600
echo "Podman $PODMAN_MAJOR, uid $(id -u)"

run -q
check "exit 0" [ "$RC" -eq 0 ]
check "root container" in_bucket "Running ONLY as root" "systemd-$P-root (unit: $P-root.container"
check "root container: host user recognized" in_bucket "Running ONLY as root" "[root = host user]"
check "non-root container" in_bucket "Running as non-root" "systemd-$P-user (unit: $P-user.container, live: 12345->"
check "uid 0 named 'app' is root" in_bucket "Running ONLY as root" "systemd-$P-renamed (unit: $P-renamed.container, image: $IMAGE, live: app(uid 0)->"
check "uid 12345 named 'root' is not root" in_bucket "Running as non-root" "systemd-$P-decoy (unit: $P-decoy.container, live: root(not uid 0)->"
check "unit without a container" in_bucket "Not running / stopped" "systemd-$P-gone (unit: $P-gone.container) (image: $IMAGE, no container)"
check ".kube unit: root container" in_bucket "Running ONLY as root" "$P-pod-web (unit: $P-stack.kube, image: $IMAGE, live: root->"
check ".kube unit: non-root container" in_bucket "Running as non-root" "$P-pod-side (unit: $P-stack.kube, live: 12345->"
check ".kube unit: infra and service containers left out" [ "$(grep -c "$P-stack.kube" <<< "$OUT")" -eq 2 ]
check "Rootfs= unit" in_bucket "Running ONLY as root" "systemd-$P-tree (unit: $P-tree.container, image: Rootfs=$UNITS/rootfs, live: root->"
setup podman run -d --name "systemd-$P-adhoc" --network none --user 12345:12345 "$IMAGE" sleep 600
run -q -c "systemd-$P-user" -c "systemd-$P-adhoc"
check "-c: exit 0" [ "$RC" -eq 0 ]
check "-c: only the two named containers" [ "$(grep -c '^  - ' <<< "$OUT")" -eq 2 ]
check "-c: a container without a unit" in_bucket "Running as non-root" "systemd-$P-adhoc (unit: none, live: 12345->"
run -q --all
check "--all: also the container without a unit" in_bucket "Running as non-root" "systemd-$P-adhoc (unit: none"
run -q --fail-on-root
check "--fail-on-root: exit 5" [ "$RC" -eq 5 ]
run
check "detail: exit 0" [ "$RC" -eq 0 ]
check "detail: /etc/passwd read from the image" has "^root:x:0:0:"
check "no scratch container left" [ -z "$(podman ps -aq --filter label=io.github.upmcplanetracker.inspect-container-users.scratch=1)" ]

if [[ "$FAIL" -ne 0 ]]; then echo "--- last output"; echo "$OUT"; fi
exit "$FAIL"
