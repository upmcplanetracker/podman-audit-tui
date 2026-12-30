#!/usr/bin/env bash
#
# Runs copies of podman-audit that were put in place by hand. Needs the network (PyPI).
#   bash tests/launcher.sh
set -uo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT
VERSION=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$ROOT/podman_audit/__init__.py")
FAILED=0
export PYTHONDONTWRITEBYTECODE=1

# Usage: check description command...
check() {
    local what="$1"
    shift
    if "$@"; then echo "  ok   $what"; else echo "  FAIL $what"; FAILED=1; fi
}
# Usage: run command...  (sets OUT and ERR)
run() { OUT=$("$@" 2>"$T/err"); RC=$?; ERR=$(cat "$T/err"); }
is() { [[ "$1" == "$2" ]] || { echo "       expected '$2', got '$1'"; return 1; }; }
has() { [[ "$1" == *"$2"* ]] || { echo "       missing '$2' in '$1'"; return 1; }; }

# An installed podman-audit would count as "on the PATH" below: leave its folder out.
while other=$(command -v podman-audit); do
    PATH=":$PATH:"
    PATH="${PATH//":${other%/*}:"/:}"
    PATH="${PATH#:}"
    PATH="${PATH%:}"
done

echo "Directly in a folder on the PATH, next to other things"
bin="$T/my bin"
mkdir -p "$bin/docs"
echo mine > "$bin/docs/README.md"
cp -r "$ROOT/podman-audit" "$ROOT/podman_audit" "$bin/"
export PATH="$bin:$PATH"
cd / || exit 1
run podman-audit --version
check "starts by name" is "$OUT" "podman-audit $VERSION"
check "says that it is setting up" has "$ERR" "setting up in $bin"
check "no PATH advice if it is on the PATH" is "${ERR/reload the shell/}" "$ERR"
run podman-audit --version
check "sets up only once" is "$ERR" ""
run podman-audit ip --version
check "runs the scripts" has "$OUT" "podman-ip-inspector "
run podman-audit network --nonsense
check "passes on the exit status" is "$RC" 2

echo "Through a link, and after moving"
ln -s "$bin/podman-audit" "$T/link"
run "$T/link" --version
check "link" is "$OUT$ERR" "podman-audit $VERSION"
mv "$bin" "$T/moved"
run "$T/moved/podman-audit" --version
check "moved folder" is "$OUT$ERR" "podman-audit $VERSION"

echo "Updating"
copy="$T/moved"
python="$copy/.podman-audit-venv/bin/python"
sed -i "s/^__version__ = .*/__version__ = \"0.9.0\"/" "$copy/podman_audit/__init__.py"
echo "# old" | tee -a "$copy/.podman-audit-venv/requirements.txt" >> "$copy/podman_audit/requirements.txt"
tar -C "$ROOT" --exclude=__pycache__ --transform 's,^\.,podman-audit-tui-9,' -czf "$T/release.tar.gz" \
    ./podman-audit ./podman_audit ./CHANGELOG.md ./docs
run "$python" -P - "$T/release.tar.gz" <<'P'
import sys
from pathlib import Path
from podman_audit import app, update
data = Path(sys.argv[1]).read_bytes()
release = update.Release((99, 0, 0), *update.read_archive(data), data)
plan = update.make_plan(release)
assert plan.folder and not plan.commands, plan
assert '-__version__ = "0.9.0"' in update.changes(release)
assert app.install(release, plan)
assert update.changes(release) == []
print(update.restart_command(["--page", "ip"])[0])
P
check "replaces the files" is "$RC" 0
check "restarts through the launcher" has "$OUT" "$copy/podman-audit"
run "$copy/podman-audit" --version
check "the new version runs" is "$OUT" "podman-audit $VERSION"
check "other packages are installed if they changed" has "$ERR" "setting up"
check "says how to get it on the PATH if it is not" has "$ERR" "reload the shell afterwards: exec bash -l"
check "the old version is kept" grep -q '0.9.0' "$copy/.podman-audit-previous/podman_audit/__init__.py"
check "other files are left alone" is "$(cat "$copy/docs/README.md")" mine
check "nothing is left over" is "$(find "$copy" -maxdepth 1 -name '.podman-audit-new-*')" ""

echo "Uninstalling"
run "$copy/podman-audit" --uninstall </dev/null
check "does not delete without asking" is "$RC $(test -e "$copy/podman-audit" && echo there)" "1 there"
ln -s "$copy/podman-audit" "$T/podman-audit"
PATH="$T:$PATH" run "$copy/podman-audit" --uninstall --yes
check "exit 0" is "$RC$ERR" 0
check "only other files are left" is "$(cd "$copy" && find . -type f)" ./docs/README.md
check "the link is gone too" is "$(find "$T" -maxdepth 1 -name podman-audit)" ""

echo "A clone"
git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1 && {
    # shellcheck disable=SC2030,SC2031
    export GIT_CONFIG_GLOBAL="$T/gitconfig" GIT_CONFIG_NOSYSTEM=1
    git config --global user.name test
    git config --global user.email test@example.com
    git init -q -b main "$T/origin/podman-audit-tui"
    origin="$T/origin/podman-audit-tui"
    cp -r "$ROOT/podman-audit" "$ROOT/podman_audit" "$origin/"
    cp "$ROOT/.gitignore" "$origin/"
    git -C "$origin" add -A && git -C "$origin" commit -qm one
    git clone -q "$origin" "$T/clone"
    echo "# newer" >> "$origin/podman_audit/__init__.py"
    git -C "$origin" commit -qam two && git -C "$origin" tag v99.0.0
    echo "# not released" >> "$origin/podman_audit/__init__.py"
    git -C "$origin" commit -qam three
    "$T/clone/podman-audit" --version >/dev/null 2>&1
    run "$T/clone/.podman-audit-venv/bin/python" -P - <<'P'
from podman_audit import app, update
release = update.Release((99, 0, 0), {}, "", b"")
plan = update.make_plan(release)
assert len(plan.commands) == 2 and not plan.folder, plan
assert app.install(release, plan)
P
    check "fast-forwards" is "$RC" 0
    check "to the release, not beyond" is "$(tail -n1 "$T/clone/podman_audit/__init__.py")" "# newer"
    run "$T/clone/podman-audit" --uninstall --yes
    check "uninstall leaves a clone alone" is "$RC $(test -e "$T/clone/podman-audit" && echo there)" "1 there"
    check "the clone stays clean" is "$(git -C "$T/clone" status --porcelain)" ""
}

echo
((FAILED == 0)) && echo "All passed" || echo "Some failed"
exit "$FAILED"
