"""Four JSON prompts, split between the offline and online teachers."""
from __future__ import annotations

import json
from pathlib import Path

from .inputs import plain, require
from .online import Decision, OnlineTeacher, TeacherEdit
from .release import ForwardResult, Milestone, OfflineTeacher, Release, TO_DROP, TO_SUMMARY

PROMPTS = Path(__file__).with_name("prompts")


class ChatTeacher:
    """OpenAI-compatible chat completions. Each pass starts a fresh conversation."""

    def __init__(self, endpoint, max_tokens=8192):
        self.endpoint = endpoint
        self.max_tokens = max_tokens

    def __call__(self, name, data):
        system = (PROMPTS / (name + ".md")).read_text(encoding="utf-8")
        choice = self.endpoint.post(
            "chat/completions", temperature=0, max_tokens=self.max_tokens,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": json.dumps(data, ensure_ascii=False)}],
        )
        try:
            obj = json.loads(choice["message"]["content"])
        except (TypeError, KeyError, ValueError):
            raise ValueError(f"The {name} teacher must return one JSON object") from None
        require(isinstance(obj, dict), f"Expected a JSON object from {name}")
        return obj


def _list(obj, name):
    require(isinstance(obj.get(name), list), f"Expected an array named {name}")
    return obj[name]


def _turn(ctx, t, first=1):
    require(type(t) is int and first <= t <= ctx.T, f"Expected a turn in [{first}, {ctx.T}]")
    return t


def _release(ctx, row, allowed):
    require(isinstance(row, dict), "Invalid release")
    b = row.get("block_id")
    require(type(b) is int and b in allowed, "Release targets an ineligible block")
    t = _turn(ctx, row.get("after_turn"), ctx.blocks[b].entry_turn)
    kind = row.get("kind")
    require(kind in ("to_gist", TO_SUMMARY, TO_DROP), "Unknown release kind")
    trigger = plain(row.get("trigger"), "release cause").strip()
    require(trigger, "Cite a release event")
    by = row.get("superseded_by")
    if by is not None:
        require(type(by) is int and 0 <= by < len(ctx.blocks)
                and ctx.blocks[b].entry_turn < ctx.blocks[by].entry_turn <= t + 1,
                "Supersession needs a later observation available by the cited action")
    return Release(b, t, TO_SUMMARY if kind == "to_gist" else kind, trigger, by)


def _session(ctx):
    return {"blocks": [{"block_id": b.index, "entry_turn": b.entry_turn, "role": b.role,
                        "tool": b.tool, "text": b.text} for b in ctx.blocks],
            "actions": [{"turn": t, "output": a} for t, a in enumerate(ctx.actions, 1)]}


class ModelOfflineTeacher(OfflineTeacher):
    def __init__(self, ask):
        self.ask = ask

    def forward(self, ctx):
        obj = self.ask("forward", _session(ctx))
        allowed = set(range(2, len(ctx.blocks)))
        result = ForwardResult()
        for item in _list(obj, "releases"):
            event = _release(ctx, item, allowed)
            result.releases.append(event)
            allowed.remove(event.block)
        milestones = _list(obj, "milestones")
        require(len(milestones) <= 2, "At most two milestones per trajectory")
        for m in milestones:
            require(isinstance(m, dict), "Invalid milestone")
            text = plain(m.get("description"), "milestone").strip()
            require(text, "Describe each milestone")
            result.milestones.append(Milestone(_turn(ctx, m.get("after_turn")), text))
        for row in obj.get("blueprints", []):
            require(isinstance(row, dict), "Invalid blueprint")
            b = row.get("block_id")
            require(type(b) is int and 2 <= b < len(ctx.blocks), "Unknown blueprint")
            result.hold[b] = _turn(ctx, row.get("through_turn"), ctx.blocks[b].entry_turn)
        return result

    def nominate(self, ctx, kept):
        kept = [b for b in kept if b > 1]
        if not kept:
            return []
        out = self.ask("nominate", {**_session(ctx), "kept": kept})
        ids = _list(out, "candidates")
        require(all(type(b) is int and b in kept for b in ids), "Nominate only kept observations")
        return ids

    def review_batch(self, ctx, candidates):
        candidates = [b for b in candidates if b > 1]
        if not candidates:
            return {}
        out = self.ask("review", {**_session(ctx), "candidates": candidates})
        approved = {}
        allowed = set(candidates)
        for item in _list(out, "releases"):
            rel = _release(ctx, item, allowed)
            approved[rel.block] = rel
            allowed.remove(rel.block)
        return approved


class ModelOnlineTeacher(OnlineTeacher):
    def __init__(self, ask):
        self.ask = ask

    def decide(self, view):
        # This allowlist is the full online interface. It carries no offline
        # free text, future actions, token counts, or proposed dispositions.
        request = {"turn": view.turn, "trigger": view.trigger, "reminder": view.reminder,
                   "blocks": [{"address": b.address, "source": b.source, "text": b.text,
                               "editable": b.editable} for b in view.blocks]}
        obj = self.ask("online", request)
        note = plain(obj.get("note"), "rationale").strip()
        no_op = obj.get("no_op")
        edits = _list(obj, "edits")
        require(type(no_op) is bool and no_op == (not edits), "no_op and edits disagree")
        require(note, "Write a visible rationale")
        allowed = {b.address for b in view.blocks if b.editable}
        result = Decision(no_op, note)
        for row in edits:
            require(isinstance(row, dict), "Invalid edit")
            op, block = row.get("op"), row.get("block")
            require(op in ("drop", "rewrite", "append"), "Unknown operation")
            if op == "append":
                require(block is None, "An append creates its own address")
            else:
                require(type(block) is int and block in allowed,
                        "Target each editable address at most once")
                allowed.remove(block)
            text = None
            if op != "drop":
                text = plain(row.get("text"), "summary").strip()
                require(text, "Expected a nonempty summary")
            else:
                require("text" not in row, "Drop takes an address only")
            result.edits.append(TeacherEdit(op, block, text))
        return result
