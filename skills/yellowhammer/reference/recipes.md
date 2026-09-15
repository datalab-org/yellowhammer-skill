# Recipes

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

Two things to notice. Selecting on `.dat` avoided downloading the 1.4 MB `slurry.jpg`
attached to the same sample — filter before you fetch. And `/item-graph` was the
traversal source; the items' own `parent_items` would have found the cells but not the
electrode.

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
