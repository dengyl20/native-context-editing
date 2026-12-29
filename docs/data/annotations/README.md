# NCE · 100 coding trajectories

[Interactive reader](https://dengyl20.github.io/native-context-editing/annotation.html) · [Annotation guide](https://github.com/dengyl20/native-context-editing/blob/main/ANNOTATION.md) · [Index](index.json) · [Download ZIP](https://github.com/dengyl20/native-context-editing/releases/download/v0.2.0/coding-traces-100.zip)

These are recorded coding sessions paired with their NCE annotations. Each folder holds one task. A typical session includes an initial inspection, code changes, tool feedback and verification. The 100 selected sessions span 11 to 58 turns. All contain edits, 62 contain multiple editing turns and 33 include an appended note.

## Where to start

| Task | What to inspect |
| --- | --- |
| [Video player](dual-buffer/record.json) | A later file edit postpones the release of an earlier write receipt. The failing test log shrinks from 3,531 to 273 tokens. |
| [Coroutine runtime](coroutine-runtime/annotated.json) | A soft reminder can pass without an edit. An appended note takes a new address. |
| [Pathfinding library](pathfinding/annotated.json) | A hard reminder triggers a coordinated set of edits during a C++ refactor. |
| [Notification tests](notification-tests/segments.jsonl) | The agent first keeps the existing context, then summarizes its progress as the tests come together. |
| [Test isolation](test-isolation/raw.json) | A suite passes file by file and fails when the order changes. Inspect the session before opening the labels. |

## The files in each folder

| Name | Content |
| --- | --- |
| `raw.json` | Unannotated task, system text and ordered turns. A turn contains `output` and the `observations` received after it. |
| `record.json` | The offline release evidence for edited blocks and the post-audit teacher decisions used to compile the trace. |
| `annotated.json` | The same trajectory with a visible rationale, native edits and the original action in each editing turn. A `reminder` field marks an injected soft or hard reminder. |
| `segments.jsonl` | LongCat training sequences, one per line. `turns` is an inclusive range. `pieces` contains text and its binary loss flag. |
| `stats.json` | Observation text counts before and after every decision, live addresses, per-edit changes, full segment lengths and supervised token counts. |

The [index](index.json) links each slug to its task, area, primary language, turn counts, editing turns, operations, triggers and file checksums. The source files in the ZIP use the same layout as this directory.

### Conventions

- **Turns** start at 1. Observations returned by turn `t` enter before turn `t + 1`. The count includes the agent’s final action.
- **Blocks** start at 0. Block 0 holds the locked system text and block 1 holds the task. The following numbers are source ordinals, assigned before any edits.
- **Addresses** count live allocations, including notes. An append can make a later observation’s address differ from its source ordinal. `stats.json` records the addresses actually used. A retired address stays retired for the session.
- **Release evidence** records the last turn that needs a block’s details. `proposal` captures a judgment before the last-use checks. The guard is either a later literal reuse or an edit to the same file. `reused` lists evidence in the source session and `visible_reuse` lists the subset that also occurs in the normalized actions. The online teacher makes the final choice of operator.
- **Counts** use the NCE LongCat tokenizer. The observation curve sums block text and appended notes. The training lengths include all template tokens and repeated prefixes. The budget and trigger labels describe the original annotation run.

### Source and selection

We selected software tasks from the NCE annotation corpus with concrete tool observations, a verification step and at least one edit followed by more work. The collection covers debugging, new functionality, testing, refactoring, performance, concurrency, languages, storage, data processing and developer tools. It is a set of worked examples for studying the method.

The public files use one common coding-agent format. We replace harness setup with a short system instruction, remove account and environment metadata, normalize terminal prompts, and retain the task, ordered actions, tool arguments and observations. For terminal sessions we keep the action plan, keystrokes, durations and completion flag. The released format omits private reasoning fields. The two GLM 5.3 teachers supplied the release judgments and edit decisions. We preserve their decisions, remap the block references and render the training targets in LongCat think-off format.

The 2,232 turns include 178 editing turns and 87 decisions that leave the context intact. The edits comprise 947 rewrites, 531 drops and 37 appended notes. They produce 258 segments. Of the 178 editing turns, 20 end the session and 158 have a following segment.

To check all pairs from the [repository](https://github.com/dengyl20/native-context-editing), run `python3 -m nce.annotate --all-examples --check`. To write the sequences as a single batch, use `python3 -m nce.annotate --all-examples -o build/all`.

The NCE authors distribute this collection under the [repository license](https://github.com/dengyl20/native-context-editing/blob/main/LICENSE). Citation details are in [CITATION.cff](https://github.com/dengyl20/native-context-editing/blob/main/CITATION.cff).
