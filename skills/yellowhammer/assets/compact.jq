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
| del(.display_order, .creator_ids, .file_ObjectIds, .immutable_id,
      .revision, .revisions)
| .blocks = [ (.blocks_obj // {}) | to_entries[]
    | .value + {block_id: .key}
    | del(.bokeh_plot_data, .b64_encoded_image, .computed, .item_id,
          .collection_id, .available_models, .system_prompt)
    | if .blocktype == "chat"
      then {block_id, blocktype, n_messages: (.messages | length), omitted: true}
      else del(.messages) end ]
| del(.blocks_obj)
| .files = [ ($files // [])[] | {name, size, file_id: .immutable_id} ]
| .creators = [ (.creators // [])[].display_name ]
| .relationships = [ (.relationships // [])[] | {item_id, relation, type} ]
| with_entries(select(.value != null and .value != [] and .value != {} and .value != ""))
