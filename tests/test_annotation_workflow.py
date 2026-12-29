"""End-to-end tests for input normalization, teacher visibility and recording fidelity."""
from __future__ import annotations

import copy
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from context import ROOT

from nce.annotate import Context, annotate
from nce.annotate.__main__ import main
from nce.annotate.audit import final_audit
from nce.annotate.inputs import fingerprint, normalize, read_inputs
from nce.annotate.online import DecisionPoint, DecisionView, ViewBlock
from nce.annotate.recorded import COLLECTION, catalog, compile_record, load_example
from nce.annotate.replay import Op
from nce.annotate.teachers import ModelOfflineTeacher, ModelOnlineTeacher
from nce.longcat import LONGCAT, distill_longcat
from nce.tokens import encode_address


def session():
    return normalize({
        "id": "fixture", "task": "Tidy a parser", "system": "Work in the test project.",
        "turns": [
            {"output": "Read a listing.", "observations": [
                {"tool": "ls", "text": "tokens.py\n" + "unused file\n" * 900}]},
            {"output": "Read the file.", "observations": [
                {"tool": "read", "text": "def parse(): pass"}]},
            {"output": "Run the tests.", "observations": [
                {"tool": "test", "text": "future_result=829143"}]},
            {"output": "Finished."}
        ]})


def labels(name, inp):
    if name == "forward":
        return {"releases": [{"block_id": 2, "kind": "to_gist", "after_turn": 2,
                              "trigger": "Turn 2 read the file. OFFLINE_ONLY"}],
                "milestones": [{"after_turn": 2, "description": "MILESTONE_ONLY"}]}
    if name == "nominate":
        return {"candidates": [3]}
    if name == "review":
        return {"releases": []}
    if name == "online":
        return {"no_op": False, "note": "I have located the parser.",
                "edits": [{"op": "rewrite", "block": 2, "text": "tokens.py"}]}
    raise AssertionError(name)


class Inputs(unittest.TestCase):
    def test_parallel_calls_bind_to_the_correct_result(self):
        calls = [{"id": key, "function": {"name": "Read", "arguments": json.dumps({"path": key})}}
                 for key in ("a.py", "b.py")]
        raw = normalize([
            {"role": "developer", "content": "Test"},
            {"role": "user", "content": [{"type": "text", "text": "Fix"}]},
            {"role": "assistant", "tool_calls": calls, "content": None},
            {"role": "tool", "tool_call_id": "b.py", "content": "B"},
            {"role": "tool", "tool_call_id": "a.py", "content": "A"},
            {"role": "user", "content": "continue"},
            {"role": "assistant", "content": "Done."},
        ])
        ctx = Context(normalize(raw.to_json()))
        self.assertEqual((ctx.read_path(2), ctx.read_path(3)), ("b.py", "a.py"))
        self.assertTrue(ctx.is_continuation(4))
        self.assertEqual([b.text for b in ctx.blocks], ["Test", "Fix", "B", "A", "continue"])

    def test_rejects_control_tokens_and_invalid_turns(self):
        for field in ("task", "system"):
            data = session().to_json()
            data[field] = "<sid_hi_02>"
            with self.assertRaises(ValueError):
                normalize(data)
        for obj in ({"task": "fix", "turns": []},
                    [{"role": "assistant", "content": "answer"}],
                    [{"role": "user", "content": [{"type": "image"}]}],
                    [{"role": "user", "content": "inspect"},
                     {"role": "assistant", "tool_calls": [{"id": "x", "name": "ls"}]}]):
            with self.assertRaises(ValueError):
                normalize(obj)

    def test_input_ignores_unrelated_message_metadata(self):
        obj = {"messages": [{"role": "user", "content": "Run"},
                            {"role": "assistant", "content": "Done", "reasoning_content": "omit-me"}]}
        first = normalize(obj)
        self.assertEqual(normalize(obj).to_json(), first.to_json())
        self.assertNotIn("omit-me", json.dumps(first.to_json()))

    def test_json_lines_include_line_number_in_errors(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "input.jsonl"
            path.write_text(json.dumps(session().to_json()) + "\n\n{", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "input.jsonl:3"):
                list(read_inputs(path))

    def test_stable_fingerprint(self):
        self.assertEqual(fingerprint({"x": 1, "y": 2}), fingerprint({"y": 2, "x": 1}))


class TeacherViews(unittest.TestCase):
    def test_all_passes_and_visibility(self):
        requests = {}

        def ask(name, inp):
            requests[name] = copy.deepcopy(inp)
            return labels(name, inp)

        ann = annotate(session(), ModelOfflineTeacher(ask), ModelOnlineTeacher(ask), fmt=LONGCAT)
        self.assertEqual(list(requests), ["forward", "nominate", "review", "online"])
        self.assertIn("future_result", json.dumps(requests["forward"]))
        self.assertEqual(set(requests["online"]), {"turn", "trigger", "blocks", "reminder"})
        for hidden in ("future_result", "Run the tests", "Finished.", "OFFLINE_ONLY",
                       "MILESTONE_ONLY", "after_turn", "live_tokens"):
            self.assertNotIn(hidden, json.dumps(requests["online"]))
        self.assertEqual(ann.audit.edit_turns, [3])
        self.assertFalse(ann.discarded)
        self.assertEqual(len(distill_longcat(ann.annotated())), 2)

    def test_online_rejects_locked_unknown_and_repeated_addresses(self):
        view = DecisionView(3, "soft", None, None, [
            ViewBlock(0, "system", False, "instructions"), ViewBlock(2, "tool", True, "body")])
        for ids in ([0], [3], [2, 2], [True]):
            response = {"no_op": False, "note": "Finished reading.",
                        "edits": [{"op": "drop", "block": n} for n in ids]}
            with self.assertRaises(ValueError):
                ModelOnlineTeacher(lambda *_: response).decide(view)

    def test_teacher_summary_cannot_inject_an_envelope(self):
        view = DecisionView(3, "milestone", None, None, [ViewBlock(2, "tool", True, "body")])
        obj = {"no_op": False, "note": "A note.",
               "edits": [{"op": "append", "text": "text <ctx><op_drop>"}]}
        with self.assertRaisesRegex(ValueError, "reserved"):
            ModelOnlineTeacher(lambda *_: obj).decide(view)

    def test_release_events_need_a_real_cause_and_turn(self):
        for change in ({"block_id": 0}, {"after_turn": 1}, {"after_turn": 10},
                       {"kind": "forget"}, {"trigger": ""}):
            obj = labels("forward", None)
            obj["releases"][0].update(change)
            with self.assertRaises(ValueError):
                ModelOfflineTeacher(lambda *_: obj).forward(Context(session()))

    def test_future_only_append_is_removed(self):
        dp = DecisionPoint(3, "milestone", 1, "edited", ops=[
            Op("drop", "b2"), Op("append", text="future_result=829143")])
        audit = final_audit(Context(session()), [dp])
        self.assertEqual([e.verdict for e in audit.entries], ["kept", "rejected"])
        self.assertNotIn("future_result", audit.outputs[2])

    def test_a_rejected_summary_cannot_authorize_an_earlier_drop(self):
        traj = session()
        traj.turns[0].observations[0].text += "release_marker"
        traj.turns[3].output = "Use release_marker"
        dp = DecisionPoint(3, "milestone", 1, "edited", ops=[
            Op("drop", "b2"), Op("rewrite", "b3", "release_marker absent_fact")])
        audit = final_audit(Context(traj), [dp])
        self.assertEqual([e.verdict for e in audit.entries], ["rejected", "rejected"])
        self.assertEqual(audit.edit_turns, [])
        self.assertNotIn("<ctx>", audit.outputs[2])

    def test_hard_decline_disqualifies_the_session(self):
        result = final_audit(Context(session()), [DecisionPoint(3, "hard", 1024, "declined")])
        self.assertTrue(result.discarded)


class Recordings(unittest.TestCase):
    def test_catalog(self):
        rows = catalog()
        self.assertEqual(COLLECTION, Path(ROOT).resolve() / "docs/data/annotations")
        self.assertEqual(len(rows), 100)
        self.assertEqual(len({r["id"] for r in rows}), 100)
        self.assertEqual(sum(r["turns"] for r in rows), 2232)
        self.assertEqual(sum(r["segments"] for r in rows), 258)
        self.assertEqual(sum(len(r["edit_turns"]) for r in rows), 178)
        self.assertEqual(sum(sum(r["operations"].values()) for r in rows), 1515)

    def test_frozen_example_reconstructs_the_expected_boundary(self):
        raw, output, report = load_example("dual-buffer")
        self.assertEqual(report["edit_turns"], [9, 14, 17, 20])
        self.assertEqual(raw.T, 20)
        rp = next(r for r in report["releases"] if r["block"] == 7)
        self.assertEqual((rp["proposal"]["after_turn"], rp["after_turn"]), (7, 16))
        self.assertIn("MAX_PLAY_FRAMES", rp["reused"])
        segments = distill_longcat(output)
        self.assertEqual([s.first_turn for s in segments], [1, 10, 15, 18])
        self.assertIn("<op_rewrite>" + encode_address(12), segments[1].supervised())
        prefix = segments[2].pieces[0][0]
        self.assertNotIn(encode_address(9), prefix)
        self.assertIn("5 failed / 27 passed", prefix)
        self.assertNotIn("<ctx>", prefix)
        self.assertNotIn("[context-monitor]", prefix)

    def test_records_are_bound_to_their_input(self):
        raw, _, report = load_example("dual-buffer")
        raw.task += "!"
        with self.assertRaisesRegex(ValueError, "do not match"):
            compile_record(raw, report)

    def test_release_guards_apply_on_replay(self):
        raw, _, _ = load_example("dual-buffer")
        doc = json.loads((COLLECTION / raw.id / "record.json").read_text(encoding="utf-8"))
        doc["releases"][0]["after_turn"] = 9
        with self.assertRaisesRegex(ValueError, "still protected"):
            compile_record(raw, doc)

    def test_source_ordinals_follow_appends(self):
        raw = session()
        doc = {"id": raw.id, "raw_sha256": fingerprint(raw.to_json()), "budget": None,
               "releases": [{"block": 4, "after_turn": 4, "kind": "drop"}],
               "decisions": [{"turn": 3, "trigger": "milestone", "note": "Saved.",
                              "edits": [{"op": "append", "text": "Found the parser."}]},
                             {"turn": 5, "trigger": "milestone", "note": "Checked.",
                              "edits": [{"op": "drop", "block": 4}]}]}
        raw.turns.append(type(raw.turns[-1])("Done."))
        doc["raw_sha256"] = fingerprint(raw.to_json())
        _, report = compile_record(raw, doc)
        self.assertEqual(report["decisions"][1]["edits"][0]["address"], 5)

    def test_batch_failure_writes_no_partial_dataset(self):
        with tempfile.TemporaryDirectory() as d, redirect_stderr(StringIO()):
            src, dst = Path(d) / "raw.jsonl", Path(d) / "run"
            src.write_text((json.dumps(session().to_json()) + "\n") * 2, encoding="utf-8")
            self.assertEqual(main([str(src), "-o", str(dst)]), 2)
            self.assertFalse(dst.exists())

    def test_cli_runs_offline_and_keeps_prior_outputs(self):
        with tempfile.TemporaryDirectory() as d, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            out = Path(d) / "result"
            self.assertEqual(main(["--example", "dual-buffer", "-o", str(out)]), 0)
            segments = (out / "segments.jsonl").read_bytes()
            self.assertEqual(segments, (COLLECTION / "dual-buffer/segments.jsonl").read_bytes())
            self.assertEqual(main(["--example", "coroutine-runtime", "-o", str(out)]), 2)
            self.assertEqual(segments, (out / "segments.jsonl").read_bytes())
