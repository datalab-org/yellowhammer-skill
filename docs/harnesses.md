# Harness notes

`SKILL.md` stays harness-neutral by design. Anything specific to one agent lives here.

## Claude Code — verified

Installed as a symlink to `~/.claude/skills/yellowhammer`, which keeps one source of
truth while iterating. Ships `.claude/settings.json` allowlisting reads and marking
writes `ask`, which is what makes the structural read/write split load-bearing:

```jsonc
"permissions": {
  "allow": ["Bash(python3 skills/yellowhammer/scripts/dl_env.py:*)",
            "Bash(python3 skills/yellowhammer/scripts/dl_plan.py:*)"]
}
```

Only the read-only scripts are allowlisted. `curl` and `python3` are deliberately left
off, so any POST hits the default approval prompt and a human sees the literal command.

Do not try to allowlist `curl` for reads and deny it for writes: Bash permission
matching is prefix-based and cannot express "a POST to this endpoint". We tested it --
a deny list of `Bash(curl:*new-sample*)` and friends did not prevent a write.

## Codex CLI — installs and validates, not yet exercised

Installed as a **copy** to `~/.codex/skills/yellowhammer`. Codex's skill discovery
enumerates directories and does not document whether a symlinked directory is followed,
so copying is the safe default. Re-run `./install.sh status` after editing, or
`./install.sh install` to refresh.

Codex ships its own validator, and this skill passes it:

```sh
python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py \
        ~/.codex/skills/yellowhammer
# -> Skill is valid!
```

That validator is the strictest of the three harnesses — it rejects any frontmatter key
outside `{name, description, license, allowed-tools, metadata}`, angle brackets in the
description, and `[TODO:]` markers anywhere. Passing it is why one `SKILL.md` can serve
all three.

**Network is blocked by default.** In `workspace-write` mode every datalab call will
fail until you set, in `~/.codex/config.toml`:

```toml
[sandbox_workspace_write]
network_access = true
```

SKILL.md opens with a preflight request for this reason: it turns the sandbox block
into an obvious first failure rather than a confusing one three steps in.

Codex also reads a per-skill `agents/openai.yaml` for display metadata, which the other
harnesses ignore.

### To flip the symlink default

Two minutes of empirical work would settle it:

```sh
rm -rf ~/.codex/skills/yellowhammer
ln -s "$PWD/skills/yellowhammer" ~/.codex/skills/yellowhammer
codex exec --skip-git-repo-check "List the names of every skill available to you."
```

If `yellowhammer` appears, change the default in `install.sh` and record the CLI version
here — this is version-dependent behaviour.

## Pi — written to spec, untested

Pi reads `~/.pi/agent/skills/`, `~/.agents/skills/`, `.pi/skills/` and `.agents/skills/`,
discovering directories containing `SKILL.md` recursively, and ignores unknown
frontmatter keys. `install.sh` targets `~/.pi/agent/skills/yellowhammer` only — Pi also
reads `~/.agents/skills/`, and installing to both would offer the same skill twice.

Nothing here has been run against Pi. The README says so rather than claiming support.
