# Troubleshooting

Most failures are plain HTTP status codes, since you are calling the API directly.
`dl_plan.py` is read-only and exits 0; it prints the command for you to approve.

## 401 with an apparently correct key

`dl_env.py` reports which variable it used. Key resolution order is
**prefixed variable first**, mirroring datalab's own behaviour:

1. `<PREFIX>_DATALAB_API_KEY` — e.g. `DEMO_DATALAB_API_KEY` on the demo instance,
   whose `identifier_prefix` is `demo`
2. `DATALAB_API_KEY`
3. a `.env` file: `$DATALAB_ENV_FILE`, then `./.env`, then the repo root, then
   `~/.config/yellowhammer/.env`

**`.env` values are often quoted.** A naive `cut -d= -f2-` leaves the quotes attached
and the server returns 401 as if the key were wrong. `dl_env.py` strips them.

A stale prefixed variable silently beating a correct `DATALAB_API_KEY` is a real
footgun. `python3 scripts/dl_env.py` reports the URL and a key fingerprint.

Never pass the key on a command line — it would be recorded in shell history and in
the agent transcript. `DATALAB_ENV_FILE=none` disables file loading, for tests that
must run with no credentials.

## 401/403 on a specific item

Either the key is wrong, or the item belongs to another user. datalab scopes items to
their creator; an admin key can read across users via the client's
`elevate_permissions`, which `dl` does not expose.

## Cannot reach the instance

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

## A data file will not parse

Binary instrument formats (`.xrdml`, `.brml`, `.rasx`, `.mpr`) cannot be parsed
locally — see `blocks.md`. If it is ASCII, look at the first few lines before
assuming a column order; `np.loadtxt` will tell you if it is ragged.

## Stale data

You are calling the API directly, so there is no cache to invalidate. If you saved
items to files earlier in the session, refetch rather than trusting them — another
user of a shared instance may have changed them.