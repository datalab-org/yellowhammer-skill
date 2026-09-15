# Troubleshooting

Most failures are plain HTTP status codes, since you are calling the API directly.
`dl_plan.py` is read-only and exits 0; it prints the command for you to approve.

## 401 with an apparently correct key

Almost always the `.env` format. It must be plain `KEY=value`:

```
DATALAB_URL=https://your-datalab-api.example.org
DATALAB_API_KEY=your_key_here
```

- **quotes** are the classic one. `DATALAB_API_KEY="abc"` sends `"abc"` including the
  quotes, and the server rejects it exactly as it would a wrong key. A 43-character key
  measuring 45 is the tell.
- **spaces** around `=`, or a trailing comment on the same line, land in the value.
- **wrong name.** These exact names are required: the datalab Python client reads
  `DATALAB_API_KEY`, so a variant like `DATALAB_INSTANCE_API_KEY` leaves the
  upload / data-block escape hatch with no key at all.

Check without printing the key:

```sh
set -a; . ./.env; set +a; echo ${#DATALAB_API_KEY}
```

A Python-client-only quirk: it probes `<PREFIX>_DATALAB_API_KEY` before
`DATALAB_API_KEY`, so a stale `DEMO_DATALAB_API_KEY` silently wins. Your curl calls are
unaffected.

## HTML instead of JSON, or "Cannot iterate over null"

`DATALAB_URL` is the **UI** host. It returns HTTP 200 with an HTML page for every path,
so the status looks fine and `jq` then fails on the body. Either use the API host
directly, or resolve it from the meta tag as the SKILL.md preflight does.

## 401/403 on a specific item

Either the key is wrong, or the item belongs to another user. datalab scopes items to
their creator; an admin key can read across users via the client's
`elevate_permissions`, which `dl` does not expose.

## Cannot reach the instance

Check the URL first: `curl -sS --max-time 10 "$DATALAB_URL/info"`.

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
## Inspecting .env without leaking the key

Two mistakes are easy to make here, and both have bitten this project.

**Mask on the value, not on an anchored key name.** A pattern like
`sed -E 's/^DATALAB_API_KEY=.*/.../'` looks right and silently fails on commented,
indented, or `export `-prefixed lines, printing the secret in full. Match the assignment
anywhere in the line:

```sh
sed -E 's/(API_KEY=).*/\1<redacted>/' .env
```

Better still, never print the value at all — compare fingerprints instead:

```sh
python3 -c "import hashlib,sys; print(hashlib.sha256(sys.stdin.read().strip().encode()).hexdigest()[:12])"
```

**A recursive search will not find your secrets.** `ripgrep`, and `ugrep` when it is
installed as `grep`, skip files matched by `.gitignore` while traversing — and `.env`,
`.env~` and `#.env#` are exactly what `.gitignore` excludes. So a sweep like
`grep -rl SECRET ~/` reports "clean" while a copy sits in plain sight. Pass
`--no-ignore` (ripgrep) or `--no-ignore-files` (ugrep) when auditing.

Naming a path explicitly is unaffected — `rg PATTERN .datalab/items/` searches a
gitignored directory normally. It is only traversal from a parent that skips.

**Editor backups are the recurring leak.** `.env~`, `#.env~#` and `.#.env` are created
automatically and outlive the edit. Keep `*~`, `#*#` and `.#*` in `.gitignore`, and
delete them once you are done — a rotated key is cheap, a leaked one is not.
