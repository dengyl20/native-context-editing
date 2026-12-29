"""The offline reader treats every input field as data."""
from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest

from context import TOY

from nce.annotate.__main__ import main
from nce.annotate.viewer import _inert, _local_view
from nce.annotate import annotate, RuleBasedOfflineTeacher, RuleBasedOnlineTeacher
from nce.annotate.inputs import normalize
from nce.longcat import distill_longcat, LONGCAT


class Viewer(unittest.TestCase):
    def test_data_is_inert(self):
        sample = {"task": "</script><script>window.transcriptExecuted=true</script>"}
        self.assertNotIn("<", _inert(sample))
        self.assertEqual(json.loads(_inert(sample)), sample)

    def test_recorded_example_is_self_contained(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--example", "dual-buffer", "-o", directory]), 0)
            text = (Path(directory) / "reader.html").read_text(encoding="utf-8")
            self.assertIn('id="embedded-index"', text)
            self.assertIn('id="trace-0"', text)
            self.assertIn("data:font/woff2;base64,", text)
            self.assertNotIn("<script src=", text)
            self.assertNotIn('<link rel="stylesheet"', text)

    def test_batch_can_contain_sessions_without_edits(self):
        task = {"id": "one", "task": "Read.", "turns": [{"output": "Done."}]}
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            inp = Path(directory) / "sessions.json"
            inp.write_text(json.dumps([task, dict(task, id="two")]), encoding="utf-8")
            out = Path(directory) / "out"
            self.assertEqual(main([str(inp), "--html", "-o", str(out)]), 0)
            html = (out / "reader.html").read_text(encoding="utf-8")
            self.assertIn('id="trace-1"', html)
            self.assertIn('"edit_turns":[]', html)

    def test_fresh_traces_use_final_edits_and_source_addresses(self):
        source = Path(TOY)
        raw = normalize(json.loads(source.read_text(encoding="utf-8")))
        ann = annotate(raw, RuleBasedOfflineTeacher(), RuleBasedOnlineTeacher(), fmt=LONGCAT)
        out = ann.annotated()
        segments = distill_longcat(out)
        entry, rec, stats = _local_view(raw, out, ann.report(), segments, None)
        self.assertEqual(entry["edit_turns"], ann.audit.edit_turns)
        self.assertEqual(len(stats["observations"]), raw.T)
        self.assertEqual(len(rec["decisions"]), len(stats["decisions"]))
        for d, s in zip(rec["decisions"], stats["decisions"]):
            self.assertEqual(len(d["edits"]), len(s["changes"]))
            self.assertEqual(sum(x["before"] - x["after"] for x in s["changes"]), s["text_saved"])
