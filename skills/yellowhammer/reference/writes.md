# Writing to datalab

Read the write contract in `SKILL.md` first. Nothing here overrides it: **the user must
approve each write in the conversation before `--confirm` is passed.**

## The two-step ritual

```
scripts/dl_write.py create ITEM_ID --data @payload.json          # prints a plan, sends nothing
# show the plan, get approval, then:
DATALAB_WRITE_OK=1 scripts/dl_write.py create ITEM_ID --data @payload.json --confirm
```

`--data` accepts `@file.json`, `-` for stdin, or inline JSON. **Prefer a file**: inline
JSON in a shell command is a quoting minefield and makes the harness's approval dialog
unreadable.

## Guards

| Guard | Behaviour |
|---|---|
| dry run | the default; `--confirm` is the opt-in, not `--dry-run` |
| shared instance | writes to `identifier_prefix` `demo`/`public` refused unless `DATALAB_WRITE_OK=1` |
| create over existing | hard refusal — `/save-item/` would clobber silently |
| update | sends only the fields you supply; `/save-item/` merges server-side |
| delete | refuses anything not named `yhtest_*` without `--any-item` |

All refusals exit 7.

## Envelopes

These differ and are easy to reverse. `dl_write.py` handles them; direct Python must not
get them wrong:

```
create   POST /new-sample/   {"new_sample_data": {...item, "item_id":…, "type":…},
                              "generate_id_automatically": false}     -> 201
update   POST /save-item/    {"item_id": …, "data": {...}}            -> 200
delete   POST /delete-sample/{"item_id": …}                           -> 200
```

## Payload shape

Only `item_id` and `type` are structurally required; everything else is schema-driven.
A useful sample payload:

```json
{
  "name": "[yh-test] NaCoO2 pellet, 900C 12h",
  "chemform": "NaCoO2",
  "date": "2026-09-14",
  "description": "Transcribed from lab notebook p.44.",
  "synthesis_description": "Ground in agate mortar, pelletised, 900 C 12 h in air.",
  "synthesis_constituents": [
    {"item": {"item_id": "AN000301"}, "quantity": 1.06, "unit": "g"},
    {"item": {"item_id": "AA000065"}, "quantity": 2.41, "unit": "g"}
  ]
}
```

Constituents want **real `item_id`s**, not free text — look them up with `dl find`
first, so the new item joins the relationship graph. Note `quantity` and `unit` are
separate fields on write, even though compaction folds them together on read.

Naming a collection that does not exist will create it as a side effect. Say so in the
plan you show the user.

## Test items

Name them `yhtest_<date>_<suffix>` with a `[yh-test]` title prefix and a description
saying they are automated test data. This makes them identifiable in a shared instance
and is what `delete` requires by default.

To clean up, **list first, show the list, then delete one at a time**:

```sh
curl --config "$CFG" "$API/samples/" \
  | jq -r '.samples[] | select(.item_id | startswith("yhtest_")) | .item_id'
```

Show that list to the user and get approval for it. Then delete each id
individually — one `--confirm` per item.

Do **not** pipe that list into `xargs ... --confirm`. SKILL.md forbids looping
`--confirm` for a reason: a single approval would then cover an unbounded number of
deletions, and if the filter or the listing is wider than you expected, the blast
radius is the whole instance.
