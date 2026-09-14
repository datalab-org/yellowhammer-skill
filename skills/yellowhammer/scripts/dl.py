#!/usr/bin/env python3
"""dl -- read-only access to a datalab instance.

This file contains NO write code path. Not one POST. That is deliberate: agent
harnesses allowlist commands by string prefix, so if writes lived here behind a
`--confirm` flag, allowlisting `dl.py` would silently permit mutation. Writes
live in dl_write.py, which no read allowlist can match.

Run `dl.py --help` for the verb list, or see SKILL.md.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _dlcore import (  # noqa: E402
    DEFAULT_TYPES, EXIT_NOTFOUND, EXIT_USAGE, TYPE_ENDPOINTS, Client, DlError,
    add_common_args, compact_item, dumps_json, dumps_jsonl, emit, install_timeout,
    load_env, run, summary_record, unwrap_list, workdir, warn,
)

INDEX_TTL = 900


# --------------------------------------------------------------------------
# Cache
# --------------------------------------------------------------------------

def paths(url: str) -> dict[str, Path]:
    wd = workdir(url)
    return {
        "root": wd, "meta": wd / "meta.json", "index": wd / "index.jsonl",
        "graph": wd / "graph.json", "items": wd / "items", "files": wd / "files",
        "out": wd / "out",
    }


def index_age(url: str) -> float:
    p = paths(url)["index"]
    return time.time() - p.stat().st_mtime if p.is_file() else float("inf")


def do_sync(client: Client, deep: bool = False, full: bool = False) -> dict:
    """Refresh the local index and graph.

    Six GETs regardless of instance size. The listing endpoints already carry
    everything a summary record needs (item_id, name, chemform, barcode,
    nblocks, nfiles, blocktypes, creators, collections, last_modified), so this
    deliberately does NOT fetch individual items -- that happens lazily in `get`.
    """
    p = paths(client.url)
    p["root"].mkdir(parents=True, exist_ok=True)
    if full and p["items"].is_dir():
        for f in p["items"].glob("*.json"):
            f.unlink()

    records, seen = [], set()
    counts: dict[str, int] = {}
    for tname in DEFAULT_TYPES:
        endpoint = TYPE_ENDPOINTS[tname]
        for item in unwrap_list(client.get(endpoint)):
            iid = item.get("item_id")
            if not iid or iid in seen:
                continue
            seen.add(iid)
            rec = summary_record(item)
            rec.setdefault("type", tname)
            records.append(rec)
            counts[rec["type"]] = counts.get(rec["type"], 0) + 1

    p["index"].write_bytes(dumps_jsonl(records))

    graph = {"nodes": [], "edges": []}
    try:
        raw = client.get("/item-graph")
        # 30 of 49 nodes on the demo instance are block nodes; they are noise
        # for relationship traversal and would triple the graph size.
        graph = {
            "nodes": [n["data"] for n in raw.get("nodes", [])
                      if n.get("data", {}).get("type") != "blocks"],
            "edges": [e["data"] for e in raw.get("edges", [])],
        }
        node_ids = {n["id"] for n in graph["nodes"]}
        graph["edges"] = [e for e in graph["edges"]
                          if e.get("source") in node_ids and e.get("target") in node_ids]
    except DlError as exc:
        # Do NOT persist an empty graph: load_graph only re-syncs when the file
        # is missing, so caching {} would disable `dl graph` for the whole TTL
        # and blame the user's item id for a transient server error.
        warn(f"/item-graph unavailable ({exc}); `dl graph` will reconstruct "
             "edges from item relationships instead (slower, one request per item)")
        graph = None
    if graph is not None:
        p["graph"].write_text(json.dumps(graph))

    graph = graph or {"nodes": [], "edges": []}
    meta = {
        "url": client.url, "prefix": client.prefix,
        "server_version": client.info().get("server_version"),
        "synced_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "counts": counts, "n_items": len(records),
        "n_nodes": len(graph["nodes"]), "n_edges": len(graph["edges"]),
    }
    p["meta"].write_text(json.dumps(meta, indent=2))

    if deep:
        p["items"].mkdir(parents=True, exist_ok=True)
        fetched = 0
        by_id = {r["item_id"]: r for r in records if r.get("item_id")}
        for rec in records:
            iid = rec.get("item_id")
            if not iid:
                continue
            # Pass the index record, or the cached blob is written with no
            # last_modified stamp and every later `dl get` refetches it.
            if fetch_item(client, iid, use_cache=True, index=by_id.get(iid)) is not None:
                fetched += 1
        meta["deep_fetched"] = fetched
        p["meta"].write_text(json.dumps(meta, indent=2))
    return meta


def read_index(client: Client) -> list[dict]:
    """Read the index if it exists. Never syncs -- for callers that only want
    last_modified values to validate their item cache."""
    p = paths(client.url)["index"]
    if not p.is_file():
        return []
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]


def ensure_index(client: Client, max_age: int) -> list[dict]:
    if index_age(client.url) > max_age:
        warn("index stale; syncing")
        do_sync(client)
    p = paths(client.url)["index"]
    if not p.is_file():
        return []
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]


def load_graph(client: Client, max_age: int) -> dict:
    p = paths(client.url)["graph"]
    if not p.is_file() or index_age(client.url) > max_age:
        do_sync(client)
    if p.is_file():
        graph = json.loads(p.read_text())
        if graph.get("nodes"):
            return graph
    return {"nodes": [], "edges": []}


def fetch_item(client: Client, item_id: str, use_cache: bool = True,
               index: dict | None = None) -> dict | None:
    """Fetch one item's raw /get-item-data response, using the cache when the
    index proves it is unchanged.

    Listings carry last_modified, so a single sync validates every cached item
    at once -- no per-item TTL and no staleness guessing.
    """
    p = paths(client.url)
    cache = p["items"] / f"{item_id}.json"
    stamp = index.get("last_modified") if index else None
    if use_cache and cache.is_file() and stamp:
        try:
            blob = json.loads(cache.read_text())
            # Require a real stamp on both sides. Comparing a missing value to a
            # missing value is True, which pinned an item in cache permanently --
            # an edit made in the datalab UI would never show up again.
            if blob.get("_cached_last_modified") == stamp:
                return blob
        except (json.JSONDecodeError, OSError):
            pass
    try:
        raw = client.get(f"/get-item-data/{item_id}")
    except DlError as exc:
        if exc.code == EXIT_NOTFOUND:
            return None
        raise
    if stamp:
        raw["_cached_last_modified"] = stamp
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(raw, default=str))
    return raw


def reconstruct_graph(client: Client, max_age: int) -> dict:
    """Fallback when /item-graph is unavailable.

    Relationship edges are recorded on the CHILD item, not the parent: a
    starting material lists nothing, while the sample made from it carries the
    link. So this cannot walk outward from a root -- it has to sweep every
    indexed item and collect their relationships, then assemble the graph.

    That means one request per item (cached ones are free), which is why this is
    a fallback and /item-graph is the normal path.
    """
    records = ensure_index(client, max_age)
    warn(f"reconstructing graph from {len(records)} items; this is slower than /item-graph")
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    by_id = {r["item_id"]: r for r in records if r.get("item_id")}
    for rec in records:
        iid = rec.get("item_id")
        if not iid:
            continue
        # Overwrite, don't setdefault: a placeholder with type=None may already
        # have been created by an earlier item referencing this one, and a
        # typeless node is silently dropped by the --types filter.
        nodes[iid] = {"id": iid, "type": rec.get("type"), "name": rec.get("name")}
        raw = fetch_item(client, iid, use_cache=True, index=by_id.get(iid))
        if raw is None:
            continue
        data = raw.get("item_data", raw)
        for rel in (data.get("relationships") or []):
            other = rel.get("item_id")
            if not other:
                continue
            nodes.setdefault(other, {"id": other, "type": None, "name": None})
            # Edges are stored on the child and point at the parent, whereas
            # /item-graph orients them parent -> child. Invert to match, so
            # `--dir down` means the same thing on both paths.
            edges.append({"source": other, "target": iid})
        # relationships alone is not enough: the "made from" edge lives in
        # synthesis_constituents (and the electrode fields on a cell), which is
        # how a starting material connects to the sample made from it. Without
        # these the reconstruction finds the cells but not the electrode.
        for field in ("synthesis_constituents", "positive_electrode",
                      "negative_electrode", "electrolyte"):
            for con in (data.get(field) or []):
                ref = (con or {}).get("item")
                other = ref.get("item_id") if isinstance(ref, dict) else None
                if not other:
                    continue
                nodes.setdefault(other, {"id": other, "type": None, "name": None})
                edges.append({"source": other, "target": iid})
    # Drop duplicate edges from an item appearing in several fields.
    seen_edges, deduped = set(), []
    for e in edges:
        key = (e["source"], e["target"])
        if key not in seen_edges:
            seen_edges.add(key)
            deduped.append(e)
    return {"nodes": list(nodes.values()), "edges": deduped}


def traverse(graph: dict, root: str, direction: str = "down", depth: int = 3,
             types: set[str] | None = None) -> tuple[list[dict], dict]:
    nodes = {n["id"]: n for n in graph.get("nodes", [])}
    if root not in nodes:
        raise DlError(
            f"{root} is not in the item graph.",
            EXIT_NOTFOUND,
            "Check the id with `dl find --name PATTERN`, or refresh with `dl sync`.\n"
            "Note the graph excludes block nodes by design.",
        )
    adj: dict[str, list[str]] = {}
    for edge in graph.get("edges", []):
        src, tgt = edge.get("source"), edge.get("target")
        if src is None or tgt is None:
            continue
        if direction in ("down", "both"):
            adj.setdefault(src, []).append(tgt)
        if direction in ("up", "both"):
            adj.setdefault(tgt, []).append(src)

    order, parent, level = [], {root: None}, {root: 0}
    queue = [root]
    while queue:
        cur = queue.pop(0)
        if level[cur] >= depth:
            continue
        for nxt in adj.get(cur, []):
            if nxt in level or nxt not in nodes:
                continue
            level[nxt] = level[cur] + 1
            parent[nxt] = cur
            order.append(nxt)
            queue.append(nxt)

    hits = [dict(nodes[n], depth=level[n], via=parent[n]) for n in order]
    if types:
        hits = [h for h in hits if h.get("type") in types]
    return hits, nodes


def render_tree(root_node: dict, hits: list[dict]) -> str:
    kids: dict[str, list[dict]] = {}
    for h in hits:
        kids.setdefault(h["via"], []).append(h)
    keep = {h["id"] for h in hits}
    shown: set[str] = set()

    def label(n):
        return f"{n['id']}  {n.get('type','?')}  {n.get('name','')}".rstrip()

    lines = [label(root_node)]

    def walk(node_id, prefix):
        children = [k for k in kids.get(node_id, []) if k["id"] in keep and k["id"] not in shown]
        for i, child in enumerate(children):
            shown.add(child["id"])
            last = i == len(children) - 1
            lines.append(prefix + ("`- " if last else "|- ") + label(child))
            walk(child["id"], prefix + ("   " if last else "|  "))

    walk(root_node["id"], "")
    # A hit whose parent was removed by the --types filter would otherwise be
    # dropped from the rendering entirely, so re-attach it with its real via.
    for h in hits:
        if h["id"] not in shown:
            shown.add(h["id"])
            lines.append(f"   (via {h['via']}) " + label(h))
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

def cmd_info(client, args):
    info = client.info()
    blocks = {}
    for b in client.block_info():
        attrs = b.get("attributes", b)
        bid = attrs.get("id") or b.get("id")
        if bid:
            blocks[bid] = {
                "name": attrs.get("name"),
                "extensions": attrs.get("accepted_file_extensions") or [],
                "multi_file": attrs.get("multi_file"),
            }
    out = {
        "url": client.url, "prefix": info.get("identifier_prefix"),
        "server_version": info.get("server_version"),
        "datamodel_version": info.get("datamodel_version"),
        "features": info.get("features"), "block_types": blocks,
    }
    emit(dumps_json(out), paths(client.url)["out"] / "info.json", args.out, args.force_stdout)


def cmd_whoami(client, args):
    import hashlib
    user = client.get("/get-current-user/")
    fp = hashlib.sha256(client.key.encode()).hexdigest()[:8]
    out = {
        "url": client.url, "prefix": client.prefix,
        "display_name": user.get("display_name"),
        "immutable_id": user.get("immutable_id"),
        "key_source": client.key_source,
        "key_fingerprint": fp,   # never the key itself
        "shared_instance": client.prefix in ("demo", "public"),
        "writes_enabled": os.environ.get("DATALAB_WRITE_OK") == "1",
    }
    emit(dumps_json(out), paths(client.url)["out"] / "whoami.json", args.out, True)


def cmd_ls(client, args):
    types = args.types or list(DEFAULT_TYPES)
    records, seen = [], set()
    for tname in types:
        endpoint = TYPE_ENDPOINTS.get(tname)
        if not endpoint:
            raise DlError(f"unknown item type {tname!r}; known: {', '.join(sorted(TYPE_ENDPOINTS))}")
        for item in unwrap_list(client.get(endpoint)):
            # Collections are keyed by collection_id, not item_id. Keying the
            # dedupe on item_id alone made every collection record collide on
            # None, so all but the first were silently dropped.
            iid = item.get("item_id") or item.get("collection_id")
            if not iid or iid in seen:
                continue
            seen.add(iid)
            rec = summary_record(item)
            rec.setdefault("type", tname)
            records.append(rec)
    if args.limit:
        records = records[: args.limit]
    emit(dumps_jsonl(records), paths(client.url)["out"] / "ls.jsonl", args.out, args.force_stdout)


def cmd_search(client, args):
    # starting_materials is NOT in the server's default types, which silently
    # breaks any "find the sample made from starting material X" query.
    types = args.types or ["samples", "cells", "starting_materials"]
    payload = client.get("/search-items", {"query": args.query, "types": ",".join(types)})
    records = [summary_record(i) for i in unwrap_list(payload)]
    emit(dumps_jsonl(records), paths(client.url)["out"] / "search.jsonl", args.out, args.force_stdout)


def cmd_get(client, args):
    index = {r["item_id"]: r for r in read_index(client)} if not args.no_cache else {}
    results = []
    for item_id in args.ids:
        raw = fetch_item(client, item_id, use_cache=not args.no_cache, index=index.get(item_id))
        if raw is None:
            warn(f"{item_id}: not found")
            continue
        results.append(compact_item(raw, args.level, f"{client.url}/get-item-data/{item_id}"))
    if not results:
        raise DlError("no items found", EXIT_NOTFOUND)
    payload = dumps_json(results[0]) if len(results) == 1 else dumps_jsonl(results)
    name = f"{args.ids[0]}.json" if len(results) == 1 else "items.jsonl"
    emit(payload, paths(client.url)["out"] / name, args.out, args.force_stdout)


def cmd_graph(client, args):
    graph = load_graph(client, args.max_age)
    if not graph.get("nodes"):
        warn("no cached item graph; reconstructing from relationships")
        graph = reconstruct_graph(client, args.max_age)
    types = set(args.types) if args.types else None
    hits, nodes = traverse(graph, args.item_id, args.direction, args.depth, types)
    if args.format == "ids":
        print("\n".join(h["id"] for h in hits))
    elif args.format == "tree":
        print(render_tree(nodes[args.item_id], hits))
    elif args.format == "edges":
        print("\n".join(f"{h['via']} -> {h['id']}  {h.get('type','')}" for h in hits))
    else:
        emit(dumps_json({"root": nodes[args.item_id], "hits": hits}),
             paths(client.url)["out"] / "graph.json", args.out, args.force_stdout)


def cmd_find(client, args):
    import re
    records = ensure_index(client, args.max_age)
    def keep(r):
        if args.type and r.get("type") != args.type:
            return False
        if args.barcode and r.get("barcode") != args.barcode:
            return False
        for field, pattern in (("name", args.name), ("chemform", args.chemform)):
            if pattern and not re.search(pattern, str(r.get(field) or ""), re.I):
                return False
        if args.creator and not any(
            re.search(args.creator, str(c), re.I) for c in (r.get("creators") or [])
        ):
            return False
        return True
    hits = [r for r in records if keep(r)]
    if not hits:
        warn("no matches in the local index; try `dl sync` or `dl search QUERY`")
    emit(dumps_jsonl(hits), paths(client.url)["out"] / "find.jsonl", args.out, args.force_stdout)


_BLOCK_EXT_CACHE: dict[str, dict[str, list[str]]] = {}


def block_extensions(client: Client) -> dict[str, list[str]]:
    """Map blocktype -> accepted file extensions, fetched live.

    Fetched rather than hardcoded: the demo instance exposes 21 block types and
    that list grows. The previous generation of this project froze an
    equivalent table into a 447-line prompt, which is now partly wrong.
    """
    if client.url in _BLOCK_EXT_CACHE:
        return _BLOCK_EXT_CACHE[client.url]
    out = {}
    for b in client.block_info():
        attrs = b.get("attributes", b)
        bid = attrs.get("id") or b.get("id")
        if bid:
            out[bid] = [e.lower() for e in (attrs.get("accepted_file_extensions") or [])]
    _BLOCK_EXT_CACHE[client.url] = out
    return out


def item_files(client: Client, item_id: str, index: dict | None,
               ext_class: str | None, exts: list[str] | None,
               name_glob: str | None, no_cache: bool) -> list[dict]:
    """List an item's attachments, optionally narrowed to those a block type
    can parse.

    The ext-class filter is a UNION of two signals, because neither alone is
    right: extensions over-match (.dat and .raw are claimed by several block
    types), while block file references under-match (a block's file_id is
    often null even when the item carries a parseable file).
    """
    import fnmatch
    raw = fetch_item(client, item_id, use_cache=not no_cache, index=index)
    if raw is None:
        return []
    data = raw.get("item_data", raw)
    files = [f for f in (data.get("files") or []) if isinstance(f, dict)]

    wanted_exts = set(e.lower() for e in (exts or []))
    referenced: set[str] = set()
    if ext_class:
        wanted_exts |= set(block_extensions(client).get(ext_class, []))
        for block in (data.get("blocks_obj") or {}).values():
            if not isinstance(block, dict) or block.get("blocktype") != ext_class:
                continue
            for key in ("file_id", "file_ids"):
                val = block.get(key)
                if isinstance(val, str):
                    referenced.add(val)
                elif isinstance(val, list):
                    referenced.update(x for x in val if isinstance(x, str))

    out = []
    for f in files:
        name = f.get("name") or ""
        fid = str(f.get("immutable_id") or "")
        dot = name.rfind(".")
        ext = name[dot:].lower() if dot > 0 else ""
        if name_glob and not fnmatch.fnmatch(name, name_glob):
            continue
        if (wanted_exts or referenced) and not (ext in wanted_exts or fid in referenced):
            continue
        out.append({"item_id": item_id, "file_id": fid, "name": name,
                    "ext": ext, "size": f.get("size")})
    return out


def cmd_files(client, args):
    import hashlib
    index = {r["item_id"]: r for r in read_index(client)} if not args.no_cache else {}
    ids = args.ids or [line.strip() for line in sys.stdin.read().splitlines() if line.strip()]
    found = []
    for item_id in ids:
        found.extend(item_files(client, item_id, index.get(item_id), args.ext_class,
                                args.ext, args.name, args.no_cache))
    if args.files_cmd == "ls":
        emit(dumps_jsonl(found), paths(client.url)["out"] / "files.jsonl",
             args.out, args.force_stdout)
        return
    dest_root = Path(args.dest) if args.dest else paths(client.url)["files"]
    for f in found:
        # Namespaced by item: three sibling cells here all carry files named
        # *-mythen_summed.dat, and a flat directory would collide.
        dest = dest_root / f["item_id"] / f["name"]
        if dest.is_file() and not args.overwrite:
            print(f"{dest}  (exists, skipped; use --overwrite)")
            continue
        n = client.download(client.quote_path("files", f["file_id"], f["name"]), dest)
        digest = hashlib.sha256(dest.read_bytes()).hexdigest()[:8]
        print(f"{dest}  {n}  {digest}")
    if not found:
        warn("no matching files")


def cmd_blocks(client, args):
    """Inventory only. Never triggers regeneration: POST /update-block persists
    to the database and returns megabytes of bokeh JSON, so it is a write and
    lives in dl_write.py."""
    index = {r["item_id"]: r for r in read_index(client)}
    raw = fetch_item(client, args.item_id, use_cache=not args.no_cache,
                     index=index.get(args.item_id))
    if raw is None:
        raise DlError(f"{args.item_id}: not found", EXIT_NOTFOUND)
    data = raw.get("item_data", raw)
    names = {str(f.get("immutable_id")): f.get("name")
             for f in (data.get("files") or []) if isinstance(f, dict)}
    out = []
    for bid, block in (data.get("blocks_obj") or {}).items():
        if not isinstance(block, dict):
            continue
        refs = []
        for key in ("file_id", "file_ids"):
            val = block.get(key)
            if isinstance(val, str):
                refs.append(val)
            elif isinstance(val, list):
                refs.extend(x for x in val if isinstance(x, str))
        out.append({"block_id": bid, "blocktype": block.get("blocktype"),
                    "title": block.get("title"),
                    "files": [names.get(r, r) for r in refs]})
    emit(dumps_jsonl(out), paths(client.url)["out"] / "blocks.jsonl", args.out, args.force_stdout)


def cmd_sync(client, args):
    meta = do_sync(client, deep=args.deep, full=args.full)
    print(json.dumps(meta, indent=2))


def cmd_raw(client, args):
    params = {}
    for item in args.param or []:
        if "=" not in item:
            raise DlError(f"--param expects key=value, got {item!r}", EXIT_USAGE)
        key, _, val = item.partition("=")
        params[key] = val
    payload = client.get(args.path if args.path.startswith("/") else "/" + args.path, params)
    dest = paths(client.url)["out"] / ("raw" + args.path.replace("/", "_") + ".json")
    emit(dumps_json(payload), dest, args.out, args.force_stdout)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    # Shared options live on a parent parser attached to every subcommand, so
    # they work AFTER the verb (`dl get X --level raw`), which is how anyone
    # would naturally write it. Putting them only on the top-level parser makes
    # that an error, and putting them on both makes subparser defaults silently
    # clobber a value given before the verb.
    common = argparse.ArgumentParser(add_help=False)
    add_common_args(common)
    common.add_argument("--level", choices=("summary", "compact", "full", "raw"),
                        default="compact", help="output detail (get)")
    common.add_argument("--max-age", type=int, default=INDEX_TTL,
                        help="seconds before the local index is refetched")
    common.add_argument("--no-cache", action="store_true")

    ap = argparse.ArgumentParser(
        prog="dl", description=__doc__.split("\n\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Writes live in dl_write.py. This program cannot mutate anything.",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, **kw):
        return sub.add_parser(name, parents=[common], **kw)

    add("info", help="instance version, features, and live block-type registry")
    add("whoami", help="authenticated user and key fingerprint (never the key)")

    p = add("ls", help="list items  [upstream: datalab-api CLI is a REPL, cannot do this]")
    p.add_argument("types", nargs="*", help=f"any of: {', '.join(sorted(TYPE_ENDPOINTS))}")
    p.add_argument("--limit", type=int)

    p = add("search", help="server-side free-text search")
    p.add_argument("query")
    p.add_argument("--types", nargs="+")

    p = add("get", help="fetch items, compacted")
    p.add_argument("ids", nargs="+")

    p = add("graph", help="traverse relationships  [upstream: /item-graph is unexposed]")
    p.add_argument("item_id")
    p.add_argument("--dir", dest="direction", choices=("down", "up", "both"), default="down")
    p.add_argument("--depth", type=int, default=3)
    p.add_argument("--types", nargs="+")
    p.add_argument("--format", choices=("ids", "tree", "edges", "json"), default="tree")

    p = add("find", help="query the local index; no network when warm")
    p.add_argument("--barcode")
    p.add_argument("--name", help="regex")
    p.add_argument("--chemform", help="regex")
    p.add_argument("--creator", help="regex")
    p.add_argument("--type")

    p = add("files", help="list or download attachments")
    p.add_argument("files_cmd", choices=("ls", "get"))
    p.add_argument("ids", nargs="*", help="item ids; reads stdin if omitted")
    p.add_argument("--ext-class", help="block type whose parseable files to select, e.g. xrd")
    p.add_argument("--ext", nargs="+", help="explicit extensions, e.g. .dat .xy")
    p.add_argument("--name", help="filename glob")
    p.add_argument("--dest", help="download directory  [upstream: get_item_files is cwd-bound]")
    p.add_argument("--overwrite", action="store_true")

    p = add("blocks", help="block inventory, without triggering regeneration")
    p.add_argument("blocks_cmd", choices=("ls",))
    p.add_argument("item_id")

    p = add("sync", help="refresh the local index and graph (6 GETs)")
    p.add_argument("--deep", action="store_true", help="also fetch every item (expensive)")
    p.add_argument("--full", action="store_true", help="discard cached items first")

    p = add("raw", help="escape hatch to any GET endpoint")
    p.add_argument("path")
    p.add_argument("--param", nargs="+")
    return ap


COMMANDS = {
    "info": cmd_info, "whoami": cmd_whoami, "ls": cmd_ls, "search": cmd_search,
    "get": cmd_get, "graph": cmd_graph, "find": cmd_find, "files": cmd_files,
    "blocks": cmd_blocks, "sync": cmd_sync, "raw": cmd_raw,
}


def main() -> int:
    args = build_parser().parse_args()
    load_env()
    install_timeout(args.timeout)
    client = Client(args.url, timeout=args.timeout, trace=args.trace)
    COMMANDS[args.cmd](client, args)
    return 0


if __name__ == "__main__":
    run(main)
