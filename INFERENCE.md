# Run Native Context Editing

[Recorded runs](https://dengyl20.github.io/native-context-editing/demo.html) · [Hugging Face weights](https://huggingface.co/SayaGugu/LongCat-Flash-Lite-Sparse-NCE) · [Training recipe](models/longcat/) · [Session code](nce/longcat.py) · [HTTP adapter](nce/inference.py)

## Replay a model run

```bash
python3 -m nce.inference
```

The local demo uses the first 40 turns of the published [MuJoCo run](docs/data/cases/tune-mjcf.json). It reconstructs the model’s edit envelopes from the recorded addresses and text, executes them, and checks the list of surviving addresses after every turn. It uses the observation excerpts in the interactive replay and the same zero-based turn numbers. [Turn 5](https://dengyl20.github.io/native-context-editing/demo.html?case=tune-mjcf&turn=5) condenses the baseline experiment. At [turn 28](https://dengyl20.github.io/native-context-editing/demo.html?case=tune-mjcf&turn=28), 21 edits reduce the context from 34,684 to 21,309 tokens. [Turn 36](https://dengyl20.github.io/native-context-editing/demo.html?case=tune-mjcf&turn=36) shows the next round of edits.

To inspect the prompts, add `--out replay.jsonl`. Each row contains the prompt before generation, the reconstructed body, the execution results and the prompt after the recorded observation arrives.

## Generate an edit with the checkpoint

Fetch the [NCE checkpoint](https://huggingface.co/SayaGugu/LongCat-Flash-Lite-Sparse-NCE) and use a model server with LongCat sparse attention, over-encoding and raw completions. The example below uses [SGLang’s server options](https://docs.sglang.io/docs/advanced_features/server_arguments) and the [LongCat model implementation](https://github.com/sgl-project/sglang/blob/d47bda7fda0359d5801c7c86486960edcbcb5ff6/python/sglang/srt/models/longcat_flash.py). Set tensor parallelism for your host. The weights occupy about 138 GB before the KV cache and execution buffers.

```bash
hf download SayaGugu/LongCat-Flash-Lite-Sparse-NCE --local-dir weights/longcat-nce
sglang serve --model-path weights/longcat-nce --served-model-name longcat-nce \
  --host 127.0.0.1 --port 30000 --tp-size 4 --context-length 65536 \
  --chunked-prefill-size 2048 --max-running-requests 2
```

In a second terminal, ask the model to edit a real coding session. Set `NCE_API_KEY` if your server requires authentication.

```bash
python3 -m nce.inference --base-url http://127.0.0.1:30000/v1 \
  --model longcat-nce --out generation.jsonl
```

This command reconstructs the unedited prefix just before turn 9 of [dual-buffer](docs/data/annotations/dual-buffer/raw.json), inserts a hard reminder and samples a new assistant turn. The model decides which edits to write. The CLI prints the status of each edit and the action for the harness. In the output file, `after` is the updated context before the next observation.

For your own session add `--input session.json --turn 12`. The CLI reads the first 11 completed turns. New annotations and CLI inputs count from turn 1. Use `--reminder soft` for an advisory signal or `--reminder none` to let the model act without a signal.

### Request and response

The runtime sends the fully rendered prompt to `POST /v1/completions`. It uses `skip_special_tokens=false` to keep the edits, `</longcat_s>` as the stop sequence and the LongCat think-off assistant prefix. The sampling defaults are temperature 1, top-p 0.95 and top-k 50. Each completion includes all edits and the action in a single turn.

An accepted edit changes the prefix. The next prompt contains the updated blocks and the visible action history. The control stream stays out of the action sent to the harness. When generation ends at the output-token limit, the runtime raises an error before committing the partial turn. Increase `--max-tokens` and retry the same prompt.

## Connect a coding harness

Use one `Session` per task. The model produces a visible action that your harness interprets. Pass the resulting observation back to the session.

```python
from nce.annotate import Observation
from nce.endpoint import Endpoint
from nce.inference import generate
from nce.longcat import Session
from nce.runtime import ReminderPolicy

model = Endpoint("http://127.0.0.1:30000/v1", "longcat-nce")
session = Session("You are a coding agent.", "Fix parse_duration('1h30m').")
policy = ReminderPolicy(budget=65536)

def next_action():
    event = generate(session, model, policy=policy)
    return event["step"]["action"]

def accept_tool_result(name, text):
    session.observe([Observation(name, text)])
```

Use `tools=` when creating the session to supply function declarations. Tool calls in the returned action use LongCat’s `<longcat_tool_call>` format. The harness owns tool execution. Attach results only to the action that produced them.

### Loopback HTTP service

```bash
python3 -m nce.inference --serve 8088 --base-url http://127.0.0.1:30000/v1 \
  --model longcat-nce --budget 65536
```

The service listens on `127.0.0.1`. Each `POST /turn` request carries its own history. `--budget` enables the reminder policy at 70% and 95% of the window. Add `--tokenizer weights/longcat-nce/tokenizer.json` with the optional Python `tokenizers` package for exact counting. The standard-library counter estimates lengths.

```bash
curl --fail http://127.0.0.1:8088/turn -H 'Content-Type: application/json' \
  -d '{"task":"Determine which test still fails.","history":[{"body":"Read the test summary.","observations":[{"tool":"test","text":"test_duration failed. The other 31 tests passed."}]}]}'
```

| Field | Meaning |
| --- | --- |
| `body` | Generated assistant body, including native edits |
| `reminder` | The signal used on this turn, if any |
| `step.action` | Visible output for the harness |
| `step.results` | Edit statuses, reasons and newly allocated addresses |
| `step.prefix_reusable` | Whether the next prompt can extend the cached prefix |

Send `body` and `reminder` back together in the new history entry, plus an `observations` array of the returned tool results. Replaying these records rebuilds the same addresses and applies earlier edits before the next generation.
