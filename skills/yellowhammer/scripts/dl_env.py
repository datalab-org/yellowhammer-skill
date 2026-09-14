#!/usr/bin/env python3
"""Resolve the datalab instance URL and API key. Stdlib only.

Exists for two reasons that repeatedly bite otherwise:

  * `.env` values are often quoted, and a naive `cut -d= -f2-` yields a key with
    the quotes still attached, producing a 401 that looks like a bad key.
  * datalab probes a PREFIXED variable first -- `DEMO_DATALAB_API_KEY` beats
    `DATALAB_API_KEY` on the demo instance -- so a stale prefixed value silently
    wins and the 401 is baffling.

Use from the shell, which writes a 0600 curl config so the key never appears in
argv, in shell history, or in an agent transcript:

    CFG=$(python3 scripts/dl_env.py --curl-config)
    curl -s --config "$CFG" https://demo-api.datalab-org.io/samples/

Or from Python:

    from dl_env import load, api_key, base_url
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

DEFAULT_URL = "https://demo-api.datalab-org.io"


def load(path: str | None = None) -> Path | None:
    """Populate os.environ from a .env file, without overriding what is set."""
    candidates = [path, os.environ.get("DATALAB_ENV_FILE")]
    if not any(candidates):
        here = Path(__file__).resolve()
        candidates = [Path.cwd() / ".env", here.parent.parent.parent.parent / ".env",
                      Path.home() / ".config" / "yellowhammer" / ".env"]
    for cand in candidates:
        if not cand or str(cand).lower() in ("none", "/dev/null"):
            return None
        p = Path(cand).expanduser()
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.removeprefix("export ").partition("=")
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]                      # the quoting trap
            os.environ.setdefault(k.strip(), v)
        return p
    return None


def base_url() -> str:
    url = os.environ.get("DATALAB_URL") or DEFAULT_URL
    return (url if url.startswith("http") else "https://" + url).rstrip("/")


def api_key(prefix: str | None = None) -> str:
    """Prefixed variable first, mirroring datalab's own precedence."""
    names = ([f"{prefix.upper()}_DATALAB_API_KEY"] if prefix else []) + ["DATALAB_API_KEY"]
    for name in names:
        val = os.environ.get(name)
        if val:
            return val.strip().strip("'").strip('"')
    raise SystemExit(
        "dl_env: no API key found.\n"
        f"  Looked for: {', '.join(names)} and a .env file.\n"
        f"  Create .env containing DATALAB_API_KEY=your_key (it is gitignored).\n"
        "  Do not pass the key on a command line -- it lands in shell history\n"
        "  and in the agent transcript."
    )


def curl_config(prefix: str | None = None) -> Path:
    """Write a 0600 curl config carrying the auth header, and return its path."""
    fd, name = tempfile.mkstemp(prefix="datalab-", suffix=".curlrc")
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(f'header = "DATALAB-API-KEY: {api_key(prefix)}"\n')
        fh.write("silent\nshow-error\nlocation\n")   # -L: collection paths 308-redirect
    return Path(name)


if __name__ == "__main__":
    load()
    if "--curl-config" in sys.argv:
        print(curl_config())
    elif "--url" in sys.argv:
        print(base_url())
    else:
        import hashlib
        print(f"url         {base_url()}")
        print(f"key         {hashlib.sha256(api_key().encode()).hexdigest()[:8]} (fingerprint)")
