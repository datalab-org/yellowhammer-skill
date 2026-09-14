# What replaced what

The thesis of this repository, component by component. The left column is the
pydantic-AI agent in
[`yue-here/yellowhammer@refactor/langchain-to-pydantic`](https://github.com/yue-here/yellowhammer/tree/refactor/langchain-to-pydantic).

| Old component | Replaced by |
|---|---|
| `item_manifest` cached in `Deps` | `.datalab/<host>/index.jsonl` |
| `FullTextSearchTool` (whoosh, ~130 lines) | `ripgrep` and `jq` over that file, plus server-side `/search-items` |
| `search_buffer`, `items_buffer`, `item_search_id_buffer` | files under `.datalab/` |
| `inspect_items_output`, `inspect_query_output` (sub-agent handoffs to avoid blowing the context) | the harness's own subagent facility, or a `jq` projection |
| `code_writer_output` + the 447-line `CODE_PROMPT` | `reference/api.md` plus a shell |
| `process_prompt_with_images`, `parse_file_paths`, `verify_and_load_image` | native multimodal input |
| `%%llm` cell magic (`magics.py`) | the agent CLI itself |
| `create_item` tool + `INGEST_PROMPT` | `dl_write.py create` (guarded) + `reference/ingest.md` |
| chromadb vector search (commented out) | dropped — `/search-items` plus ripgrep is better at this scale and has no index to keep fresh |
| **`utils.process_item_for_chat`** | **kept** as `compact_item()` in `_dlcore.py`, with eight fixes |

## Why `process_item_for_chat` survived

It was the only part encoding hard-won domain knowledge: which datalab fields are
enormous (`bokeh_plot_data`, `b64_encoded_image`), which are noise (`display_order`,
`revisions`), and that folding `unit` into `quantity` removes a key *and* removes a
chance for the model to drop the unit.

What changed, now that the consumer has a filesystem rather than a prompt slot:

1. Files keep `file_id` and `size`. Reducing files to bare names was fine for an agent
   that only *talks about* files; it is unactionable for one that downloads them, since
   `GET /files/{immutable_id}/{name}` needs the id.
2. `refcode` is kept — the stable identifier a human pastes.
3. `file_ids` (plural) is mapped as well as `file_id`; `xrd` is multi-file, so the
   original lost every reference on multi-file blocks.
4. `block_id` is kept, or a block cannot be addressed later.
5. Chat blocks become a census stub instead of vanishing. An item with five chat blocks
   previously reported one block.
6. Empty-value pruning no longer uses `if v`, which also discarded `0` and `False` —
   and `full_percent: 0` means "this bottle is empty".
7. It consumes the whole `/get-item-data` response, so `parent_items`/`child_items`
   survive.
8. It carries `_meta`, so the uncompacted version stays discoverable.

## What the old prompts taught, and why they were not copied

`prompts/datalab-api-prompt.md` was 447 lines, roughly 380 of them a JSON Schema dump
the agent can now fetch on demand. Of the remaining cheat-sheet, three examples had gone
wrong as the API moved: `upload_file` with the wrong keyword and argument order,
`create_data_block` missing its required `block_type`, and `search_items` defaults that
exclude starting materials — which silently breaks the canonical XRD query.

Vendoring it verbatim would have propagated broken code into a new generation. It was
rewritten against v0.5.3 source instead, and `reference/blocks.md` is generated from the
live `/info/blocks` registry with a note that the live registry is authoritative.
Freezing that list is exactly what went stale last time.
