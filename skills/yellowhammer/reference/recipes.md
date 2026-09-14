# Recipes

Worked solutions. Each is a real command sequence, with the measured cost.

## Plot the data for everything made from a starting material

The canonical yellowhammer task. On the demo instance, barcode `AN000811` (NMC-811)
leads to one electrode sample and two coin cells.

```
scripts/dl sync
scripts/dl find --barcode AN000811                      # -> AN000811
scripts/dl graph AN000811 --dir down --depth 3 --format tree
```
```
AN000811  starting_materials  NMC-811
`- NMC811_e1  samples  NMC-811 electrode films
   |- NMC811_e1_c2  cells  NMC811 coin cell
   `- NMC811_e1_c3  cells  NMC811 coin cell
```
```
scripts/dl graph AN000811 --dir down --depth 3 --types samples cells --format ids \
  | scripts/dl files get --ext-class xrd --dest .datalab/files
uv run scripts/dl_plot.py .datalab/files/*/*.dat -o .datalab/out/xrd.png \
  --title "XRD from AN000811" --xlabel "2theta / degrees" --ylabel Intensity \
  --offset auto --xlim 2 20
```

**Cost: 12 HTTP requests cold, 0 for the traversal when warm; under 300 bytes of
stdout.** The naive approach — list every sample, `get_item` each at full detail, and
`load_blocks=True` to get the plots — is hundreds of kilobytes and does not fit in a
context window.

Note what did *not* happen: the 1.4 MB `slurry.jpg` attached to `NMC811_e1` was never
downloaded, because `--ext-class xrd` selected only files an XRD block can parse.

## What has someone been working on lately?

```
scripts/dl sync
jq -c 'select(.creators[]? | test("Bocarsly";"i"))
       | {item_id, name, type, date, blocktypes}' \
   .datalab/*/index.jsonl | sort -t'"' -k16 | tail -20
```

Zero API calls once synced. This is what previously required a cached manifest, a
full-text index, and a summarisation sub-agent.

## Which items have a given block type?

```
jq -c 'select(.blocktypes[]? == "cycle") | {item_id, name}' .datalab/*/index.jsonl
```

## Find items by chemistry

```
scripts/dl find --chemform 'Na.*O2'          # regex, local index
scripts/dl search "sodium layered oxide"     # server-side free text
```

`find` is instant and offline but only sees indexed fields. `search` reaches
descriptions but costs a request — and remember its server-side default omits starting
materials, which is why `dl search` passes them explicitly.

## Free-text search inside descriptions

The listing endpoints do not carry descriptions, so this needs a deep sync first:

```
scripts/dl sync --deep                        # one request per item; say so before running it
rg -l 'sol-gel' .datalab/*/items/
```

## Judging many items at once

For "which of these 60 used a sol-gel route", do not read 60 items into the
conversation. Fetch them to disk, then fan out:

```
scripts/dl ls samples | jq -r .item_id | head -60 \
  | xargs scripts/dl get --level compact -o .datalab/out/batch.jsonl
```

Then hand slices of that file to subagents if your environment has them, and take back
only their verdicts.

## Compare an item before and after a change

```
scripts/dl get ITEM_ID --level raw -o before.json
# ... make the change through the write ritual ...
scripts/dl get ITEM_ID --level raw --no-cache -o after.json
diff <(jq -S . before.json) <(jq -S . after.json)
```
