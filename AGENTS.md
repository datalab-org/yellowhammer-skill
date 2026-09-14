# Working on this repository

This repo *is* an agent skill. Everything an installed skill needs lives in
`skills/yellowhammer/` — nothing outside it is available at runtime, because
`install.sh` copies or links only that directory. If you add a file the skill depends
on, it goes inside there.

## Layout

| Path | Purpose |
|---|---|
| `skills/yellowhammer/SKILL.md` | the entrypoint; keep it short and route to `reference/` |
| `skills/yellowhammer/scripts/_dlcore.py` | env, HTTP, compaction, cache. Stdlib only. |
| `skills/yellowhammer/scripts/dl.py` | reads. **Must never contain a POST.** |
| `skills/yellowhammer/scripts/_dlwrite.py`, `dl_write.py` | writes, dry-run by default |
| `skills/yellowhammer/scripts/dl_plot.py` | plotting, own uv environment, no network |
| `tests/` | `test_skill.py` (portability), `smoke.sh` (live) |
| `docs/` | human-facing; never loaded by an agent |

## Invariants

1. **`dl.py` contains no write path**, and does not import `_dlwrite`. The read/write
   split is what lets a harness allowlist reads by command prefix without also
   permitting mutation. Adding a POST to `dl.py` silently destroys that guarantee.
2. **The read core stays stdlib-only.** Importing `datalab-api` into `_dlcore` would
   reintroduce the `numpy<2` pin and the `getpass` hang.
3. **`SKILL.md` names no harness-specific tool and contains no absolute path.**
   `tests/test_skill.py` enforces this; run it before committing.
4. **Frontmatter carries only `name`, `description`, `license`.** Codex rejects
   anything else. Harness-specific config goes in `agents/openai.yaml` or `docs/`.
5. **Never hardcode the block-type registry.** Fetch `/info/blocks`. Freezing that list
   is exactly what went stale in the previous generation.

## Before committing

```sh
python3 tests/test_skill.py    # portability contract
./tests/smoke.sh               # 22 live checks
./install.sh status            # copy-mode targets may be stale
```

## Testing writes

Default to the dry-run path, which sends nothing. If you must write to the shared demo,
name the item `yhtest_<date>_<suffix>` with a `[yh-test]` title and a description saying
it is automated test data, and delete it afterwards. `DATALAB_WRITE_OK=1` is required
and is deliberately not set in any script.

## Secrets

`.env` is gitignored along with `*~`, `#*#` and `.#*` — editor autosaves of a secrets
file are a real leak vector and were present in this directory before the first commit.
Never paste a key into a command line; it lands in shell history and the transcript.
