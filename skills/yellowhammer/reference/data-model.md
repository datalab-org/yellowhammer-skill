# datalab data model

## Items

Everything is an **item** with a `type`: `samples`, `cells`, `starting_materials`,
`equipment`. Cells are served by the `/samples/` endpoint — they are samples with an
extra schema for electrodes and electrolyte.

### Three identifiers, and which to use

| Identifier | Example | Use |
|---|---|---|
| `item_id` | `NMC811_e1` | human-chosen, unique per instance. **Use this** for every `dl` command. |
| `refcode` | `demo:BFAATU` | server-assigned, prefixed by instance. Stable and quotable; `GET /items/{refcode}` accepts it. |
| `immutable_id` | `65d6f3aa91cd...` | internal MongoDB id. You need it for files: `GET /files/{immutable_id}/{name}`. |

Compaction keeps all three where they are actionable. Files in particular keep their
`file_id`, because a filename alone cannot be downloaded.

### Common fields

`name`, `chemform`, `date`, `description`, `creators`, `collections`, `relationships`,
`files`, `blocks_obj`, `last_modified`. Starting materials add `barcode`, `supplier`,
`location`, `chemical_purity`, `molar_mass`, `CAS`, `GHS_codes`. Samples add
`synthesis_constituents` and `synthesis_description`; cells add `positive_electrode`,
`negative_electrode`, `electrolyte`, `cell_format`.

Constituent entries carry a `quantity` and a separate `unit`. Compaction folds them
into one string (`"1.06 g"`), which removes a key and removes any chance of the unit
being dropped silently.

## Blocks

`blocks_obj` maps `block_id` to a block. Each has a `blocktype` (see `blocks.md`) and
usually references attached files by `file_id` or `file_ids` — **both spellings occur**,
because some block types accept multiple files.

Blocks also carry generated output: `bokeh_plot_data` and `b64_encoded_image`. These
are enormous and are stripped at every compaction level, including `--level full`.
There is no case where they belong in a context window.

`chat` blocks hold conversation history with datalab's own built-in assistant. They are
replaced by a census stub (`{"blocktype":"chat","n_messages":N,"omitted":...}`) rather
than dropped, so you can still tell they exist.

## Relationships — read this before traversing

An item exposes relationships three ways, and **they do not agree**:

- `relationships` — typed links on the item, including `is_part_of`
- `parent_items` / `child_items` — returned alongside `item_data` by the API, but
  reflecting only `synthesis_constituents`-derived edges
- `/item-graph` — the full node/edge graph

Verified on the demo instance: `NMC811_e1_c2` reports **empty** `parent_items`, yet the
graph contains `NMC811_e1 -> NMC811_e1_c2`. A traversal built on `parent_items` finds
one item where three exist.

**Always use `dl graph`,** which reads `/item-graph` and filters out block nodes (30 of
49 nodes on the demo instance are blocks). Note that `DatalabClient.get_item()` discards
`parent_items`/`child_items` entirely, so direct Python is worse still here.

## Collections and groups

Collections group items; `collections` on an item is a list of collection references.
Groups control sharing. Creating an item with a collection that does not exist will
create the collection as a side effect — worth stating in a write plan.
