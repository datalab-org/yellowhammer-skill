# yellowhammer-skill

An Agent Skill for [*datalab*](https://github.com/datalab-org/datalab), the electronic
lab notebook for experimental materials chemistry.

Install it, point it at your datalab instance, and ask your coding agent questions in
plain language:

> *"Which samples were made from the starting material with barcode BC-0042?"*
>
> *"Plot the XRD data for everything derived from that sample."*
>
> *"What has Alice added this month, and which of it has electrochemistry blocks?"*
>
> *"Here's a photo of my lab notebook page — create a sample for it."*

The agent queries datalab's REST API directly, pulls attached instrument files, and
analyses them locally. It will not change anything in your datalab without showing you
what it intends to send and waiting for you to approve it.

Works with **Claude Code**, **Codex CLI**, and **Pi**.

## Requirements

- `python3`, `curl`, `jq`
- an agent that supports Agent Skills (see [Supported agents](#supported-agents))
- a datalab account and API key
- [`uv`](https://docs.astral.sh/uv/) — optional, convenient for ad-hoc analysis
  environments

## Install

```sh
git clone https://github.com/datalab-org/yellowhammer-skill
cd yellowhammer-skill
./install.sh install
```

`install.sh` places the skill wherever each agent on your machine looks for skills, and
skips agents you do not have. `./install.sh status` shows what is installed, and
`./install.sh uninstall` removes only what it installed.

**Restart your agent session afterwards** — skills are discovered at startup.

## Configure

Create `.env` in the directory you work from:

```sh
cp .env.example .env
chmod 600 .env
```

```
DATALAB_URL=https://your-datalab-api.example.org
DATALAB_API_KEY=your_key_here
```

Get an API key by logging in to your datalab instance and opening the account menu.

Three things that will otherwise cost you an afternoon:

- **No quotes.** `DATALAB_API_KEY="abc"` sends the quotes along with the key, and the
  server rejects it exactly as it would a wrong key.
- **Use these exact variable names.** The `datalab-api` Python package reads
  `DATALAB_API_KEY`, so the upload and data-block features work with no extra setup.
- **Prefer your API URL** (usually the web address with an `-api` suffix). The web
  address also works — the API address is read from the page — but it costs an extra
  request.

Never paste your key into a chat or a command line: it would be recorded in your shell
history and in the agent's transcript.

## Use

Just ask. The skill activates when your question mentions datalab, a sample, a cell, a
starting material, a refcode or barcode, or a datalab URL.

A typical session:

```
> Which samples came from the starting material with barcode BC-0042?

  Three, all derived from one electrode film:
    ELEC-0042    NMC electrode film
      CELL-0042a coin cell
      CELL-0042b coin cell

> Plot their XRD data.

  Downloaded 3 .dat files (skipped the 1.4 MB photo on the same sample)
  Wrote xrd.png — three patterns, offset, labelled by item.
```

Ask for the underlying commands at any point; the skill is a thin layer over datalab's
REST API and everything it does is ordinary `curl` and `jq` you can inspect and re-run.
`skills/yellowhammer/examples/` holds runnable scripts for common tasks, each tested
against a mock server so it cannot silently go stale.

### Writing to datalab

Creating or changing items always goes through a preview first:

```
  instance : https://your-datalab-api.example.org  (prefix: lab)
  action   : UPDATE  SAMPLE-0042
  exists?  : yes

  changes (1 field):
  - name                   "NMC electrode, first attempt"
  + name                   "NMC electrode, 900C 12h"

  !! This writes to https://your-datalab-api.example.org. Check that is the
     instance you mean.

  Nothing has been sent. Show this plan to the user and wait for approval.
  After they approve, run exactly:

    curl -sS -X POST -H "Content-Type: application/json" \
         -H "DATALAB-API-KEY: $DATALAB_API_KEY" \
         --data @/tmp/datalab-write-body.json \
         "https://your-datalab-api.example.org/save-item/"
```

You then approve it, and only then is anything sent. `dl_plan.py`, the script that
produces this, is read-only and cannot itself write.

Two limits worth knowing:

- **This is a convention, not a sandbox.** Your API key carries your full permissions,
  and datalab has no read-only keys, so no setting can express "let the agent read but
  not write". The preview exists so your approval is informed, not to make writing
  impossible.
- If you want a hard guarantee for a session, do not put `DATALAB_API_KEY` in the
  environment at all, and supply it only when you intend to write.

The repository ships a `.claude/settings.json` that allows the read-only helpers without
prompting and leaves everything else to your agent's normal approval flow.

## Supported agents

| Agent | Installed to | Status |
|---|---|---|
| Claude Code | `~/.claude/skills/yellowhammer` | verified end to end |
| Codex CLI | `~/.codex/skills/yellowhammer` | installs and passes Codex's own skill validator |
| Pi | `~/.pi/agent/skills/yellowhammer` | written to the spec, not yet tested |

**Codex** blocks network access by default in its `workspace-write` sandbox, so datalab
calls fail until you enable it:

```toml
# ~/.codex/config.toml
[sandbox_workspace_write]
network_access = true
```

See [`docs/harnesses.md`](docs/harnesses.md) for per-agent detail.

## What is in the repository

```
skills/yellowhammer/     the skill itself; this is all that gets installed
  SKILL.md               entry point
  reference/             API details, data model, block types, writes, recipes
  examples/              runnable scripts for common tasks, one per file
  assets/compact.jq      reduces datalab's verbose item JSON ~15x
  scripts/dl_plan.py     read-only preview of a proposed write
install.sh               install / status / uninstall
tests/                   offline test suite; no network or credentials needed
docs/                    design notes and upstream contribution candidates
```

The skill is mostly documentation rather than code, on the principle that a coding agent
can call a JSON REST API perfectly well on its own and mainly needs to know the shape of
the data and where the traps are. [`docs/lineage.md`](docs/lineage.md) records how the
project arrived at that, including the two designs that were built and discarded.

## Development

```sh
make test        # portability contract, offline suite, and every shipped example
                 # no key or network required
make status      # whether installed copies are up to date
```

After editing the skill, re-run `./install.sh install` to refresh copy-mode installs.

Rough edges that belong in `datalab-python-api` rather than here are tracked in
[`docs/upstream.md`](docs/upstream.md).

## Credits

Continues the work of [yeLLowhaMMer](https://github.com/bocarsly-group/llm-hackathon-2024)
(LLM Hackathon for Applications in Materials and Chemistry, 2024) and
[datalab-org/yellowhammer](https://github.com/datalab-org/yellowhammer). See
[`CREDITS.md`](CREDITS.md).

## Licence

MIT. See [`LICENSE`](LICENSE).
