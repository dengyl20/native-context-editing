"""Build a standalone, offline viewer from the same code as the project site."""
from __future__ import annotations

import base64
from collections import Counter
import json
import re

from ..longcat import Session, render_output
from ..render import approx_tokens
from .recorded import COLLECTION, catalog

DOCS = COLLECTION.parents[1]
SITE = "https://dengyl20.github.io/native-context-editing/"


def _read(path):
    return path.read_text(encoding="utf-8")


def _data_url(match):
    path = (DOCS / "static" / match[1]).resolve()
    if not path.is_relative_to(DOCS.resolve()):
        raise ValueError("Viewer asset outside the documentation directory")
    media = {".woff2": "font/woff2", ".svg": "image/svg+xml"}[path.suffix]
    return "url(data:" + media + ";base64," + base64.b64encode(path.read_bytes()).decode() + ")"


def _inert(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def _template():
    page = _read(DOCS / "annotation.html")
    page = page.replace('href="./"', 'href="' + SITE + '"')
    page = page.replace('href="demo.html"', 'href="' + SITE + 'demo.html"')
    page = re.sub(r'  <link rel="(?:stylesheet|icon)".*?\n', "", page)
    css = "\n".join(_read(DOCS / "static" / f) for f in ("fonts.css", "tokens.css", "annotation.css"))
    css = re.sub(r'url\(["\x27]?([^"\x27)]+)["\x27]?\)', _data_url, css)
    page = page.replace('<script src="static/annotation.js" defer></script>', "<style>" + css + "</style>")
    page = page.replace("<head>", '<head>\n  <meta name="referrer" content="no-referrer">')
    return page.split("</body>")[0]


def _local_view(raw, annotated, report, segments, tokenizer):
    """Resolve source ordinals by replaying allocations. Count accepted edits only."""
    def count(s):
        return len(tokenizer.encode(s, add_special_tokens=False).ids) if tokenizer else approx_tokens(s)

    decisions = {p["turn"]: p for p in report["decision_points"]}
    releases = {r["block"]: r for r in report["releases"]}
    used, records, stats, curve = set(), [], [], []
    session = Session(raw.system, raw.task, raw.meta.get("tools", ()))
    index, live, operations = {}, {}, Counter()
    for t, row in enumerate(annotated.turns, 1):
        decision = decisions.get(t)
        before, size = sum(live.values()), len(session.state.blocks)
        context = count(session.context(row.reminder)) if decision else None
        body = render_output(row.output)
        step = session.step(body, row.reminder)
        edits, changes = [], []
        for result in step.results:
            edit = result.edit
            if edit.op == "drop":
                addresses = edit.addresses
            else:
                addresses = [result.new_address if edit.op == "append" else edit.address]
            for address in addresses:
                item = {"op": edit.op}
                if address in index:
                    item["block"] = index[address]
                    used.add(index[address])
                if edit.op != "drop":
                    item["text"] = edit.text
                old = live.pop(address, 0)
                if edit.op != "drop":
                    live[address] = count(edit.text)
                changes.append({"address": address, "before": old, "after": live.get(address, 0)})
                edits.append(item)
                operations[edit.op] += 1
        after = sum(live.values())
        curve.append([before, after])
        if decision:
            label = {"turn": t, "trigger": decision["trigger"], "edits": edits}
            if row.reminder:
                label["reminder"] = row.reminder
            if decision["note"] and row.output.startswith(decision["note"].strip()):
                label["note"] = decision["note"]
            records.append(label)
            stats.append({"turn": t, "context": context, "before_blocks": size,
                          "after_blocks": len(session.state.blocks), "text_saved": before - after,
                          "changes": changes})
        first = session.state.pool.next_address
        session.observe(row.observations)
        for i, obs in enumerate(row.observations):
            index[first + i] = len(index) + 2
            live[first + i] = count(obs.text)

    def kind(s):
        return "drop" if s == "to_drop" else "rewrite"

    rows = []
    for n in sorted(used):
        r = releases[n]
        item = {"block": n, "after_turn": r["r_hat"], "cause": r["trigger"],
                "kind": kind(r["kind"]), "stage": "review" if r["stage"] == "second_pass" else "forward"}
        if r["postponed_by"]:
            item.update(guard=r["postponed_by"][-1], reused=r["reappeared"],
                        proposal={"after_turn": r["k"], "kind": kind(r.get("initial_kind", r["kind"]))})
        rows.append(item)
    record = {"id": raw.id, "budget": report["budget"], "releases": rows, "decisions": records}
    lengths = []
    for s in segments:
        sizes = [(count(value), loss) for value, loss in s.pieces]
        lengths.append({"turns": [s.first_turn, s.last_turn], "tokens": sum(n for n, _ in sizes),
                        "supervised": sum(n for n, loss in sizes if loss)})
    info = {"decisions": stats, "observations": curve, "segments": lengths}
    entry = {"id": raw.id, "title": raw.task.splitlines()[0][:96] or raw.id,
             "language": "Exact counts" if tokenizer else "Estimated counts",
             "area": "Local trace", "turns": raw.T, "segments": len(segments),
             "edit_turns": report["edit_turns"], "operations": dict(operations),
             "triggers": [r["trigger"] for r in records if r["edits"]], "local": True}
    return entry, record, info


class Viewer:
    """Stream each input as inert JSON. Load only the selected trace in the browser."""

    def __init__(self, handle):
        self.handle = handle
        self.entries = []
        self.library = None
        handle.write(_template())

    def _embed(self, key, obj):
        self.handle.write(f'<script type="application/json" id="{key}">' + _inert(obj) + "</script>\n")

    def add(self, raw, annotated, report, segments, tokenizer, recorded):
        if recorded:
            if self.library is None:
                self.library = {entry["id"]: entry for entry in catalog()}
            entry = self.library[raw.id]
            record = json.loads(_read(COLLECTION / raw.id / "record.json"))
            info = json.loads(_read(COLLECTION / raw.id / "stats.json"))
        else:
            entry, record, info = _local_view(raw, annotated, report, segments, tokenizer)
        self._embed("trace-" + str(len(self.entries)), {
            "raw.json": raw.to_json(), "annotated.json": annotated.to_json(),
            "record.json": record, "stats.json": info,
            "segments.jsonl": "".join(json.dumps(s.to_json(), ensure_ascii=False, separators=(",", ":"))
                                      + "\n" for s in segments)})
        self.entries.append(entry)

    def finish(self):
        self._embed("embedded-index", self.entries)
        self._embed("font-licenses", [_read(p) for p in sorted((DOCS / "static/fonts").glob("OFL-*.txt"))])
        self.handle.write("<script>\n" + _read(DOCS / "static/annotation.js") + "\n</script></body></html>\n")
