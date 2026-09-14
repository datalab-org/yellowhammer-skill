#!/usr/bin/env python3
"""dl_write -- mutations against a datalab instance. Dry-run by default.

Every subcommand here writes nothing unless --confirm is passed. Without it the
command prints exactly what it would send and exits 0, having made no change.

This is a separate program from dl.py so that an agent harness can allowlist
reads by command prefix without also permitting writes. Keep it that way.

The script cannot know whether a human consented -- only the harness and the
skill instructions can. Its job is to make the consequence legible and the
unguarded path unreachable. See SKILL.md for the approval ritual.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _dlcore import (  # noqa: E402
    EXIT_NOTFOUND, EXIT_REFUSED, EXIT_USAGE, DlError, add_common_args,
    install_timeout, load_env, run, warn,
)
from _dlwrite import (  # noqa: E402
    TEST_PREFIX, WriteClient, check_instance_allows_writes, load_payload, render_plan,
)


def current_item(client: WriteClient, item_id: str) -> dict | None:
    try:
        return client.get(f"/get-item-data/{item_id}").get("item_data")
    except DlError as exc:
        if exc.code == EXIT_NOTFOUND:
            return None
        raise


def cmd_create(client, args):
    payload = load_payload(args.data)
    existing = current_item(client, args.item_id)
    if existing is not None:
        raise DlError(
            f"{args.item_id} already exists.",
            EXIT_REFUSED,
            "Creating over an existing item would overwrite it. Use `update` instead,\n"
            "or pick a different item_id.",
        )
    if not args.confirm:
        print(render_plan(client, f"CREATE {args.type}", args.item_id, payload))
        return
    check_instance_allows_writes(client)
    body = dict(payload)
    body.update({"item_id": args.item_id, "type": args.type})
    # POST /new-sample/ expects 201 and a different envelope from /save-item/.
    result = client.post(
        "/new-sample/",
        {"new_sample_data": body, "generate_id_automatically": False},
        expected=201,
    )
    entry = result.get("sample_list_entry", result)
    print(json.dumps({"created": entry.get("item_id", args.item_id),
                      "refcode": entry.get("refcode"),
                      "url": f"{client.url}/get-item-data/{args.item_id}"}, indent=2))


def cmd_update(client, args):
    payload = load_payload(args.data)
    existing = current_item(client, args.item_id)
    if existing is None:
        raise DlError(f"{args.item_id}: not found", EXIT_NOTFOUND)
    if not args.confirm:
        print(render_plan(client, "UPDATE", args.item_id, payload, current=existing))
        return
    check_instance_allows_writes(client)
    # Send EXACTLY what the plan showed, and nothing else.
    #
    # /save-item/ merges server-side -- verified by sending only {"name": ...}
    # and observing chemform, description and synthesis_description survive
    # untouched. So echoing the whole fetched item back would be worse than
    # useless: it replays server-managed state (immutable_id, revision,
    # last_modified, relationships, the entire blocks_obj) that was read before
    # the user approved anything, which is a lost update waiting to happen if a
    # block regenerates or another client writes in between. It would also mean
    # the bytes sent differ from the diff the human approved, which defeats the
    # entire point of the preview.
    client.post("/save-item/", {"item_id": args.item_id, "data": payload})
    print(json.dumps({"updated": args.item_id, "fields": sorted(payload)}, indent=2))


def cmd_delete(client, args):
    existing = current_item(client, args.item_id)
    if existing is None:
        raise DlError(f"{args.item_id}: not found", EXIT_NOTFOUND)
    if not args.item_id.startswith(TEST_PREFIX) and not args.any_item:
        raise DlError(
            f"refusing to delete {args.item_id}: it is not a {TEST_PREFIX}* test item.",
            EXIT_REFUSED,
            "Deleting real data should take a deliberate extra step. If you are sure,\n"
            "re-run with --any-item as well as --confirm.",
        )
    if not args.confirm:
        summary = {k: existing.get(k) for k in ("item_id", "type", "name", "chemform", "date")}
        print(render_plan(client, "DELETE", args.item_id, summary, current=None, exists=True,
                          extra=["! Deletion is not reversible through this API."]))
        return
    check_instance_allows_writes(client)
    client.post("/delete-sample/", {"item_id": args.item_id})
    print(json.dumps({"deleted": args.item_id}, indent=2))


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    add_common_args(common)
    common.add_argument("--confirm", action="store_true",
                        help="actually perform the write (default is dry run)")

    ap = argparse.ArgumentParser(
        prog="dl_write", description=__doc__.split("\n\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Without --confirm, nothing is ever sent.",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("create", parents=[common], help="create a new item")
    p.add_argument("item_id")
    p.add_argument("--type", default="samples")
    p.add_argument("--data", help="@file.json, - for stdin, or inline JSON")

    p = sub.add_parser("update", parents=[common], help="update an existing item")
    p.add_argument("item_id")
    p.add_argument("--data", required=True, help="@file.json, - for stdin, or inline JSON")
    # No --replace flag: /save-item/ always merges server-side, so "send only
    # these fields" is the only behaviour there is, and it is now the default.

    p = sub.add_parser("delete", parents=[common], help=f"delete an item ({TEST_PREFIX}* only by default)")
    p.add_argument("item_id")
    p.add_argument("--any-item", action="store_true", help="permit deleting a non-test item")
    return ap


COMMANDS = {"create": cmd_create, "update": cmd_update, "delete": cmd_delete}


def main() -> int:
    args = build_parser().parse_args()
    load_env()
    install_timeout(args.timeout)
    client = WriteClient(args.url, timeout=args.timeout, trace=args.trace)
    COMMANDS[args.cmd](client, args)
    return 0


if __name__ == "__main__":
    run(main)
