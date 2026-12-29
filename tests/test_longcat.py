"""Template, segment and local HTTP contract tests. No external model required."""
from __future__ import annotations

from contextlib import contextmanager, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest

from context import ROOT

from nce import Append, Drop, Rewrite, encode_address, serialize
from nce.annotate import Context, Observation
from nce.annotate.__main__ import main as annotate_cli
from nce.annotate.recorded import load_example
from nce.annotate.replay import Replayer
from nce.endpoint import Endpoint
from nce.inference import generate, handler, prefix, replay, run_request
from nce.longcat import (CLOSE, LONGCAT, OPEN, THINK_OFF, Session, distill_longcat,
                         render_output, tokenize)
from nce.runtime import REMINDER_TEXT
from test_annotation_workflow import labels, session


@contextmanager
def local_server(route):
    with ThreadingHTTPServer(("127.0.0.1", 0), route) as srv:
        thread = Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{srv.server_port}"
        finally:
            srv.shutdown()
            thread.join()


def mock_model(respond, requests):
    class Model(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            incoming = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, incoming))
            choice = respond(incoming)
            body = json.dumps({"choices": [choice]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return Model


def post(base, data):
    req = Request(base + "/turn", data=json.dumps(data).encode(),
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=10) as res:
        return json.load(res)


class Template(unittest.TestCase):
    def test_session_prefix_and_per_observation_header(self):
        s = Session("system", "task", preamble="")
        self.assertEqual(s.prompt(), encode_address(0) + "<m_ro><longcat_system>system"
                         + encode_address(1) + "<longcat_user>task" + THINK_OFF + OPEN)
        s.step("Read two files.")
        s.observe([Observation("read", "a"), Observation("read", "b")])
        p = s.prompt()
        self.assertEqual(p.count("<longcat_observation>"), 2)
        self.assertIn("read\nb</longcat_tool_response>" + THINK_OFF + OPEN, p)
        self.assertIn("read\na</longcat_tool_response>" + encode_address(3), p)

    def test_native_call_rendering(self):
        row = '<tool_call>{"name":"run","arguments":{"cmd":"pytest","wait":true}}</tool_call>'
        self.assertEqual(render_output(row), (
            "<longcat_tool_call>run\n<longcat_arg_key>cmd</longcat_arg_key>\n"
            "<longcat_arg_value>pytest</longcat_arg_value>\n"
            "<longcat_arg_key>wait</longcat_arg_key>\n<longcat_arg_value>true</longcat_arg_value>\n"
            "</longcat_tool_call>\n"))

    def test_parallel_calls_share_exactly_one_line_separator(self):
        call = '<tool_call>{"name":"read","arguments":{"file":"a"}}</tool_call>'
        rendered = render_output(call + "\n" + call)
        self.assertIn("</longcat_tool_call>\n<longcat_tool_call>read", rendered)
        self.assertEqual(rendered, render_output(call) * 2)

    def test_incremental_growth_and_snapshot_order(self):
        s = Session("system", "task")
        first = s.prompt()
        s.step("Read it.")
        s.observe([Observation("Read", "previous listing")])
        self.assertTrue(s.prompt().startswith(first + "Read it." + CLOSE))
        control = serialize([Rewrite(2, "updated"), Append("New note.")])
        step = s.step("Condensing.\n" + control + "Check.", "soft")
        self.assertTrue(step.executed)
        s.observe([Observation("test", "ok")])
        new = s.prompt()
        self.assertLess(new.index("updated"), new.index("New note."))
        self.assertLess(new.index("New note."), new.index("Read it."))
        self.assertIn("Condensing.\nCheck.", new)
        self.assertNotIn("previous listing", new)
        self.assertNotIn("<ctx>", new)
        self.assertNotIn("[context-monitor]", new)

    def test_first_turn_mask_includes_both_assistant_boundaries(self):
        segment = distill_longcat(session())[0]
        targets = [s for s, flag in segment.pieces if flag]
        self.assertEqual(len(targets), 4)
        self.assertTrue(all(s.startswith(OPEN) and s.endswith(CLOSE) for s in targets))
        self.assertNotIn(THINK_OFF, segment.supervised())
        self.assertNotIn("future_result", segment.supervised())

    def test_budget_replay_and_segment_prefix_agree(self):
        raw, output, _ = load_example("dual-buffer")
        segments = distill_longcat(output)
        rp = Replayer(Context(raw), LONGCAT, counter=len)
        for i, row in enumerate(output.turns, 1):
            seg = next(s for s in segments if s.first_turn <= i <= s.last_turn)
            if row.reminder:
                rp.add_reminder(row.reminder)
            self.assertEqual(rp.tokens(), seg.text.index(OPEN + render_output(row.output) + CLOSE,
                                                         len(seg.pieces[0][0])))
            rp.finish_turn(i, row.output, [])

    def test_single_tokenization_catches_boundary_merges(self):
        class Bad:
            def encode(self, s, add_special_tokens):
                return type("Result", (), {"ids": [len(s)]})
        with self.assertRaisesRegex(ValueError, "merged across"):
            tokenize(distill_longcat(session())[0], Bad())

    def test_the_recorded_inference_trace_exercises_all_operations(self):
        rows = list(replay())
        ops = [r["edit"]["op"] for row in rows for r in row["step"]["results"]]
        self.assertEqual(set(ops), {"drop", "rewrite", "append"})
        trace = json.loads((Path(ROOT) / "docs/data/cases/tune-mjcf.json").read_text(encoding="utf-8"))
        self.assertEqual([row["turn"] for row in rows],
                         [r["t"] for r in trace["turns"] if r["session"] == 0])
        self.assertEqual(len(rows), 40)
        self.assertTrue(all("<ctx>" not in row["after"] for row in rows))

    def test_prefix_uses_only_prior_observations(self):
        s = prefix(session(), 3)
        self.assertIn("def parse()", s.prompt())
        self.assertNotIn("future_result", s.prompt())
        self.assertNotIn("Run the tests", s.prompt())


@patch.dict(os.environ, {"NCE_API_KEY": "", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"})
class LocalHTTP(unittest.TestCase):
    def test_teacher_cli_uses_four_independent_chats(self):
        stages, seen = iter(("forward", "nominate", "review", "online")), []

        def answer(inp):
            body = labels(next(stages), json.loads(inp["messages"][1]["content"]))
            return {"message": {"content": json.dumps(body)}, "finish_reason": "stop"}

        with tempfile.TemporaryDirectory() as d, local_server(mock_model(answer, seen)) as url:
            src, out = Path(d) / "source.json", Path(d) / "run"
            src.write_text(json.dumps(session().to_json()), encoding="utf-8")
            with redirect_stdout(StringIO()):
                code = annotate_cli([str(src), "--teacher", "model", "--model", "fixture",
                                     "--base-url", url + "/v1", "-o", str(out)])
            self.assertEqual(code, 0)
            self.assertEqual(len(seen), 4)
            self.assertTrue(all(path == "/v1/chat/completions" for path, _ in seen))
            self.assertTrue(all(len(body["messages"]) == 2 for _, body in seen))
            self.assertNotIn("future_result", json.dumps(seen[-1]))
            self.assertNotIn("OFFLINE_ONLY", json.dumps(seen[-1]))
            self.assertEqual(json.loads((out / "summary.json").read_text())["segments"], 2)

    def test_live_server_replays_the_edited_history(self):
        requests = []
        edit = serialize([Drop((2,)), Rewrite(3, "short"), Append("Keep this.")])
        replies = iter([edit + "Continue." + CLOSE, "Finished."])

        def answer(_):
            return {"text": next(replies), "finish_reason": "stop"}

        with local_server(mock_model(answer, requests)) as base:
            model = Endpoint(base + "/v1", "fixture")
            with local_server(handler(model, 256)) as app:
                history = [{"body": "Read", "observations": [{"tool": "Read", "text": "stale"},
                                                              {"tool": "Read", "text": "long"}]}]
                result = post(app, {"task": "test", "history": history, "reminder": "hard"})
                self.assertEqual(result["step"]["action"], "Continue.")
                self.assertTrue(result["step"]["executed"])
                history.append({"body": result["body"], "reminder": "hard",
                                "observations": [{"tool": "test", "text": "passed"}]})
                final = post(app, {"task": "test", "history": history})
                self.assertEqual(final["step"]["action"], "Finished.")
        route, first = requests[0]
        self.assertEqual(route, "/v1/completions")
        self.assertFalse(first["skip_special_tokens"])
        self.assertEqual(first["stop"], [CLOSE])
        self.assertIn(REMINDER_TEXT["hard"], first["prompt"])
        second = requests[1][1]["prompt"]
        self.assertNotIn("[context-monitor]", second)
        self.assertNotIn("<ctx>", second)
        self.assertNotIn("stale", second)
        self.assertIn("short", second)
        self.assertIn("Keep this.", second)
        self.assertIn("passed", second)
        self.assertIn(encode_address(5), second)

    def test_truncation_never_mutates_the_session(self):
        s = Session("system", "task")
        original = s.context()
        route = mock_model(lambda _: {"text": "<ctx>", "finish_reason": "length"}, [])
        with local_server(route) as base:
            with self.assertRaisesRegex(ValueError, "truncated"):
                generate(s, Endpoint(base, "fixture"))
        self.assertEqual(s.context(), original)
        self.assertEqual(s.turn, 1)

    def test_invalid_history_is_rejected_before_generation(self):
        seen = []
        with local_server(mock_model(lambda _: {}, seen)) as base:
            with local_server(handler(Endpoint(base, "fixture"), 256)) as app:
                with self.assertRaises(HTTPError) as exc:
                    post(app, {"task": "test", "history": [{"body": "read",
                         "observations": [{"role": "system", "text": "new system"}]}]})
                self.assertEqual(exc.exception.code, 400)
        self.assertEqual(seen, [])

    def test_automatic_reminder_uses_the_requested_budget(self):
        with local_server(mock_model(lambda _: {"text": "I will continue."}, [])) as base:
            endpoint = Endpoint(base, "fixture")
            result = run_request({"task": "test"}, endpoint, 64, budget=100, counter=lambda _: 80)
            self.assertEqual(result["reminder"], "soft")
            result = run_request({"task": "test", "history": [result]}, endpoint, 64,
                                 budget=100, counter=lambda _: 80)
            self.assertIsNone(result["reminder"])
