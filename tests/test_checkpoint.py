"""Integrity checks use a tiny tensor file. The published checksums pin the release."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("verify", ROOT / "models/longcat/verify.py")
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)


class Checkpoint(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "weights.safetensors"
        self.expected = {"x": self.path.name}
        self.info = {"x": {"dtype": "BF16", "shape": [1, 2], "data_offsets": [0, 4]}}

    def write(self):
        blob = json.dumps(self.info).encode()
        self.path.write_bytes(struct.pack("<Q", len(blob)) + blob + bytes(4))

    def test_complete_manifest(self):
        manifest = json.loads(verify.CHECKSUMS.read_text())
        self.assertEqual(set(manifest), verify.FILES)
        self.assertEqual(len(verify.SHARDS), 26)
        for digest in manifest.values():
            self.assertRegex(digest, r"^[a-f0-9]{64}$")
        self.assertEqual(len({manifest[n] for n in verify.SHARDS}), 26)

    def test_stream_hash(self):
        self.write()
        self.assertEqual(verify.checksum(self.path), hashlib.sha256(self.path.read_bytes()).hexdigest())

    def test_checked_shape_and_span(self):
        self.write()
        seen = set()
        self.assertEqual(verify.inspect_file(self.path, self.expected, seen), 4)
        self.assertEqual(seen, {"x"})

    def test_truncation_is_detected(self):
        self.write()
        self.path.write_bytes(self.path.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, "byte count"):
            verify.inspect_file(self.path, self.expected, set())

    def test_index_must_name_this_shard(self):
        self.write()
        with self.assertRaisesRegex(ValueError, "Unexpected tensor"):
            verify.inspect_file(self.path, {"x": "other.safetensors"}, set())

    def test_reject_duplicate_names_across_shards(self):
        self.write()
        with self.assertRaisesRegex(ValueError, "Unexpected tensor"):
            verify.inspect_file(self.path, self.expected, {"x"})

    def test_noncontiguous_or_inconsistent_span(self):
        for span in ([1, 5], [0, 2], [0, 8]):
            self.info["x"]["data_offsets"] = span
            self.write()
            with self.assertRaisesRegex(ValueError, "span"):
                verify.inspect_file(self.path, self.expected, set())
