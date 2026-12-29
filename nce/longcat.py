"""The LongCat NCE training template and inference session, in think-off mode.

A segment starts with a snapshot of live blocks followed by action history.
Subsequent observations and turns extend the segment in interaction order.
An executed edit closes the segment. The next snapshot uses the new state.
"""
from __future__ import annotations

import json
import re

from .annotate.inputs import plain, require
from .distill import Segment
from .grammar import parse_output
from .runtime import REMINDER_TEXT, apply_output
from .state import State
from .tokens import LOCKED, NCE_TOKENS, encode_address

OPEN = "<longcat_assistant><longcat_think>\n\n</longcat_think>\n"
CLOSE = "</longcat_s>"
THINK_OFF = " /think_off "
CALL = re.compile(r"<tool_call>(.*?)</tool_call>", re.S)

PREAMBLE = """# Managing your context

Keep the information you need for the next steps. Once a result has served its
purpose, clean it up before continuing the task. Replace bulky results with
short, faithful summaries. Remove empty results, receipts and superseded
details. When several results support one conclusion, record it in a single
note. Preserve file paths, identifiers, line numbers, signatures, numeric
values and commands that still matter.

Handle all the finished work in one pass. Keep anything you may still need.
You may decline an advisory reminder if little can be cleaned up. When the
context is close to its limit, clean up everything that is safe to release."""


def _json(value):
    return json.dumps(value, ensure_ascii=False)


def declarations(tools):
    if not tools:
        return ""
    out = ["<longcat_tool_declare>\n# Tools\nYou have access to the following tools:\n\n"]
    seen = set()
    for tool in tools:
        namespace = tool.get("type", "function")
        if namespace not in seen:
            out.append(f"## Tool namespace: {namespace}\n\n")
            seen.add(namespace)
        fn = tool["function"]
        out.append("### Tool name: " + fn["name"] + "\n")
        out.append("Description: " + fn.get("description", "") + "\n\n")
        out.append("InputSchema: " + _json(fn.get("parameters", {})) + "\n\n")
    out.append("**Note**: For each function call, output the function name and arguments within the "
               "following XML format:\n<longcat_tool_call>{function-name}\n"
               "<longcat_arg_key>{arg-key-1}</longcat_arg_key>\n"
               "<longcat_arg_value>{arg-value-1}</longcat_arg_value>\n"
               "<longcat_arg_key>{arg-key-2}</longcat_arg_key>\n"
               "<longcat_arg_value>{arg-value-2}</longcat_arg_value>\n...\n"
               "</longcat_tool_call>\n</longcat_tool_declare>")
    return "".join(out)


def _call(match):
    try:
        item = json.loads(match[1])
    except ValueError:
        return match[0]
    if not isinstance(item, dict) or not isinstance(item.get("name"), str):
        return match[0]
    args = item.get("arguments", {})
    require(isinstance(args, dict), "Tool arguments must be a JSON object")
    out = ["<longcat_tool_call>" + item["name"] + "\n"]
    for key, value in args.items():
        value = value if isinstance(value, str) else _json(value)
        out.append(f"<longcat_arg_key>{key}</longcat_arg_key>\n")
        out.append(f"<longcat_arg_value>{value}</longcat_arg_value>\n")
    return "".join(out) + "</longcat_tool_call>\n"


def render_output(output):
    """Convert canonical actions and group adjacent edit envelopes as in SFT."""
    # Consecutive canonical calls have a line separator. LongCat emits
    # that newline as part of the closing tag of each tool call.
    output = output.replace("</tool_call>\n<tool_call>", "</tool_call><tool_call>")
    parsed = parse_output(output)
    require(not parsed.stray_tokens and len(parsed.well_formed) == len(parsed.edits),
            "Malformed control stream in a training target")
    if not parsed.raws:
        return CALL.sub(_call, output)
    start = output.index(parsed.raws[0])
    lead = output[:start]
    rest = output[start:]
    for raw in parsed.raws:
        require(rest.startswith(raw), "Expected edits between rationale and action")
        rest = rest[len(raw):].lstrip("\n")
    return lead + "".join(parsed.raws) + CALL.sub(_call, rest)


def render_block(block):
    head = encode_address(block.address) + (LOCKED if block.locked else "")
    if block.role == "system":
        body = block.meta.get("tools", "") + "<longcat_system>" + block.text
    elif block.role == "tool" and block.tool_name:
        body = ("<longcat_observation><longcat_tool_response>" + block.tool_name
                + "\n" + block.text + "</longcat_tool_response>")
    elif block.role in ("user", "tool"):
        body = "<longcat_user>" + block.text
    else:
        body = block.text
    return head + body + block.meta.get("suffix", "")


class Session:
    """One runtime per conversation. Pass only the new observations to observe()."""

    def __init__(self, system, task, tools=(), *, preamble=PREAMBLE):
        self.state = State()
        self.history = []
        self.pieces = []
        self.turn = 1
        self.fresh = True
        system = "\n\n".join(part for part in (system, preamble) if part)
        sys_block = self.state.add_block("system", plain(system, "system"), locked=True)
        sys_block.meta["tools"] = declarations(tools)
        self.state.add_block("user", plain(task, "task")).meta["suffix"] = THINK_OFF

    def observe(self, observations):
        for i, obs in enumerate(observations):
            b = self.state.add_block(obs.role, plain(obs.text, "observation"), tool_name=obs.tool)
            following = observations[i + 1].role if i + 1 < len(observations) else "assistant"
            if ((b.role == "tool" and following != "tool")
                    or (b.role == "user" and following == "assistant")):
                b.meta["suffix"] = THINK_OFF
            if not self.fresh:
                self.pieces.append((render_block(b), 0))

    def snapshot(self, state=None):
        state = self.state if state is None else state
        return "".join(render_block(b) for b in state.live_blocks()) + "".join(self.history)

    def context(self, reminder=None):
        text = self.snapshot() if self.fresh else "".join(p[0] for p in self.pieces)
        return text + ("<longcat_user>" + REMINDER_TEXT[reminder] if reminder else "")

    def prompt(self, reminder=None):
        return self.context(reminder) + OPEN

    def step(self, body, reminder=None):
        """Accept the generated body between the assistant prefill and EOS."""
        if self.fresh:
            self.pieces = [(self.snapshot(), 0)]
            self.fresh = False
        if reminder:
            self.pieces.append(("<longcat_user>" + REMINDER_TEXT[reminder], 0))
        self.pieces.append((OPEN + body + CLOSE, 1))
        parsed = parse_output(body)
        step = apply_output(self.state, body)
        visible = body
        for raw in parsed.raws:
            visible = visible.replace(raw, "", 1)
        if step.stray_tokens:
            visible = step.action_text
        self.history.append(OPEN + visible + CLOSE)
        self.fresh = step.executed
        self.turn += 1
        return step


class LongCatFormat:
    """Adapter for budget selection and the two annotation replays."""
    render_block = staticmethod(render_block)
    render_output = staticmethod(render_output)

    @staticmethod
    def open_session(traj):
        return Session(traj.system, traj.task, traj.meta.get("tools", ()))


LONGCAT = LongCatFormat()
BUDGETS = (32 * 1024, 48 * 1024, 64 * 1024, 128 * 1024)


def distill_longcat(traj):
    """Emit (text, loss) pieces including assistant open and close in each target."""
    session = Session(traj.system, traj.task, traj.meta.get("tools", ()))
    first, segments = 1, []
    for t, turn in enumerate(traj.turns, 1):
        body = render_output(turn.output)
        step = session.step(body, turn.reminder)
        require(all(r.status == "applied" for r in step.results),
                f"Invalid training edit at turn {t}")
        if step.executed or t == traj.T:
            segments.append(Segment(traj.id, len(segments), first, t, session.pieces[:],
                                    sum(r.executed for r in step.results)))
            first = t + 1
        session.observe(turn.observations)
    return segments


def tokenizer_from_file(path):
    """Optional Hugging Face Tokenizers integration. Count only supplied text."""
    import tokenizers

    tok = tokenizers.Tokenizer.from_file(str(path))
    if not hasattr(tok, "encode"):
        tok = tok.compile()
    for control in NCE_TOKENS + [CLOSE, "<longcat_assistant>", "<longcat_user>"]:
        ids = tok.encode(control, add_special_tokens=False).ids
        require(len(ids) == 1 and tok.id_to_token(ids[0]) == control,
                f"Expected one dedicated token for {control}")
    return tok


def tokenize(segment, tokenizer):
    """Check boundaries against a single encoding before exposing any labels."""
    ids, mask = [], []
    for text, loss in segment.pieces:
        encoded = tokenizer.encode(text, add_special_tokens=False).ids
        ids.extend(encoded)
        mask.extend([loss] * len(encoded))
    require(ids == tokenizer.encode(segment.text, add_special_tokens=False).ids,
            f"Tokenizer merged across a span in segment {segment.index}")
    return {"id": f"{segment.trajectory_id}#{segment.index}", "input_ids": ids,
            "loss_mask": mask, "labels": [i if flag else -100 for i, flag in zip(ids, mask)]}
