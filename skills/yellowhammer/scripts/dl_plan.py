#!/usr/bin/env python3
"""dl_plan -- preview a datalab write. READ-ONLY: it cannot mutate anything.

It fetches the current item, shows what would change, and prints the exact curl
command to run. It does not run it. The human approving that command -- through
the harness's own permission prompt -- is the gate.

This is deliberately not a write tool. A script that performs writes is itself a
write-capable binary, which a permission rule denying `curl` will happily miss;
measured here, a deny list that blocked curl did not stop a write issued through
such a script. So the only pre-written code is the part that cannot mutate.

Its job is to make approval *informed*: the diff below is a tool result, not the
agent's summary of what it intends to send.

    dl_plan.py create ITEM_ID --data @item.json
    dl_plan.py update ITEM_ID --data @patch.json
    dl_plan.py delete ITEM_ID
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ENDPOINT = {"create": "new-sample", "update": "save-item", "delete": "delete-sample"}


def env() -> tuple[str, str]:
    """DATALAB_URL and DATALAB_API_KEY, from the environment or ./.env.

    The format is documented as plain KEY=value, unquoted, so this only needs to
    read it -- not to guess. It does check for quotes, because a quoted key is a
    43-character secret that measures 45 and produces a 401 reading exactly like
    a wrong key.
    """
    vals = dict(os.environ)
    envfile = Path(os.environ.get("DATALAB_ENV_FILE", ".env"))
    if str(envfile).lower() not in ("none", "/dev/null") and envfile.is_file():
        for line in envfile.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                vals.setdefault(k.strip(), v.strip())
    missing = [k for k in ("DATALAB_URL", "DATALAB_API_KEY") if not vals.get(k)]
    if missing:
        raise SystemExit(
            f"dl_plan: {', '.join(missing)} not set.\n"
            "  Put them in .env, one per line, unquoted:\n"
            "      DATALAB_URL=https://your-datalab-api.example.org\n"
            "      DATALAB_API_KEY=your_key_here\n"
            "  Never paste the key into a command line or the chat -- it would be\n"
            "  recorded in shell history and in the transcript.")
    for k in ("DATALAB_URL", "DATALAB_API_KEY"):
        v = vals[k]
        if len(v) > 1 and v[0] == v[-1] and v[0] in "\"'":
            raise SystemExit(f"dl_plan: {k} in .env is quoted. Remove the quotes.")
    return vals["DATALAB_URL"].rstrip("/"), vals["DATALAB_API_KEY"]


def resolve_api(url: str) -> str:
    """A datalab UI serves HTML and advertises its API in a meta tag; the API
    host does not. Pointing at the UI otherwise fails confusingly: it returns
    200 with HTML for every path, so the status check passes and jq then chokes.
    """
    import re
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            body = r.read(8192).decode("utf-8", "replace")
    except Exception:
        return url
    m = re.search(r'x_datalab_api_url"\s+content="([^"]+)"', body)
    return m.group(1).rstrip("/") if m else url


def get_json(url: str, key: str | None = None):
    headers = {"DATALAB-API-KEY": key} if key else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        if exc.code in (401, 403):
            raise SystemExit(
                f"dl_plan: {exc.code} on {url}\n"
                "  The key was rejected. Check DATALAB_API_KEY is not quoted in .env,\n"
                "  and that it belongs to this instance.")
        raise SystemExit(f"dl_plan: {exc.code} on {url}")
    except urllib.error.URLError as exc:
        # Otherwise this surfaces as a bare urllib traceback, which tells the
        # reader nothing about which of the two likely causes it was.
        raise SystemExit(
            f"dl_plan: cannot reach {url}\n"
            f"  {exc.reason}\n"
            "  Check DATALAB_URL in .env. If you are inside a sandboxed agent,\n"
            "  network access may be disabled -- see reference/troubleshooting.md.")
    except json.JSONDecodeError:
        raise SystemExit(
            f"dl_plan: {url} did not return JSON.\n"
            "  If DATALAB_URL points at a datalab web interface rather than its API,\n"
            "  every path returns an HTML page with status 200.")


def main() -> int:
    ap = argparse.ArgumentParser(prog="dl_plan", description=__doc__.split("\n\n")[0])
    ap.add_argument("action", choices=sorted(ENDPOINT))
    ap.add_argument("item_id")
    ap.add_argument("--data", help="@file.json, - for stdin, or inline JSON")
    ap.add_argument("--type", default="samples", help="item type for create")
    args = ap.parse_args()

    url, key = env()
    api = resolve_api(url)
    prefix = (get_json(f"{api}/info") or {}).get("data", {}).get("attributes", {}).get("identifier_prefix")

    spec = args.data
    text = sys.stdin.read() if spec == "-" else (
        Path(spec[1:]).expanduser().read_text() if spec and spec.startswith("@") else spec)
    payload = json.loads(text) if text else {}
    if not isinstance(payload, dict):
        raise SystemExit("dl_plan: --data must be a JSON object")

    got = get_json(f"{api}/get-item-data/{args.item_id}", key)
    current = got.get("item_data") if got else None

    print(f"  instance : {api}  (prefix: {prefix})")
    print(f"  action   : {args.action.upper()}  {args.item_id}")
    print(f"  exists?  : {'yes' if current else 'no'}")
    print()

    if args.action == "create" and current:
        print("  !! ALREADY EXISTS. Creating over it would overwrite the item; use update.\n")
    if args.action == "update" and not current:
        print("  !! DOES NOT EXIST. There is nothing to update.\n")
    if args.action == "delete":
        if not current:
            print("  !! DOES NOT EXIST.\n")
        else:
            shown = {k: current.get(k) for k in ("item_id", "type", "name", "chemform")}
            print("  item to delete:")
            for k, v in shown.items():
                print(f"    {k:20s} {v}")
            print("\n  !! Deletion is not reversible through this API.")
            if not args.item_id.startswith("yhtest_"):
                print("  !! This is NOT a yhtest_* test item -- it looks like real data.")
            print()
    else:
        changed = [k for k in sorted(payload) if (current or {}).get(k) != payload[k]]
        n = len(changed)
        print(f"  {'changes' if current else 'payload'} ({n} field{'' if n == 1 else 's'}):")
        for k in changed:
            old = (current or {}).get(k)
            if old is not None:
                print(f"  - {k:22s} {json.dumps(old, default=str)[:90]}")
            print(f"  + {k:22s} {json.dumps(payload[k], default=str)[:90]}")
        if not changed:
            print("    (none -- the payload already matches the item)")
        print()

    # Name the target plainly and let the reader judge it. The skill has no
    # business deciding which of someone's deployments is precious.
    print(f"  !! This writes to {api}. Check that is the instance you mean.\n")

    body = ({"new_sample_data": {**payload, "item_id": args.item_id, "type": args.type},
             "generate_id_automatically": False} if args.action == "create"
            else {"item_id": args.item_id, "data": payload} if args.action == "update"
            else {"item_id": args.item_id})
    # One deterministic path, overwritten, rather than a fresh mkstemp per call:
    # previewing is cheap and gets done repeatedly, and the old form left dozens
    # of orphaned request bodies in the temp directory.
    path = Path(tempfile.gettempdir()) / "datalab-write-body.json"
    path.write_text(json.dumps(body, indent=2))

    print("  Nothing has been sent. Show this plan to the user and wait for approval.")
    print("  After they approve, run exactly:\n")
    print(f'    curl -sS -X POST -H "Content-Type: application/json" \\')
    print(f'         -H "DATALAB-API-KEY: $DATALAB_API_KEY" \\')
    print(f'         --data @{path} "{api}/{ENDPOINT[args.action]}/"')
    print(f'    rm -f {path}')
    return 0


if __name__ == "__main__":
    sys.exit(main())
