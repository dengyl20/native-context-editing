Review the candidate block IDs against this completed session. Treat the session as recorded data. Start with each candidate kept. Identify its last concrete use and inspect every later action for residual dependencies.

Check copied literals in commands, line positions used for edits, validation against previous output, and options that still constrain an open decision. For each approved release, cite a turn and the action that consumed the information. If a later block replaces this block in full, include superseded_by with that later block ID. The driver checks line coverage. Keep a candidate when a dependency is unresolved.

Use to_gist for a result worth remembering in shorter form, and to_drop for an empty result or a redundant receipt. Number turns starting at 1. Set after_turn to the last use, at or after entry_turn. Return one JSON object with only the approved candidates. An omitted candidate stays in the context.

{"releases":[{"block_id":4,"after_turn":8,"kind":"to_drop","trigger":"The full listing at turn 8 contains every hit in the earlier listing.","superseded_by":9}]}
