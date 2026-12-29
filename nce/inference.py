"""Run an NCE session with recorded edits or a LongCat completions endpoint."""
from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .annotate.inputs import normalize, plain, require
from .annotate.recorded import COLLECTION
from .annotate.trajectory import Observation
from .endpoint import Endpoint
from .grammar import Append, Drop, Rewrite, serialize
from .longcat import CLOSE, Session, render_output, tokenizer_from_file
from .render import approx_tokens
from .runtime import REMINDER_TEXT, ReminderPolicy
from .tokens import ADDR_BASE, encode_address


def _address(s):
    hi, lo = map(int, s.split(":"))
    require(0 <= hi < ADDR_BASE and 0 <= lo < ADDR_BASE, "Invalid address")
    return hi * ADDR_BASE + lo


def _recorded_output(data):
    edits = []
    for e in data["edits"]:
        ids = tuple(map(_address, e["addrs"]))
        if e["op"] == "drop":
            edits.append(Drop(ids))
        elif e["op"] == "rewrite":
            edits.append(Rewrite(ids[0], e["text"]))
        else:
            require(e["op"] == "append", "Unexpected recorded operator")
            edits.append(Append(e["text"]))
    action = data["action"]
    parts = [data["rationale"] or "", serialize(edits), action["text"] or ""]
    for call in action["calls"]:
        body = json.dumps({"name": call["tool"], "arguments": call["args"]}, ensure_ascii=False)
        parts.append("<tool_call>" + body + "</tool_call>")
    return render_output("\n".join(filter(None, parts)))


def replay():
    """Execute session zero of the published MuJoCo trace using its displayed excerpts."""
    data = json.loads((COLLECTION.parent / "cases/tune-mjcf.json").read_text(encoding="utf-8"))
    session = Session("You are a terminal agent.", data["task"])
    for row in data["turns"]:
        if row["session"] != 0:
            break
        body = _recorded_output(row["output"])
        before = session.prompt(row["reminder"])
        step = session.step(body, row["reminder"])
        require(all(r.executed for r in step.results), f"Recorded edit failed at turn {row['t']}")
        session.observe([Observation(item["tool"], item["text"]) for item in row["observations"]])
        expected = [_address(b["addr"]) for b in row["blocks"]]
        require([b.address for b in session.state.live_blocks()] == expected,
                f"Block list differs at turn {row['t']}")
        yield {"turn": row["t"], "before": before, "body": body, "step": step.to_json(),
               "after": session.prompt()}


def prefix(raw, turn):
    """Reconstruct the raw prompt *before* turn. Only completed turns supply results."""
    require(type(turn) is int and 1 <= turn <= raw.T + 1, "Turn is outside this session")
    session = Session(raw.system, raw.task, raw.meta.get("tools", ()))
    for tr in raw.turns[:turn - 1]:
        session.step(render_output(tr.output))
        session.observe(tr.observations)
    return session


def generate(session, endpoint, *, reminder=None, max_tokens=4096, policy=None, counter=approx_tokens):
    """Generate one turn and commit its edits. The caller supplies the next observation."""
    if reminder is None and policy:
        reminder = policy.due(counter(session.prompt()), session.turn)
    require(reminder is None or reminder in REMINDER_TEXT, "Unknown reminder")
    prompt = session.prompt(reminder)
    result = endpoint.post("completions", prompt=prompt, temperature=1.0, top_p=0.95, top_k=50,
                           max_tokens=max_tokens, stream=False, stop=[CLOSE], skip_special_tokens=False)
    text = result.get("text")
    require(isinstance(text, str) and text.strip(), "The completion has no text")
    text = text.removesuffix(CLOSE)
    require(CLOSE not in text, "Server returned more than one assistant turn")
    turn = session.turn
    step = session.step(text, reminder)
    if policy and reminder:
        policy.issued(reminder, turn)
        policy.outcome(reminder, step.executed)
    return {"turn": turn, "before": prompt, "body": text, "reminder": reminder,
            "step": step.to_json(), "after": session.context()}


def run_request(data, endpoint, max_tokens, *, budget=None, counter=approx_tokens):
    """Stateless one-step interface. Each request carries its own session history."""
    require(isinstance(data, dict) and isinstance(data.get("task"), str), "Missing task")
    turns = data.get("history", [])
    require(isinstance(turns, list), "Expected a history array")
    require(data["task"].strip(), "Empty task")
    tools = data.get("tools", [])
    require(isinstance(tools, list), "Expected an array of function declarations")
    plain(json.dumps(tools), "tool declarations")
    session = Session(data.get("system", ""), data["task"], tools)
    policy = ReminderPolicy(budget) if budget else None
    for t, row in enumerate(turns, 1):
        require(isinstance(row, dict) and isinstance(row.get("body"), str), "Expected history[].body")
        reminder = row.get("reminder")
        require(reminder is None or reminder in REMINDER_TEXT, "Unknown reminder")
        step = session.step(row["body"], reminder)
        if reminder and policy:
            policy.issued(reminder, t)
            policy.outcome(reminder, step.executed)
        obs = row.get("observations", [])
        require(isinstance(obs, list) and all(isinstance(x, dict) for x in obs),
                f"Expected observations at turn {t}")
        for x in obs:
            require(x.get("role", "tool") in ("tool", "user"), "Expected a tool or user observation")
            if x.get("tool") is not None:
                plain(x["tool"], "tool name")
        session.observe([Observation(x.get("tool"), x["text"], x.get("role", "tool")) for x in obs])
    event = generate(session, endpoint, max_tokens=max_tokens, reminder=data.get("reminder"),
                     policy=policy, counter=counter)
    return {key: event[key] for key in ("turn", "body", "reminder", "step")}


def handler(endpoint, max_tokens, *, budget=None, counter=approx_tokens):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_json(self, status, value):
            body = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if self.path != "/turn":
                return self.send_json(404, {"error": "Use POST /turn"})
            if self.headers.get_content_type() != "application/json":
                return self.send_json(415, {"error": "Expected application/json"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                require(0 < length <= 16 * 1024 * 1024, "Expected a JSON body up to 16 MiB")
                row = json.loads(self.rfile.read(length))
                result = run_request(row, endpoint, max_tokens, budget=budget, counter=counter)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                return self.send_json(400, {"error": str(exc)})
            self.send_json(200, result)
    return Handler


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base-url", help="completions API base ending in /v1")
    p.add_argument("--model", default="longcat-nce")
    p.add_argument("--serve", type=int, metavar="PORT", help="listen for POST /turn on loopback")
    p.add_argument("--input", type=Path, help="JSON trajectory for live completion")
    p.add_argument("--turn", type=int, help="one-based decision in the input, default 9")
    p.add_argument("--reminder", choices=["soft", "hard", "none"], default="hard")
    p.add_argument("--max-tokens", type=int, default=4096)
    p.add_argument("--budget", type=int, help="automatic reminder budget for the loopback server")
    p.add_argument("--tokenizer", type=Path, help="NCE tokenizer.json for exact budget accounting")
    p.add_argument("--out", type=Path, help="save prompts, completions and runtime results as JSONL")
    args = p.parse_args(argv)
    if (args.serve is not None or args.input or args.turn is not None) and not args.base_url:
        p.error("Supply --base-url for live inference")
    if args.serve is None and (args.budget or args.tokenizer):
        p.error("--budget and --tokenizer configure the local server")
    if args.budget is not None and args.budget < 1:
        p.error("--budget must be positive")
    if args.serve is not None and (args.input or args.turn is not None or args.out):
        p.error("Use a one-shot call for --input, --turn or --out")
    if args.out and args.out.exists():
        p.error("Choose a new output file with --out")
    if args.max_tokens < 1:
        p.error("--max-tokens must be positive")
    if args.base_url:
        endpoint = Endpoint(args.base_url, args.model)
        if args.serve is not None:
            if args.tokenizer:
                tok = tokenizer_from_file(args.tokenizer)

                def counter(text):
                    return len(tok.encode(text, add_special_tokens=False).ids)
            else:
                counter = approx_tokens
            route = handler(endpoint, args.max_tokens, budget=args.budget, counter=counter)
            with ThreadingHTTPServer(("127.0.0.1", args.serve), route) as server:
                print(f"POST http://127.0.0.1:{server.server_port}/turn", flush=True)
                server.serve_forever()
            return
        path = args.input or COLLECTION / "dual-buffer/raw.json"
        raw = normalize(json.loads(path.read_text(encoding="utf-8")))
        t = args.turn if args.turn is not None else (raw.T if args.input else 9)
        session = prefix(raw, t)
        reminder = None if args.reminder == "none" else args.reminder
        events = [generate(session, endpoint, reminder=reminder, max_tokens=args.max_tokens)]
        print("Live completion")
    else:
        events = list(replay())
        print("Recorded model trace · tune-mjcf · session 0 · zero-based turns")
    for event in events:
        step = event["step"]
        if step["results"] or args.base_url:
            print(f"Turn {event['turn']} · {len(step['results'])} edits")
            for r in step["results"]:
                op = r["edit"]
                targets = op.get("addresses", [op.get("address", r.get("new_address"))])
                print(" ", op["op"], " ".join(encode_address(a) for a in targets if a is not None),
                      r["status"], op.get("text", "")[:100])
            print(" ", step["action"][:180].replace("\n", " "))
    if args.out:
        with args.out.open("x", encoding="utf-8") as f:
            for event in events:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError) as exc:
        sys.exit(f"nce.inference: {exc}")
