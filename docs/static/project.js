/* Homepage previews read the same public records as the two full demos. */
(() => {
  "use strict";
  const byId = id => document.getElementById(id);
  const fmt = n => n.toLocaleString("en-US");
  const two = n => String(n).padStart(2, "0");
  const address = n => two(Math.floor(n / 32)) + ":" + two(n % 32);

  async function load(path) {
    const response = await fetch(path);
    if (!response.ok) throw new Error(path);
    return response.json();
  }

  function turns(host, numbers, first, pick) {
    const label = document.createElement("span");
    label.textContent = "Turn";
    host.append(label);
    const choices = numbers.map(n => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = n;
      b.setAttribute("aria-label", "Turn " + n);
      b.addEventListener("click", () => select(n));
      host.append(b);
      return b;
    });
    function select(n) {
      pick(n);
      choices.forEach((button, i) => button.setAttribute("aria-pressed", String(numbers[i] === n)));
    }
    select(first);
    host.hidden = false;
  }

  async function trainingPreview() {
    // The reader selects the same rewrite, even on turns with several operations.
    const examples = [
      [9, 2, "Source tree", "The summary keeps the file paths used to locate the player."],
      [14, 12, "Test output", "The summary keeps the five failing tests and the error locations."],
      [17, 7, "Engine implementation", "The summary keeps the buffer design and playback settings."],
      [20, 15, "Test rerun", "The summary records which two tests still failed on the previous run."]
    ];
    const data = await load("data/annotations/dual-buffer/stats.json");
    const rows = new Map();
    for (const [t, block, title, note] of examples) {
      const change = data.decisions.find(d => d.turn === t)?.changes.find(c => c.address === block);
      if (!change || !change.before || !change.after) return;
      rows.set(t, {block, title, note, ...change});
    }
    turns(byId("training-turns"), [...rows.keys()], 14, t => {
      const c = rows.get(t);
      byId("example-address").textContent = address(c.address);
      byId("example-kind").textContent = c.title + " · tokens";
      byId("raw-count").textContent = fmt(c.before);
      byId("kept-count").textContent = fmt(c.after);
      byId("kept-meter").style.width = (100 * c.after / c.before) + "%";
      byId("example-note").textContent = c.note;
      const url = "annotation.html?trace=dual-buffer&turn=" + t + "&view=edits&block=" + c.block;
      byId("annotation-link").href = byId("annotation-open").href = url;
    });
  }

  function plot(series, budget, turn) {
    const container = byId("session-chart");
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    const width = Math.max(180, container.clientWidth);
    const height = Math.max(68, container.clientHeight);
    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
    svg.setAttribute("aria-hidden", "true");
    const right = width - 6;
    const bottom = height - 4;
    const top = 7;
    const max = Math.max(...series.map(v => v.context_tokens_without_edits), budget);
    const x = t => 4 + (right - 4) * t / (series.length - 1);
    const y = n => bottom - (n / max) * (bottom - top);
    const add = (name, attrs) => {
      const elem = document.createElementNS(ns, name);
      for (const [attr, value] of Object.entries(attrs)) elem.setAttribute(attr, String(value));
      svg.append(elem);
      return elem;
    };
    const edited = [], unedited = [];
    for (const v of series) {
      const x0 = x(v.t);
      unedited.push([x0, y(v.context_tokens_without_edits)]);
      edited.push([x0, y(v.context_tokens)]);
      if (v.context_tokens_after_edits !== v.context_tokens)
        edited.push([x0, y(v.context_tokens_after_edits)]);
    }
    const d = points => "M" + points.map(pair => pair.map(v => v.toFixed(2)).join(" ")).join("L");
    add("path", {d: d(edited) + " L" + right + " " + bottom + " H4Z", class: "plot-fill"});
    add("line", {x1: 68, y1:y(budget), x2:right, y2:y(budget), class:"plot-limit"});
    add("text", {x: 3, y: y(budget)+3, class: "plot-label"}).textContent = (budget / 1024) + "K limit";
    add("path", {d:d(unedited), class:"plot-raw"});
    add("path", {d:d(edited), class:"plot-nce"});
    const cx = x(turn.t), high = y(turn.context_tokens), low = y(turn.context_tokens_after_edits);
    add("line", {x1:cx, y1:high, x2:cx, y2:low, class:"plot-edit"});
    add("circle", {cx, cy:high, r:3.4, class:"plot-dot"});
    add("circle", {cx, cy:low, r:3.4, class:"plot-dot"});
    container.replaceChildren(svg);
    container.title = "Turn " + turn.t + " · " + fmt(turn.context_tokens) + " → " +
      fmt(turn.context_tokens_after_edits) + " tokens";
  }

  async function inferencePreview() {
    const trace = await load("data/cases/tune-mjcf.json");
    const series = trace.turns.filter(t => t.session === 0);
    const edits = series.filter(t => t.output.edits.length);
    let active;
    turns(byId("run-turns"), edits.map(t => t.t), 28, n => {
      active = edits.find(t => t.t === n);
      plot(series, trace.budget_tokens, active);
      byId("inference-note").textContent = "Turn " + n + " frees " + fmt(active.removed_tokens) +
        " tokens across " + active.output.edits.length + " edits.";
      const url = "demo.html?case=tune-mjcf&turn=" + n;
      byId("inference-link").href = byId("inference-open").href = url;
    });
    if ("ResizeObserver" in window) {
      new ResizeObserver(() => plot(series, trace.budget_tokens, active)).observe(byId("session-chart"));
    }
  }

  // Use the poster as the first control. Leave native controls in place
  // for playback, keyboard access and browsers with scripting disabled.
  function setupFilm() {
    const video = byId("pv");
    const play = byId("pv-play");
    const sound = byId("pv-sound");
    const strip = document.querySelector(".chapters");
    const chapters = [...strip.querySelectorAll("button")];
    const times = chapters.map(button => Number(button.dataset.time));
    let pending;
    video.controls = false;
    play.hidden = false;
    strip.hidden = false;

    function showTime() {
      const now = pending ?? video.currentTime;
      const current = times.filter(t => t <= now).length - 1;
      chapters.forEach((button, i) => {
        const end = times[i + 1] || video.duration || 130;
        const fraction = Math.max(0, Math.min(1, (now - times[i]) / (end - times[i])));
        button.style.setProperty("--progress", (fraction * 100).toFixed(2) + "%");
        if (i === current) button.setAttribute("aria-current", "time");
        else button.removeAttribute("aria-current");
      });
    }
    function seek() {
      if (pending !== undefined && video.readyState >= 1) {
        video.currentTime = pending;
        pending = undefined;
      }
      showTime();
    }
    async function start(at) {
      if (at !== undefined) pending = at;
      seek();
      try {
        await video.play();
      } catch (error) {
        if (error.name !== "NotAllowedError") return;
        // A link from the paper may arrive before the browser allows sound.
        video.muted = true;
        try {
          await video.play();
          sound.hidden = false;
        } catch {
          video.muted = false;
          play.hidden = false;
        }
      }
    }
    video.addEventListener("loadedmetadata", seek);
    video.addEventListener("timeupdate", showTime);
    video.addEventListener("playing", () => {
      const focused = document.activeElement === play;
      video.controls = true;
      play.hidden = true;
      if (focused) video.focus({preventScroll: true});
    });
    video.addEventListener("volumechange", () => { if (!video.muted) sound.hidden = true; });
    video.addEventListener("ended", () => {
      video.controls = false;
      play.hidden = false;
      sound.hidden = true;
    });
    function failed() {
      play.hidden = sound.hidden = strip.hidden = true;
      byId("pv-fallback").hidden = false;
    }
    video.addEventListener("error", failed);
    video.querySelector("source").addEventListener("error", failed);
    play.addEventListener("click", () => {
      if (video.ended) video.muted = false;
      start(video.ended ? 0 : undefined);
    });
    sound.addEventListener("click", () => {
      video.muted = false;
      sound.hidden = true;
      if (video.paused) start();
    });
    chapters.forEach((button, i) => {
      button.addEventListener("click", () => {
        start(times[i]);
        const rect = video.getBoundingClientRect();
        if (rect.top < 0 || rect.bottom > innerHeight)
          video.scrollIntoView({block:"center"});
      });
    });
    document.querySelector(".btn--film").addEventListener("click", () => {
      if (video.paused) start(video.ended ? 0 : undefined);
    });
    if (location.hash === "#video") {
      const t = Number(new URLSearchParams(location.search).get("t"));
      // Direct film links should arrive at the player before the first frame.
      // Recheck the offset after the display font has sized the title.
      const align = () => {
        if (location.hash === "#video")
          byId("video").scrollIntoView({block:"start", behavior:"instant"});
      };
      align();
      document.fonts.ready.then(align);
      start(times.includes(t) ? t : 0);
    }
  }

  // Keep all three benchmark tables in the document for print and no-JS readers.
  function setupResults() {
    // On narrow screens, stack success and cost with their own row labels.
    // Read both from the full table so that a correction only has one source.
    for (const scroll of document.querySelectorAll(".table-scroll")) {
      const table = scroll.querySelector("table");
      const groups = table.querySelectorAll("thead [scope=colgroup]");
      if (groups.length !== 2) continue;
      const pair = document.createElement("div");
      pair.className = "metric-pair";
      let offset = 0;
      for (const group of groups) {
        const part = table.cloneNode(true);
        part.caption.classList.remove("sr-only");
        part.caption.replaceChildren(...group.cloneNode(true).childNodes);
        const heading = part.tHead.rows[0].cells[0];
        heading.removeAttribute("rowspan");
        part.tHead.deleteRow(0);
        part.tHead.rows[0].prepend(heading);
        for (const row of part.rows) {
          [...row.cells].slice(1).forEach((cell, i) => {
            if (i < offset || i >= offset + group.colSpan) cell.remove();
          });
        }
        pair.append(part);
        offset += group.colSpan;
      }
      scroll.after(pair);
      scroll.classList.add("has-pair");
    }
    const group = document.querySelector(".result-tabs");
    const tabs = [...group.querySelectorAll("button")];
    function select(index) {
      tabs.forEach((tab, i) => {
        const panel = byId(tab.getAttribute("aria-controls"));
        const current = i === index;
        tab.setAttribute("aria-selected", String(current));
        tab.tabIndex = current ? 0 : -1;
        panel.hidden = !current;
        panel.setAttribute("role", "tabpanel");
        panel.setAttribute("aria-labelledby", tab.id);
      });
    }
    tabs.forEach((tab, i) => {
      tab.addEventListener("click", () => select(i));
      tab.addEventListener("keydown", e => {
        const moves = {ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: tabs.length - 1};
        if (!Object.prototype.hasOwnProperty.call(moves, e.key)) return;
        e.preventDefault();
        const next = (moves[e.key] + tabs.length) % tabs.length;
        tabs[next].focus();
        select(next);
      });
    });
    group.hidden = false;
    const index = tabs.findIndex(t => "#" + t.getAttribute("aria-controls") === location.hash);
    select(Math.max(0,index));
  }

  const menu = document.querySelector(".more-nav");
  document.addEventListener("click", event => {
    if (!menu.contains(event.target) || event.target.closest("a")) menu.open = false;
  });
  menu.addEventListener("focusout", event => {
    if (event.relatedTarget && !menu.contains(event.relatedTarget)) menu.open = false;
  });
  menu.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    menu.open = false;
    menu.querySelector("summary").focus();
  });

  setupFilm();
  setupResults();

  for (const b of document.querySelectorAll("[data-copy]")) {
    const el = byId(b.dataset.copy);
    if (!el) continue;
    b.hidden = false;
    let timer;
    b.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(el.textContent);
        b.textContent = "Copied";
      } catch {
        const selection = window.getSelection();
        selection.selectAllChildren(el);
        b.textContent = "Selected";
      }
      clearTimeout(timer);
      timer = setTimeout(() => { b.textContent = "Copy"; }, 2000);
    });
  }
  // Keep the navigation in sync with the section the reader is viewing.
  const links = [...document.querySelectorAll(".site-nav a")];
  const targets = links.map(a => byId(a.hash.slice(1)));
  function markSection() {
    const start = Math.min(220, innerHeight * .28);
    const current = targets.findIndex(el => {
      const rect = el.getBoundingClientRect();
      return rect.top <= start && rect.bottom > start;
    });
    const atEnd = innerHeight + scrollY >= document.documentElement.scrollHeight - 2;
    links.forEach((a, i) => {
      if (i === (atEnd ? links.length - 1 : current)) {
        if (!a.hasAttribute("aria-current")) a.setAttribute("aria-current", "location");
      } else if (a.hasAttribute("aria-current")) a.removeAttribute("aria-current");
    });
  }
  markSection();
  window.addEventListener("scroll", markSection, {passive: true});
  window.addEventListener("resize", markSection);

  // Keep the recordings off the initial load. Both links work even when
  // the user opens the static page directly from disk.
  function loadPreviews() {
    trainingPreview().catch(() => { byId("training-turns").hidden = true; });
    inferencePreview().catch(() => { byId("run-turns").hidden = true; });
  }
  if (location.protocol !== "file:") {
    if ("IntersectionObserver" in window) {
      const observer = new IntersectionObserver(entries => {
        if (entries.some(e => e.isIntersecting)) {
          observer.disconnect();
          loadPreviews();
        }
      }, {rootMargin: "700px 0px"});
      observer.observe(byId("demo"));
    } else {
      loadPreviews();
    }
  }
})();
