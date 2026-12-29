/* Native Context Editing · static trajectory reader. All transcript content is text. */
"use strict";
const $ = id => document.getElementById(id);
const fmt = n => n.toLocaleString("en-US");
const two = n => String(n).padStart(2, "0");
const seq = n => String(n).padStart(3, "0");
const addr = n => two(Math.floor(n / 32)) + ":" + two(n % 32);
const sid = n => "<sid_hi_" + two(Math.floor(n / 32)) + "><sid_lo_" + two(n % 32) + ">";
const pages = ["raw", "release", "edits", "segments"];
const node = (tag, cls, text) => {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
};
const line = (cls, ...children) => {
  const el = node("div", cls);
  el.append(...children);
  return el;
};
const button = (text, onClick, cls = "") => {
  const b = node("button", cls, text);
  b.type = "button";
  b.addEventListener("click", onClick);
  return b;
};
const text = (s, cls = "") => node("span", cls, s);
const badge = (s, cls = "addr") => text(s, "chip " + cls);
const pressed = (b, active) => b.setAttribute("aria-pressed", String(active));
const folder = id => "data/annotations/" + encodeURIComponent(id) + "/";
const embedded = $("embedded-index");
const blobURLs = [];
let catalog = [], data, index = 0, turn = 1, page = "edits", revision = 0;
let segmentIndex = 0, selectedBlock, selectedAddress, clipTimer;
const detail = $("detail");
const entry = () => catalog[index];
const showText = (title, content) => {
  $("doc-title").textContent = title;
  $("doc-body").textContent = content.replace(/⎯/g, "─");
  $("document").showModal();
  $("doc-body").scrollTop = 0;
};
function card(title, body, cls = "", prose = false) {
  const div = node("section", "card " + cls);
  const preview = (body || "∅").replace(/⎯{4,}/g, "────").replace(/\n{4,}/g, "\n\n");
  const pre = node("pre", prose ? "prose" : "", preview);
  pre.tabIndex = 0;
  div.append(line("cardhead", text(title), button("Expand ↗", () => showText(title, body), "link")), pre);
  return div;
}
function codeBlock(title, value, cls = "snippet", open = false) {
  const div = node("details", cls);
  const s = node("summary");
  if (typeof title === "string") s.textContent = title;
  else s.append(...title);
  div.append(s);
  function fill() {
    if (div.childElementCount > 1) return;
    const pre = node("pre");
    pre.tabIndex = 0;
    for (const part of value.split(/(<\/?ctx>|<op_(?:drop|append|rewrite)>|<sid_(?:hi|lo)_\d\d>)/g)) {
      const k = part.startsWith("<op_") ? part.slice(4, -1)
        : part.startsWith("<sid_") ? "badge" : /^<\/?ctx>$/.test(part) ? "env" : "";
      pre.append(k ? node("mark", k, part) : document.createTextNode(part.replace(/⎯/g, "─")));
    }
    div.append(pre);
  }
  div.addEventListener("toggle", fill);
  if (open) { fill(); div.open = true; }
  return div;
}

function positions(raw, record, stats) {
  // A source ordinal and a live address diverge as soon as the first note arrives.
  const sources = [null, null], live = new Map(), events = new Map();
  record.decisions.forEach((d, i) => events.set(d.turn, {...d, ...stats.decisions[i]}));
  let next = 2;
  raw.turns.forEach((t, i) => {
    const d = events.get(i + 1);
    if (d) d.ops = d.edits.map((edit, k) => {
      const change = d.changes[k];
      const a = edit.op === "append" ? next++ : (sources[edit.block]?.address ?? change.address);
      if (a !== change.address) throw Error("Address mismatch");
      const before = live.get(a);
      if (edit.op === "drop") live.delete(a);
      else live.set(a, edit.text);
      return {...edit, ...change, old: before, turn: i + 1};
    });
    t.observations.forEach(obs => {
      sources.push({...obs, address: next, action: i + 1});
      live.set(next++, obs.text);
    });
  });
  const ops = [...events.values()].flatMap(d => d.ops);
  const releases = record.releases.map(r => ({...r, source: sources[r.block],
    edited: ops.filter(e => e.block === r.block)}));
  return {events, sources, releases};
}

async function fetchData(url, json = true) {
  if (embedded) {
    if (url === "data/annotations/index.json") return JSON.parse(embedded.textContent);
    const n = catalog.findIndex(r => url.startsWith(folder(r.id)));
    const name = url.split("/").pop();
    return JSON.parse($("trace-" + n).textContent)[name];
  }
  const r = await fetch(url);
  if (!r.ok) throw Error("HTTP " + r.status);
  return json ? r.json() : r.text();
}

async function openTrace(i, opts = {}) {
  const current = ++revision;
  $("reader").hidden = true;
  $("copy").disabled = true;
  $("message").hidden = false;
  $("message").textContent = "Loading trajectory…";
  const item = catalog[i], path = folder(item.id);
  try {
    const [raw, annotated, record, stats] = await Promise.all(
      ["raw", "annotated", "record", "stats"].map(k => fetchData(path + k + ".json")));
    if (current !== revision) return;
    index = i;
    data = {raw, annotated, record, stats, ...positions(raw, record, stats)};
    page = pages.includes(opts.page) ? opts.page : "edits";
    turn = Number(opts.turn);
    if (!Number.isInteger(turn) || turn < 1 || turn > item.turns)
      turn = !item.local && item.id === "dual-buffer" ? 14 : item.edit_turns[0] || 1;
    selectedBlock = Number(opts.block) || undefined;
    selectedAddress = Number(opts.address) || undefined;
    $("total").textContent = catalog.length;
    if (catalog.length === 1) {
      $("browse").textContent = item.local ? "Local trace" : "Coding trace";
      $("browse").disabled = true;
      $("ordinal").hidden = true;
      document.querySelector(".pager").hidden = true;
    }
    document.querySelector(".run").hidden = !!item.local;
    document.querySelector(".all-traces").hidden = !!item.local;
    $("ordinal").textContent = seq(i + 1) + " / " + catalog.length;
    $("case-title").textContent = item.title;
    $("meta").replaceChildren(...[item.area, item.language, item.turns + " turns",
      item.edit_turns.length + " editing " + (item.edit_turns.length === 1 ? "turn" : "turns"),
      item.segments + (item.segments === 1 ? " segment" : " segments")].map(s => text(s)));
    $("scrub").max = item.turns;
    $("previous").disabled = i === 0;
    $("next").disabled = i === catalog.length - 1;
    $("command").textContent = item.local ? "" : "python3 -m nce.annotate --example " + item.id;
    $("copy").disabled = false;
    $("copied").textContent = "";
    while (blobURLs.length) URL.revokeObjectURL(blobURLs.pop());
    const stored = embedded ? JSON.parse($("trace-" + i).textContent) : null;
    document.querySelectorAll("[data-file]").forEach(a => {
      if (stored) {
        const value = stored[a.dataset.file];
        const content = typeof value === "string" ? value : JSON.stringify(value,null,2) + "\n";
        const link = URL.createObjectURL(new Blob([content], {type:"application/octet-stream"}));
        blobURLs.push(link);
        a.href = link;
      } else a.href = path + a.dataset.file;
      a.download = item.id.replace(/[^a-zA-Z0-9_.-]+/g, "-") + "-" + a.dataset.file;
    });
    $("message").hidden = true;
    $("reader").hidden = false;
    render();
  } catch (err) {
    if (current !== revision) return;
    $("reader").hidden = true;
    $("message").hidden = false;
    $("message").replaceChildren("This trace could not be loaded. ",
      button("Retry", () => openTrace(i, opts), "link"));
    console.error(err);
  }
}

function chart() {
  if (!data || $("reader").hidden) return;
  const host = $("chart"), w = host.clientWidth, h = 128;
  if (w < 60) return;
  const pairs = data.stats.observations;
  const high = Math.max(1000, Math.ceil(Math.max(...pairs.flat()) / 2000) * 2000);
  const X = 42, Y = 107, H = 89, width = (w - X - 3) / pairs.length;
  const y = n => Y - H * n / high;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("viewBox", "0 0 " + w + " " + h);
  const draw = (kind, attrs, value) => {
    const el = document.createElementNS(svg.namespaceURI, kind);
    Object.entries(attrs).forEach(([k,v]) => el.setAttribute(k, v));
    if (value !== undefined) el.textContent = value;
    svg.append(el);
  };
  const hits = [];
  for (const n of [0, high / 2, high]) {
    draw("line", {x1:X, x2:w-1, y1:y(n), y2:y(n), class:"grid"});
    draw("text", {x:X-8, y:y(n)+3, "text-anchor":"end", class:"tick"}, n === 0 ? "0" : n/1000 + "k");
  }
  const spacing = Math.max(1, Math.ceil(32 / width));
  const dx = Math.max(0.8, Math.min(5, width * .13));
  pairs.forEach(([before, after], i) => {
    const x = X + width*i, bw = Math.max(1, width - dx*2), active = i+1 === turn;
    const label = "Turn " + (i+1) + " · " + fmt(before) + (before === after ? "" : " → " + fmt(after)) + " tokens";
    if (active) draw("rect", {x, y:0, width, height:Y, fill:"var(--brand-tint)", rx:4});
    const top = y(before);
    if (before > after) {
      draw("rect", {x:x+dx, y:top, width:bw, height:y(after)-top+1, rx:2, fill:"var(--chip-rewrite-bg)"});
      draw("line", {x1:x+dx, x2:x+dx+bw, y1:top, y2:top, stroke:"var(--block-rewritten)", "stroke-width":2});
    }
    draw("rect", {x:x+dx, y:Math.min(y(after),Y-2), width:bw, height:Math.max(2,Y-y(after)),
      rx:Math.min(2,bw/3), fill:active ? "var(--brand)" : "var(--block-tool)"});
    if (active || (i % spacing === 0 && Math.abs(i+1-turn)*width>22)) {
      draw("text", {x:x+width/2, y:Y+15, "text-anchor":"middle", class:"tick",
        style:active ? "fill:var(--brand-strong);font-weight:700" : ""}, String(i+1));
    }
    if (active) {
      const cx = Math.max(X+32, Math.min(w-34, x+width/2));
      draw("text", {x:cx, y:Math.max(11, top-7), "text-anchor":"middle", class:"tick",
        style:"fill:var(--brand-strong);font-weight:600"}, fmt(before));
    }
    const hit = button("", () => go(i+1));
    hit.tabIndex = -1;
    hit.title = label;
    hit.setAttribute("aria-label", label);
    hit.style.left = x+"px";
    hit.style.width = width+"px";
    hits.push(hit);
  });
  host.replaceChildren(svg, ...hits);
}

function go(t, view = page, block) {
  if (t < 1 || t > entry().turns) return;
  turn = t;
  page = view;
  selectedBlock = block;
  selectedAddress = undefined;
  render();
}

// Source block numbers and live addresses can diverge after an append.
function linkToSelection() {
  const params = new URLSearchParams({trace:entry().id, turn:String(turn), view:page});
  if ((page === "release" || page === "edits") && selectedBlock) params.set("block", selectedBlock);
  else if (page === "edits" && selectedAddress) params.set("address", selectedAddress);
  const url = (embedded ? "#" : "?") + params;
  if ((embedded ? location.hash : location.search) !== url)
    history.replaceState(null, "", url);
}

function render() {
  $("turn").textContent = turn + " / " + entry().turns;
  $("scrub").value = turn;
  $("back").disabled = turn === 1;
  $("forward").disabled = turn === entry().turns;
  const jumps = entry().edit_turns.map(t => {
    const b = button(String(t), () => go(t, "edits"));
    pressed(b, t === turn);
    b.setAttribute("aria-label", "Edits at turn " + t);
    return b;
  });
  $("jumps").replaceChildren(text(jumps.length ? "Jump to edits" : "Context kept throughout"), ...jumps);
  chart();
  document.querySelectorAll(".tabs button").forEach(b => pressed(b, b.dataset.page === page));
  segmentIndex = data.stats.segments.findIndex(s => turn <= s.turns[1]);
  detail.replaceChildren();
  ({raw: rawView, release: releaseView, edits: editsView, segments: segmentView})[page]();
  linkToSelection();
}

function rawView() {
  const row = data.raw.turns[turn-1];
  const result = row.observations.map(o => (o.tool || "user") + "\n" + o.text).join("\n\n");
  detail.append(line("status", node("b", "", "Turn " + turn), badge("Raw input")),
    node("p", "description", "The agent emits an action. Each result enters the context as a separate, addressable block before the next turn."),
    line("pair", card("Recorded action", row.output), card("Results of this action", result || "The session ends with the agent’s answer.")));
  const incoming = data.sources.slice(2).filter(b => b.action === turn);
  incoming.forEach(b => {
    const release = data.releases.find(r => r.source.address === b.address);
    if (release) detail.append(line("more", badge("Address " + addr(b.address)),
      button("See why it becomes editable →", () => go(turn, "release", release.block), "link")));
  });
  detail.append(codeBlock("Full task", data.raw.task));
}

function selection(items, selected, label, draw) {
  const nav = line("opnav"), body = line("decision-body");
  nav.setAttribute("aria-label", label);
  const buttons = items.map((item, i) => {
    const b = button("", () => choose(i));
    b.append(...item);
    nav.append(b);
    return b;
  });
  function choose(i) {
    buttons.forEach((b,j) => pressed(b, i === j));
    body.replaceChildren();
    draw(body,i);
    const el = buttons[i];
    if (nav.scrollWidth > nav.clientWidth) {
      const start = el.offsetLeft - buttons[0].offsetLeft;
      if (start < nav.scrollLeft || start + el.offsetWidth > nav.scrollLeft + nav.clientWidth)
        nav.scrollLeft = start - (nav.clientWidth - el.offsetWidth)/2;
    }
    else if (el.offsetTop - buttons[0].offsetTop + el.offsetHeight > nav.clientHeight + nav.scrollTop
        || el.offsetTop < buttons[0].offsetTop + nav.scrollTop)
      nav.scrollTop = el.offsetTop - buttons[0].offsetTop;
  }
  detail.append(line("detail-grid", nav, body));
  choose(Math.max(0, selected));
}

function releaseView() {
  const rows = data.releases;
  detail.append(line("status", node("b", "", "Offline teacher"), badge(rows.length + " source blocks")),
    node("p", "description", "The teacher reads the finished session and cites the last use of each edited observation. A later reuse of a path, number or identifier can move the release forward."));
  let i = rows.findIndex(r => r.block === selectedBlock);
  if (i < 0) i = rows.findIndex(r => r.proposal && r.edited.some(e => e.turn === turn));
  if (i < 0) i = rows.findIndex(r => r.edited.some(e => e.turn === turn && e.op === "rewrite"));
  if (i < 0) i = rows.findIndex(r => r.edited.some(e => e.turn === turn));
  if (i < 0) i = rows.findIndex(r => r.proposal);
  if (!rows.length) {
    detail.append(node("p", "description", "The agent keeps the original observations throughout this session."));
    return;
  }
  selection(rows.map(r => [text(addr(r.source.address), "num"), text("after T" + r.after_turn,"sub")]),
    i, "Released blocks", (body, n) => {
      const r = rows[n], src = r.source, edit = r.edited[0];
      selectedBlock = r.block;
      linkToSelection();
      body.append(line("status", node("b","","Block " + r.block), badge(sid(src.address)),
        text(r.stage === "review" ? "Second pass" : "Forward pass")));
      const f = line("release-flow", text("Entered T" + (src.action+1),"badge"));
      if (r.proposal) f.append(text("→"), badge("Proposed after T" + r.proposal.after_turn, r.proposal.kind));
      f.append(text("→"), text("Released after T" + r.after_turn,"badge"),
        text("→"), badge(edit.op + " T" + edit.turn, edit.op));
      body.append(f);
      if (r.proposal) {
        const clue = r.guard === "file_edit" ? "The agent edits the same file again." :
          r.guard === "blueprint" ? "This observation guides a later implementation." :
          "A literal reappears later in the recorded session.";
        body.append(node("p","rationale", clue + " The release check keeps this block through turn " + r.after_turn + "."));
        if (r.reused && r.reused.length) body.append(line("native", ...r.reused.map(s => badge(s))));
      }
      if (r.cause) body.append(codeBlock(r.proposal ? "Initial judgment" : "Cited event",r.cause,!r.proposal ? "snippet evidence" : "snippet",!r.proposal));
      body.append(codeBlock("Original observation · after turn " + src.action, src.text),
        line("more",button("Read the source turn", () => go(src.action, "raw"), "link"),
          button("Inspect the edit at turn " + edit.turn + " →",
            () => go(edit.turn, "edits", r.block), "primary")));
    });
}

function editsView() {
  const d = data.events.get(turn);
  const kind = {milestone:"Milestone",soft:"Soft reminder",hard:"Hard reminder"};
  const bar = line("status", node("b","","Turn " + turn));
  const obs = data.stats.observations[turn-1];
  if (d) bar.append(badge(kind[d.trigger]));
  if (d && d.ops.length) bar.append(text(fmt(obs[0]) + " → " + fmt(obs[1]) + " observation tokens","count"));
  detail.append(bar);
  if (!d || !d.ops.length) {
    const next = entry().edit_turns.find(t => t > turn) || entry().edit_turns[0];
    detail.append(node("p","rationale",d?.note || (d ? "The decision leaves this context intact." : "The agent continues with its existing context.")),
      line("pair",card("Recorded action",data.raw.turns[turn-1].output),
        card("Training target",data.annotated.turns[turn-1].output)),
      line("more", next ? button("Jump to editing turn " + next + " →", () => go(next), "link")
                        : button("Inspect the training segment →", () => go(turn,"segments"), "link")));
    return;
  }
  detail.append(node("p","rationale",d.note));
  let preferred = selectedBlock ? d.ops.findIndex(e => e.block === selectedBlock) : -1;
  if (preferred < 0 && selectedAddress) preferred = d.ops.findIndex(e => e.address === selectedAddress);
  if (preferred < 0) preferred = d.ops.findIndex(e => e.op === "rewrite");
  selection(d.ops.map(e => [badge(e.op,e.op), text(addr(e.address),"num")]),
    preferred,"Edits at this turn", (body,i) => {
      const e = d.ops[i];
      selectedBlock = e.block;
      selectedAddress = e.address;
      linkToSelection();
      const chips = line("native", badge("<ctx>","env"), badge("<op_" + e.op + ">",e.op));
      if (e.op !== "append") chips.append(badge(sid(e.address)));
      if (e.op !== "drop") chips.append(text("…", "muted"));
      chips.append(badge("</ctx>","env"));
      const left = e.op === "append" ?
        card("Before", "The agent combines facts from several observations in a new note.", "", true)
        : card("Before · " + fmt(e.before) + " tokens", e.old);
      const right = card("After · " + fmt(e.after) + " tokens",
        e.text || "The runtime retires this address. Its content leaves the next prompt.", "after", true);
      body.append(line("pair",left,right),chips);
      const more = line("more");
      if (e.block !== undefined) more.append(button("Why block " + e.block + " was released", () => go(turn,"release",e.block),"link"));
      else more.append(text("New note · " + addr(e.address),"sub"));
      more.append(button("Inspect the training segment →", () => go(turn,"segments"),"link"));
      body.append(more);
      if (turn < entry().turns) {
        const next = button("View this address in the next prefix →", async () => {
          const selected = data, nextIndex = segmentIndex + 1;
          if (!selected.segments) {
            try {
              const lines = await fetchData(folder(entry().id) + "segments.jsonl", false);
              selected.segments = lines.trim().split("\n").map(s => JSON.parse(s));
            } catch {
              next.textContent = "Retry loading the next prefix";
              return;
            }
          }
          if (selected !== data || !next.isConnected) return;
          const prefix = selected.segments[nextIndex].pieces[0].text;
          const pos = prefix.indexOf(sid(e.address));
          const end = pos < 0 ? -1 : prefix.slice(pos+1).search(/<sid_hi_|<longcat_assistant>/);
          const chunk = pos < 0 ? "The address is absent from the new prefix." :
            prefix.slice(pos, end < 0 ? undefined : pos+1+end);
          showText("Segment " + (nextIndex+1) + " · address " + addr(e.address), chunk);
        }, "link");
        body.append(line("more", next));
      }
    });
  const target = data.annotated.turns[turn-1].output;
  detail.append(codeBlock("Complete annotated action · turn " + turn, target));
}

async function segmentView() {
  const current = data, i = segmentIndex;
  const row = data.stats.segments[i];
  detail.append(line("status", node("b","","Segment " + (i+1)),badge("Turns " + row.turns.join("–")),
    text(fmt(row.supervised) + " supervised / " + fmt(row.tokens) + " tokens","count")),
    node("p","description","Each edit closes a segment. The next one opens with the updated blocks and the agent’s visible history. Blue marks the tokens that contribute to the loss."));
  const nav = line("segments");
  data.stats.segments.forEach((s,n) => {
    const b = button("",() => go(s.turns[1],"segments"));
    const bar = line("timeline",text(""),text("","train"));
    bar.firstChild.style.flex = s.tokens - s.supervised;
    bar.lastChild.style.flex = s.supervised;
    b.append(text("Turns " + s.turns.join("–")),bar,text(fmt(s.supervised) + " targets","sub"));
    pressed(b,i===n);
    nav.append(b);
  });
  const result = line("pieces",text("Loading pieces…","sub"));
  detail.append(nav,result);
  try {
    if (!data.segments) {
      const lines = await fetchData(folder(entry().id) + "segments.jsonl",false);
      current.segments = lines.trim().split("\n").map(s => JSON.parse(s));
    }
    if (current !== data || !result.isConnected) return;
    const pieces = current.segments[i].pieces;
    const close = pieces.length-1;
    result.replaceChildren(...pieces.map((piece,k) => {
      const start = row.turns[0];
      const target = start + pieces.slice(0,k).filter(p => p.loss).length;
      const name = k === 0 ? "Prefix" : piece.loss ? "Turn " + target + " · assistant"
        : (piece.text.includes("[context-monitor]") ? "Reminder" : "Observation") + " before turn " + target;
      const count = piece.text.match(/<ctx>/g)?.length || 0;
      const label = [badge("loss " + piece.loss, piece.loss ? "addr" : "env"),
        text(name + (count ? " · " + count + " edits" : ""))];
      return codeBlock(label,piece.text,piece.loss ? "piece train" : "piece",k === close && !!count);
    }));
  } catch (err) {
    result.replaceChildren(button("Retry loading segments", () => render(), "link"));
  }
}

function filter() {
  const query = $("search").value.toLowerCase().trim();
  const area = $("area").value, op = $("operation").value;
  const choices = [];
  catalog.forEach((r,i) => {
    if (area && r.area !== area) return;
    if (op === "multiple" ? r.edit_turns.length < 2 : op === "hard" ? !r.triggers.includes("hard")
        : op && !r.operations[op]) return;
    if (![r.title,r.id,r.language,r.area].join(" ").toLowerCase().includes(query)) return;
    const b = button("", () => { $("collection").close(); openTrace(i); });
    const name = text(r.title);
    name.append(text(r.language + " · " + r.area,"sub"));
    b.append(text(seq(i+1),"num"),name,text(r.turns + " turns","sub"));
    if (i === index) b.setAttribute("aria-current","true");
    choices.push(b);
  });
  $("found").textContent = choices.length ? choices.length + " of " + catalog.length + " traces" : "No matching traces";
  $("choices").replaceChildren(...choices);
  if (!choices.length) $("choices").append(button("Clear filters", () => {
    $("search").value = $("area").value = $("operation").value = "";
    filter();
  }, "link"));
  $("choices").scrollTop = 0;
}

$("counts").onclick = () => showText("Reading the chart",
  "Each bar counts the text of the tool observations and notes in view just before the agent acts. The amber cap marks the tokens freed by edits. The base shows what remains.\n\nThe chart uses the NCE tokenizer on each block body. The Segments tab counts the entire rendered sequence, including the prompt, addresses, role tags, actions and edits.\n\nThe trigger labels come from the original annotation run. The display counts use the published, normalized trace.");
$("theme").onclick = () => {
  const root = document.documentElement;
  const mode = root.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  root.dataset.theme = mode === "dark" ? "light" : "dark";
  if (!embedded) {
    try { localStorage.setItem("nce-theme",root.dataset.theme); } catch {}
  }
};
$("browse").onclick = () => { filter(); $("collection").showModal(); $("search").focus(); };
$("task").onclick = () => showText(entry().title,data.raw.task);
$("search").oninput = $("area").onchange = $("operation").onchange = filter;
$("previous").onclick = () => openTrace(index-1);
$("next").onclick = () => openTrace(index+1);
$("back").onclick = () => go(turn-1);
$("forward").onclick = () => go(turn+1);
$("scrub").oninput = e => go(Number(e.target.value));
document.querySelectorAll(".tabs button").forEach(b => b.onclick = () => go(turn,b.dataset.page));
document.querySelectorAll(".close").forEach(b => b.onclick = () => b.closest("dialog").close());
document.querySelectorAll("dialog").forEach(d => d.addEventListener("click",e => {
  if (e.target === d) {
    const r = d.getBoundingClientRect();
    if (e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom) d.close();
  }
}));
$("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("command").textContent);
    $("copied").textContent = "Copied";
  } catch {
    const sel = getSelection();
    sel.selectAllChildren($("command"));
    $("copied").textContent = "Command selected";
  }
  clearTimeout(clipTimer);
  clipTimer = setTimeout(() => { $("copied").textContent = ""; },2200);
};
if (!embedded && navigator.clipboard && location.protocol !== "file:") {
  const share = $("share");
  let reset;
  share.hidden = false;
  share.onclick = async () => {
    try {
      await navigator.clipboard.writeText(location.href);
      share.textContent = "Copied";
    } catch {
      showText("Link to this turn", location.href);
    }
    clearTimeout(reset);
    reset = setTimeout(() => { share.textContent = "Copy link"; }, 2000);
  };
}
new ResizeObserver(chart).observe($("chart"));
async function init() {
  try {
    catalog = await fetchData("data/annotations/index.json");
    for (const area of [...new Set(catalog.map(r => r.area))].sort())
      $("area").append(new Option(area,area));
    if (!catalog.length) {
      $("message").textContent = "The audit discarded every session. See report.jsonl for the findings.";
      return;
    }
    const p = new URLSearchParams(embedded ? location.hash.slice(1) : location.search);
    const i = Math.max(0,catalog.findIndex(x => x.id === p.get("trace")));
    await openTrace(i,{turn:p.get("turn"),page:p.get("view"),block:p.get("block"),address:p.get("address")});
    if (!embedded && p.has("turn") && !$("reader").hidden) {
      await document.fonts.ready;
      const target = $("reader");
      window.scrollTo({top: Math.max(0, scrollY + target.getBoundingClientRect().top - 18), behavior:"instant"});
    }
  } catch (err) {
    $("message").textContent = "Open this page over HTTP to load the trajectory collection.";
    console.error(err);
  }
}
init();
