# datalab API reference

Checked against `datalab-api` v0.5.3 and the live demo instance.

> This file **replaces** the 447-line API prompt used by earlier versions of
> yellowhammer. Several examples in that prompt are now wrong: `upload_file` had the
> wrong keyword and argument order, `create_data_block` omitted its required
> `block_type`, and `search_items`' default types exclude starting materials. Do not
> copy code from the old prompt.

## Prefer `dl`

`scripts/dl` covers the read surface and handles compaction, caching and the request
budget. Drop to Python only for analysis or for endpoints `dl` does not wrap.

## REST endpoints

Auth is the header `DATALAB-API-KEY`. Collection endpoints 308-redirect, so keep the
trailing slash (`curl` needs `-L`).

| Method | Path | Notes |
|---|---|---|
| GET | `/info` | unauthenticated; gives `identifier_prefix`, versions, features |
| GET | `/info/blocks` | live block-type registry |
| GET | `/get-current-user/` | authenticated user |
| GET | `/samples/` | samples **and** cells |
| GET | `/starting-materials/`, `/equipment/`, `/collections/` | other types |
| GET | `/get-item-data/{item_id}` | full item; envelope also carries `parent_items`/`child_items` |
| GET | `/items/{refcode}` | same, by refcode |
| GET | `/search-items?query=Q&types=a,b` | free-text |
| GET | `/item-graph[/{item_id}]` | **the only complete relationship graph** |
| GET | `/files/{immutable_id}/{name}` | raw file bytes |
| POST | `/new-sample/` | create; expects **201** |
| POST | `/save-item/` | update |
| POST | `/delete-sample/` | delete; **absent from the Python client** |
| POST | `/update-block` | regenerate a block — **this is a write** |

Listing envelopes are inconsistent: `/samples/` returns `{"samples": [...]}` while the
others return `{"items": [...]}`.

## The Python escape hatch

```python
# /// script
# requires-python = ">=3.10"
# dependencies = ["datalab-api==0.5.3"]
# ///
import sys, pathlib
sys.path.insert(0, "skills/yellowhammer/scripts")
from _dlcore import load_env
load_env()

from datalab_api import DatalabClient
DatalabClient.interactive = False        # CLASS attribute, BEFORE constructing

with DatalabClient("https://demo-api.datalab-org.io", log_level="ERROR") as client:
    ...
```

Run it as `uv run script.py < /dev/null`.

Three traps, all verified:

1. **`interactive` is a class attribute, not an `__init__` keyword.** `_find_api_key()`
   runs at the end of `__init__` and calls `getpass()` when no key is set, which blocks
   forever in a non-interactive shell.
2. **`datalab-api` pins `numpy<2`** through `bokeh~=2.4`, purely to deserialize plot
   JSON. Never put it in the same environment as your analysis code; keep fetch and
   analysis in separate `uv` environments that share files on disk.
3. **`DatalabClient.__init__` makes three network calls** before returning
   (`_detect_api_url`, `get_info`, `get_block_info`), so construct one client and reuse
   it rather than one per operation.

## Client methods, corrected

| Method | Real signature | Caveat |
|---|---|---|
| `get_items` | `(item_type="samples")` | `cells` maps to `samples` |
| `search_items` | `(query, item_types=("samples","cells"))` | **excludes starting materials by default** — pass them explicitly |
| `get_item` | `(item_id=None, refcode=None, load_blocks=False)` | returns `item_data` only, **discarding `parent_items`/`child_items`**; `load_blocks=True` is a write and a token bomb |
| `create_item` | `(item_id, item_type, item_data, collection_id, collection_ids, group_ids)` | mutates the `item_data` dict you pass in |
| `update_item` | `(item_id, item_data)` | sets the keys you send |
| `get_item_files` | `(item_id)` | **downloads into the current working directory**, no destination argument, warns-and-skips rather than overwriting, returns `None` |
| `upload_file` | `(item_id, file_path, replace_file_id=None)` | returns a dict with `not_modified` |
| `create_data_block` | `(item_id, block_type, file_ids=None, file_paths=None)` | `block_type` is **required** |
| `get_block` | `(item_id, block_id, block_data, event_data)` | `block_data` must contain `blocktype`; this is a write |

There is also a bundled `datalab` CLI. It is an interactive REPL with an animated
intro and only three subcommands rendering Rich tables — not usable from a script.

## Known gaps (upstream candidates)

See `docs/upstream.md` in the repository. The short list: expose `/item-graph`; stop
discarding `parent_items`/`child_items`; give `get_item_files` a destination; make
`interactive` a constructor argument defaulting to `sys.stdin.isatty()`; add
`delete_item()`; make bokeh an optional extra.
