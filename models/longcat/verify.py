#!/usr/bin/env python3
"""Check a local copy of the LongCat NCE release offline with the standard library."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import math
import struct
import sys

CHECKSUMS = Path(__file__).with_name("sha256.json")
SHARDS = {f"model-{i:05d}-of-00026.safetensors" for i in range(1, 27)}
INDEX = "model.safetensors.index.json"
FILES = SHARDS | {INDEX, "config.json", "generation_config.json", "tokenizer.json",
                  "special_tokens_map.json", "tokenizer_config.json"}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def checksum(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for piece in iter(lambda: f.read(8 * 1024 ** 2), b""):
            h.update(piece)
    return h.hexdigest()


def check_tokenizer(folder):
    tok = json.loads((folder / "tokenizer.json").read_text(encoding="utf-8"))
    table = {r["id"]: r["content"] for r in tok["added_tokens"] if r["special"]}
    vocab = tok["model"]["vocab"]
    controls = ["<longcat_observation>", "<ctx>", "</ctx>", "<op_drop>", "<op_rewrite>",
                "<op_append>", "<m_ro>"]
    controls += [f"<sid_{band}_{n:02d}>" for band in ("hi", "lo") for n in range(32)]
    check(len(vocab) == 131072, "Unexpected vocabulary size")
    check(all(table.get(i) == key and vocab.get(key) == i for i, key in enumerate(controls, 55)),
          "NCE token IDs differ")
    print("Verified the observation tag and all 70 NCE tokens")


def inspect_file(path, expected, seen):
    with path.open("rb") as f:
        length, = struct.unpack("<Q", f.read(8))
        check(0 < length < 32 * 1024 ** 2, f"Invalid header size in {path.name}")
        header = json.loads(f.read(length))
    header.pop("__metadata__", None)
    end = 0
    for key, entry in sorted(header.items(), key=lambda kv: kv[1]["data_offsets"][0]):
        check(key not in seen and expected.get(key) == path.name, f"Unexpected tensor {key}")
        seen.add(key)
        start, stop = entry["data_offsets"]
        size = math.prod(entry["shape"]) * {"BF16": 2, "F32": 4}[entry["dtype"]]
        check(start == end and stop - start == size, f"Invalid span for {key}")
        end = stop
    check(path.stat().st_size == 8 + length + end, f"Wrong byte count for {path.name}")
    return end


def verify(folder, tokenizer_only=False):
    manifest = json.loads(CHECKSUMS.read_text(encoding="utf-8"))
    check(set(manifest) == FILES, "Incomplete checksum file")
    for name in sorted({"tokenizer.json"} if tokenizer_only else FILES):
        path = folder / name
        check(checksum(path) == manifest[name], f"Hash mismatch for {name}")
        print(f"Verified {name}", flush=True)
    check_tokenizer(folder)
    if tokenizer_only:
        return
    index = json.loads((folder / INDEX).read_text(encoding="utf-8"))
    mapping = index["weight_map"]
    check(set(mapping.values()) == SHARDS, "Shards and index disagree")
    seen = set()
    total = sum(inspect_file(folder / name, mapping, seen) for name in sorted(SHARDS))
    check(seen == set(mapping) and len(seen) == 11220, "Incomplete tensor set")
    check(total == index["metadata"]["total_size"] == 138288833280, "Tensor sizes disagree")
    print(f"Verified {len(seen):,} tensors across {len(SHARDS)} shards")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--tokenizer-only", action="store_true", help="verify just tokenizer.json")
    opts = parser.parse_args()
    try:
        verify(opts.directory, opts.tokenizer_only)
    except (OSError, ValueError, KeyError, struct.error) as exc:
        sys.exit(f"verify: {exc}")
