#!/usr/bin/env bash
# TASK: Find everything made from a starting material (by barcode) and download
#       only the data files a given block type can parse.
# NEEDS: $API and $DATALAB_API_KEY set; $BARCODE; optionally $EXT (default .dat)
# NOTE: This file is executed by tests/test_examples.py against a mock server,
#       so it cannot silently rot the way a pasted snippet can.
set -euo pipefail
: "${API:?set API to your datalab API URL}" "${DATALAB_API_KEY:?}" "${BARCODE:?}"
EXT=${EXT:-.dat}
AUTH="DATALAB-API-KEY: $DATALAB_API_KEY"
OUT=${OUT:-./data}

# 1. Resolve the barcode to an item_id. Listings carry barcode, so this is one call.
ID=$(curl -sS -H "$AUTH" "$API/starting-materials/" \
     | jq -r --arg bc "$BARCODE" '.items[] | select(.barcode==$bc) | .item_id')
[ -n "$ID" ] || { echo "no starting material with barcode $BARCODE" >&2; exit 1; }

# 2. Descend the item graph. Two things matter here.
#    - Use /item-graph, NOT the item's own parent_items, which reflects only
#      synthesis-constituent links and silently misses is_part_of edges.
#    - Scope it to the item. The GLOBAL graph is 1.4 MB on a ~1900-sample
#      instance; the same query scoped to one item was 132 bytes. Always write
#      it to a file and filter, never print it.
DEPTH=${DEPTH:-3}
curl -sS -H "$AUTH" "$API/item-graph/$ID?max_depth=$DEPTH" -o graph.json
KIDS=$(jq -r --arg r "$ID" '
  [.nodes[].data | select(.type != "blocks") | .id] as $items
  | [.edges[].data] as $e
  | [$e[] | select(.source==$r).target] as $a
  | ($a + [$e[] | select([.source] | inside($a)).target])
  | unique - [$r] | map(select(. as $x | $items | index($x))) | .[]' graph.json)

# 3. Select matching attachments, then fetch only those.
: > files.tsv
for k in $KIDS; do
  curl -sS -H "$AUTH" "$API/get-item-data/$k" \
    | jq -r --arg k "$k" --arg ext "$EXT" '.item_data.files[]?
        | select(.name | endswith($ext))
        | "\($k)\t\(.immutable_id)\t\(.name)"' >> files.tsv
done
while IFS=$'\t' read -r item fid name; do
  mkdir -p "$OUT/$item"
  curl -sS -H "$AUTH" "$API/files/$fid/$name" -o "$OUT/$item/$name"
done < files.tsv

echo "root=$ID"
echo "derived=$(echo $KIDS | tr '\n' ' ')"
echo "downloaded=$(find "$OUT" -type f | wc -l | tr -d ' ')"
