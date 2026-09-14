---
name: yellowhammer
description: "Work with a datalab electronic lab notebook instance through its API: search and cross-reference samples, cells, starting materials and collections; pull item metadata and attached raw data files; analyse and plot experimental data such as XRD, echem, NMR and UV-Vis; and, only with explicit user confirmation, create or update items, upload files and add data blocks. Use whenever the user mentions datalab, an ELN sample, cell, starting material, refcode or barcode, a DATALAB_API_KEY, a datalab-org.io URL, or asks to record a lab-notebook entry or photograph into their ELN."
license: MIT
---

# yellowhammer

*datalab* is an electronic lab notebook for experimental materials chemistry. It stores
**items** (samples, cells, starting materials, equipment), each carrying **blocks** that
render attached instrument data, and **relationships** linking items to what they were
made from.

This skill gives you read access to a datalab instance, local analysis and plotting of
its raw data, and guarded write access.

**Every path below is relative to this file's directory.** Do not rewrite them as
absolute paths; the install location differs per agent.

## Preflight

Always run this first. It resolves the instance, proves the key works, and turns every
common misconfiguration into a named error:

```
scripts/dl whoami
```

| Exit | Meaning | Fix |
|---|---|---|
| 0 | fine | proceed |
| 2 | no API key | the message names the exact file to create; see `reference/troubleshooting.md` |
| 4 | key rejected | wrong key, or the item belongs to another user |
| 5 | cannot reach the instance | network, or a sandbox with networking disabled |

The instance comes from `DATALAB_URL`, else a `.env` file, else the demo deployment.
**Never guess an instance URL**, and never write to one the user has not named.

## Two ways to call datalab

1. **`scripts/dl SUBCOMMAND`** — preferred. Handles compaction, caching, and the
   request budget for you.
2. **Direct Python**, for analysis or API surface `dl` does not wrap:
   ```
   uv run --with datalab-api python your_script.py < /dev/null
   ```
   Save it to a file first rather than using a long heredoc, so it is reviewable and
   re-runnable. Two things will bite you: `DatalabClient.interactive` is a **class**
   attribute that must be set to `False` *before* constructing the client, or a missing
   key blocks forever on a password prompt; and `datalab-api` pins `numpy<2`, so never
   put it in the same environment as your plotting code. See `reference/api.md`.

## The working loop

**Survey → narrow → fetch detail → analyse.**

```
scripts/dl sync                    # 6 requests, whole-instance index + graph
scripts/dl find --barcode AN000811 # searches the local index; no network when warm
scripts/dl graph ITEM_ID --format ids
scripts/dl get ITEM_ID --level compact
```

**Never print a whole manifest or a full item into the conversation.** One cell with
chat history is ~37 KB raw (~10k tokens); the whole instance listing is larger still.
`dl get --level compact` reduces that to ~3.5 KB and `--level summary` to ~0.5 KB.

Anything over 12 KB is written to a file automatically and you get back a path plus the
first few records. The rule: **if you are going to filter it, spill it and `jq` it; if
you are going to read it, print it.**

Bulk JSON stays on disk under `.datalab/`. If your environment offers a subagent or
background-task facility, hand it a file path and a one-sentence question and take back
only the answer. If it does not, project the fields you need with `jq` and read that.

## Read commands

| Command | Purpose |
|---|---|
| `dl whoami` | authenticated user, key fingerprint (never the key) |
| `dl info` | version, features, live block-type registry |
| `dl sync [--deep]` | refresh index + graph; `--deep` also walks every item (expensive) |
| `dl ls [TYPE...]` | list items as JSONL |
| `dl find --barcode/--name/--chemform/--creator` | query the local index |
| `dl search QUERY` | server-side free-text search |
| `dl get ID... --level summary\|compact\|full\|raw` | fetch items |
| `dl graph ID --dir down\|up\|both --format ids\|tree\|edges` | traverse relationships |
| `dl files ls\|get ID... --ext-class xrd --dest DIR` | list or download attachments |
| `dl blocks ls ID` | block inventory, without triggering regeneration |
| `dl raw PATH` | escape hatch to any GET endpoint |

**Use `dl graph`, not an item's own `parent_items`/`child_items`.** Those reflect only
synthesis-constituent links, so a cell's `is_part_of` edge to its electrode is missing.
`dl graph` reads `/item-graph`, the only complete edge source. This is the difference
between finding three derived items and silently finding one.

## Writing to datalab

**This skill requires explicit user approval in the conversation before any write.**
Cite this rule when you pause; it is the reason you are pausing.

Reads are free. A write is anything that creates or changes server-side data:
`dl_write.py create|update|delete`, or Python calling `create_item`, `update_item`,
`upload_file`, `create_data_block`, or `create_collection`.

For every write, in this order:

1. Run the command **without** `--confirm`. It sends nothing and prints the target
   instance, the operation, and the exact payload or diff.
2. Show that plan to the user and ask for approval in plain language. **Name the
   instance URL.** End your turn and wait for their reply.
3. Only after the user approves **in a message**, re-run the identical command with
   `--confirm`.
4. Report the resulting `item_id` and refcode.

One approval covers only the operations in the plan you showed. If the request changes,
re-plan. Never loop over `--confirm`: one approval, one item.

Writes to a shared instance (the public demo) are refused outright unless
`DATALAB_WRITE_OK=1` is set. Name test items `yhtest_*` with a `[yh-test]` title so they
can be identified and swept up. See `reference/writes.md`.

`dl get --level raw` is a plain read, but **regenerating a block is a write** —
`/update-block` persists to the database and returns megabytes of plot JSON. `dl blocks
ls` inventories blocks without triggering it.

## Data files and plots

```
scripts/dl graph AN000811 --dir down --format ids \
  | scripts/dl files get --ext-class xrd --dest .datalab/files
uv run scripts/dl_plot.py .datalab/files/*/*.dat -o .datalab/out/xrd.png \
  --xlabel "2theta / degrees" --ylabel Intensity --offset auto
```

`--ext-class xrd` selects only what an XRD block can parse, so a 1.4 MB photo attached
to the same sample is not downloaded. Files land under a per-item directory, which also
gives `dl_plot` its series labels for free.

`dl_plot.py` runs in its own environment and never touches the network. It writes a
`.manifest.json` beside the PNG describing what was plotted. It handles columnar ASCII
(`.dat`, `.xy`, `.xye`, `.csv`). **Binary instrument formats (`.xrdml`, `.brml`,
`.rasx`) cannot be parsed locally** — use datalab's own parser via a block instead, and
remember that is a guarded write. See `reference/blocks.md`.

Never call `plt.show()`. Save to a file and tell the user the path.

## Creating items from a lab-notebook photo

The image is already available to you — read it directly. Extract: name, chemical
formula, date, synthesis description, and any starting materials mentioned. Look up
those starting materials with `dl find` so the new item can reference real ids rather
than free text.

**Anything not legible in the image must be asked about, not invented.** Then follow the
write ritual above. See `reference/ingest.md`.

## Reference files

| File | Read it when |
|---|---|
| `reference/api.md` | writing direct Python, or you need an endpoint `dl` does not wrap |
| `reference/data-model.md` | you need item/block/relationship structure or identifier semantics |
| `reference/blocks.md` | choosing a block type, or mapping a file extension to a parser |
| `reference/writes.md` | constructing a create/update payload |
| `reference/recipes.md` | worked solutions to common multi-step questions |
| `reference/ingest.md` | transcribing a lab-notebook page into an item |
| `reference/troubleshooting.md` | any non-zero exit code |
