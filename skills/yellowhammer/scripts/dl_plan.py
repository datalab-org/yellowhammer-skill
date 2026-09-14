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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dl_env import api_key, base_url, load  # noqa: E402

SHARED = {"demo", "public"}
ENDPOINT = {"create": "new-sample", "update": "save-item", "delete": "delete-sample"}


def get_json(url: str, key: str | None = None):
    headers = {"DATALAB-API-KEY": key} if key else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise SystemExit(f"dl_plan: {exc.code} on {url}")


def main() -> int:
    ap = argparse.ArgumentParser(prog="dl_plan", description=__doc__.split("\n\n")[0])
    ap.add_argument("action", choices=sorted(ENDPOINT))
    ap.add_argument("item_id")
    ap.add_argument("--data", help="@file.json, - for stdin, or inline JSON")
    ap.add_argument("--type", default="samples", help="item type for create")
    args = ap.parse_args()
    load()

    api = base_url()
    prefix = (get_json(f"{api}/info") or {}).get("data", {}).get("attributes", {}).get("identifier_prefix")
    key = api_key(prefix)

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
        print(f"  {'changes' if current else 'payload'} ({len(changed)} field(s)):")
        for k in changed:
            old = (current or {}).get(k)
            if old is not None:
                print(f"  - {k:22s} {json.dumps(old, default=str)[:90]}")
            print(f"  + {k:22s} {json.dumps(payload[k], default=str)[:90]}")
        if not changed:
            print("    (none -- the payload already matches the item)")
        print()

    if prefix in SHARED:
        print("  !! SHARED PUBLIC instance. Anything written here is visible to everyone.")
        print("     Prefer test items named yhtest_* with a [yh-test] title.\n")

    body = ({"new_sample_data": {**payload, "item_id": args.item_id, "type": args.type},
             "generate_id_automatically": False} if args.action == "create"
            else {"item_id": args.item_id, "data": payload} if args.action == "update"
            else {"item_id": args.item_id})
    fd, path = tempfile.mkstemp(prefix="datalab-body-", suffix=".json")
    os.write(fd, json.dumps(body, indent=2).encode())
    os.close(fd)

    print("  Nothing has been sent. Show this plan to the user and wait for approval.")
    print("  After they approve, run exactly:\n")
    print(f'    CFG=$(python3 {Path(__file__).parent}/dl_env.py --curl-config)')
    print(f'    curl --config "$CFG" -X POST -H "Content-Type: application/json" \\')
    print(f'         --data @{path} \\')
    print(f'         "{api}/{ENDPOINT[args.action]}/"')
    print(f'    rm -f "$CFG" {path}')
    return 0


if __name__ == "__main__":
    sys.exit(main())
