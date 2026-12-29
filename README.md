<div align="center">

<img src="assets/longcat-lockup.svg" alt="LongCat" height="44">

# Native Context Editing

*Editing as Language: Teaching LLM Agents a Grammar for Native Context Editing*

[**arXiv**](https://arxiv.org/abs/2610.25550) &nbsp; · &nbsp; [**Project&nbsp;page**](https://dengyl20.github.io/native-context-editing/) &nbsp; · &nbsp; [**Film&nbsp;·&nbsp;2:10**](https://dengyl20.github.io/native-context-editing/#video)

</div>

NCE teaches an agent to **drop, rewrite and append** blocks of its own context as it works. Across four coding benchmarks at 256K, LongCat NCE raises mean task success from **48.3% to 53.9%** and uses **36% fewer tokens** per task than harness compaction.

<a href="docs/static/img/paper-figure-1.png">
  <img src="docs/static/img/paper-figure-1.png" width="100%" alt="Figure 1. An agent edits a read and a failing test log. The plot compares success and tokens per task across four context budgets.">
</a>

<p align="center"><sub><b>Figure 1.</b> One editing turn in a coding task (left) and task success versus token cost (right). <a href="#results">See the results</a>.</sub></p>

<p align="center">
  <a href="https://dengyl20.github.io/native-context-editing/#video">
    <img src="docs/static/videos/nce-poster-play.jpg" width="100%" alt="Play Editing as Language, the 2 minute 10 second project film">
  </a>
</p>

<p align="center">
  <b><a href="https://dengyl20.github.io/native-context-editing/#video">Editing as Language</a></b> &nbsp;·&nbsp; 2:10 &nbsp;·&nbsp; With sound<br>
  <sub><a href="https://dengyl20.github.io/native-context-editing/?t=13#video">00:13&nbsp;Idea</a> &nbsp; &nbsp; <a href="https://dengyl20.github.io/native-context-editing/?t=33#video">00:33&nbsp;Grammar</a> &nbsp; &nbsp; <a href="https://dengyl20.github.io/native-context-editing/?t=64#video">01:04&nbsp;Training</a> &nbsp; &nbsp; <a href="https://dengyl20.github.io/native-context-editing/?t=86#video">01:26&nbsp;Results</a></sub>
</p>

## Results

At a 256K budget, NCE improves average success by **5.6 percentage points on LongCat** and **4.5 points on Qwen** over harness compaction. Mean tokens per task fall by 36% and 15%, respectively.

[![Success rate and tokens per task for LongCat and Qwen on four benchmarks at a 256K budget](docs/static/img/readme/results.png)](https://dengyl20.github.io/native-context-editing/#results)

<details>
<summary><b>Benchmark scores, token counts and smaller context budgets</b></summary>

Each pair gives success (%) and tokens per task (millions). **Comp.** denotes harness compaction. **Tools** uses tool calls trained on the same edits as NCE.

**LongCat-Flash-Lite-Sparse · 256K**

| Benchmark | Comp. | Tools | NCE |
|---|---|---|---|
| Terminal-Bench 2.0 | 32.6 / 6.62 | 32.6 / 6.38 | **38.2 / 4.60** |
| SWE-bench Verified | 65.2 / 4.07 | 62.4 / 3.40 | **70.0 / 2.70** |
| SWE-bench Multilingual | 56.0 / 10.83 | 54.3 / 10.93 | **62.3 / 6.12** |
| SWE-bench Pro | 39.4 / 9.50 | 39.7 / 8.46 | **44.9 / 6.42** |
| **Average** | 48.3 / 7.76 | 47.3 / 7.29 | **53.9 / 4.96** |

**Qwen3.6-35B-A3B · 256K**

| Benchmark | Comp. | NCE |
|---|---|---|
| Terminal-Bench 2.0 | 38.2 / 2.98 | **43.8 / 3.04** |
| SWE-bench Verified | 69.8 / 2.92 | **74.0 / 2.19** |
| SWE-bench Multilingual | 58.0 / 5.12 | **64.3 / 4.13** |
| SWE-bench Pro | 43.6 / 5.82 | **45.3 / 4.92** |
| **Average** | 52.4 / 4.21 | **56.9 / 3.57** |

**Terminal-Bench 2.0 · LongCat success (%) by context budget**

| Budget | Comp. | Tools | NCE |
|---|---|---|---|
| 256K | 32.6 | 32.6 | **38.2** |
| 128K | 25.8 | 30.3 | **34.8** |
| 64K | 27.0 | 29.2 | **32.6** |
| 48K | 20.2 | 27.0 | **30.3** |

NCE at 64K matches the 32.6% success rate of both baselines at 256K on Terminal-Bench 2.0.

</details>

## What NCE is

An agent working on a long task accumulates files, tool results and intermediate decisions. NCE gives each observation a stable two-token address. Alongside its next action, the model can emit edits that refer to these addresses. The runtime applies them and renders the next prompt from the updated blocks.


```text
S_{t+1} = Execute(S_t, e_t) ⊕ (a_t, b_t)
```

After applying edits `e_t` to context `S_t`, the runtime adds the action `a_t` and its observation `b_t`. The model writes the edit and the action in the same generation.

## The grammar

[![A drop operator and a two-token address inside an edit envelope remove block 4](docs/static/img/readme/grammar.png)](spec/grammar.md)

To drop block 4, the model copies its address inside one edit envelope.

```text
<ctx><op_drop><sid_hi_00><sid_lo_04></ctx>
```

The high digit is `4 // 32 = 0` and the low digit is `4 % 32 = 4`. The grammar uses **70 special tokens**.

| Tokens | Count | Meaning |
|---|---|---|
| `sid_hi_00`…`sid_hi_31` + `sid_lo_00`…`sid_lo_31` | 64 | Address pair, naming 1,024 blocks. |
| `<op_drop>`, `<op_rewrite>`, `<op_append>` | 3 | The three operators. |
| `<ctx>`, `</ctx>` | 2 | Envelope delimiters. Every edit is wrapped in exactly one pair. |
| `<m_ro>` | 1 | Lock marker. The runtime locks the system prompt at the start of a session. |

<details>
<summary><b>Execution rules and context reminders</b></summary>

- An edit contains one operator. A `drop` takes one or more addresses, a `rewrite` takes one address and replacement text, and an `append` takes a new note.
- The runtime checks the syntax, issued addresses and locks. It skips malformed edits and duplicates within the turn.
- A rewrite of a retired block becomes an append with status `applied_as_append`.
- The runtime removes the envelopes from the action history and keeps the rationale and action. It rerenders the prompt after an edit. A turn without edits can reuse the prefix cache.
- Both NCE and tool-call editing receive a soft reminder at 70% of the budget and a hard reminder at 95%.

</details>

<details>
<summary><b>Use the Python runtime in an agent loop</b></summary>

Run the [grammar example](examples/01_token_grammar.py) with `python3 examples/01_token_grammar.py`. In the example below, two reads arrive. The model drops the first and rewrites the second into a short diagnosis.

```python
from nce import Runtime, encode_address

rt = Runtime(budget=64_000)                      # 64K budget, reminders enabled
rt.add_block("system", "You are a coding agent.", locked=True)
rt.add_block("user", "Fix parse_duration('1h30m') in the timeparse package.")
first  = rt.add_block("tool", "src/timeparse/core.py:9:def parse_duration(text): ...",
                      tool_name="read")
second = rt.add_block("tool", "src/timeparse/core.py:9:def parse_duration(text): ...",
                      tool_name="read")

output = (
    "The composite branch is now visible. The first read is superseded.\n"
    f"<ctx><op_drop>{encode_address(first.address)}</ctx>\n"
    f"<ctx><op_rewrite>{encode_address(second.address)} "
    "src/timeparse/core.py:9 parse_duration() sums per-unit terms. "
    "'1h30m' still returns 1800, since the minute term is divided by 60 twice.</ctx>\n"
    "Let me add the regression test."
)

step = rt.step(output)
for r in step.results:
    print(r.edit.op, r.status, r.reason)   # drop applied None / rewrite applied None
print(step.action_text)                     # rationale and action, envelopes removed
print(rt.prompt())                          # the next prompt, from the new state
```

`rt.step` returns the action text and one result per edit. In a harness, pass that action to the environment and add the new observation.

```python
rt = Runtime(budget=128_000)
rt.add_block("system", system_prompt, locked=True)
rt.add_block("user", task)
while not done:
    output = model(rt.prompt())
    step = rt.step(output)                       # edits executed, action recorded
    observation = environment(step.action_text)  # the action is what the harness sees
    rt.add_block("tool", observation, tool_name="bash")
```

Pass a tokenizer with `Runtime(..., counter=nce.render.hf_counter(tok))` for exact token counts. The default `approx_tokens` estimates them. [More examples](examples/) cover streaming, edit traces and segment boundaries.

</details>

## See it work

<p align="center">
  <a href="https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&amp;turn=14&amp;view=edits&amp;block=12"><img src="docs/static/img/readme/annotation-demo.png" width="364" alt="Open the annotation demo. A test log shrinks from 3,531 to 273 tokens at turn 14."></a>
  <a href="https://dengyl20.github.io/native-context-editing/demo.html?case=tune-mjcf&amp;turn=28"><img src="docs/static/img/readme/inference-replay.png" width="364" alt="Open the inference replay. An agent tuning a MuJoCo simulation frees 13,375 tokens at turn 28."></a>
</p>

- **[Annotation demo](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&turn=14&view=edits&block=12)** · Compare the original test output and its rewrite, then inspect the [training targets](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&turn=14&view=segments).
- **[Inference replay](https://dengyl20.github.io/native-context-editing/demo.html?case=tune-mjcf&turn=28)** · Step through the agent’s edits and see the next prompt. [Browse the runs](https://dengyl20.github.io/native-context-editing/demo.html).

<details>
<summary><b>Four inference runs and their peak context sizes</b></summary>

Each link starts at an editing turn. Use **Copy turn link** to share the current step.

| Recorded run | Benchmark | Peak tokens with NCE | Without edits |
| --- | --- | ---: | ---: |
| [Tune a MuJoCo model · turn 28](https://dengyl20.github.io/native-context-editing/demo.html?case=tune-mjcf&turn=28) | Terminal-Bench 2.0 | 35,086 | 54,015 |
| [Fix a Django admin URL · turn 37](https://dengyl20.github.io/native-context-editing/demo.html?case=django-14855&turn=37) | SWE-bench Verified | 75,734 | 123,551 |
| [Fix Valkey cluster output · turn 22](https://dengyl20.github.io/native-context-editing/demo.html?case=valkey-790&turn=22) | SWE-bench Multilingual | 49,997 | 58,381 |
| [Edit a million-row CSV · turn 11](https://dengyl20.github.io/native-context-editing/demo.html?case=large-scale-text-editing&turn=11) | Terminal-Bench 2.0 | 40,214 | 49,973 |

The [recordings](docs/data/cases/) include token counts for the same actions with editing disabled. The Valkey row covers turns 0–30 of a 197-turn run.

</details>

## Install and quick start

Use Python 3.9+ and the standard library to rebuild a training example and replay a model run.

```bash
git clone https://github.com/dengyl20/native-context-editing.git
cd native-context-editing
python3 -m nce.annotate
python3 -m nce.inference
```

- **Annotation.** Open `build/dual-buffer/reader.html` to inspect the 20-turn video player session and its four training segments.
- **Inference.** The replay checks which context blocks survive each of the first 40 turns of the MuJoCo run.

[Annotation guide](ANNOTATION.md) · [Inference guide](INFERENCE.md) · [Python examples](examples/) · [Release v0.2.0](https://github.com/dengyl20/native-context-editing/releases/tag/v0.2.0)

## Model weights

[**SayaGugu/LongCat-Flash-Lite-Sparse-NCE**](https://huggingface.co/SayaGugu/LongCat-Flash-Lite-Sparse-NCE) is the LongCat checkpoint from the paper. It has 69B parameters, with 3B active per token. The 26 safetensors shards occupy about 138.3 GB.

```bash
python3 -m pip install huggingface_hub
hf download SayaGugu/LongCat-Flash-Lite-Sparse-NCE --local-dir weights/longcat-nce
python3 models/longcat/verify.py weights/longcat-nce
```

The verifier checks file hashes, tensor shapes and token IDs. For annotation alone, [download the tokenizer](models/longcat/README.md#download). To run the model, follow the [serving instructions](INFERENCE.md#generate-an-edit-with-the-checkpoint) and [connect a coding agent](INFERENCE.md#connect-a-coding-harness).

[Training recipe](models/longcat/README.md#training-recipe) · [Hyperparameters](models/longcat/training.json) · [Weights and tokenizer](https://huggingface.co/SayaGugu/LongCat-Flash-Lite-Sparse-NCE/tree/main) · [Base model](https://huggingface.co/meituan-longcat/LongCat-Flash-Lite-Sparse)

## The annotation pipeline

[Browse the 100 traces](https://dengyl20.github.io/native-context-editing/annotation.html) · [Download the ZIP · 7.8 MB](https://github.com/dengyl20/native-context-editing/releases/download/v0.2.0/coding-traces-100.zip) · [Inspect the files](docs/data/annotations/) · [Teacher prompts](nce/annotate/prompts/)

The collection covers 11 programming languages and 2,232 turns. Each session pairs a raw trajectory with teacher decisions, annotated actions, training segments and token counts. Together the 1,515 edits yield 258 segments.

### Start with one coding session

An agent replaces the frame buffer in a video player. Five tests fail. The full log helps the agent locate the bug, then a short summary preserves the failures for the next round.

[![A 3,531-token test log becomes a 273-token summary that opens the next training segment](assets/annotation.svg)](ANNOTATION.md#a-worked-example)

1. **Read the [raw action and its result](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&turn=11&view=raw).** The log from turn 11 enters the context as block 12.
2. **Find the [last use of the log](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&turn=14&view=release&block=12).** The offline teacher checks later actions and marks the log eligible for editing after turn 12.
3. **Inspect [the rewrite at turn 14](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&turn=14&view=edits&block=12).** The online teacher rewrites the log and drops four other results. The runtime executes the edits.
4. **Compare [segments 2 and 3](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&turn=15&view=segments).** The edit closes segment 2. Segment 3 begins with the summary at the original address.

For a case where the teacher revises its decision, follow [block 7 through review](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&turn=17&view=release&block=7) and [its eventual rewrite](https://dengyl20.github.io/native-context-editing/annotation.html?trace=dual-buffer&turn=17&view=edits&block=7).

### Reproduce or extend the collection

```bash
# Rebuild the 100 examples and compare all 258 training segments.
python3 -m nce.annotate --all-examples --check

# Annotate a new session with the built-in teachers and open run/reader.html.
python3 -m nce.annotate examples/data/toy_trajectory.json --html -o run
```

Substitute your own [JSON or JSONL trace](ANNOTATION.md#annotate-a-new-session) for the sample file. The guide covers [model teachers](ANNOTATION.md#use-a-self-hosted-teacher), audits, token IDs and loss masks.

## Repository guide

| Path | Contents |
| --- | --- |
| [`nce/annotate/`](nce/annotate/) | Input conversion, release analysis, teacher adapters, live replay, audit and CLI |
| [`nce/longcat.py`](nce/longcat.py) | LongCat template, training segments and token-level masks |
| [`nce/inference.py`](nce/inference.py) | Recorded model replay, live completions and a loopback HTTP service |
| [`nce/runtime.py`](nce/runtime.py) | The grammar interpreter, reminder policy and model-neutral session |
| [`models/longcat/`](models/longcat/) | Hugging Face checkpoint, integrity checks and training hyperparameters |
| [`examples/`](examples/) | Five small scripts covering the grammar, runtime and distillation |
| [`docs/`](docs/) | Project page, annotation reader and four recorded inference runs |
| [`tests/`](tests/) | Conformance fixtures and end-to-end tests |

## Spec and conformance

The [vocabulary](spec/tokens.md), [grammar](spec/grammar.md) and [execution semantics](spec/semantics.md) define the language. Use the [conformance guide](spec/conformance.md) and [JSON fixtures](tests/fixtures/) to check a second implementation.

```bash
python3 -m unittest discover -s tests -v
```

## Citation

```bibtex
@misc{deng2026nce,
  title         = {Editing as Language: Teaching {LLM} Agents
                   a Grammar for Native Context Editing},
  author        = {Yunlong Deng and Yan Li and Xing Hu and Yida Zhu
                   and Sean Du and Weiyang Liu and Guangyi Chen},
  year          = {2026},
  eprint        = {2610.25550},
  archivePrefix = {arXiv},
  primaryClass  = {cs.AI},
  url           = {https://github.com/dengyl20/native-context-editing}
}
```

[arXiv:2610.25550](https://arxiv.org/abs/2610.25550). Maintained citation metadata lives in [`CITATION.cff`](CITATION.cff).

## License

[NCE](LICENSE) and the [LongCat base model](models/longcat/LICENSE) use the MIT license.
