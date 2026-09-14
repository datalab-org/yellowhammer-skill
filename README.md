# yellowhammer-agent

A portable **Agent Skill** for [*datalab*](https://github.com/datalab-org/datalab), the
electronic lab notebook for experimental materials chemistry.

Point Claude Code, Codex CLI, or Pi at your datalab instance and ask questions in
plain language: *"plot the XRD data for everything made from the starting material with
barcode AN000811"*, *"what has Alice been working on this month?"*, *"take this photo of
my lab book and create a sample for it"*.

## Why this is a skill and not an agent

yellowhammer has been built twice as a bespoke agent. The insight behind this version is
that **almost none of that machinery needs to exist any more** — modern agent harnesses
provide it natively:

| The old agent hand-built | A coding agent already has |
|---|---|
| a cached `item_manifest` | a file on disk |
| a whoosh full-text index | `ripgrep` and `jq` |
| `search_buffer` / `items_buffer` | files on disk |
| sub-agents to inspect buffers without blowing the context | its own subagent facility |
| a `code_writer` sub-agent with a 447-line API prompt | a reference doc and a shell |
| image parsing for lab-book photos | native multimodal input |
| a Jupyter `%%llm` magic as the UI | the agent CLI itself |

What genuinely had to be written is small: **token compaction** of datalab's very fat
JSON, and a handful of convenience verbs. That is this repository.

The same logic applies one level further down, and this repo learned it the hard way:
having deleted the agent, do not rebuild it as a CLI. See *Almost no code* below.

## Install

Requires `python3`, `curl` and `jq`. [`uv`](https://docs.astral.sh/uv/) is handy for
ad-hoc analysis environments but is not required.

```sh
git clone <this repo> && cd yellowhammer-skill
cp .env.example .env          # add your DATALAB_API_KEY
chmod 600 .env
./install.sh install          # Claude Code, Codex CLI, Pi
./tests/smoke.sh              # 23 checks against your instance
```

Restart your agent session — skills are enumerated at startup.

Get an API key by logging into your datalab instance and using the account menu.
**Never pass it on a command line**; it would land in shell history and the agent
transcript.

## Portability

One `SKILL.md` serves all three harnesses. Its frontmatter carries only the three keys
they all accept (`name`, `description`, `license`) — Codex's validator rejects anything
outside a small allowlist, so it sets the contract. `tests/test_skill.py` enforces this,
along with rules that keep the body portable: no harness-specific tool names, no
absolute paths, no dangling reference links.

| Harness | Install path | Status |
|---|---|---|
| Claude Code | `~/.claude/skills/yellowhammer` (symlink) | **verified end to end** |
| Codex CLI | `~/.codex/skills/yellowhammer` (copy) | installs; passes Codex's own bundled validator |
| Pi | `~/.pi/agent/skills/yellowhammer` (copy) | written to spec, **not yet tested** |

Codex blocks network access by default in its `workspace-write` sandbox, so datalab
calls fail until that is enabled. See `docs/harnesses.md`.

## Almost no code

datalab is a plain JSON REST API, and a coding agent can call it. So this skill is
mostly **knowledge**: 336 lines of code against 719 of documentation.

The canonical task — find a starting material by barcode, traverse to everything made
from it, download only the XRD files, plot them — is **22 lines** of curl, `jq` and
matplotlib written on the spot:

```sh
CFG=$(python3 scripts/dl_env.py --curl-config); API=$(python3 scripts/dl_env.py --url)
curl --config "$CFG" "$API/item-graph" -o graph.json
ID=$(curl --config "$CFG" "$API/starting-materials/" \
     | jq -r '.items[] | select(.barcode=="AN000811").item_id')
# ...traverse graph.json, pick .dat files, download, plot. See reference/recipes.md.
```

An earlier draft wrapped all of that in ~1,960 lines of CLI. It was deleted: the wrapper
was slower to use than writing the code, and it hid the API instead of teaching it.

What survives is only what cannot be a document:

| | Why it exists |
|---|---|
| `scripts/dl_env.py` (99) | writes a 0600 curl config so the API key never enters argv, shell history, or an agent transcript. Absorbs two traps: `.env` values are often quoted, and datalab probes a *prefixed* key variable first. |
| `scripts/dl_write.py` (204) | a safety interlock, not a convenience. Dry-run-by-default and the shared-instance refusal hold even if nobody reads SKILL.md, and keeping writes in a separate program is what lets a harness allowlist reads without permitting mutation. |
| `assets/compact.jq` (33) | the one piece of real domain knowledge — which datalab fields are enormous. 15x reduction on a typical item. |

**Writes are guarded:** dry-run is the default posture (`--confirm` is the opt-in), the
preview names the target instance first, and writes to a shared instance are refused
unless `DATALAB_WRITE_OK=1`. The harness allowlist in `.claude/settings.json` adds a
fourth layer; without it the other three still hold.

## Lineage

| Year | Project | Contribution |
|---|---|---|
| 2024 | [`bocarsly-group/llm-hackathon-2024`](https://github.com/bocarsly-group/llm-hackathon-2024) | the original multimodal tool-calling demo, and the two challenge tasks that still define "working" |
| 2024–25 | [`datalab-org/yellowhammer`](https://github.com/datalab-org/yellowhammer) | LangChain + a Jupyter `%%llm` magic; established that generating API code beats a fixed tool schema |
| 2025 | [`yue-here/yellowhammer@refactor/langchain-to-pydantic`](https://github.com/yue-here/yellowhammer/tree/refactor/langchain-to-pydantic) | pydantic-AI rewrite; established that token compaction of datalab JSON is the real problem |
| 2026 | this repository | a portable Agent Skill — the harness is the harness |

`docs/lineage.md` maps every old component to what replaced it. See `CREDITS.md`.

## Contributing upstream

Several rough edges belong in `datalab-python-api` rather than here — exposing
`/item-graph`, giving `get_item_files` a destination, making `interactive` a
constructor argument. `docs/upstream.md` lists them with evidence, ranked.

## Licence

MIT. See `LICENSE`.
