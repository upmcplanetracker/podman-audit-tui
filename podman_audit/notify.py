"""Send a message to ntfy or to a webhook.

The settings file has the same three settings as the alerts of the author's other scripts.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import NoReturn
from urllib.parse import urlsplit

from podman_audit import __version__

FILE = Path(".config/podman-audit/notify.conf")  # in the home folder
TIMEOUT = 20  # seconds per try
TRIES = 3
WAIT = 5.0  # seconds between tries
MAX_MESSAGE = 3500  # characters; ntfy turns more than 4096 bytes into an attachment
_KEYS = ("NOTIFY_URL", "NOTIFY_KIND", "NOTIFY_TOKEN")
_URL = re.compile(
    r"https?://(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~/-]*)?"
)
_TOKEN = re.compile(r"[A-Za-z0-9._~+/=-]{0,512}")


class NotifyError(RuntimeError):
    """The message cannot be sent. The text never contains the address' path or the token."""


@dataclass(frozen=True)
class Target:
    """Where messages go."""

    url: str = field(repr=False)  # whoever knows an ntfy topic can read it
    kind: str = "ntfy"
    token: str = field(default="", repr=False)

    @property
    def server(self) -> str:
        """The address without its secret part."""
        parts = urlsplit(self.url)
        return f"{parts.scheme}://{parts.netloc}"


def load(home: Path, env: Mapping[str, str] | None = None) -> Target:
    """Read the settings; a variable in the environment wins. Raises NotifyError."""
    env = os.environ if env is None else env
    path = home / FILE
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        text = ""
    except (OSError, UnicodeDecodeError) as error:
        raise NotifyError(f"cannot read {path}") from error
    for number, line in enumerate(text.splitlines(), 1):
        setting = line.strip()
        if not setting or setting.startswith("#"):
            continue
        key, equals, value = (part.strip() for part in setting.partition("="))
        if key not in _KEYS or not equals:
            # Not the line itself: it could be the address or the token.
            raise NotifyError(f"{path}, line {number}: expected one of {', '.join(_KEYS)}")
        if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    values.update({key: env[key] for key in _KEYS if env.get(key)})
    url = values.get("NOTIFY_URL", "")
    kind = values.get("NOTIFY_KIND") or "ntfy"
    token = values.get("NOTIFY_TOKEN", "")
    if not url:
        raise NotifyError(f"no address to send to: set NOTIFY_URL in {path}")
    if not _URL.fullmatch(url):
        raise NotifyError("NOTIFY_URL must be an http(s) address like https://ntfy.sh/your-topic")
    if kind not in {"ntfy", "webhook"}:
        raise NotifyError("NOTIFY_KIND must be ntfy or webhook")
    if not _TOKEN.fullmatch(token):
        raise NotifyError("NOTIFY_TOKEN has characters a token can't have")
    return Target(url, kind, token)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would take the token along to another server."""

    def redirect_request(self, *_: object) -> NoReturn:
        raise NotifyError("the server redirects: put the final address in NOTIFY_URL")


def shorten(message: str) -> str:
    """Cut a long message at the end of a line."""
    if len(message) <= MAX_MESSAGE:
        return message
    return message[:MAX_MESSAGE].rpartition("\n")[0] + "\n…"


def send(target: Target, title: str, message: str) -> None:
    """Send it, with up to three tries. Raises NotifyError."""
    headers = {"User-Agent": f"podman-audit/{__version__}"}
    if target.kind == "ntfy":
        body = shorten(message).encode()
        # Header values must be ASCII; host names and our own titles are.
        headers |= {"Title": title.encode("ascii", "replace").decode(), "Tags": "mag"}
        headers["Content-Type"] = "text/plain; charset=utf-8"
    else:
        body = json.dumps({"title": title, "message": message, "source": "podman-audit"}).encode()
        headers["Content-Type"] = "application/json"
    if target.token:
        headers["Authorization"] = f"Bearer {target.token}"
    request = urllib.request.Request(target.url, body, headers)  # noqa: S310 - checked in load()
    opener = urllib.request.build_opener(_NoRedirect)
    problem = ""
    for attempt in range(TRIES):
        if attempt:
            time.sleep(WAIT)
        try:
            with opener.open(request, timeout=TIMEOUT):
                return
        except urllib.error.HTTPError as error:
            problem = f"HTTP {error.code}"
            if 400 <= error.code < 500 and error.code not in {408, 429}:
                raise NotifyError(f"the server refused it ({problem})") from None
        except (OSError, http.client.HTTPException) as error:
            problem = str(getattr(error, "reason", "") or error or type(error).__name__)
    raise NotifyError(problem)
