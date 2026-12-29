"""Build training segments from a raw session or replay the published annotations."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from ..distill import distill
from ..endpoint import Endpoint
from ..longcat import BUDGETS, LONGCAT, distill_longcat, tokenize, tokenizer_from_file
from .inputs import read_inputs, require
from .pipeline import annotate
from .recorded import COLLECTION, catalog, load_example
from .rules import RuleBasedOfflineTeacher, RuleBasedOnlineTeacher
from .teachers import ChatTeacher, ModelOfflineTeacher, ModelOnlineTeacher
from .viewer import Viewer


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    src = p.add_mutually_exclusive_group()
    src.add_argument("input", type=Path, nargs="?", help="JSON or JSONL raw sessions")
    src.add_argument("--example", metavar="ID", help="recompile one archived annotation")
    src.add_argument("--all-examples", action="store_true", help="recompile the whole collection")
    src.add_argument("--list", action="store_true", help="list the collection and exit")
    p.add_argument("-o", "--out", type=Path, help="output directory (default: build/<source>)")
    p.add_argument("--check", action="store_true", help="check data in memory and print totals")
    p.add_argument("--html", action="store_true", help="write a standalone offline reader.html")
    p.add_argument("--teacher", choices=["rules", "model"], help="fresh labels for raw input")
    p.add_argument("--base-url", help="explicit chat completions API base ending in /v1")
    p.add_argument("--model", help="teacher model name")
    p.add_argument("--max-tokens", type=int, default=8192, help="maximum completion per teacher call")
    p.add_argument("--format", choices=["longcat", "reference"], default="longcat")
    p.add_argument("--tokenizer", type=Path, help="LongCat NCE tokenizer.json for token-level labels")
    return p


def _examples(args):
    if args.all_examples:
        for row in catalog():
            yield load_example(row["id"])
    else:
        yield load_example(args.example or "dual-buffer")


def _fresh(args, tok):
    if args.teacher == "model":
        require(args.base_url and args.model, "Use --base-url and --model with --teacher model")
        ask = ChatTeacher(Endpoint(args.base_url, args.model), args.max_tokens)
        offline, online = ModelOfflineTeacher(ask), ModelOnlineTeacher(ask)
    else:
        offline, online = RuleBasedOfflineTeacher(), RuleBasedOnlineTeacher()
    options = {"fmt": LONGCAT, "tiers": BUDGETS} if args.format == "longcat" else {}
    if tok:
        options["counter"] = lambda text: len(tok.encode(text, add_special_tokens=False).ids)
    for traj in read_inputs(args.input):
        ann = annotate(traj, offline, online, **options)
        report = ann.report()
        report["teacher"] = args.model if args.teacher == "model" else "rules"
        yield traj, ann.annotated(), report


def build(args, files):
    def emit(name, data):
        if files:
            files[name].write(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")

    format_segments = distill_longcat if args.format == "longcat" else distill
    tok = tokenizer_from_file(args.tokenizer) if args.tokenizer else None
    batch = _fresh(args, tok) if args.input else _examples(args)
    viewer = Viewer(files["html"]) if "html" in files else None
    seen = set()
    totals = dict(trajectories=0, accepted=0, discarded=0, turns=0, editing_turns=0,
                  segments=0, format=args.format)
    if tok:
        totals.update(tokens=0, supervised_tokens=0)
    for raw, output, report in batch:
        require(raw.id not in seen, f"Duplicate trajectory id: {raw.id}")
        seen.add(raw.id)
        totals["trajectories"] += 1
        emit("raw", raw.to_json())
        emit("report", report)
        if report["discarded"]:
            totals["discarded"] += 1
            continue
        totals["accepted"] += 1
        totals["turns"] += raw.T
        totals["editing_turns"] += len(report["edit_turns"])
        emit("annotated", output.to_json())
        segments = format_segments(output)
        require([s.last_turn for s in segments if s.edits] == report["edit_turns"],
                f"Edit boundaries changed in {raw.id}")
        if not args.input and args.format == "longcat":
            directory = COLLECTION / raw.id
            source = (directory / "segments.jsonl").read_text(encoding="utf-8")
            require([s.to_json() for s in segments] == [json.loads(line) for line in source.split("\n") if line],
                    f"Segment contents differ in {raw.id}")
            expected = json.loads((directory / "stats.json").read_text(encoding="utf-8"))["segments"]
        for s in segments:
            totals["segments"] += 1
            emit("segments", s.to_json())
            if tok:
                batch_row = tokenize(s, tok)
                totals["tokens"] += len(batch_row["input_ids"])
                totals["supervised_tokens"] += sum(batch_row["loss_mask"])
                if not args.input:
                    stats = expected[s.index]
                    require(stats["tokens"] == len(batch_row["input_ids"])
                            and stats["supervised"] == sum(batch_row["loss_mask"]),
                            f"Tokenizer differs from the released checkpoint for {batch_row['id']}")
                emit("tokens", batch_row)
        if viewer:
            viewer.add(raw, output, report, segments, tok, recorded=not args.input)
    if viewer:
        viewer.finish()
    require(seen, "No input trajectories")
    return totals


def run(args):
    if args.list:
        for row in catalog():
            print(f"{row['id']:<28} {row['title']}")
        return 0
    require(args.input or not args.teacher, "Pass a raw file to request new teacher labels")
    require(args.teacher == "model" or not (args.base_url or args.model),
            "Use --teacher model for model server options")
    require(args.format == "longcat" or not args.tokenizer, "Use --format longcat with --tokenizer")
    require(not args.html or (not args.check and args.format == "longcat"),
            "Use --html with a LongCat output directory")
    require(not (args.check and args.out), "Choose --check or an output directory")
    require(args.max_tokens > 0, "--max-tokens must be positive")
    if args.check:
        totals = build(args, {})
    else:
        source = (args.input.stem if args.input else "collection" if args.all_examples
                  else args.example or "dual-buffer")
        require(Path(source).name == source and source not in (".", ".."), "Invalid source name")
        target = args.out or Path("build") / source
        names = ["raw", "report", "annotated", "segments"]
        if args.tokenizer:
            names.append("tokens")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            require(target.is_dir() and not any(target.iterdir()),
                    f"Choose an empty output directory with -o. {target} already contains files.")
        with TemporaryDirectory(dir=target.parent, prefix=".nce-") as staging:
            folder = Path(staging)
            with ExitStack() as stack:
                files = {k: stack.enter_context((folder / (k + ".jsonl")).open("w", encoding="utf-8"))
                         for k in names}
                if args.html or (not args.input and not args.all_examples and args.format == "longcat"):
                    files["html"] = stack.enter_context((folder / "reader.html").open("w", encoding="utf-8"))
                totals = build(args, files)
            (folder / "summary.json").write_text(json.dumps(totals, indent=2) + "\n", encoding="utf-8")
            if target.exists():
                # Some network filesystems reject replacing an empty directory.
                # Preserve its permissions and create each member exclusively.
                require(not any(target.iterdir()), "The output directory changed during annotation")
                created = []
                try:
                    for member in sorted(folder.iterdir()):
                        dst = target / member.name
                        with member.open("rb") as src, dst.open("xb") as out:
                            created.append(dst)
                            shutil.copyfileobj(src, out)
                except BaseException:
                    for dst in created:
                        dst.unlink(missing_ok=True)
                    raise
            else:
                os.replace(folder, target)
        print(f"Wrote {target}/")
    print(json.dumps(totals, ensure_ascii=False))
    return 0 if totals["accepted"] else 2


def main(argv=None):
    try:
        return run(parser().parse_args(argv))
    except (ValueError, OSError, KeyError, ImportError, TypeError) as exc:
        print(f"nce.annotate: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
