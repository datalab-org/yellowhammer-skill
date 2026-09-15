# Upstream candidates for `datalab-python-api`

**Status against v0.6.0 (2026-09-15):** items 1 and 6 are **done** -- `get_item_graph()`
was added (with `max_depth` and an optional `networkx` return), and numpy/bokeh became
optional extras. Items 2, 3, 4, 5 and 7 still stand. One new bug is listed at the end.

Things this repository works around that would be better fixed in the client itself.
Ranked by value x likelihood of acceptance / invasiveness. Every claim below was
verified against v0.5.3 source or the live demo instance while building this skill.

## 0. Read-only API keys

A datalab API key carries the issuing user's **full permissions**. There is no scoped or
read-only key, and the GET-only notion that exists (`active_users_or_get_only`, used for
per-item share tokens) is not a general substitute.

That matters for any automated consumer, and especially for an LLM agent. Measured while
building this skill: because reads and writes are the same credential over the same
transport, **no client-side permission rule can express "reads yes, writes no"**. A deny
list matching `curl` failed to prevent a write; denying the interpreters outright blocked
reads too. The only real control left is withholding the credential entirely, which is
far too coarse for "let the agent explore my data but not change it".

A read-only key would make that a one-line configuration, and would be useful well beyond
agents — dashboards, notebooks, CI, shared analysis scripts. Proposed: a `scopes` field on
`ApiKey`, honoured in `_get_base_permissions`, defaulting to full access so nothing
changes for existing keys.

This is the single change that would most improve datalab's safety story for automated
clients, and it is the only one on this list that cannot be worked around downstream.

## ~~1. Expose `/item-graph`~~ — DONE in 0.6.0

*(kept for the reasoning; `get_item_graph()` now exists)*

### Original report: expose `/item-graph`, and stop discarding `parent_items`/`child_items`

`get_item()` returns `item["item_data"]`, silently dropping the `parent_items` and
`child_items` the server sent alongside it. Worse, **those fields are incomplete
anyway**: they reflect only `synthesis_constituents`-derived edges.

Verified on the public demo: `NMC811_e1_c2` reports empty `parent_items`, yet
`/item-graph` contains `NMC811_e1 -> NMC811_e1_c2`. A traversal built on `parent_items`
returns **one** item where **three** exist.

`/item-graph` is the only complete edge source and the client does not expose it at all.
Proposed: `client.get_item_graph(item_id=None)`, roughly fifteen lines and a pure
addition. This is the highest-value item by a wide margin, and it is demonstrable on
their own public instance.

## 2. `get_item_files()` writes to the current working directory

No destination argument, warns-and-skips rather than overwriting, and returns `None`.
The warn-and-continue behaviour is a silent-partial-success footgun: you get a mixture
of old and new files and no return value telling you which is which. It also collides
by design — three sibling cells on the demo all carry files named `*-mythen_summed.dat`.

Proposed, backwards compatible: `get_item_files(item_id, destination=None,
overwrite=False, filter=None) -> list[Path]`.

## 3. `interactive` cannot be set at construction time

`BaseDatalabClient.interactive` is a **class** attribute; `_find_api_key()` runs at the
end of `__init__` and calls `getpass()` when no key is found. In a non-interactive
shell that blocks indefinitely rather than failing — measured here as a five-minute
agent timeout. Because `getpass` reads `/dev/tty`, redirecting stdin does not help.

Proposed: `DatalabClient(..., interactive: bool = None)` defaulting to
`sys.stdin.isatty()`. Ten lines, and it removes a whole class of CI and agent failure.

## 4. No `delete_item()`

`POST /delete-sample/` exists server-side — verified here with a full create/delete/404
round trip — but the client can only create and update. Anyone writing tests against a
real instance therefore cannot clean up after themselves.

## 5. A compact serialization mode

Every LLM consumer of datalab needs this and it currently lives in at least three forks.
Measured on the demo: one cell with chat history is 37.8 kB raw and 3.5 kB compacted,
a better than 10x reduction, and 0.5 kB as a summary. The project has the same problem
in-product — `/info` reports `ai_integrations.openai: true` and there is a `chat` block
type. Propose as a separate module with no default behaviour change.

## 6. `load_blocks=True` is an undocumented write — bokeh part DONE in 0.6.0

`/update-block` calls `_save_block_to_db()`, so `get_item(load_blocks=True)` and
`get_block()` mutate server state while reading. This should be documented loudly.

Relatedly, `bokeh~=2.4` forces `numpy<2` on every consumer, purely to deserialize plot
JSON. `uv pip compile datalab-api pandas matplotlib` resolves to `numpy==1.26.4`
alongside `pandas==3.0.5` — a combination nobody should ship. Proposed:
`block_output="data"|"bokeh"` returning plain arrays, and bokeh as an optional extra.

## 7. A non-interactive CLI

`cli.py` plays a fifty-frame animated intro and then enters a `click_shell` REPL, with
three subcommands rendering Rich tables. It cannot be used from a script, and it says of
itself that it "does not expose the full functionality of the underlying DatalabClient".
Propose `datalab --json <verb>` batch subcommands with stable exit codes — framed as
making the existing CLI scriptable rather than replacing it.

## 8. Minor

- `create_item()` does `new_item = item_data` and then mutates it, so it modifies the
  caller's dictionary in place.
- `search_items()` defaults to `("samples", "cells")`, excluding starting materials.
  Any "find what was made from starting material X" query silently returns nothing.
- Collection endpoints 308-redirect; `httpx` follows it, so this only bites stdlib
  consumers. Worth a documentation note rather than a code change.

## Sequencing

Open 1 and 2 together as one issue with the reproduction transcripts — they are short
and hard to argue with. Then PRs for 2, 3 and 4, which are small and mechanical. Then
`get_item_graph` from 1. Raise 6 as a discussion before writing code.

## What stays here regardless

The two-phase `--confirm` write gate (a policy choice, not a library concern), `.env`
loading, and the `.datalab/` cache layout.


## 10. v0.6.0 does not import on a clean install

`pyproject.toml` requires `httpx2~=2.13`, but `src/datalab_api/__init__.py` and
`_base.py` still `import httpx`, and the `httpx2` distribution provides a module named
`httpx2`. So:

```
$ uv run --with 'datalab-api==0.6.0' python -c "import datalab_api"
ModuleNotFoundError: No module named 'httpx'
```

v0.5.3 imports fine. Installing `httpx` alongside works around it. Either the imports
should be updated to `httpx2`, or `httpx` should be added back as a dependency.
