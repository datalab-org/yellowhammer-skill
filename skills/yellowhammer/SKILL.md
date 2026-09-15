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

**Write the code yourself.** datalab is a plain JSON REST API; the work is curl, `jq`,
and a few lines of Python. This skill is mostly knowledge — the endpoint shapes, the
traps, and the handful of facts that are expensive to rediscover. There is exactly one
script, `dl_plan.py`, which previews a write so the user's approval is informed. It is
read-only and cannot mutate anything.

**Every path below is relative to this file's directory.**

## Preflight

Credentials come from `.env` in the working directory, or the environment. The format is
plain `KEY=value`, **unquoted**:

```
DATALAB_URL=https://your-datalab-api.example.org
DATALAB_API_KEY=your_key_here
```

Load and check in one go:

```sh
set -a; . ./.env; set +a
API=${DATALAB_URL%/}
# A datalab UI advertises its API in a meta tag; the API host does not. This
# resolves either form and is a no-op when the URL is already correct.
D=$(curl -sS "$API" | sed -n 's/.*x_datalab_api_url" content="\([^"]*\)".*/\1/p' | head -1)
API=${D:-$API}
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/get-current-user/" | jq -e .display_name
```

Export `API` and reuse it. Referring to `$DATALAB_API_KEY` by name keeps the key out of
your transcript — **never expand it, echo it, or paste it into the conversation.**

**If `DATALAB_URL` is not set, ask the user which instance to use.** Never ask for the
API key in the conversation; a key typed into a chat is in the transcript and the session
log permanently. Ask them to add it to `.env` instead.

What the failures look like:

| Symptom | Cause |
|---|---|
| `jq` says "Cannot iterate over null", body is HTML | `DATALAB_URL` is the UI host and the meta-tag detection above was skipped |
| 401 with a key you believe is right | the value is quoted in `.env`, so the quotes travel with it |
| variable empty after sourcing | quotes, spaces around `=`, or the wrong name |
| hangs forever | the Python client prompting for a key — see `reference/api.md` |

If you cannot reach the instance at all, you may be in a sandbox with networking
disabled — see `reference/troubleshooting.md`.

## Reading

Plain GETs. `-L` matters: collection paths 308-redirect, and Python 3.10's `urllib`
will not follow that.

| Path | Notes |
|---|---|
| `/info` | unauthenticated; `identifier_prefix`, versions, features |
| `/info/blocks` | live block-type registry — **fetch it, never hardcode it** |
| `/samples/` | samples **and** cells; envelope key is `samples`, not `items` |
| `/starting-materials/`, `/equipment/` | envelope key is `items` |
| `/collections` | no trailing slash, unlike the others |
| `/get-item-data/{item_id}` | one item |
| `/search-items?query=Q&types=a,b` | **types defaults exclude starting materials** |
| `/item-graph` | **the only complete relationship graph** |
| `/files/{immutable_id}/{name}` | raw bytes; URL-encode the name |

**Use `/item-graph` for relationships**, scoped to the item
(`/item-graph/ITEM_ID?max_depth=N`) — the global graph is ~1.4 MB on a 1,900-sample
instance. An item's own `parent_items`/`child_items`
reflect only synthesis-constituent links, so a cell's `is_part_of` edge to its electrode
is missing. For deep or repeated traversals the Python client wraps this as
`get_item_graph(item_id, max_depth=N, as_networkx=True)`, which hands you a
`networkx.DiGraph` — see `reference/api.md`. A cell can report empty `parent_items` while the graph still carries the
edge from the electrode it was built from — the difference between finding every derived
item and finding only some. Node types include `blocks`; filter those out before traversing.

Items are fat. Pipe them through the compaction filter before reading one:

```
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/get-item-data/$ID" | jq -f assets/compact.jq
```

That is typically a 10–15x reduction. **Never print a whole item or a full listing into
the conversation** — a cell with chat history is ~37 kB raw. Write bulk JSON to a file
and narrow it with `jq`/`rg`; if you are going to filter it, spill it, and if you are
going to read it, compact it first.

If your environment offers a subagent facility, hand it a file path and a
one-sentence question and take back only the answer.

## Analysis and plots

Write them inline, tailored to the question. Do not build a general-purpose plotter.

```python
import glob, matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt, numpy as np
fig, ax = plt.subplots(figsize=(9, 5.5), dpi=140)
for i, f in enumerate(sorted(glob.glob("data/*/*.dat"))):
    d = np.loadtxt(f)                      # XRD .dat is 2theta, intensity, sigma
    ax.plot(d[:, 0], d[:, 1] + i * 2e5, lw=0.8, label=f.split("/")[1])
ax.set(xlabel="2theta / degrees", ylabel="Intensity (offset)")
ax.legend(frameon=False); fig.tight_layout(); fig.savefig("xrd.png")
```

Run it with `uv run --with matplotlib --with numpy python plot.py`. Since
`datalab-api` 0.6 its numpy and bokeh dependencies are optional extras, so you may put
the client in the same environment if you want it. Never call `plt.show()`; save and
report the path.

Columnar ASCII (`.dat`, `.xy`, `.xye`, `.csv`) you can parse directly. Binary formats
(`.xrdml`, `.brml`, `.rasx`, `.mpr`) you cannot — those need datalab's own parser via a
block, which is a write. See `reference/blocks.md`.

## Writing to datalab

**Never construct and send a write in one step.** Preview it, show the user, wait for
their reply, then send it.

```
python3 scripts/dl_plan.py create ITEM_ID --data @item.json
python3 scripts/dl_plan.py update ITEM_ID --data @patch.json
python3 scripts/dl_plan.py delete ITEM_ID
```

`dl_plan.py` is **read-only** — it cannot write. It fetches the current item, shows
exactly what would change, flags a shared instance and a non-test delete, and prints the
curl command to run. Show that output to the user verbatim, **name the instance URL**,
and end your turn. Only after they approve in a message, run the printed command.

The preview matters because it is a *tool result* rather than your own account of what
you are about to send. Do not paraphrase it.

**Be honest about what enforces this.** Nothing in this skill can stop a write; the
agent holds a full-permission key and a shell. The real controls are, in order:

1. the human keeping `DATALAB_API_KEY` out of the environment except when a write is
   intended — the only true capability separation available today
2. the harness's own approval prompt on the `curl ... -X POST` command
3. this instruction

datalab has no read-only API keys — a key carries the issuing user's full permissions —
so a permission rule cannot express "reads yes, writes no". Measured: a deny list
matching `curl` did not prevent a write, because the request can be issued another way.
Treat the ritual above as something you follow, not something that is imposed on you.

Uploading a file and creating a block are also writes, and are not previewed by
`dl_plan.py` — see `reference/writes.md` for their payloads and get the same approval.

Note `POST /update-block` **persists to the database**, so regenerating a block is a
write even though it feels like a read.

## Reference

| File | Read it when |
|---|---|
| `reference/api.md` | endpoint details, worked curl, the Python client's traps |
| `reference/data-model.md` | item/block/relationship structure, identifier semantics |
| `reference/blocks.md` | choosing a block type or mapping an extension to a parser |
| `reference/writes.md` | create/update/upload/block payloads, and lab-notebook ingest |
| `reference/recipes.md` | worked multi-step solutions, and working at scale |
| `examples/*.sh` | runnable versions; `grep -h '^# TASK:' examples/*.sh` to list them |
| `reference/troubleshooting.md` | anything failing |
| `assets/compact.jq` | the item-compaction filter |
