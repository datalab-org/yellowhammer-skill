"""Enforce the cross-harness SKILL.md contract.

Claude Code, Codex CLI and Pi all read `NAME/SKILL.md` with YAML frontmatter,
but they disagree about what is tolerated. Codex's bundled validator is the
strictest -- it hard-fails on any unrecognised frontmatter key -- so the rules
below mirror it. Passing this test means the skill loads in all three.

Run: python3 tests/test_skill.py
"""

import re
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "yellowhammer" / "SKILL.md"

# The intersection of what the three harnesses accept. Claude Code tolerates
# more (user-invocable, version, disable-model-invocation) but Codex rejects
# anything outside this set, so the intersection is the portable contract.
ALLOWED_KEYS = {"name", "description", "license", "allowed-tools", "metadata"}

# Naming a harness's tools makes the skill non-portable: Codex has no tool
# called Bash or Grep, Pi's are lowercase. Describe the capability instead.
HARNESS_TOKENS = [
    r"\bBash tool\b", r"\bGrep tool\b", r"\bGlob tool\b", r"\bRead tool\b",
    r"\bWrite tool\b", r"\bEdit tool\b", r"\bTask tool\b", r"\bapply_patch\b",
    r"\bstr_replace\b", r"\buse the Bash\b",
]

FAILURES = []


def check(cond, msg):
    if not cond:
        FAILURES.append(msg)


def parse_frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return None, text
    body = text[m.end():]
    fields, key = {}, None
    for line in m.group(1).split("\n"):
        km = re.match(r'^([A-Za-z0-9_-]+):\s*(.*)$', line)
        if km:
            key = km.group(1)
            val = km.group(2).strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            fields[key] = val
        elif key and line.startswith((" ", "\t")):
            fields[key] += " " + line.strip().rstrip('"')
    return fields, body


def main():
    check(SKILL.is_file(), f"{SKILL} does not exist")
    if FAILURES:
        return report()
    text = SKILL.read_text()
    fm, body = parse_frontmatter(text)

    check(fm is not None, "SKILL.md has no YAML frontmatter")
    if fm is None:
        return report()

    unknown = set(fm) - ALLOWED_KEYS
    check(not unknown, f"frontmatter keys rejected by Codex: {sorted(unknown)}")

    name = fm.get("name", "")
    check(bool(re.fullmatch(r"[a-z0-9-]{1,64}", name)),
          f"name {name!r} must be 1-64 chars of [a-z0-9-]")
    check(name == SKILL.parent.name,
          f"name {name!r} must equal the directory name {SKILL.parent.name!r}")

    desc = fm.get("description", "")
    check(bool(desc), "description is required; a skill without one is not loaded")
    check(len(desc) <= 1024, f"description is {len(desc)} chars, max 1024")
    check("<" not in desc and ">" not in desc,
          "description must not contain angle brackets (Codex validator rejects them)")

    check("[TODO:" not in text, "SKILL.md contains a [TODO: ...] marker")

    for pattern in HARNESS_TOKENS:
        hits = re.findall(pattern, body)
        check(not hits, f"body names a harness-specific tool: {hits}")

    # A machine-specific absolute path would be wrong everywhere but here, since
    # each harness installs the skill to a different location.
    for m in re.finditer(r"(/Users/[A-Za-z0-9._-]+|/home/[A-Za-z0-9._-]+)", body):
        check(False, f"body contains a machine-specific absolute path: {m.group(0)}")

    # Referenced files must exist, or progressive disclosure dead-ends.
    for ref in sorted(set(re.findall(r"(?:reference|scripts)/[A-Za-z0-9_.-]+", body))):
        check((SKILL.parent / ref).exists(), f"SKILL.md references missing file: {ref}")

    return report()


def report():
    if FAILURES:
        print(f"FAIL ({len(FAILURES)} problems)")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("PASS  SKILL.md satisfies the Claude Code / Codex / Pi intersection")
    return 0


if __name__ == "__main__":
    sys.exit(main())
