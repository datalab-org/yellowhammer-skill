# Writing to datalab

Read the write contract in `SKILL.md` first. Nothing here overrides it: preview, show
the user, wait for their reply, then send.

## The ritual

```sh
python3 scripts/dl_plan.py update ITEM_ID --data @patch.json   # read-only preview
# show the output verbatim, name the instance, wait for approval, then run the
# curl command the preview printed.
```

`dl_plan.py` cannot write. It only GETs. The gate is the human approving the printed
`curl ... -X POST`, through the harness's own permission prompt.

## What actually enforces this

Very little, and it is worth being precise:

| Control | Strength |
|---|---|
| Human keeps `DATALAB_API_KEY` out of the environment until a write is wanted | real capability separation |
| Harness approval prompt on the POST command | real, if Bash is not broadly allowlisted |
| The instruction in SKILL.md | cooperative only |

datalab API keys carry the issuing user's **full permissions**; there is no read-only
key, and a per-item GET-only share token is not a substitute. So no permission rule can
express "reads yes, writes no" for a shell-issued REST call. This was measured: a deny
list matching `curl` failed to prevent a write, while denying the interpreters outright
blocked reads as well.

Do not install a script that performs writes in order to "guard" them. Such a script is
itself a write-capable binary that a deny rule aimed at `curl` will miss — which is
exactly how the measured bypass happened.

## Envelopes

```
create   POST /new-sample/    {"new_sample_data": {...item, "item_id":…, "type":…},
                               "generate_id_automatically": false}    -> 201
update   POST /save-item/     {"item_id": …, "data": {...}}           -> 200
delete   POST /delete-sample/ {"item_id": …}                          -> 200
```

`/save-item/` **merges** server-side — verified by sending only `{"name": ...}` and
watching `chemform`, `description` and `synthesis_description` survive. Send only the
fields you mean to change. Echoing a whole fetched item back replays stale `blocks_obj`
and `revision` state and invites a lost update, and makes the bytes sent differ from the
diff the user approved.

`/new-sample/` will overwrite silently if the id exists. `dl_plan.py` checks and warns;
if you hand-roll a create, check first.

## Payload shape

Only `item_id` and `type` are structurally required. A useful sample:

```json
{
  "name": "[yh-test] NaCoO2 pellet, 900C 12h",
  "chemform": "NaCoO2",
  "date": "2026-09-14",
  "description": "Transcribed from lab notebook p.44.",
  "synthesis_description": "Ground in agate mortar, pelletised, 900 C 12 h in air.",
  "synthesis_constituents": [
    {"item": {"item_id": "AN000301"}, "quantity": 1.06, "unit": "g"},
    {"item": {"item_id": "AA000065"}, "quantity": 2.41, "unit": "g"}
  ]
}
```

Constituents want **real `item_id`s**, not free text, so the new item joins the
relationship graph. Look them up first. `quantity` and `unit` are separate on write,
even though `compact.jq` folds them together on read.

Naming a collection that does not exist creates it as a side effect. Say so in the plan.

## Creating an item from a lab-notebook page

### 1. Read the image

The image is already available to you. Do not shell out to an OCR tool.

### 2. Extract, and mark what you are unsure of

| Field | Notes |
|---|---|
| `name` | a descriptive title; include the key condition if legible ("900C 12h") |
| `chemform` | target composition, not the reagents |
| `date` | the date **on the page**. Only fall back to today if none is written, and say so. |
| `synthesis_description` | the procedure, transcribed rather than paraphrased |
| `synthesis_constituents` | reagents with quantity and unit |
| `description` | note the provenance, e.g. "Transcribed from lab notebook p.44." |

**Anything not legible must be asked about, not invented.** Handwritten chemical
formulae and quantities are exactly where a confident guess does real damage — a wrong
`chemform` or a transposed mass silently corrupts the record. Ambiguous digits,
unclear units, and unreadable reagent names are all worth one question.

### 3. Resolve reagents to real items

```sh
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/search-items?query=Na2CO3&types=starting_materials" \
  | jq -c '.items[] | {item_id, name, chemform, barcode}'
```

Or search the full starting-materials listing locally, which is one request and lets
you match on formula as well as name:

```sh
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/starting-materials/" \
  | jq -c '.items[] | select(.chemform // "" | test("Co3O4"; "i")) | {item_id, name, chemform}'
```

Use the returned `item_id`s in `synthesis_constituents` so the new sample joins the
relationship graph and shows up in `/item-graph`. Free-text reagent names do not link.
If a reagent genuinely is not in the instance, say so rather than inventing an id.

### 4. Choose an item_id

Short, meaningful, unique — `jb_NaCoO2_01`, not `sample1`. For test or demo runs use
the `yhtest_` prefix (see `writes.md`). If the id collides, `create` refuses; pick
another rather than switching to `update`, which would overwrite someone's item.

### 5. Follow the write ritual

Build the payload as a file, dry-run it, show the plan, wait for approval, then
`--confirm`. Follow the ritual above.

### 6. Attach the photo

The notebook image itself is worth keeping as provenance. Upload it to the created
item — that is a further write and needs its own approval. `dl` does not wrap
multipart upload; use `upload_file(item_id, file_path)` through the Python escape
hatch in `api.md`.

## Uploads and blocks

Not previewed by `dl_plan.py`; get the same approval before running either.

File upload is multipart and is the one place the Python client earns its keep:

```python
from datalab_api import DatalabClient
DatalabClient.interactive = False
with DatalabClient(URL, log_level="ERROR") as c:
    c.upload_file(item_id="ID", file_path="scan.xrdml")     # note the argument names
    c.create_data_block(item_id="ID", block_type="xrd", file_ids=[...])  # block_type required
```

## Test items

Name them `yhtest_<date>_<suffix>` with a `[yh-test]` title and a description saying they
are automated test data, so they are identifiable on a shared instance.

To clean up, list first and show the list:

```sh
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/samples/" \
  | jq -r '.samples[] | select(.item_id | startswith("yhtest_")) | .item_id'
```

Get approval for that list, then delete them **one at a time**. Do not pipe it into
`xargs`: a single approval would then cover an unbounded number of deletions, and if the
filter is wider than you expected the blast radius is the whole instance.
