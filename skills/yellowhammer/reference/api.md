# datalab API reference

Checked against the live demo instance and `datalab-api` v0.5.3.

> This replaces the 447-line API prompt used by earlier versions of yellowhammer.
> Several of its examples had gone wrong as the API moved — `upload_file` with the
> wrong keyword and argument order, `create_data_block` missing its required
> `block_type`, `search_items` defaults excluding starting materials. Do not copy code
> from the old prompt.

## Auth

Header `DATALAB-API-KEY`. Get it via `scripts/dl_env.py --curl-config`, which writes a
0600 curl config so the key stays out of argv and your transcript.

Resolution order is **prefixed variable first**: on an instance whose
`identifier_prefix` is `demo`, `DEMO_DATALAB_API_KEY` beats `DATALAB_API_KEY`.

## Endpoints

```sh
CFG=$(python3 scripts/dl_env.py --curl-config); API=$(python3 scripts/dl_env.py --url)
curl --config "$CFG" "$API/samples/" | jq '.samples | length'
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

Usually unnecessary — curl is enough. Reach for it for multipart upload and block
creation, where its logic is non-trivial:

```python
# /// script
# dependencies = ["datalab-api==0.5.3"]
# ///
from datalab_api import DatalabClient
DatalabClient.interactive = False        # CLASS attribute, BEFORE constructing
with DatalabClient("https://demo-api.datalab-org.io", log_level="ERROR") as c:
    c.upload_file(item_id="ID", file_path="scan.xrdml")
```

Run as `uv run script.py < /dev/null`. Three traps, all verified:

1. **`interactive` is a class attribute, not an `__init__` keyword.** `_find_api_key()`
   runs at the end of `__init__` and calls `getpass()` when no key is set — that blocks
   forever in a non-interactive shell, and `getpass` reads `/dev/tty` so redirecting
   stdin does not save you.
2. **It pins `numpy<2`** via `bokeh~=2.4`. Never install it alongside your analysis
   environment.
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
