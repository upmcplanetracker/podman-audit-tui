"""Copy text with the desktop's own tool, where there is one.

Without one (over SSH, or as root on Wayland) the app falls back to OSC 52, which asks the
terminal to set the clipboard. Some terminals ignore that, and none of them says so.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Mapping


def tool(env: Mapping[str, str]) -> list[str] | None:
    """The clipboard command for this desktop session, if any."""
    if env.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        return ["wl-copy"]
    if env.get("DISPLAY"):
        if shutil.which("xclip"):
            return ["xclip", "-selection", "clipboard"]
        if shutil.which("xsel"):
            return ["xsel", "--input", "--clipboard"]
    return None


def copy(text: str, env: Mapping[str, str] | None = None) -> bool:
    """Copy ``text`` with a desktop tool. False if there is none or it failed."""
    command = tool(os.environ if env is None else env)
    if command is None:
        return False
    try:
        # The tools stay in the background to serve the clipboard: give them no pipe to hold.
        done = subprocess.run(
            command,
            input=text.encode(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0
