#!/usr/bin/env bash
# Smoke test against a live datalab instance.
#
#   ./tests/smoke.sh                 reads + write guards (sends nothing)
#   ./tests/smoke.sh --read-only     skip the write-guard section
#
# Most of this skill is documentation, so most of what is worth testing is that
# the documented API facts are still true. If one of these fails, a reference
# file is wrong, which is worse than a broken script.
set -uo pipefail
cd "$(dirname "$0")/.."

ENV=skills/yellowhammer/scripts/dl_env.py
pass=0; fail=0
ok(){ pass=$((pass+1)); printf '  ok   %s\n' "$1"; }
bad(){ fail=$((fail+1)); printf '  FAIL %s\n' "$1"; }
check(){ if eval "$2" >/dev/null 2>&1; then ok "$1"; else bad "$1"; fi; }

# Exactly the preflight SKILL.md documents -- if this breaks, the docs are wrong.
set -a; . ./.env 2>/dev/null; set +a
[ -n "${DATALAB_API_KEY:-}" ] || { echo "no DATALAB_API_KEY; see .env.example"; exit 2; }
API=${DATALAB_URL:-https://demo-api.datalab-org.io}; API=${API%/}
D=$(curl -sS "$API" | sed -n 's/.*x_datalab_api_url" content="\([^"]*\)".*/\1/p' | head -1)
API=${D:-$API}
# No space after the colon, so this survives eval in check() unquoted.
AUTH="-H DATALAB-API-KEY:$DATALAB_API_KEY"

echo "== A. credentials =="
check "documented .env format parses"     "[ ${#DATALAB_API_KEY} -gt 20 ]"
check "key is not quoted in .env"         "! grep -qE '^DATALAB_API_KEY=[\"'\"'\"']' .env"
check "UI-or-API url resolves to the API" "curl -sS '$API/info' | jq -e .data.attributes.server_version"
check "authenticates"                     "curl -sS $AUTH '$API/get-current-user/' | jq -e .display_name"
check ".env is gitignored"                "git check-ignore -q .env"

echo "== B. documented API facts =="
# Each of these is asserted somewhere in reference/. If one breaks, the docs lie.
check "/samples/ keys its list 'samples'"        "curl -sS $AUTH '$API/samples/' | jq -e '.samples|length>0'"
check "/starting-materials/ keys it 'items'"     "curl -sS $AUTH '$API/starting-materials/' | jq -e '.items|length>0'"
check "/collections needs no trailing slash"     "curl -sS $AUTH '$API/collections' | jq -e 'has(\"data\")'"
check "/info/blocks still lists xrd"             "curl -sS $AUTH '$API/info/blocks' | jq -e '[.data[].id]|index(\"xrd\")'"
check "listings carry creators and nblocks"      "curl -sS $AUTH '$API/samples/' | jq -e '.samples[0]|has(\"creators\") and has(\"nblocks\")'"

echo "== C. the relationship claim =="
# The central documented fact: /item-graph is the only complete edge source.
curl -sS $AUTH "$API/item-graph" -o /tmp/yh_graph.json 2>/dev/null
got=$(jq -r '[.edges[].data] as $e
  | [$e[]|select(.source=="AN000811").target] as $a
  | ($a + [$e[]|select([.source]|inside($a)).target]) | unique - ["AN000811"]
  | map(select(startswith("NMC811"))) | sort | join(" ")' /tmp/yh_graph.json)
[ "$got" = "NMC811_e1 NMC811_e1_c2 NMC811_e1_c3" ] \
  && ok "item-graph descends to the sample and both cells" \
  || bad "item-graph traversal gave: '$got'"
# ...and that parent_items alone would NOT have found them, which is why we say so.
kids=$(curl -sS $AUTH "$API/get-item-data/NMC811_e1_c2" | jq -r '.parent_items|length')
[ "$kids" = "0" ] \
  && ok "parent_items is indeed incomplete (still true)" \
  || bad "parent_items now reports $kids parents - reference/data-model.md may be stale"

echo "== D. compaction filter =="
raw=$(curl -sS $AUTH "$API/get-item-data/jdb2_e1_c1" | wc -c)
cmp=$(curl -sS $AUTH "$API/get-item-data/jdb2_e1_c1" | jq -c -f skills/yellowhammer/assets/compact.jq | wc -c)
if [ "$cmp" -gt 0 ] && [ $((raw / cmp)) -ge 5 ]; then ok "compact.jq reduces >=5x ($raw -> $cmp)"
else bad "compact.jq only $((raw / (cmp==0?1:cmp)))x"; fi
check "compact.jq keeps file_id"   "curl -sS $AUTH '$API/get-item-data/jdb2_e1_c1' | jq -f skills/yellowhammer/assets/compact.jq | jq -e '.files[0].file_id'"
check "compact.jq keeps refcode"   "curl -sS $AUTH '$API/get-item-data/jdb2_e1_c1' | jq -f skills/yellowhammer/assets/compact.jq | jq -e .refcode"
check "compact.jq censuses chat"   "curl -sS $AUTH '$API/get-item-data/jdb2_e1_c1' | jq -f skills/yellowhammer/assets/compact.jq | jq -e '[.blocks[]|select(.blocktype==\"chat\")]|length>0'"

if [ "${1:-}" != "--read-only" ]; then
echo "== E. write preview (read-only by construction) =="
PLAN="python3 skills/yellowhammer/scripts/dl_plan.py"
# The strongest assertion available: the previewer issues no request with a body.
check "dl_plan makes no request with a body" \
  "python3 -c \"import ast;t=ast.parse(open('skills/yellowhammer/scripts/dl_plan.py').read());import sys;sys.exit(0 if not [n for n in ast.walk(t) if isinstance(n,ast.Call) and any(k.arg=='data' for k in n.keywords)] else 1)\""
check "no write-capable script is shipped" \
  "! ls skills/yellowhammer/scripts/dl_write.py 2>/dev/null"
out=$($PLAN update NMC811_e1 --data '{"name":"probe"}' 2>&1)
grep -q "Nothing has been sent" <<<"$out" && ok "preview states nothing was sent"  || bad "no 'nothing sent' line"
grep -q "SHARED PUBLIC"        <<<"$out" && ok "shared-instance warning shown"     || bad "no shared warning"
grep -q "$API"                 <<<"$out" && ok "preview names the instance"        || bad "preview omits instance"
grep -q "curl"                 <<<"$out" && ok "preview prints the command to run" || bad "no curl command printed"
out=$($PLAN delete NMC811_e1 2>&1)
grep -q "NOT a yhtest_" <<<"$out" && ok "delete of real data is flagged"   || bad "no real-data warning"
grep -q "not reversible" <<<"$out" && ok "delete irreversibility flagged"  || bad "no irreversibility warning"
out=$($PLAN create NMC811_e1 --data '{"name":"x"}' 2>&1)
grep -q "ALREADY EXISTS" <<<"$out" && ok "create-over-existing is flagged" || bad "no overwrite warning"
# The item must be untouched by all of the above.
nm=$(curl -sS $AUTH "$API/get-item-data/NMC811_e1" | jq -r .item_data.name)
[ "$nm" = "NMC-811 electrode films" ] && ok "previews left the item unchanged" || bad "item changed: $nm"
fi

echo "== F. portability =="
python3 tests/test_skill.py >/dev/null 2>&1 && ok "SKILL.md passes the harness intersection" || bad "SKILL.md contract"
check "no stale wrapper references" "! grep -rqE 'dl_plot|scripts/dl ' skills/"

rm -f /tmp/yh_graph.json
echo; echo "$pass passed, $fail failed"; [ "$fail" -eq 0 ]
