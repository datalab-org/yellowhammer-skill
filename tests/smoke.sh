#!/usr/bin/env bash
# End-to-end smoke test against a live datalab instance.
#
#   ./tests/smoke.sh                 reads + write guards (sends nothing)
#   ./tests/smoke.sh --read-only     skip the write-guard section
#
# Every assertion is an exit-code or jq -e check, so a false or null fails.
set -uo pipefail

cd "$(dirname "$0")/.."
DL=./skills/yellowhammer/scripts/dl
DW=./skills/yellowhammer/scripts/dl_write.py
URL="${DATALAB_URL:-https://demo-api.datalab-org.io}"
pass=0; fail=0

ok()   { pass=$((pass+1)); printf '  ok   %s\n' "$1"; }
bad()  { fail=$((fail+1)); printf '  FAIL %s\n' "$1"; }
check(){ if eval "$2" >/dev/null 2>&1; then ok "$1"; else bad "$1"; fi; }

# macOS has no coreutils `timeout`. This matters more than it looks: the whole
# point of section B is proving a missing key TERMINATES, so the guard against a
# regression reintroducing getpass must itself be reliable.
with_timeout() {
  local secs=$1; shift
  "$@" & local pid=$!
  ( sleep "$secs"; kill -9 $pid 2>/dev/null ) & local watcher=$!
  wait $pid 2>/dev/null; local rc=$?
  kill -9 $watcher 2>/dev/null; wait $watcher 2>/dev/null
  return $rc
}

echo "== A. reachability (no auth) =="
check "/info responds"            "curl -sf --max-time 15 '$URL/info' | jq -e '.data.attributes.server_version'"
check "/info/blocks lists xrd"    "curl -sf --max-time 15 '$URL/info/blocks' | jq -e '[.data[]|.attributes.id//.id]|index(\"xrd\")'"

echo "== B. failure modes terminate (the anti-getpass gate) =="
# A regression reintroducing an interactive prompt would hang forever; the
# external timeout turns that into a test failure instead of a wedged suite.
with_timeout 20 env -u DATALAB_API_KEY -u DEMO_DATALAB_API_KEY DATALAB_ENV_FILE=none \
  $DL ls samples >/dev/null 2>&1
rc=$?; [ "$rc" -eq 2 ] && ok "missing key exits 2, no hang" || bad "missing key: exit $rc, wanted 2"
with_timeout 30 env DATALAB_API_KEY=deadbeefdeadbeef DATALAB_ENV_FILE=none \
  $DL ls samples >/dev/null 2>&1
rc=$?; [ "$rc" -eq 4 ] && ok "bad key exits 4" || bad "bad key: exit $rc, wanted 4"
$DL get definitely_not_a_real_item >/dev/null 2>&1
rc=$?; [ "$rc" -eq 3 ] && ok "unknown item exits 3" || bad "unknown item: exit $rc, wanted 3"

echo "== C. reads =="
check "whoami authenticates"      "$DL whoami | jq -e '.display_name'"
check "whoami hides the key"      "! $DL whoami | grep -qi 'api.key\"*: *\"[A-Za-z0-9]\{16\}'"
check "sync indexes items"        "$DL sync | jq -e '.n_items > 5'"
check "ls returns JSONL"          "test \$($DL ls starting_materials | wc -l) -ge 5"
check "find by barcode"           "$DL find --barcode AN000811 | jq -e '.item_id == \"AN000811\"'"

echo "== D. the graph gate =="
# Shape, not exact ids: the demo instance is shared and writable by others.
got=$($DL graph AN000811 --dir down --depth 3 --types samples cells --format ids 2>/dev/null | sort | tr '\n' ' ')
case "$got" in
  *NMC811_e1*NMC811_e1_c2*NMC811_e1_c3*) ok "graph descends to the sample and both cells" ;;
  *) bad "graph traversal returned: '$got'" ;;
esac
n=$($DL graph AN000811 --dir down --depth 3 --types samples cells --format ids 2>/dev/null | wc -l | tr -d ' ')
[ "$n" -ge 3 ] && ok "at least 3 descendants ($n)" || bad "only $n descendants; parent_items-style traversal would give 1"

echo "== E. compaction budget =="
raw=$($DL get jdb2_e1_c1 --level raw --stdout 2>/dev/null | wc -c)
cmp=$($DL get jdb2_e1_c1 --level compact --stdout 2>/dev/null | wc -c)
if [ "$cmp" -gt 0 ] && [ $((raw / cmp)) -ge 5 ]; then
  ok "compaction >=5x on a chat-heavy item ($raw -> $cmp)"
else
  bad "compaction only $((raw / (cmp==0?1:cmp)))x ($raw -> $cmp)"
fi

echo "== F. file selection is precise =="
check "ext-class xrd picks .dat"  "$DL files ls NMC811_e1 --ext-class xrd | jq -e '.ext == \".dat\"'"
check "ext-class xrd skips .jpg"  "! $DL files ls NMC811_e1 --ext-class xrd | grep -q '\.jpg'"

if [ "${1:-}" != "--read-only" ]; then
echo "== G. write guards (nothing is sent) =="
# Strip DATALAB_WRITE_OK for this whole section. Without it, a user who set the
# variable (reference/writes.md tells them to, and load_env reads it from .env)
# would have the --confirm probe below actually create an item on the live
# instance. smoke.sh is allowlisted in .claude/settings.json while dl_write.py
# sits behind `ask`, so that would also be a route to an unprompted mutation --
# exactly the read/write split this repo is built around.
DW="env -u DATALAB_WRITE_OK $DW"
out=$($DW create yhtest_smoke_guard --data '{"name":"[yh-test] guard"}' 2>&1)
grep -q "DRY RUN" <<<"$out" && ok "dry run is the default" || bad "no DRY RUN banner"
grep -q "SHARED PUBLIC" <<<"$out" && ok "shared-instance warning shown" || bad "no shared-instance warning"
grep -q "$URL" <<<"$out" && ok "plan names the instance" || bad "plan omits the instance URL"
$DW create yhtest_smoke_guard --data '{"name":"x"}' --confirm >/dev/null 2>&1
rc=$?; [ "$rc" -eq 7 ] && ok "confirm refused without DATALAB_WRITE_OK (exit 7)" || bad "shared guard: exit $rc, wanted 7"
$DW delete NMC811_e1 >/dev/null 2>&1
rc=$?; [ "$rc" -eq 7 ] && ok "delete refuses a non-test item (exit 7)" || bad "delete guard: exit $rc, wanted 7"
$DW create NMC811_e1 --data '{"name":"x"}' >/dev/null 2>&1
rc=$?; [ "$rc" -eq 7 ] && ok "create refuses to overwrite (exit 7)" || bad "overwrite guard: exit $rc, wanted 7"
fi

echo "== R. regressions (issues found in review) =="
check "ls collections does not crash"  "$DL ls collections"
$DL raw /info --param novalue >/dev/null 2>&1
rc=$?; [ "$rc" -eq 1 ] && ok "raw --param without = exits 1, no traceback" || bad "raw --param: exit $rc, wanted 1"
check "filenames are URL-quoted"       "grep -q 'quote_path' skills/yellowhammer/scripts/dl.py"
check "update sends only the payload"  "! grep -q '{\*\*existing, \*\*payload}' skills/yellowhammer/scripts/dl_write.py"
check "writes use a redirect-free opener" "grep -q '_write_opener' skills/yellowhammer/scripts/_dlwrite.py"
check "empty graph is never cached"    "grep -q 'if graph is not None' skills/yellowhammer/scripts/dl.py"
check "graph fallback exists"          "grep -q 'def reconstruct_graph' skills/yellowhammer/scripts/dl.py"
check "reference does not loop --confirm" "! grep -qE '^\s*scripts/dl ls.*xargs.*--confirm' skills/yellowhammer/reference/writes.md"
# The graph fallback must reach the same descendants as /item-graph, or a
# degraded run silently answers a different question.
got=$(python3 -c "
import sys; sys.path.insert(0,'skills/yellowhammer/scripts')
import _dlcore as c, dl
c.load_env(); cl=c.Client()
g=dl.reconstruct_graph(cl,900)
h,_=dl.traverse(g,'AN000811','down',3,{'samples','cells'})
print(' '.join(sorted(x['id'] for x in h)))
" 2>/dev/null)
[ "$got" = "NMC811_e1 NMC811_e1_c2 NMC811_e1_c3" ] \
  && ok "graph fallback matches /item-graph" || bad "fallback gave: '$got'"

echo "== H. skill portability =="
python3 tests/test_skill.py >/dev/null 2>&1 && ok "SKILL.md passes the harness intersection" || bad "SKILL.md contract"

echo
echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
