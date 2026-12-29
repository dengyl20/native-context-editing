"""Normalize raw coding sessions. Tool calls are always data, including in replay."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..tokens import NCE_TOKENS
from .trajectory import Observation, Trajectory, Turn


def fingerprint(obj) -> str:
    payload = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def plain(text, where):
    require(isinstance(text, str), f"{where} must be text")
    require(not any(s in text for s in NCE_TOKENS) and "<longcat_" not in text
            and "</longcat_" not in text, f"{where} contains reserved tokens")
    return text


def _content(m):
    text = m.get("content")
    if text is None:
        return ""
    if isinstance(text, list):
        require(all(isinstance(p, dict) and p.get("type") in ("text", "input_text", "output_text")
                    and isinstance(p.get("text"), str) for p in text),
                "Use text content for each message part")
        text = "\n".join(p["text"] for p in text)
    return plain(text, "message content")


def _messages(data) -> Trajectory:
    messages = data["messages"]
    require(isinstance(messages, list) and all(isinstance(m, dict) for m in messages),
            "messages must be a list of objects")
    system, tasks, turns = [], [], []
    pending = {}
    for pos, m in enumerate(messages, 1):
        role, text = m.get("role"), _content(m)
        if role in ("system", "developer") and not turns and not tasks:
            system.append(text)
        elif role == "user" and not turns:
            tasks.append(text)
        elif role == "assistant":
            require(tasks, f"Message {pos} needs a user task first")
            require(not pending, f"Message {pos} follows an unanswered tool call")
            chunks = [text] if text else []
            for i, call in enumerate(m.get("tool_calls") or []):
                require(isinstance(call, dict), f"Invalid tool call at message {pos}")
                fn = call.get("function", call)
                require(isinstance(fn, dict), "Expected a function object")
                name = plain(fn.get("name"), "tool name")
                args = fn.get("arguments", {})
                if isinstance(args, str):
                    args = json.loads(args)
                require(name and isinstance(args, dict), "A tool call needs a name and JSON object")
                key = call.get("id", str(i))
                require(isinstance(key, str) and key not in pending, "Duplicate or invalid tool_call id")
                pending[key] = (i, name)
                body = json.dumps({"name": name, "arguments": args}, ensure_ascii=False,
                                  separators=(",", ":")).replace("</tool_call>", r"<\/tool_call>")
                chunks.append("<tool_call>" + body + "</tool_call>")
            turns.append(Turn("\n".join(chunks)))
        elif role == "tool" and turns:
            key = m.get("tool_call_id", next(iter(pending), None))
            require(not pending or key in pending, f"Unknown tool_call_id at message {pos}")
            # Preserve response order. Associate each result with its generating
            # call even when a batch completes out of order.
            index, name = pending.pop(key, (None, m.get("name")))
            require(name and (not m.get("name") or name == m["name"]),
                    f"Missing or inconsistent tool name at message {pos}")
            turns[-1].observations.append(Observation(name, text, call_index=index))
        elif role == "user" and turns:
            turns[-1].observations.append(Observation(None, text, "user"))
        else:
            raise ValueError(f"Unexpected role or order at message {pos}: {role!r}")
    require(not pending, "The last turn has unanswered tool calls")
    meta = {"tools": data["tools"]} if data.get("tools") else {}
    return Trajectory(data["id"], "\n\n".join(system), "\n\n".join(tasks), turns, meta)


def normalize(obj) -> Trajectory:
    """Accept canonical trajectories, chat-completion messages, or a message array."""
    if isinstance(obj, list):
        obj = {"messages": obj}
    require(isinstance(obj, dict), "Expected a trajectory object")
    data = dict(obj)
    if "id" not in data:
        data["id"] = "session-" + fingerprint(data)[:12]
    require(isinstance(data["id"], str) and data["id"].strip(), "Expected a non-empty string id")
    if "messages" in data:
        require("turns" not in data, "Supply one trajectory format")
        traj = _messages(data)
    else:
        data.setdefault("system", "")
        require(isinstance(data.get("turns"), list), "Expected turns or messages")
        try:
            traj = Trajectory.from_json(data)
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("Expected task, turns[].output and observations[].text") from exc
    plain(traj.system, "system")
    require(plain(traj.task, "task").strip() and traj.turns, "A task and at least one turn are required")
    for t, turn in enumerate(traj.turns, 1):
        require(turn.reminder is None, f"Turn {t} already contains a reminder")
        require(plain(turn.output, f"turn {t}").strip(), f"Empty assistant action at turn {t}")
        for obs in turn.observations:
            require(obs.role in ("tool", "user"), f"Unknown observation role at turn {t}")
            if obs.tool is not None:
                plain(obs.tool, "tool name")
            if obs.call_index is not None:
                require(type(obs.call_index) is int and obs.call_index >= 0, "Invalid call_index")
            plain(obs.text, f"observation at turn {t}")
    if "tools" in traj.meta:
        require(isinstance(traj.meta["tools"], list), "tools must be an array")
        plain(json.dumps(traj.meta["tools"], ensure_ascii=False), "tools")
    return traj


def read_inputs(path: Path):
    """Stream JSONL one trajectory per line. JSON files can contain a batch."""
    if path.suffix.lower() == ".jsonl":
        with path.open(encoding="utf-8") as f:
            for line_no, line in enumerate(f, 1):
                if line.strip():
                    try:
                        yield normalize(json.loads(line))
                    except ValueError as exc:
                        raise ValueError(f"{path}:{line_no}: {exc}") from exc
    else:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(doc, list) and doc and isinstance(doc[0], dict) and "role" not in doc[0]:
            for row in doc:
                yield normalize(row)
        else:
            yield normalize(doc)
