# Working on this repository

This repo *is* an agent skill. Everything an installed skill needs lives in
`skills/yellowhammer/` — nothing outside it is available at runtime, because
`install.sh` copies or links only that directory. If you add a file the skill depends
on, it goes inside there.

## Layout

| Path | Purpose |
|---|---|
| `skills/yellowhammer/SKILL.md` | the entrypoint; keep it short and route to `reference/` |
| `skills/yellowhammer/reference/` | the actual substance — API facts, traps, recipes |
| `skills/yellowhammer/examples/` | runnable tasks, one per file, executed by the test suite |
| `skills/yellowhammer/assets/compact.jq` | item compaction filter |
| `skills/yellowhammer/scripts/dl_plan.py` | read-only write preview |
| `tests/` | `test_skill.py` (portability), `test_offline.py`, `test_examples.py` |
| `docs/` | human-facing; never loaded by an agent |

## Invariants

1. **Do not add scripts.** This skill deliberately has one, and it exists for a reason a
   document cannot serve: the write preview must be a tool result rather than the
   agent's own account of what it is about to send. Everything else is the agent writing
   curl or Python. A read wrapper was written once, measured at ~1,960 lines against a
   22-line hand-written equivalent, and deleted; a credential helper followed it once
   the `.env` format was pinned down in documentation.
2. **Never add a script that performs a write.** It would be a write-capable binary that
   a permission rule aimed at `curl` misses — measured, that is exactly how a deny list
   was bypassed. `dl_plan.py` previews and prints a command; it must stay read-only, and
   `tests/test_offline.py` proves it against a loopback server that records POSTs.
3. **`SKILL.md` names no harness-specific tool and contains no absolute path.**
   `tests/test_skill.py` enforces this; run it before committing.
4. **Frontmatter carries only `name`, `description`, `license`.** Codex rejects
   anything else. Harness-specific config goes in `agents/openai.yaml` or `docs/`.
5. **Never hardcode the block-type registry.** Fetch `/info/blocks`. Freezing that list
   is exactly what went stale in the previous generation.

## Before committing

```sh
make test           # portability contract + 35 offline checks
./install.sh status # copy-mode targets may be stale
```

**Tests must not need a network, a key, or a particular deployment.** An earlier live
suite pinned item ids from one instance and one person's API key, so nobody else could
run it. `tests/fixtures/` holds synthetic JSON, and `tests/mockapi.py` is a loopback
stand-in that records POSTs, so "the preview sends nothing" is asserted rather than
asserted-about. Those fixtures immediately caught two real regressions in `compact.jq`
that the live suite had missed for days.

## Testing writes

Default to the dry-run path, which sends nothing. If you must write to the shared demo,
name the item `yhtest_<date>_<suffix>` with a `[yh-test]` title and a description saying
it is automated test data, and delete it afterwards. `DATALAB_WRITE_OK=1` is required
and is deliberately not set in any script.

## Secrets

`.env` is gitignored along with `*~`, `#*#` and `.#*` — editor autosaves of a secrets
file are a real leak vector and were present in this directory before the first commit.
Never paste a key into a command line; it lands in shell history and the transcript.

## Adding an example

Examples live in `skills/yellowhammer/examples/`, one task per file. Each must:

- open with `# TASK:` (one line) and `# NEEDS:` — the index is generated from these
- `set -euo pipefail`
- take `$API` and `$DATALAB_API_KEY`; **no hardcoded hostname**, so it runs anywhere
- have an entry in `EXPECT` in `tests/test_examples.py`

`tests/test_examples.py` runs each one against the mock server and checks both the
structural rules and the output. That is the whole point: an example nobody executes
drifts, and a drifted example is worse than none. This project has been bitten twice
that way — a vendored prompt whose `upload_file` signature had gone stale, and a `jq`
path that was wrong in two reference files at once.

The mock is a floor, not a ceiling. It catches syntax errors, `jq` typos and structural
drift, but it cannot catch a server that changed behaviour. Run examples against a real
instance when you have one — that is how the scale figures in `reference/recipes.md`
were found, and they were invisible on a seven-sample demo.
