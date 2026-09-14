# Troubleshooting

`dl` uses distinct exit codes so you can branch without parsing prose.

| Exit | Meaning |
|---|---|
| 0 | success |
| 1 | usage error |
| 2 | no API key found |
| 3 | item or endpoint not found (404) |
| 4 | not authorised (401/403) |
| 5 | network failure or timeout |
| 6 | server error (5xx) |
| 7 | write refused by a guard |

## Exit 2 — no API key

The error names the exact file to create. Key resolution order is
**prefixed variable first**, mirroring datalab's own behaviour:

1. `<PREFIX>_DATALAB_API_KEY` — e.g. `DEMO_DATALAB_API_KEY` on the demo instance,
   whose `identifier_prefix` is `demo`
2. `DATALAB_API_KEY`
3. a `.env` file: `$DATALAB_ENV_FILE`, then `./.env`, then the repo root, then
   `~/.config/yellowhammer/.env`

A stale prefixed variable silently beating a correct `DATALAB_API_KEY` is a real
footgun. `dl whoami` reports which variable won under `key_source`.

Never pass the key on a command line — it would be recorded in shell history and in
the agent transcript. `DATALAB_ENV_FILE=none` disables file loading, for tests that
must run with no credentials.

## Exit 4 — key rejected

Either the key is wrong, or the item belongs to another user. datalab scopes items to
their creator; an admin key can read across users via the client's
`elevate_permissions`, which `dl` does not expose.

## Exit 5 — cannot reach the instance

Check the URL first: `curl -sS --max-time 10 https://demo-api.datalab-org.io/info`.

**If you are running inside a sandboxed agent, network access may be disabled by
default.** Codex CLI blocks it in `workspace-write` mode unless
`[sandbox_workspace_write] network_access = true` is set in `~/.codex/config.toml`,
or the session runs with a more permissive sandbox. Every datalab call will fail
until that is changed. This is a configuration issue, not a bug in the skill.

## A command hangs instead of failing

If you dropped to direct Python, you probably hit `getpass`. `DatalabClient` prompts
for a key on construction when none is set, and that blocks forever in a
non-interactive shell. It reads `/dev/tty` directly, so redirecting stdin is not
reliable protection.

```python
from datalab_api import DatalabClient
DatalabClient.interactive = False   # CLASS attribute, set BEFORE constructing
```

It is not an `__init__` keyword argument. `dl` itself never constructs a
`DatalabClient`, so it cannot hit this.

## A listing returns HTML or nothing

datalab's collection endpoints 308-redirect (`/samples` to `/samples/`), and Python
3.10's `urllib` does not follow 308. `dl` installs a handler for this; direct `urllib`
code needs the trailing slash, and `curl` needs `-L`.

## The plot is empty or dl_plot errors

`dl_plot` reads columnar ASCII. Binary instrument formats (`.xrdml`, `.brml`, `.rasx`)
cannot be parsed locally — see `blocks.md`. If the file is ASCII but the columns
differ, pass `--x-col` / `--y-col`.

## Stale data

The index has a 15-minute TTL; per-item caches are validated against it by
`last_modified`, so one `dl sync` revalidates everything. Force a refetch with
`--no-cache`, or `dl sync --full` to discard cached items entirely.
