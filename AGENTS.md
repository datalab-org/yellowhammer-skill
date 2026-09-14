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
| `skills/yellowhammer/assets/compact.jq` | item compaction filter |
| `skills/yellowhammer/scripts/dl_plan.py` | read-only write preview |
| `tests/` | `test_skill.py` (portability), `smoke.sh` (live) |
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
   `tests/smoke.sh` asserts it issues no request with a body.
3. **`SKILL.md` names no harness-specific tool and contains no absolute path.**
   `tests/test_skill.py` enforces this; run it before committing.
4. **Frontmatter carries only `name`, `description`, `license`.** Codex rejects
   anything else. Harness-specific config goes in `agents/openai.yaml` or `docs/`.
5. **Never hardcode the block-type registry.** Fetch `/info/blocks`. Freezing that list
   is exactly what went stale in the previous generation.

## Before committing

```sh
python3 tests/test_skill.py    # portability contract
./tests/smoke.sh               # 23 live checks, mostly asserting documented API facts
./install.sh status            # copy-mode targets may be stale
```

`smoke.sh` deliberately tests the **documentation**: if `/samples/` stops keying its
list `samples`, or `parent_items` becomes complete, a reference file is now lying and
that matters more than a broken script.

## Testing writes

Default to the dry-run path, which sends nothing. If you must write to the shared demo,
name the item `yhtest_<date>_<suffix>` with a `[yh-test]` title and a description saying
it is automated test data, and delete it afterwards. `DATALAB_WRITE_OK=1` is required
and is deliberately not set in any script.

## Secrets

`.env` is gitignored along with `*~`, `#*#` and `.#*` — editor autosaves of a secrets
file are a real leak vector and were present in this directory before the first commit.
Never paste a key into a command line; it lands in shell history and the transcript.
