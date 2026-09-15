"""Run every shipped example against the mock server.

The point of an example is that it works. An example that has drifted is worse
than none -- this project has been bitten twice, once by a vendored prompt whose
upload_file signature had gone stale, once by a jq path that was wrong in two
reference files. So examples are executed here, not just pasted.

Offline: no key, no network, no particular deployment.

    python3 tests/test_examples.py
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "skills" / "yellowhammer" / "examples"
sys.path.insert(0, str(ROOT / "tests"))
from mockapi import MockServer  # noqa: E402

# What each example should produce when run against the fixtures.
EXPECT = {
    "derived-items-and-their-data.sh": {
        "env": {"BARCODE": "BC-0001", "EXT": ".dat"},
        "stdout": [r"root=starting_mat_01",
                   r"derived=.*example_sample_01",
                   r"downloaded=1"],
    },
}

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  ok   {name}")
    else:
        failed += 1
        print(f"  FAIL {name}" + (f"  ({detail})" if detail else ""))


def main():
    scripts = sorted(EXAMPLES.glob("*.sh")) if EXAMPLES.is_dir() else []
    check("examples/ is not empty", bool(scripts))

    for script in scripts:
        text = script.read_text()
        # Every example must describe itself, so the index can be generated and
        # an agent can pick one without reading them all.
        check(f"{script.name}: has a TASK line", "# TASK:" in text)
        check(f"{script.name}: declares what it needs", "# NEEDS:" in text)
        check(f"{script.name}: fails fast", "set -euo pipefail" in text)
        check(f"{script.name}: no hardcoded hostname",
              not re.search(r"https?://(?!\$)", text),
              "examples must take $API")
        check(f"{script.name}: key never inlined",
              "DATALAB-API-KEY: $DATALAB_API_KEY" in text or "$AUTH" in text)

        spec = EXPECT.get(script.name)
        if spec is None:
            check(f"{script.name}: has expectations in test_examples.py", False)
            continue

        with MockServer() as srv, tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "API": srv.url, "DATALAB_API_KEY": "test-key",
                   **spec["env"]}
            r = subprocess.run(["bash", str(script)], capture_output=True,
                               text=True, env=env, cwd=tmp)
            check(f"{script.name}: runs clean", r.returncode == 0,
                  (r.stderr or "")[-200:])
            for pattern in spec["stdout"]:
                check(f"{script.name}: output matches /{pattern}/",
                      bool(re.search(pattern, r.stdout)), r.stdout.strip()[:160])
            check(f"{script.name}: sent no POST", srv.posts == [])


if __name__ == "__main__":
    main()
    print(f"\n{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
