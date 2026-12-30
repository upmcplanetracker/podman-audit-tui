"""Command line: open the app, or run one of the scripts directly."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from typing import NoReturn

from podman_audit import GITHUB_URL, __version__
from podman_audit.privileges import Identity, identify, root_command, self_command, user_command
from podman_audit.tools import BY_KEY, TOOLS, Tool

EPILOG = """\
examples:
  podman-audit                      open the app
  podman-audit ip -m -u             tree of networks with IPv4 usage
  podman-audit network caddy plex   what two containers listen on
  podman-audit users -q             who runs as root, summary only
  podman-audit all                  everything in one report; also for cron
  podman-audit --root network       the same for the containers of root
  podman-audit ip --help            options of one script
"""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="podman-audit",
        description="Audit Podman containers: IP addresses, listening ports, users and root.",
        epilog=f"{EPILOG}\n{GITHUB_URL}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("-V", "--version", action="version", version=f"podman-audit {__version__}")
    parser.add_argument("--root", action="store_true", help="run as root, through sudo")
    parser.add_argument("--uninstall", action="store_true", help="delete podman-audit; asks first")
    parser.add_argument("-y", "--yes", action="store_true", help="with --uninstall: do not ask")
    app = parser.add_argument_group("app")
    app.add_argument("--page", choices=[*BY_KEY], default=TOOLS[0].key, help="page to start on")
    app.add_argument("--save-dir", metavar="DIR", default="", help="folder for saved reports")
    app.add_argument("--hostname", action="store_true", help="computer name in file names")
    app.add_argument("--autosave", action="store_true", help="save every run")
    app.add_argument(
        "--no-update-check", action="store_true", help="do not look for a new version at the start"
    )
    parser.add_argument(
        "script",
        nargs="?",
        choices=[*BY_KEY, "all"],
        help="run this script, or all three, instead of the app",
    )
    parser.add_argument("args", nargs=argparse.REMAINDER, help="options of that script")
    return parser


def _replace(command: Sequence[str]) -> NoReturn:
    """Become ``command``, so that signals and the exit status are its own."""
    sys.stdout.flush()
    try:
        os.execvp(command[0], list(command))  # noqa: S606 - fixed programs, no shell
    except OSError as error:
        print(f"podman-audit: cannot run {command[0]}: {error.strerror}", file=sys.stderr)
        raise SystemExit(1) from error


def run_script(tool: Tool, args: Sequence[str]) -> NoReturn:
    """Become one of the scripts."""
    _replace(["bash", str(tool.path), *args])


def _open_app(identity: Identity, options: argparse.Namespace) -> None:
    # Imported here: the scripts must work, and start fast, without the app.
    from podman_audit.app import Settings, run  # noqa: PLC0415
    from podman_audit.update import restart_command  # noqa: PLC0415

    settings = Settings(
        options.page,
        options.save_dir,
        options.hostname,
        options.autosave,
        not options.no_update_check,
    )
    restart = run(identity, settings)
    if restart is None:
        return
    args = restart.settings.as_args()
    if restart.root is None:
        _replace(restart_command(args) or self_command(args))
    if restart.root:
        _replace(root_command(args))
    if identity.caller:
        # Root's current folder may be closed to the user, and Podman refuses to start there.
        os.chdir("/")
        _replace(user_command(identity.caller, args))


def main(argv: Sequence[str] | None = None) -> None:
    """Entry point of ``podman-audit``."""
    argv = sys.argv[1:] if argv is None else list(argv)
    parser = _parser()
    options = parser.parse_args(argv)
    if options.uninstall and options.script:
        parser.error("--uninstall removes all of podman-audit, not one script")
    if options.yes and not options.uninstall:
        parser.error("--yes only goes with --uninstall")
    identity = identify()
    if options.root and not identity.root:
        _replace(root_command(argv))
    if options.uninstall:
        from podman_audit.uninstall import uninstall  # noqa: PLC0415 - rarely needed

        raise SystemExit(uninstall(options.yes))
    if options.script == "all":
        from podman_audit.audit_all import main as audit_all  # noqa: PLC0415 - rarely needed

        raise SystemExit(audit_all(options.args, identity))
    if options.script:
        run_script(BY_KEY[options.script], options.args)
    _open_app(identity, options)


# The old command names, so that cron jobs and habits keep working.


def ip() -> None:
    """Entry point of ``podman-ip-inspector``."""
    run_script(BY_KEY["ip"], sys.argv[1:])


def network() -> None:
    """Entry point of ``podman-network-audit``."""
    run_script(BY_KEY["network"], sys.argv[1:])


def users() -> None:
    """Entry point of ``inspect-container-users``."""
    run_script(BY_KEY["users"], sys.argv[1:])
