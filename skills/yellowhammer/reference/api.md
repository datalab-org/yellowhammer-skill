# datalab API reference

Checked against the live demo instance and `datalab-api` v0.5.3.

> This replaces the 447-line API prompt used by earlier versions of yellowhammer.
> Several of its examples had gone wrong as the API moved — `upload_file` with the
> wrong keyword and argument order, `create_data_block` missing its required
> `block_type`, `search_items` defaults excluding starting materials. Do not copy code
> from the old prompt.

## Auth

Header `DATALAB-API-KEY`, from `$DATALAB_API_KEY` in `.env` (plain `KEY=value`,
unquoted). Refer to it by variable name; never expand it into a command you write down.

One quirk that only affects the **Python client**: it probes a prefixed variable first,
so on an instance whose `identifier_prefix` is `demo`, a stale `DEMO_DATALAB_API_KEY`
silently beats `DATALAB_API_KEY`. Your own curl calls are unaffected.

## Endpoints

```sh
set -a; . ./.env; set +a
API=${DATALAB_URL%/}
D=$(curl -sS "$API" | sed -n 's/.*x_datalab_api_url" content="\([^"]*\)".*/\1/p' | head -1)
API=${D:-$API}
```

```sh
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/samples/" | jq '.samples | length'
```

| Method | Path | Notes |
|---|---|---|
| GET | `/info` | unauthenticated |
| GET | `/info/blocks` | live block registry |
| GET | `/get-current-user/` | who the key belongs to |
| GET | `/samples/` | samples and cells; key is `samples` |
| GET | `/starting-materials/`, `/equipment/` | key is `items` |
| GET | `/collections` | **no** trailing slash |
| GET | `/get-item-data/{item_id}` | envelope also carries `parent_items`/`child_items` |
| GET | `/items/{refcode}` | same, by refcode |
| GET | `/search-items?query=Q&types=a,b` | types default excludes starting materials |
| GET | `/item-graph[/{item_id}]` | the only complete relationship graph |
| GET | `/files/{immutable_id}/{name}` | raw bytes; URL-encode the name |
| POST | `/new-sample/` | create; expects **201** |
| POST | `/save-item/` | update; **merges** server-side |
| POST | `/delete-sample/` | delete; absent from the Python client |
| POST | `/update-block` | regenerate a block — **this is a write** |

Gotchas worth repeating: listing envelopes are inconsistent (`samples` vs `items`);
collection paths 308-redirect so pass `-L`; a filename with `#` truncates the URL
unless encoded.

### Write envelopes

Easy to reverse, so check before hand-rolling one:

```
create   POST /new-sample/    {"new_sample_data": {...item, "item_id":…, "type":…},
                               "generate_id_automatically": false}    -> 201
update   POST /save-item/     {"item_id": …, "data": {...}}           -> 200
delete   POST /delete-sample/ {"item_id": …}                          -> 200
```

`/save-item/` **merges**: verified by sending only `{"name": ...}` and observing
`chemform`, `description` and `synthesis_description` survive. Send only the fields you
mean to change — echoing a fetched item back replays stale `blocks_obj` and `revision`
state and invites a lost update.

## Using the Python client

Usually unnecessary — curl is enough. Reach for it for multipart upload, block creation,
and graph traversal, where it does real work:

```python
# /// script
# dependencies = ["datalab-api>=0.6", "httpx", "networkx"]
# ///
from datalab_api import DatalabClient
DatalabClient.interactive = False        # CLASS attribute, BEFORE constructing
with DatalabClient(os.environ["DATALAB_URL"], log_level="ERROR") as c:
    c.upload_file(item_id="ID", file_path="scan.xrdml")

    # 0.6+: the item graph, optionally as a networkx.DiGraph
    G = c.get_item_graph(item_id="ID", max_depth=3, as_networkx=True)
    import networkx as nx
    derived = nx.descendants(G, "ID")
```

**`datalab-api` 0.6.0 does not import on a clean install.** Its metadata requires
`httpx2`, but the source still does `import httpx`, and the `httpx2` distribution
provides a module called `httpx2`. Adding `httpx` alongside it works, which is why the
header above lists both. Check whether this is fixed before copying the workaround
forward.

Run as `uv run script.py < /dev/null`. Three traps, all verified:

1. **`interactive` is a class attribute, not an `__init__` keyword.** `_find_api_key()`
   runs at the end of `__init__` and calls `getpass()` when no key is set — that blocks
   forever in a non-interactive shell, and `getpass` reads `/dev/tty` so redirecting
   stdin does not save you.
2. **Before 0.6 it pinned `numpy<2`** via `bokeh~=2.4`, which poisoned any analysis
   environment. From 0.6 both are optional extras (`datalab-api[plotting]`), and the
   base install resolves happily alongside numpy 2 and matplotlib.
3. **`__init__` makes three network calls** before returning, so construct one client
   and reuse it.

Method caveats: `get_item()` returns `item_data` only, **discarding
`parent_items`/`child_items`**; `get_item_files()` writes into the current working
directory with no destination argument and warn-skips rather than overwriting;
`search_items()` excludes starting materials by default; `create_data_block()` requires
`block_type`; `create_item()` mutates the dict you pass it. There is no `delete_item()`
even though the endpoint exists. The bundled `datalab` CLI is an interactive REPL with
an animated intro and cannot be scripted.

See `docs/upstream.md` for which of these are worth fixing upstream.
