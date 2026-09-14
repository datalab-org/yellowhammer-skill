# Creating an item from a lab-notebook page

The original yellowhammer demo: photograph a notebook page, get a datalab sample.

## 1. Read the image

The image is already available to you. Do not shell out to an OCR tool.

## 2. Extract, and mark what you are unsure of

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

## 3. Resolve reagents to real items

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

## 4. Choose an item_id

Short, meaningful, unique — `jb_NaCoO2_01`, not `sample1`. For test or demo runs use
the `yhtest_` prefix (see `writes.md`). If the id collides, `create` refuses; pick
another rather than switching to `update`, which would overwrite someone's item.

## 5. Follow the write ritual

Build the payload as a file, dry-run it, show the plan, wait for approval, then
`--confirm`. See `writes.md`.

## 6. Attach the photo

The notebook image itself is worth keeping as provenance. Upload it to the created
item — that is a further write and needs its own approval. `dl` does not wrap
multipart upload; use `upload_file(item_id, file_path)` through the Python escape
hatch in `api.md`.
