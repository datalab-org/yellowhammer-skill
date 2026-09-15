# Reduce a /get-item-data response to something worth putting in a context window.
#
#   curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/get-item-data/$ID" | jq -f assets/compact.jq
#
# Typical reduction is 10-15x; on an item carrying chat history it is far more,
# because bokeh_plot_data and b64_encoded_image dominate and are pure noise here.
#
# Descended from process_item_for_chat() in yue-here/yellowhammer. What it keeps
# that the original dropped, and why:
#   file_id  - you cannot GET /files/{id}/{name} without it, so bare filenames
#              are unactionable the moment you want the data
#   refcode  - the stable identifier a human pastes from the UI
#   block_id - required to address a block later
#   chat blocks become a census rather than vanishing, so "5 blocks" stays true
# Empty-value pruning deliberately keeps 0 and false: full_percent 0 means the
# bottle is empty, which is a fact.

.item_data
| .files as $files
# file_id -> filename, so block references read as names rather than opaque ids
| ([($files // [])[] | {key: (.immutable_id | tostring), value: .name}] | from_entries) as $names
| del(.display_order, .creator_ids, .file_ObjectIds, .immutable_id,
      .revision, .revisions)
| .blocks = [ (.blocks_obj // {}) | to_entries[]
    | .value + {block_id: .key}
    | del(.bokeh_plot_data, .b64_encoded_image, .computed, .item_id,
          .collection_id, .available_models, .system_prompt)
    | if .blocktype == "chat"
      then {block_id, blocktype, n_messages: (.messages | length), omitted: true}
      else del(.messages)
           # Both spellings occur: multi-file block types use file_ids.
           | (((.file_ids // []) + (if .file_id then [.file_id] else [] end))
              | map($names[tostring] // tostring)) as $f
           | if ($f | length) > 0 then .files = $f else . end
           | del(.file_id, .file_ids)
      end ]
| del(.blocks_obj)
| .files = [ ($files // [])[] | {name, size, file_id: .immutable_id} ]
| .creators = [ (.creators // [])[].display_name ]
| .relationships = [ (.relationships // [])[] | {item_id, relation, type} ]
# Fold unit into quantity: removes a key, and removes any chance of the unit
# being read separately from the number it belongs to.
| reduce ("synthesis_constituents", "positive_electrode",
          "negative_electrode", "electrolyte") as $k (.;
    if (.[$k] | type) == "array"
    then .[$k] |= [ .[] | if .unit then .quantity = ((.quantity | tostring) + " " + .unit)
                                        | del(.unit) else . end ]
    else . end)
| with_entries(select(.value != null and .value != [] and .value != {} and .value != ""))
