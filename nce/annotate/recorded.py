"""Compile archived teacher labels against a raw trajectory, one decision at a time.

The collection stores the accepted teacher decisions separately from both the
unannotated inputs and the expected outputs. Block numbers in a decision are
source ordinals. The runtime assigns addresses as it ingests observations and
notes, so an append can change the address of every subsequent observation.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..grammar import Append, Drop, Rewrite
from .inputs import fingerprint, normalize, plain, require
from .release import Context
from .replay import Op, Replayer, compose_output
from .trajectory import Trajectory, Turn

COLLECTION = Path(__file__).resolve().parents[2] / "docs/data/annotations"


def read_json(path):
    return path.read_text(encoding="utf-8")


def catalog():
    return json.loads(read_json(COLLECTION / "index.json"))


def compile_record(traj: Trajectory, record: dict):
    """Compile, execute, and check the post-audit decisions for this exact input."""
    require(record["id"] == traj.id and record["raw_sha256"] == fingerprint(traj.to_json()),
            "Teacher record and raw trajectory do not match")
    ctx = Context(traj)
    rp = Replayer(ctx)
    released = {}
    for row in record["releases"]:
        b, k = row["block"], row["after_turn"]
        require(type(b) is int and 1 < b < len(ctx.blocks) and b not in released,
                "Unknown, protected, or duplicate release")
        require(type(k) is int and ctx.blocks[b].entry_turn <= k < ctx.T, "Invalid release turn")
        require(row["kind"] in ("drop", "rewrite"), "Unknown release kind")
        released[b] = k

    schedule = {}
    for row in record["decisions"]:
        t = row["turn"]
        require(type(t) is int and max(schedule, default=0) < t <= traj.T,
                "Expected strictly increasing decision turns")
        require(row["trigger"] in ("milestone", "soft", "hard"), "Unknown trigger")
        if "reminder" in row:
            require(row["reminder"] in ("soft", "hard") and row["trigger"] == row["reminder"],
                    "Inconsistent reminder")
        schedule[t] = row

    turns, log, edit_turns = [], [], []
    for t, turn in enumerate(traj.turns, 1):
        row = schedule.get(t, {})
        reminder = row.get("reminder")
        if reminder:
            rp.add_reminder(reminder)
        ops, envelopes, targets, resolved = [], [], set(), []
        for e in row.get("edits", []):
            op = e["op"]
            require(op in ("drop", "rewrite", "append"), "Unknown operation")
            text = None
            if op != "drop":
                text = plain(e["text"], "edit text").strip()
                require(text, "Empty summary")
            ref = None
            item = dict(e)
            if op == "append":
                require("block" not in e, "Append creates a new block")
                edit = Append(text)
            else:
                block = e["block"]
                require(type(block) is int and released.get(block, ctx.T) < t,
                        f"Block {block} is still protected at turn {t}")
                ref = f"b{block}"
                addr = rp.addr_of.get(ref)
                require(addr in rp.state.blocks and addr not in targets,
                        f"Missing or repeated target {ref} at turn {t}")
                targets.add(addr)
                item["address"] = addr
                edit = Drop((addr,)) if op == "drop" else Rewrite(addr, text)
            envelopes.append(edit.to_text())
            ops.append(Op(op, ref, text))
            resolved.append(item)
        note = plain(row.get("note", ""), "rationale")
        require(not ops or note.strip(), "An editing turn needs a rationale")
        require(row.get("trigger") != "hard" or ops, "Hard reminder left unanswered")
        output = compose_output(note, envelopes, turn.output)
        step = rp.finish_turn(t, output, ops)
        require(len(step.results) == len(ops) and all(r.status == "applied" for r in step.results),
                f"Replay failed at turn {t}")
        if ops:
            edit_turns.append(t)
        if row:
            for item, result in zip(resolved, step.results):
                if result.new_address is not None:
                    item["address"] = result.new_address
            log.append({**row, "edits": resolved})
        turns.append(Turn(output, turn.observations, reminder))
    require(not (len(edit_turns) > 6 and len(edit_turns) > traj.T * 0.15),
            "Edit density exceeds the trajectory filter")
    output = Trajectory(traj.id, traj.system, traj.task, turns, {**traj.meta, "budget": record["budget"]})
    report = {**record, "decisions": log, "edit_turns": edit_turns, "discarded": False}
    return output, report


def load_example(example_id):
    matches = [row for row in catalog() if row["id"] == example_id]
    require(len(matches) == 1, f"Unknown example {example_id!r}. List examples with --list.")
    directory = COLLECTION / example_id
    for stem, expected in matches[0]["sha256"].items():
        require(stem in ("raw", "record", "annotated"), "Unknown archive member")
        path = directory / (stem + ".json")
        require(hashlib.sha256(path.read_bytes()).hexdigest() == expected,
                f"Checksum mismatch for {example_id}/{path.name}")
    raw = normalize(json.loads(read_json(directory / "raw.json")))
    labels = json.loads(read_json(directory / "record.json"))
    require(raw.id == example_id, "Directory and trajectory id differ")
    output, report = compile_record(raw, labels)
    require(output.to_json() == json.loads(read_json(directory / "annotated.json")),
            f"Recompiled output differs from {example_id}/annotated.json")
    return raw, output, report
