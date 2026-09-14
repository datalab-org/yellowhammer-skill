"""POST support and the write guard.

Deliberately a separate module from _dlcore so that the read path imports no
code capable of mutation. dl.py never imports this file.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _dlcore import EXIT_REFUSED, USER_AGENT, Client, DlError  # noqa: E402

SHARED_PREFIXES = {"demo", "public"}
TEST_PREFIX = "yhtest_"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse to follow redirects on a write.

    urllib turns a 301 into a GET and drops the body. Since the read path maps
    308 onto 301 (Python 3.10 cannot follow 308 otherwise), a redirected POST
    would silently become a GET: the body is discarded, the server returns 200
    from the redirected read, and post() would report success having written
    nothing. Fail loudly instead.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise DlError(
            f"refusing to follow a {code} redirect on a write "
            f"({req.get_method()} {req.full_url} -> {newurl}).",
            EXIT_REFUSED,
            "Following it would drop the request body and silently write nothing.\n"
            "Use the redirect target URL directly.",
        )


class WriteClient(Client):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Deliberately NOT the inherited opener, which maps 308 onto 301.
        self._write_opener = urllib.request.build_opener(_NoRedirect)

    def post(self, path: str, payload: dict, expected: int = 200) -> dict:
        body = json.dumps(payload).encode()
        req = urllib.request.Request(
            self.url + path, data=body, method="POST",
            headers={
                "User-Agent": USER_AGENT,
                "Content-Type": "application/json",
                "DATALAB-API-KEY": self.key,
            },
        )
        self.n_requests += 1
        try:
            with self._write_opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read()
                if resp.status not in (expected, 200, 201):
                    raise DlError(f"unexpected status {resp.status} from {path}")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc, path) from None


def check_instance_allows_writes(client: Client) -> None:
    """Refuse writes to a shared instance unless explicitly enabled.

    The demo deployment is shared and public: anything written there is visible
    to everyone using it. This is cheap insurance against a stray --confirm.
    """
    if client.prefix in SHARED_PREFIXES and os.environ.get("DATALAB_WRITE_OK") != "1":
        raise DlError(
            f"refusing to write to the shared instance {client.url} "
            f"(identifier_prefix={client.prefix!r}).",
            EXIT_REFUSED,
            "Anything created here is visible to every user of the public demo.\n"
            "If that is genuinely intended, set DATALAB_WRITE_OK=1 for this command:\n"
            "    DATALAB_WRITE_OK=1 dl_write.py ...\n"
            f"Prefer test items named {TEST_PREFIX}* so they can be swept up afterwards.",
        )


def fmt(value, width: int = 90) -> str:
    if isinstance(value, (dict, list)):
        text = json.dumps(value, default=str)
        if len(text) > width:
            n = len(value)
            kind = "keys" if isinstance(value, dict) else "entries"
            return f"{text[:width]}... ({n} {kind})"
        return text
    text = str(value)
    return text if len(text) <= width else text[:width] + f"... (+{len(text) - width} chars)"


def render_plan(client: Client, action: str, item_id: str, payload: dict,
                current: dict | None = None, extra: list[str] | None = None,
                exists: bool | None = None) -> str:
    """The dry-run preview. This is what the human actually approves, so it
    names the instance first -- the most expensive mistake is writing to
    production while believing you are on demo."""
    user = "unknown"
    try:
        user = client.get("/get-current-user/").get("display_name", "unknown")
    except DlError:
        pass
    lines = [
        "DRY RUN - nothing was sent.",
        "",
        f"  instance : {client.url}  (prefix: {client.prefix}, server {client.info().get('server_version')})",
        f"  as user  : {user}",
        f"  action   : {action}",
        f"  item_id  : {item_id}",
    ]
    # `exists` is tracked separately from `current`: a delete preview has a
    # real existing item but renders it as a field list, not a diff.
    if exists is None:
        exists = current is not None
    if current is None:
        lines.append(f"  exists?  : {'yes' if exists else 'no'}")
        lines.append("")
        lines.append(f"  {'item' if exists else 'payload'} ({len(payload)} fields):")
        for key in sorted(payload):
            lines.append(f"  + {key:24s} {fmt(payload[key])}")
    else:
        lines.append("  exists?  : yes")
        lines.append("")
        lines.append("  changes:")
        changed = 0
        for key in sorted(payload):
            new, old = payload[key], current.get(key)
            if old == new:
                continue
            changed += 1
            if key in current:
                lines.append(f"  - {key:24s} {fmt(old)}")
                lines.append(f"  + {key:24s} {fmt(new)}")
            else:
                lines.append(f"  + {key:24s} {fmt(new)}")
        if not changed:
            lines.append("    (none - the payload matches the current item)")
    if client.prefix in SHARED_PREFIXES:
        lines += ["", "  ! This is a SHARED PUBLIC instance. This will be visible to everyone."]
    if extra:
        lines += [""] + [f"  {e}" for e in extra]
    lines += ["", "To execute: re-run the identical command with --confirm"]
    return "\n".join(lines)


def load_payload(spec: str | None) -> dict:
    """Accept --data @file.json, --data - (stdin), or inline JSON.

    File and stdin are preferred: inline JSON in a shell command is a quoting
    minefield and makes the harness's permission dialog unreadable.
    """
    if not spec:
        return {}
    if spec == "-":
        text = sys.stdin.read()
    elif spec.startswith("@"):
        path = Path(spec[1:]).expanduser()
        if not path.is_file():
            raise DlError(f"--data file not found: {path}")
        text = path.read_text()
    else:
        text = spec
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DlError(f"--data is not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise DlError("--data must be a JSON object")
    return data
