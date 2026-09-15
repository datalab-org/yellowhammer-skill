# Recipes

Runnable versions of several of these live in `examples/`, one task per file,
each with a `# TASK:` line. List them before writing your own:

```sh
grep -h '^# TASK:' examples/*.sh
```

They take `$API`, `$DATALAB_API_KEY` and their own parameters, so they work
against any instance. They are executed by the repository's test suite against a
mock server, so unlike a pasted snippet they cannot quietly rot.


Worked solutions. All of them assume the preflight from SKILL.md has run:

```sh
set -a; . ./.env; set +a
API=${DATALAB_URL%/}
D=$(curl -sS "$API" | sed -n 's/.*x_datalab_api_url" content="\([^"]*\)".*/\1/p' | head -1)
API=${D:-$API}
```

`$DATALAB_API_KEY` is referred to by name, never expanded into a command you write
down — that keeps it out of the transcript.

## Plot the data for everything made from a starting material

The canonical yellowhammer task, start to finish. On the demo instance barcode
a starting material typically leads to one or more samples, and to cells built from those.

```sh
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/item-graph"            -o graph.json
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/starting-materials/"   -o sm.json

ID=$(jq -r --arg bc "$BARCODE" '.items[] | select(.barcode==$bc).item_id' sm.json)

# Descend two levels. Edges are parent -> child; block nodes are filtered by
# only following ids that appear as items.
KIDS=$(jq -r --arg r "$ID" '
  [.edges[].data] as $e
  | [$e[] | select(.source==$r).target] as $a
  | ($a + [$e[] | select([.source] | inside($a)).target]) | unique - [$r] | .[]' graph.json)

# Locate the XRD files on each descendant.
for k in $KIDS; do
  curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/get-item-data/$k" \
    | jq -r --arg k "$k" '.item_data.files[]?
        | select(.name | endswith(".dat"))
        | "\($k)\t\(.immutable_id)\t\(.name)"'
done > files.tsv

while IFS=$'\t' read -r item fid name; do
  mkdir -p "data/$item"
  curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/files/$fid/$name" -o "data/$item/$name"
done < files.tsv
```

That is the whole retrieval: **about a dozen HTTP requests**, and the only thing
that reaches your context is `files.tsv`. Then plot it with the snippet in SKILL.md.

Two things to notice: filtering on extension before fetching avoids pulling a large
photograph attached to the same sample, and the traversal used `/item-graph` rather than
the items' own `parent_items` (see `data-model.md` for why that matters).

For a stricter file filter, intersect with what an `xrd` block actually accepts:

```sh
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/info/blocks" \
  | jq -r '.data[] | select(.id=="xrd") | .attributes.accepted_file_extensions[]'
```

## What has someone been working on lately?

```sh
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/samples/" \
  | jq -c '.samples[]
      | select(any(.creators[]?; .display_name | test("Bocarsly"; "i")))
      | {item_id, name, type, date, nblocks}' \
  | sort -t'"' -k12 | tail -20
```

The listing endpoints already carry `creators`, `date`, `nblocks`, `nfiles` and
`blocks`, so broad survey questions need no per-item fetches at all.

## Which items have a given block type?

```sh
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/samples/" \
  | jq -c '.samples[] | select(any(.blocks[]?; .blocktype=="cycle")) | {item_id, name}'
```

## Free-text search

```sh
# Server-side. Note starting_materials must be requested explicitly -- the
# server's default types are samples and cells only.
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/search-items?query=sodium&types=samples,cells,starting_materials" \
  | jq -c '.items[] | {item_id, name, type}'
```

Descriptions are not in the listings, so searching inside them means fetching items.
Do that to files and `rg` them rather than pulling them into context:

```sh
mkdir -p items
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/samples/" | jq -r '.samples[].item_id' | while read -r id; do
  curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/get-item-data/$id" -o "items/$id.json"
done
rg -l 'sol-gel' items/
```

Say so before running that — it is one request per item.

## Read one item without drowning in it

```sh
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/get-item-data/$ID" | jq -f assets/compact.jq
```

Add `| jq '{item_id, name, chemform, blocks: [.blocks[].blocktype], files}'` to go
further when you only need the shape.

## Judging many items at once

Fetch to disk, then fan out to subagents over slices — never read 60 items into one
context:

```sh
for id in $(cat ids.txt); do
  curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/get-item-data/$id" | jq -f assets/compact.jq
done > batch.jsonl
```

## Working on a large instance

Everything above is written to scale, and it matters. Measured on a real
deployment holding ~1,900 samples:

| request | size | note |
|---|---|---|
| `/samples/` (full listing) | ~970 kB | never print it; filter with `jq` |
| the same, projected to summary fields | ~260 kB | still far too large to read |
| `/item-graph` (global) | **~1.4 MB** | ~4,400 nodes. Do not fetch this. |
| `/item-graph/ITEM_ID` | 132 bytes | same question, scoped |
| `/item-graph/ITEM_ID?max_depth=4` | varies | a hub item reached ~850 kB |

Two rules follow:

**Scope the graph to the item.** `/item-graph/ITEM_ID?max_depth=N` answers
"what came from this?" without downloading the instance. The global graph is
only reasonable on a small or demo deployment, and `max_depth` is honoured from
datalab 0.7.6.

**Always redirect listings to a file and filter them there.** `curl ... -o
samples.json` then `jq`, rather than piping into your own context. Pipe to a
terminal only when the filter is already narrow — a count, a `select` over one
creator, the top twenty by date.

A leaf item's graph is bytes; a well-connected one is hundreds of kilobytes.
Check the size before reading:

```sh
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" \
     "$API/item-graph/$ID?max_depth=3" -o graph.json
wc -c graph.json          # decide whether to read it or jq it
```
