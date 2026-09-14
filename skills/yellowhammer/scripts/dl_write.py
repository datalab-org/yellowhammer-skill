#!/usr/bin/env python3
"""dl_write -- the only pre-written code for mutating datalab. Dry-run by default.

Everything else in this skill is you writing curl or Python directly. This is a
script for one reason: it is a safety interlock, not a convenience. Dry-run and
the shared-instance refusal hold even if nobody reads SKILL.md, and keeping
writes in a separate program is what lets a harness allowlist reads by command
prefix without also permitting mutation.

  dl_write.py create ID --data @f.json        # prints a plan, sends nothing
  dl_write.py create ID --data @f.json --confirm

Reads are not here on purpose: use curl. See reference/api.md.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dl_env import api_key, base_url, load  # noqa: E402

SHARED = {"demo", "public"}
TEST_PREFIX = "yhtest_"
UA = "yellowhammer-skill/0.2"


class Refused(SystemExit):
    def __init__(self, msg: str, hint: str = ""):
        super().__init__(7)
        print(f"dl_write: {msg}" + (f"\n\n{hint}" if hint else ""), file=sys.stderr)


def request(url: str, payload: dict | None = None, expect: int = 200):
    """GET, or POST when payload is given.

    A redirect is refused rather than followed: urllib turns 301 into a GET and
    drops the body, and datalab's collection paths do 308-redirect, so a
    redirected write would silently succeed having written nothing.
    """
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"User-Agent": UA, "DATALAB-API-KEY": api_key(prefix())}
    if data:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            raise Refused(f"refusing to follow a redirect on {url}",
                          "Following it would drop the request body.")

    opener = urllib.request.build_opener(NoRedirect) if data else urllib.request.build_opener()
    try:
        with opener.open(req, timeout=60) as resp:
            body = resp.read()
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and payload is None:
            return None
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise SystemExit(f"dl_write: {exc.code} on {url}\n{detail}")


_INFO: dict = {}


def prefix() -> str | None:
    """identifier_prefix, needed both for key precedence and the shared-instance
    guard. Fetched unauthenticated to avoid a chicken-and-egg with api_key()."""
    if not _INFO:
        with urllib.request.urlopen(base_url() + "/info", timeout=30) as r:
            _INFO.update(json.load(r)["data"]["attributes"])
    return _INFO.get("identifier_prefix")


def get_item(item_id: str) -> dict | None:
    got = request(f"{base_url()}/get-item-data/{item_id}")
    return got.get("item_data") if got else None


def fmt(v, width=90) -> str:
    t = json.dumps(v, default=str) if isinstance(v, (dict, list)) else str(v)
    return t if len(t) <= width else t[:width] + f"... (+{len(t)-width} chars)"


def plan(action: str, item_id: str, payload: dict, current: dict | None, exists: bool):
    """The preview the human actually approves. Names the instance first: the
    expensive mistake is writing to production while believing you are on demo."""
    print("DRY RUN - nothing was sent.\n")
    print(f"  instance : {base_url()}  (prefix: {prefix()})")
    print(f"  action   : {action}")
    print(f"  item_id  : {item_id}")
    print(f"  exists?  : {'yes' if exists else 'no'}\n")
    if current is None:
        print(f"  payload ({len(payload)} fields):")
        for k in sorted(payload):
            print(f"  + {k:24s} {fmt(payload[k])}")
    else:
        print("  changes:")
        changed = [k for k in sorted(payload) if current.get(k) != payload[k]]
        for k in changed:
            if k in current:
                print(f"  - {k:24s} {fmt(current[k])}")
            print(f"  + {k:24s} {fmt(payload[k])}")
        if not changed:
            print("    (none - the payload matches the current item)")
    if prefix() in SHARED:
        print("\n  ! SHARED PUBLIC instance. This will be visible to everyone.")
    print("\nTo execute: re-run the identical command with --confirm")


def allow_write():
    if prefix() in SHARED and os.environ.get("DATALAB_WRITE_OK") != "1":
        raise Refused(
            f"refusing to write to the shared instance {base_url()} (prefix={prefix()!r}).",
            "Anything created here is visible to every user of the public demo.\n"
            "If intended: DATALAB_WRITE_OK=1 dl_write.py ...\n"
            f"Prefer test items named {TEST_PREFIX}* so they can be swept up.")


def payload_from(spec: str | None) -> dict:
    if not spec:
        return {}
    text = sys.stdin.read() if spec == "-" else (
        Path(spec[1:]).expanduser().read_text() if spec.startswith("@") else spec)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise SystemExit("dl_write: --data must be a JSON object")
    return data


def main() -> int:
    ap = argparse.ArgumentParser(prog="dl_write", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("create", "update", "delete"):
        p = sub.add_parser(name)
        p.add_argument("item_id")
        p.add_argument("--confirm", action="store_true")
        if name != "delete":
            p.add_argument("--data", help="@file.json, - for stdin, or inline JSON")
        if name == "create":
            p.add_argument("--type", default="samples")
        if name == "delete":
            p.add_argument("--any-item", action="store_true")
    args = ap.parse_args()
    load()

    existing = get_item(args.item_id)

    if args.cmd == "create":
        if existing:
            raise Refused(f"{args.item_id} already exists.",
                          "Creating over it would overwrite. Use `update`, or pick another id.")
        body = payload_from(args.data)
        if not args.confirm:
            plan(f"CREATE {args.type}", args.item_id, body, None, False)
            return 0
        allow_write()
        # /new-sample/ expects 201 and a different envelope from /save-item/.
        res = request(f"{base_url()}/new-sample/",
                      {"new_sample_data": {**body, "item_id": args.item_id, "type": args.type},
                       "generate_id_automatically": False}, expect=201) or {}
        entry = res.get("sample_list_entry", {})
        print(json.dumps({"created": args.item_id, "refcode": entry.get("refcode")}, indent=2))

    elif args.cmd == "update":
        if existing is None:
            raise SystemExit(f"dl_write: {args.item_id} not found")
        body = payload_from(args.data)
        if not args.confirm:
            plan("UPDATE", args.item_id, body, existing, True)
            return 0
        allow_write()
        # Send EXACTLY what the plan showed. /save-item/ merges server-side
        # (verified), so echoing the fetched item back would replay stale
        # blocks_obj and revision fields and make the bytes sent differ from the
        # diff the user approved.
        request(f"{base_url()}/save-item/", {"item_id": args.item_id, "data": body})
        print(json.dumps({"updated": args.item_id, "fields": sorted(body)}, indent=2))

    else:
        if existing is None:
            raise SystemExit(f"dl_write: {args.item_id} not found")
        if not args.item_id.startswith(TEST_PREFIX) and not args.any_item:
            raise Refused(f"refusing to delete {args.item_id}: not a {TEST_PREFIX}* test item.",
                          "Deleting real data should take a deliberate extra step: --any-item.")
        if not args.confirm:
            plan("DELETE", args.item_id,
                 {k: existing.get(k) for k in ("item_id", "type", "name", "chemform")}, None, True)
            return 0
        allow_write()
        request(f"{base_url()}/delete-sample/", {"item_id": args.item_id})
        print(json.dumps({"deleted": args.item_id}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
