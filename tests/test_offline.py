"""Offline tests. No network, no credentials, no particular datalab instance.

The live suite this replaces depended on one person's API key and on specific
items existing in one deployment, so it could not be run by anyone else. These
run anywhere.

    python3 tests/test_offline.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"
SKILL = ROOT / "skills" / "yellowhammer"
sys.path.insert(0, str(ROOT / "tests"))
from mockapi import MockServer  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  ok   {name}")
    else:
        failed += 1
        print(f"  FAIL {name}" + (f"  ({detail})" if detail else ""))


def jq(filt_file, target):
    out = subprocess.run(["jq", "-f", str(filt_file), str(target)],
                         capture_output=True, text=True)
    if out.returncode:
        return None
    return json.loads(out.stdout)


def test_compaction():
    print("== compaction ==")
    src = json.loads((FIX / "item.json").read_text())
    got = jq(SKILL / "assets" / "compact.jq", FIX / "item.json")
    check("compact.jq runs", got is not None)
    if got is None:
        return
    raw, small = len((FIX / "item.json").read_text()), len(json.dumps(got))
    check("reduces the payload", small < raw, f"{raw} -> {small}")

    # Things that must survive, each because losing them broke something real.
    check("keeps refcode", got.get("refcode") == "inst:ABCDEF")
    check("keeps file_id on files", got["files"][0].get("file_id") == "f1")
    check("keeps file size", got["files"][0].get("size") == 727835)
    check("keeps block_id", all("block_id" in b for b in got["blocks"]))
    check("keeps 0 values (full_percent)", got.get("full_percent") == 0,
          "an empty bottle is a fact")

    # Things that must be dropped, because they are enormous.
    blob = json.dumps(got)
    check("drops bokeh_plot_data", "bokeh_plot_data" not in blob)
    check("drops b64_encoded_image", "b64_encoded_image" not in blob)
    check("drops revisions", "revisions" not in got)

    # Behaviours that regressed once already when this moved Python -> jq.
    by_id = {b["block_id"]: b for b in got["blocks"]}
    check("maps file_ids to names (multi-file block)",
          by_id["b1"].get("files") == ["pattern.dat"], str(by_id["b1"].get("files")))
    check("maps file_id to name (single-file block)",
          by_id["b2"].get("files") == ["photo.jpg"], str(by_id["b2"].get("files")))
    check("censuses chat rather than dropping it",
          by_id["b3"].get("n_messages") == 3 and len(got["blocks"]) == 3)
    check("folds unit into quantity",
          got["synthesis_constituents"][0].get("quantity") == "400.0 mg",
          str(got["synthesis_constituents"][0].get("quantity")))
    check("drops the separate unit key", "unit" not in got["synthesis_constituents"][0])
    check("does not mutate its input",
          json.loads((FIX / "item.json").read_text()) == src)


def test_graph_traversal():
    print("== graph traversal (the jq in reference/recipes.md) ==")
    prog = ('[.edges[].data] as $e '
            '| [$e[] | select(.source==$r).target] as $a '
            '| ($a + [$e[] | select([.source] | inside($a)).target]) | unique - [$r]')
    out = subprocess.run(["jq", "-r", "--arg", "r", "starting_mat_01", prog + " | .[]",
                          str(FIX / "item-graph.json")], capture_output=True, text=True)
    got = sorted(x for x in out.stdout.split() if x)
    check("descends two levels",
          got == ["b1", "b3", "example_cell_01", "example_cell_02", "example_sample_01"],
          str(got))
    # Block nodes are noise for relationship questions and must be filterable.
    blocks = {n["data"]["id"] for n in
              json.loads((FIX / "item-graph.json").read_text())["nodes"]
              if n["data"].get("type") == "blocks"}
    items = [g for g in got if g not in blocks]
    check("items only, once block nodes are excluded",
          items == ["example_cell_01", "example_cell_02", "example_sample_01"], str(items))


def test_preview_sends_nothing():
    print("== dl_plan is read-only ==")
    with MockServer() as srv:
        env = {**os.environ, "DATALAB_URL": srv.url, "DATALAB_API_KEY": "test-key",
               "DATALAB_ENV_FILE": "none"}
        for action, args in [("create", ["new_item_id"]),
                             ("update", ["example_sample_01"]),
                             ("delete", ["example_sample_01"])]:
            cmd = [sys.executable, str(SKILL / "scripts" / "dl_plan.py"), action, *args]
            if action != "delete":
                cmd += ["--data", '{"name":"probe"}']
            r = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=ROOT)
            check(f"{action} preview succeeds", r.returncode == 0, r.stderr[:120])
            check(f"{action} says nothing was sent", "Nothing has been sent" in r.stdout)
            check(f"{action} names the instance", srv.url in r.stdout)
        check("no POST reached the server", srv.posts == [],
              f"{len(srv.posts)} posts: {srv.posts}")

    # Guard-rail warnings, which are advisory but must still appear.
    with MockServer() as srv:
        env = {**os.environ, "DATALAB_URL": srv.url, "DATALAB_API_KEY": "test-key",
               "DATALAB_ENV_FILE": "none"}
        r = subprocess.run([sys.executable, str(SKILL / "scripts" / "dl_plan.py"),
                            "create", "example_sample_01", "--data", '{"name":"x"}'],
                           capture_output=True, text=True, env=env, cwd=ROOT)
        check("create over an existing item is flagged", "ALREADY EXISTS" in r.stdout)
        r = subprocess.run([sys.executable, str(SKILL / "scripts" / "dl_plan.py"),
                            "delete", "example_sample_01"],
                           capture_output=True, text=True, env=env, cwd=ROOT)
        check("delete warns it is irreversible", "not reversible" in r.stdout)
        check("delete of a non-test item is flagged", "NOT a yhtest_" in r.stdout)
        check("no POST reached the server", srv.posts == [])


def test_env_handling():
    print("== .env handling ==")
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / ".env").write_text('DATALAB_URL="http://x"\nDATALAB_API_KEY="abc"\n')
        r = subprocess.run([sys.executable, str(SKILL / "scripts" / "dl_plan.py"),
                            "update", "x", "--data", "{}"],
                           capture_output=True, text=True, cwd=d,
                           env={k: v for k, v in os.environ.items()
                                if k not in ("DATALAB_URL", "DATALAB_API_KEY")})
        check("a quoted .env value is refused by name", "is quoted" in r.stderr, r.stderr[:100])
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run([sys.executable, str(SKILL / "scripts" / "dl_plan.py"),
                            "update", "x", "--data", "{}"],
                           capture_output=True, text=True, cwd=d,
                           env={k: v for k, v in os.environ.items()
                                if k not in ("DATALAB_URL", "DATALAB_API_KEY")})
        check("missing credentials name the file to create", ".env" in r.stderr)
        check("missing credentials warn against pasting the key",
              "transcript" in r.stderr)


if __name__ == "__main__":
    test_compaction()
    test_graph_traversal()
    test_preview_sends_nothing()
    test_env_handling()
    print(f"\n{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
