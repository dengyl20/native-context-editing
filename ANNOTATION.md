# From a coding trace to NCE training data

[Explore 100 traces](https://dengyl20.github.io/native-context-editing/annotation.html) · [Download the collection](https://github.com/dengyl20/native-context-editing/releases/download/v0.2.0/coding-traces-100.zip) · [Teacher prompts](nce/annotate/prompts/) · [Model weights](https://huggingface.co/SayaGugu/LongCat-Flash-Lite-Sparse-NCE) · [Training recipe](models/longcat/)

A coding agent often needs a test log twice. First it needs the full stack trace to find the bug. After it changes the code, the test names and failure locations may be enough. NCE teaches the agent to make that change to its own context and carry on working.

Run the following command from the repository root with Python 3.9 or newer.

```bash
python3 -m nce.annotate
```

It replays the video player example offline. The compiler reads the [raw trace](docs/data/annotations/dual-buffer/raw.json) and [teacher decisions](docs/data/annotations/dual-buffer/record.json), resolves addresses and executes the edits. It compares the result with the published annotated trace and checks every training segment. Open `build/dual-buffer/reader.html` in your browser to step through it offline.

| File | Contents |
| --- | --- |
| `raw.jsonl` | One normalized session per input |
| `report.jsonl` | Release evidence, decisions, edit turns and audit results |
| `annotated.jsonl` | Accepted sessions with native edits and reminders |
| `segments.jsonl` | One causal sequence per line, split into text pieces with a loss flag |
| `summary.json` | Input, acceptance, turn and segment counts |
| `tokens.jsonl` | Token IDs, loss masks and labels when `--tokenizer` is supplied |

## A worked example

[![The test output at block 12 before and after its rewrite](assets/annotation.svg)](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&turn=14&view=edits&block=12)

The task is to replace the frame buffer in a Vue video player. The agent reads the component, writes a new playback engine and runs `npm test`. Five of 32 tests fail.

1. **Give observations addresses.** The [result of turn 11](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&turn=11&view=raw) enters before turn 12 as block 12. At this point its address is `<sid_hi_00><sid_lo_12>`. The system is locked. Each tool result has its own address. Earlier assistant actions stay in the history.
2. **Identify the last use.** At turn 12 the agent adds `getCurrentWindowMs` and changes frame repetition. The offline teacher [marks the test log available](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&turn=14&view=release&block=12) after this turn. The agent starts another test run at turn 13.
3. **Edit the live state.** At turn 14 a soft reminder arrives. The online teacher drops four redundant results and rewrites the log into 273 tokens. The summary keeps the five failures, the missing method and the exact assertion at `tests/dual-buffer.spec.ts:196:35`. Across all five edits the observation text falls from 12,711 to 8,782 tokens. [Inspect this decision](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&turn=14&view=edits&block=12).
4. **Continue under the new prefix.** The edit closes segment 2. [Segment 3](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&turn=15&view=segments) opens at turn 15 with the summary at the same address. The agent checks the remaining failures, adjusts jitter measurement and playback limits, then reruns the tests. All 32 pass.

A second block shows why the offline check matters. The teacher first proposed dropping the write receipt for `DualBufferEngine.ts` after turn 7. The path and `MAX_PLAY_FRAMES` appear in later actions. The check moves the release to the end of turn 16, and the online teacher rewrites the block at turn 17. [Follow block 7](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&view=release&turn=17&block=7).

| Segment | Turns | Tokens | Supervised tokens |
| --- | ---: | ---: | ---: |
| 1 | 1–9 | 18,024 | 5,632 |
| 2 | 10–14 | 21,822 | 3,513 |
| 3 | 15–17 | 24,608 | 3,806 |
| 4 | 18–20 | 17,264 | 515 |

The chart counts text in live tool results and notes. Segment counts include every rendered token, including the locked system block, task, history, addresses and targets.

### Inspect the transition in Python

```python
from nce import encode_address
from nce.annotate.recorded import load_example
from nce.longcat import distill_longcat

raw, annotated, report = load_example("dual-buffer")
segments = distill_longcat(annotated)
assert report["edit_turns"] == [9, 14, 17, 20]

target = segments[1].supervised()
prefix, loss = segments[2].pieces[0]
assert "<op_rewrite>" + encode_address(12) in target
assert loss == 0 and "5 failed / 27 passed" in prefix
assert encode_address(9) not in prefix
assert "<ctx>" not in prefix
print(annotated.turns[13].output)
```

## Annotate a new session

Pass a JSON file containing a session or an array of sessions. For a batch, use JSONL with a distinct `id` per session. The deterministic teachers run locally.

```bash
python3 -m nce.annotate examples/data/toy_trajectory.json --html -o build/fresh
python3 -m nce.annotate docs/data/annotations/dual-buffer/raw.json -o build/rules
```

For your own data, substitute the path to your file. Add `--html` to view the accepted sessions in a standalone reader. It embeds the traces, scripts and fonts locally. The following minimal record illustrates the input shape. Short sessions can yield an ordinary segment with no edits.

```json
{
  "id": "duration-parser",
  "messages": [
    {"role": "system", "content": "You are a coding agent."},
    {"role": "user", "content": "Check how long 1h30m is in seconds."},
    {"role": "assistant", "tool_calls": [
      {"id": "a", "type": "function", "function": {
        "name": "shell", "arguments": {"command": "python -c 'print(3600 + 30 * 60)'"}
      }}
    ]},
    {"role": "tool", "tool_call_id": "a", "content": "5400"},
    {"role": "assistant", "content": "1h30m is 5,400 seconds."}
  ]
}
```

[The input adapter](nce/annotate/inputs.py) accepts a message array, an object with `messages` and optional `tools`, or the [turn-based format](docs/data/annotations/README.md). It pairs parallel results by tool-call ID, accepts arguments as objects or JSON strings and preserves user follow-ups. Supply text content. The driver treats recorded commands as data throughout.

### Use a self-hosted teacher

Serve an instruction model with an OpenAI-compatible `/v1/chat/completions` endpoint. The released labels use GLM 5.3. Set `NCE_API_KEY` in the environment if the endpoint requires authentication. A fresh run sends the input to the endpoint you specify.

```bash
python3 -m nce.annotate session.jsonl --teacher model \
  --base-url http://127.0.0.1:8000/v1 --model glm-5.3 \
  --max-tokens 8192 -o build/model-labels
```

Each prompt asks for a JSON object. The offline context must fit the whole session plus the response. Each online call starts a fresh conversation with the live blocks at that turn. The [model adapters](nce/annotate/teachers.py) check the response schema, address eligibility and turn boundaries. Choose a fresh output directory for each run. A malformed batch leaves the destination untouched.

## How the pipeline decides

| Stage | Evidence and output |
| --- | --- |
| [Block assignment](nce/annotate/trajectory.py) | Source blocks start at zero. The system and task enter at turn 1. Results of turn `t` enter at `t + 1`. |
| [Forward pass](nce/annotate/prompts/forward.md) | Read the full session. Cite the action that consumed each result, distinguish summary from drop, and mark up to two subgoal milestones. |
| [Nomination](nce/annotate/prompts/nominate.md) and [review](nce/annotate/prompts/review.md) | Revisit kept results, abandoned branches, continuation messages and observations whose literals stop appearing. Check the cited replacement against distinctive lines. |
| [Release checks](nce/annotate/release.py) | Trace rare literals through later actions and tool arguments. Hold a read through the last edit to that file and a blueprint through the turn that implements it. Reuse can postpone a drop and turn it into a summary. |
| [Online teacher](nce/annotate/prompts/online.md) | Show the trigger and current blocks with eligibility markers. The teacher writes a rationale and edits, or declines. Run the edits immediately so the next decision sees the resulting state. |
| [Final audit](nce/annotate/audit.py) | Check grounding, premature removal, savings and edit density. Recheck earlier releases when a later supporting summary is removed. Keep the original actions and observations in order. |
| [Training sequences](nce/longcat.py) | Close a segment on an executed editing turn. Rebuild the next prefix from live blocks and visible action history. Keep the trailing segment if work continues. |

**Release timing.** A release after turn `k` first permits editing at turn `k + 1`. A source ordinal stays fixed. The live address is allocated as the agent runs. An appended note takes an address of its own, so later source ordinals and live addresses can differ. [The replay compiler](nce/annotate/replay.py) resolves them at the point of use.

**Budget and triggers.** For fresh LongCat annotation the driver selects the largest viable tier from 32K, 48K, 64K and 128K, with K = 1,024. The unedited peak must reach the 70% soft line and the irreducible remainder must fit. Milestones still apply when no tier qualifies. Soft and hard reminders use 70% and 95% of the window. Each trigger has a two-turn cooldown. At a soft reminder or milestone, at least 8% of the context must be editable before an online call and at least 8% must be freed to accept the decision. A summary becomes eligible again at 400 tokens. The driver keeps counts separate from the teacher prompts.

**Audit and masks.** An editing turn must free at least 3% of its context. A hard reminder without a surviving edit discards the trajectory, as does editing on more than six turns that together exceed 15% of the session. Discarded sessions appear in the report. The LongCat format assigns loss 0 to prefixes, observations, reminders and the thinking-mode marker. It assigns loss 1 to the complete assistant turn, from the opening role tag through the closing token. These examples use think-off mode.

**Tokenization.** By default, fresh runs estimate token lengths with the standard library. Supply the released tokenizer for exact counts, token IDs and labels. The encoder checks that concatenating the separately encoded spans gives exactly the same IDs as encoding the full sequence. Masked labels are `-100`. The optional `--format reference` selects the model-neutral text format in [the language specification](spec/).

```bash
python3 -m pip install huggingface_hub tokenizers==0.22.1
hf download SayaGugu/LongCat-Flash-Lite-Sparse-NCE tokenizer.json --local-dir build/tokenizer
python3 -m nce.annotate --all-examples --tokenizer build/tokenizer/tokenizer.json -o build/tokenized
```

## Reproduce the collection

```bash
python3 -m nce.annotate --list
python3 -m nce.annotate --example coroutine-runtime
python3 -m nce.annotate --all-examples --check
python3 -m nce.annotate --all-examples -o build/all
```

Replaying an example uses its archived release points, triggers and accepted edits. Fresh annotation computes new ones. The full check reconstructs 100 sessions, 2,232 turns, 178 editing turns and 258 segments. With the checkpoint tokenizer, the segments contain 5,725,504 tokens, including 1,257,137 supervised tokens.

Continue with the [inference guide](INFERENCE.md) to see the model apply edits at generation time.
