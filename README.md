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

The payoff is measurable. The canonical task — *plot the XRD data for all samples made
from starting material AN000811* — costs **12 HTTP requests and under 300 bytes of
conversational output**, versus hundreds of kilobytes for the naive approach, which does
not fit in a context window at all.

## Install

Requires `python3` and [`uv`](https://docs.astral.sh/uv/) (only for plotting).

```sh
git clone <this repo> && cd yellowhammer-agent
cp .env.example .env          # add your DATALAB_API_KEY
chmod 600 .env
./install.sh install          # Claude Code, Codex CLI, Pi
./tests/smoke.sh              # 22 checks against your instance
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

## What it does

```sh
dl whoami                                    # preflight
dl sync                                      # 6 requests: whole-instance index + graph
dl find --barcode AN000811                   # local index, no network when warm
dl graph AN000811 --dir down --format tree   # relationship traversal
dl get ITEM_ID --level compact               # ~10x smaller than raw
dl files get ITEM_ID --ext-class xrd --dest ./data
uv run dl_plot.py ./data/*/*.dat -o xrd.png
```

Reads are unrestricted. **Writes are guarded in four layers:**

1. mutations live in a *separate program*, so allowlisting reads by command prefix
   cannot reach them
2. dry-run is the default posture — `--confirm` is the opt-in, not `--dry-run`
3. the preview names the target instance first, because the expensive mistake is
   writing to production while believing you are on demo
4. writes to a shared instance are refused outright unless `DATALAB_WRITE_OK=1`

Layer 1 depends on the allowlist in `.claude/settings.json` being present. Without it,
layers 2–4 still hold — but that is worth knowing rather than over-claiming.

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
