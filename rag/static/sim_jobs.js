// Run jobs of the Mir sim (global SimJobs): the named jobs a user starts from Main, their queue, and the
// pieces of the left column and the centre that show them. A job replays the run's cached FDS solve (the
// bundle's solve/<run id>.json, simulation/mir/library/solve_log.py) over a few seconds; no FDS is started.
// Classic script; load after sim_state.js and sim_library.js.
//
//   Job = {id, name, devices, run: run id | null, status: "queued"|"solving"|"done"|"missing"|"failed"|"cancelled", created,
//          fdsJob?: server job id}
//         "missing" = the setting is not in the library ("not simulated yet", SA-3); it never solves.
//         fdsJob: a real FDS run on the server (rag/sim_jobs.py, POST /api/mir/jobs). It is not replayed: every 2 s the page
//         polls GET /api/mir/jobs/<fdsJob>/progress; "running" shows as solving (SimJobs.live(id) holds the last reply),
//         "done" sets run = "job_<fdsJob>", "failed" / "cancelled" keep the server's message (fdsMessage). "blocked" (no
//         FDS on the server) becomes a dummy job (dummy: true, fdsBlocked: message) that replays like the old dummy.
//   Jobs live in localStorage ("sim-jobs"): they survive a refresh and show in a new tab. A job stored as
//   queued or solving replays again from the start when a page loads.
//
//   list(), get(id), add({name, devices, run, status}), rename(id, name) -> bool, remove(id)
//   nextName()            "run1", "run2", ... (one past the highest runN in the list; old "run-N" names count too)
//   nextSweepName()       "sweep1", "sweep2", ... (one past the highest sweepN among the list's sweep groups)
//   seedRuns(runs)        the done runs (index runs[]) that carry field data, in index order; a run with "seed": false
//                         (the demo answer's candidate runs, opened only when a card is run) is left out
//   seed(runs)            first visit: fill an empty list with one done job per seedRuns(runs) entry, named
//                         "P5 · CO₂ 20" ("Control" for the run without an extinguisher); returns the jobs added.
//                         Once per browser ("sim-jobs-seeded", next to the jobs): removed entries are not added back.
//   nameTaken(name, exceptId?)     case-insensitive
//   paramText(devices)    "P2" | "none" (+ " · fan off")
//   progress(id)          0..1 (1 when done, 0 when queued or missing; an FDS job: simulated time / end time)
//   live(id)              the last progress reply of an FDS job {status, t_sim, t_end, pct, wall_s, message, series} | null
//   cancel(id)            POST /api/mir/jobs/<fdsJob>/cancel; the job turns "cancelled"
//   on(fn) / onTick(fn)   fn() after a change of the list / fn(id, f) every 100 ms while a job solves
//   replayMs              length of one replay (default 6000)
//   loadSolve(runId)      Promise<solve doc | null> (GET /mir/solve/<id>.json; null when the bundle has none)
//   knobs()               ids of the factors the form offers now (more than one level in the library)
//   mountForm(host, o)    name field + the knobs the library's factors offer + fixed values (left column)
//   mountList(host, o)    the left list: pinned Main, the jobs, the saved sweeps. o = {active, onOpen, onMain, onRemove,
//                         onPin?}: a double click calls onPin(job) when given (Main's kept tab), else renames; F2 renames
//   monitor(host, o)      the solver monitor view: .setData(run, solve), .draw(f, label), .play(onEnd), .stop(), .destroy()
//   liveMonitor(host, o)  the live FDS run view: .update(progress reply), .destroy(); o = {title, band: [start_s, duration_s],
//                         onCancel()}: bar "Solving 37 % · t = 111 / 360 s", wall time, charts growing over [0, t_end]
(function () {
  "use strict";
  const esc = SimState.esc;
  const MOON = window.SimCase && window.SimCase.isMoon ? window.SimCase : null;   // Moon: its own saved runs (keys + ":moon")
  const NS = (k) => (MOON ? MOON.key(k) : k);
  const KEY = NS("sim-jobs"), MAIN = "/mir/main";
  const STATUS = ["queued", "solving", "done", "missing", "failed", "cancelled"];
  const clone = (o) => JSON.parse(JSON.stringify(o));

  // ---------------------------------------------------------------- store
  let mem = [];   // used when localStorage is unavailable
  const valid = (j) => j && typeof j === "object" && typeof j.id === "string" && typeof j.name === "string" && STATUS.indexOf(j.status) >= 0;
  function readStore() {
    try {
      const v = JSON.parse(localStorage.getItem(KEY) || "[]");
      if (Array.isArray(v)) return v.filter(valid);
    } catch (e) { /* storage blocked: this page's memory */ }
    return clone(mem);
  }
  let jobs = readStore();
  // once: runs named by the old automatic rules (a seeded run's "(x, y, z) · CO₂ 20", "run-3", a setting's text)
  // become run1, run2 … in creation order; names typed by hand and sweep runs stay
  (function renameAuto() {
    const FLAG = NS("sim-jobs-named-v2");
    try { if (localStorage.getItem(FLAG) === "1") return; localStorage.setItem(FLAG, "1"); } catch (e) { return; }
    const looksAuto = (j) => !j.sweep && (j.auto || /^run-\d+$/i.test(j.name) || /^\(-?\d/.test(j.name) || /^P\d\b/.test(j.name) || /^none\b/i.test(j.name));
    let n = jobs.reduce((m, j) => { const x = /^run(\d+)$/i.exec(j.name); return x ? Math.max(m, +x[1]) : m; }, 0), changed = false;
    jobs.slice().sort((a, b) => (a.created || 0) - (b.created || 0)).forEach((j) => { if (looksAuto(j)) { n += 1; j.name = "run" + n; changed = true; } });
    if (changed) { try { localStorage.setItem(KEY, JSON.stringify(jobs)); } catch (e) { /* memory only */ } }
  })();
  // once: the library runs a first visit used to list as saved runs (seed, auto: true) are dropped; the runs stay in the
  // library and the list holds only the runs the user starts (Main no longer seeds)
  (function dropSeeded() {
    const FLAG = "sim-jobs-unseeded-v1";
    try { if (localStorage.getItem(FLAG) === "1") return; localStorage.setItem(FLAG, "1"); } catch (e) { return; }
    const keep = jobs.filter((j) => !j.auto);
    if (keep.length !== jobs.length) { jobs = keep; try { localStorage.setItem(KEY, JSON.stringify(jobs)); } catch (e) { /* memory only */ } }
  })();
  const subs = [], ticks = [];
  const prog = {};   // job id -> 0..1 while this page replays it

  function save() {
    mem = clone(jobs);
    try { localStorage.setItem(KEY, JSON.stringify(jobs)); } catch (e) { /* memory only */ }
  }
  function emit() { subs.slice().forEach((fn) => { try { fn(); } catch (e) { console.error(e); } }); }
  function change() { save(); emit(); runner(); }
  const on = (fn) => { subs.push(fn); return () => { const i = subs.indexOf(fn); if (i >= 0) subs.splice(i, 1); }; };
  const onTick = (fn) => { ticks.push(fn); return () => { const i = ticks.indexOf(fn); if (i >= 0) ticks.splice(i, 1); }; };

  const list = () => clone(jobs);
  const get = (id) => { const j = jobs.find((x) => x.id === id); return j ? clone(j) : null; };
  const cap = (s) => String(s == null ? "" : s).trim().slice(0, 40);
  const nameTaken = (name, exceptId) => jobs.some((j) => j.id !== exceptId && j.name.toLowerCase() === cap(name).toLowerCase());
  function nextName() {
    const n = jobs.reduce((m, j) => { const x = /^run-?(\d+)$/i.exec(j.name); return x ? Math.max(m, +x[1]) : m; }, 0);
    return "run" + (n + 1);
  }
  function nextSweepName() {
    const n = jobs.reduce((m, j) => { const x = j.sweep && /^sweep(\d+)$/i.exec(j.sweep.name || ""); return x ? Math.max(m, +x[1]) : m; }, 0);
    return "sweep" + (n + 1);
  }
  function add(o) {
    const j = {
      id: "j" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
      name: cap(o.name) || nextName(), devices: clone(o.devices), run: o.run || null,
      status: STATUS.indexOf(o.status) >= 0 ? o.status : o.run ? "queued" : "missing", created: Date.now(),
    };
    if (o.fdsJob) j.fdsJob = String(o.fdsJob);
    jobs.push(j);
    change();
    return clone(j);
  }
  // ---------------------------------------------------------------- first visit: the library's runs as finished jobs
  const SEED_KEY = NS("sim-jobs-seeded");
  let seededMem = false;
  function seeded() {
    try { return localStorage.getItem(SEED_KEY) === "1" || seededMem; } catch (e) { return seededMem; }
  }
  const seedRuns = (runs) => (Array.isArray(runs) ? runs : []).filter((r) => r && r.status === "done" && r.seed !== false && typeof r.id === "string" && r.fields && r.fields.data);
  function seed(runs) {
    const pick = seedRuns(runs);
    if (jobs.length || !pick.length || seeded()) return [];
    seededMem = true;
    try { localStorage.setItem(SEED_KEY, "1"); } catch (e) { /* memory only */ }
    const t = Date.now(), added = [];
    pick.forEach((r, i) => {
      const j = {   // named run1, run2 … like any run; the setting shows beside the name
        id: "j" + (t + i).toString(36) + Math.random().toString(36).slice(2, 6),
        name: nextName(), devices: SimState.devicesOf(r.params), run: r.id, status: "done", created: t + i, auto: true,
      };
      jobs.push(j); added.push(clone(j));
    });
    change();
    return added;
  }

  function rename(id, name) {
    const j = jobs.find((x) => x.id === id), n = cap(name);
    if (!j || !n || nameTaken(n, id)) return false;
    j.name = n; change();
    return true;
  }
  function remove(id) {
    const i = jobs.findIndex((x) => x.id === id);
    if (i < 0) return;
    jobs.splice(i, 1); delete prog[id]; delete lives[id]; change();
  }
  function patch(id, p) {
    const j = jobs.find((x) => x.id === id);
    if (j) { Object.assign(j, p); change(); }
  }
  const progress = (id) => { const j = jobs.find((x) => x.id === id); return !j ? 0 : j.status === "done" ? 1 : j.status === "solving" ? prog[id] || 0 : 0; };
  const lives = {};   // job id -> the last progress reply of its FDS job
  // "(x, y, z) m · aim" | "none" (hint: a job's saved point {xyz, aim}), then what differs from the cached family: " · fan off · 40 kW · short burn · hatch closed · N₂ · 6 L/s · 120 s"
  // the nozzle as a point, never the hidden position key: the hint, the card point (MirGoalA), else the library position's coordinates
  function nozzleLabel(x, hint) {
    const g = window.MirGoalA, nz = g && g.nozzle ? g.nozzle(x, hint) : hint;
    if (nz && Array.isArray(nz.xyz)) return "(" + nz.xyz.map((v) => (+v).toFixed(2)).join(", ") + ") m \u00b7 " + (nz.aim || "auto");
    return SimState.nozzleText(x) || "nozzle point";
  }
  // a job's setting as text, with the nozzle point it saved (a card point the page has since dropped)
  const pmText = (j) => paramText(j.devices, j.goalA && j.goalA.point);
  function paramText(d, hint) {
    if (MOON) return d && typeof d.gravity_m_s2 === "number" ? SimState.levelText("gravity_m_s2", d.gravity_m_s2) : "";   // Moon: the one setting
    const F = SimState.FIXED, x = d && d.ext, t = [x ? nozzleLabel(x, hint) : "none"];
    if (!d) return t[0];
    if (d.fan_on === false) t.push("fan off");
    if (d.hrr_kw != null && d.hrr_kw !== F.hrr_kw) t.push(d.hrr_kw + " kW");
    if (d.burn_s != null && d.burn_s !== F.burn_s) t.push(SimState.levelText("burn_s", d.burn_s).toLowerCase() + " burn");
    if (d.dm_hatch === "closed") t.push("hatch closed");
    if (d.core_hatch === "closed") t.push("core hatch closed");
    if (x) {
      if (x.agent && x.agent !== F.ext_agent) t.push(SimState.levelText("ext_agent", x.agent));
      if (x.flow_l_s != null && x.flow_l_s !== F.ext_flow_l_s) t.push(x.flow_l_s + " L/s");
      if (x.start_s != null && x.start_s !== F.discharge_start_s) t.push(x.start_s + " s");
    }
    return t.join(" · ");
  }

  // other tabs: take their list, replay what is pending
  window.addEventListener("storage", (e) => { if (e.key === KEY) { jobs = readStore(); emit(); runner(); poller(); } });

  // ---------------------------------------------------------------- the queue: one job replays at a time
  // (FDS jobs are not replayed: poller() follows them on the server)
  const api = { replayMs: 6000, pollMs: 2000 };
  let timer = null, cur = null, t0 = 0;
  const pending = (j) => j.status === "queued" || j.status === "solving";
  const replays = (j) => pending(j) && !j.fdsJob;
  function runner() {
    if (!timer && jobs.some(replays)) timer = setInterval(step, 100);
    poller();
  }
  function step() {
    const now = performance.now();
    if (cur && !jobs.some((j) => j.id === cur && !j.fdsJob)) cur = null;   // removed while solving
    if (!cur) {
      const nxt = jobs.find((j) => j.status === "solving" && !j.fdsJob) || jobs.find((j) => j.status === "queued" && !j.fdsJob);
      if (!nxt) { clearInterval(timer); timer = null; return; }
      cur = nxt.id; t0 = now; prog[cur] = 0;
      if (nxt.status !== "solving") patch(cur, { status: "solving" });
    }
    const f = Math.min(1, (now - t0) / api.replayMs), id = cur;
    prog[id] = f;
    if (f >= 1) { cur = null; delete prog[id]; patch(id, { status: "done" }); }
    ticks.slice().forEach((fn) => { try { fn(id, f); } catch (e) { console.error(e); } });
  }

  // ---------------------------------------------------------------- FDS jobs: poll the server
  let pollT = null, polling = false;
  const tick = (id, f) => ticks.slice().forEach((fn) => { try { fn(id, f); } catch (e) { console.error(e); } });
  function poller() {
    if (!pollT && jobs.some((j) => j.fdsJob && pending(j))) { pollT = setTimeout(poll, 0); }
  }
  async function poll() {
    if (polling) return;
    polling = true;
    try {
      for (const j of jobs.filter((x) => x.fdsJob && pending(x))) {
        let p = null;
        try {
          const r = await fetch("/api/mir/jobs/" + encodeURIComponent(j.fdsJob) + "/progress", { cache: "no-store" });
          if (r.status === 404) p = { status: "failed", message: "the server no longer has this FDS job", series: {} };
          else if (r.ok) p = await r.json();
        } catch (e) { p = null; }   // offline for a moment: try again on the next poll
        if (!p || !jobs.some((x) => x.id === j.id)) continue;
        lives[j.id] = p;
        const f = Math.max(0, Math.min(1, (+p.pct || 0) / 100));
        if (p.status === "running") {
          prog[j.id] = f;
          if (j.status !== "solving") patch(j.id, { status: "solving" });
          tick(j.id, f);
        } else if (p.status === "done") {
          delete prog[j.id];
          patch(j.id, { status: "done", run: p.run || (p.library_run ? p.library_run : null), fdsMessage: p.message || "" });
        } else if (p.status === "blocked") {   // no FDS on this server: the old dummy job, with the reason
          delete prog[j.id];
          patch(j.id, { status: "queued", dummy: true, fdsBlocked: p.message || "FDS is not installed on this server", fdsJob: undefined });
        } else if (p.status === "failed" || p.status === "cancelled") {
          delete prog[j.id];
          patch(j.id, { status: p.status, fdsMessage: p.message || p.status });
        } else tick(j.id, 0);   // queued on the server
      }
    } finally {
      polling = false;
      pollT = null;
      if (jobs.some((j) => j.fdsJob && pending(j))) pollT = setTimeout(poll, api.pollMs);
    }
  }
  const live = (id) => lives[id] || null;
  async function cancel(id) {
    const j = jobs.find((x) => x.id === id);
    if (!j || !j.fdsJob) return;
    try { await fetch("/api/mir/jobs/" + encodeURIComponent(j.fdsJob) + "/cancel", { method: "POST" }); } catch (e) { /* marked here anyway */ }
    delete prog[id];
    patch(id, { status: "cancelled", fdsMessage: "cancelled" });
  }

  // ---------------------------------------------------------------- solve logs
  const solves = new Map();
  function loadSolve(runId) {
    if (!solves.has(runId)) {
      solves.set(runId, fetch("/mir/solve/" + encodeURIComponent(runId) + ".json")
        .then((r) => (r.ok ? r.json() : null), () => null)
        .then((d) => (d && Array.isArray(d.steps) ? d : null)));
    }
    return solves.get(runId);
  }

  // ---------------------------------------------------------------- left column: form
  // The knobs the library offers (a factor with more than one level) that a setup can carry.
  const KNOBS = {
    ext_position: { label: "Nozzle", get: (d) => (d.ext ? d.ext.position : null), set: (d, v) => Object.assign({}, d, { ext: SimState.extAt(v) }) },   // read-only point (set by a card) or None
    fan_on: { label: "Fan", get: (d) => d.fan_on, set: (d, v) => Object.assign({}, d, { fan_on: !!v }) },
  };
  function knobsOf() {
    const idx = SimLibrary.index, f = (idx && idx.factors) || {};
    return Object.keys(KNOBS).filter((k) => Array.isArray(f[k]) && f[k].length > 1);
  }

  // o: {getDevices(), setDevices(devices), isCached(devices) -> true|false|null, fixedText() -> string, knobs?: false}
  // knobs: false leaves the setting to another control (Main's configuration bar): the form is the name field only.
  // Returns {render(), name(), setName(text), reset()}; call render() when the devices or the library change.
  function mountForm(host, o) {
    host.classList.add("sj-form");
    // the name starts as the next free name (o.suggest(): run3, or sweep2 for a sweep) to keep or type over; cleared,
    // it shows a prompt and Run asks for a name (mir_main.js)
    host.innerHTML = `<input class="sj-name" type="text" maxlength="40" spellcheck="false" autocomplete="off" aria-label="Run name" placeholder="Enter a name…">
      <div class="sj-knobs"></div><div class="sj-fixed"></div>`;
    const input = host.querySelector(".sj-name"), box = host.querySelector(".sj-knobs"), fixed = host.querySelector(".sj-fixed");
    const reset = () => { input.value = typeof o.suggest === "function" ? o.suggest() || "" : ""; input.classList.remove("need"); };
    input.addEventListener("input", () => input.classList.remove("need"));
    reset();
    function render() {
      const d = o.getDevices();
      box.innerHTML = "";
      (o.knobs === false ? [] : knobsOf()).forEach((k) => {
        const K = KNOBS[k], cur = K.get(d);
        const row = document.createElement("div"); row.className = "sj-knob";
        row.innerHTML = `<span class="lab">${esc(K.label)}</span><span class="mm-chips" role="group" aria-label="${esc(K.label)}"></span>`;
        const chips = row.lastChild;
        // no nozzle presets: the options are None and the current point (set by an agent card), never a list of positions
        const lv = k === "ext_position" ? [null].concat(cur ? [cur] : []) : (SimLibrary.levels(k) || []);
        lv.filter((v) => v === null || typeof v !== "object").forEach((v) => {
          const b = document.createElement("button");
          b.type = "button"; b.className = "mir-chip";
          b.textContent = v === null ? "None" : k === "ext_position" ? nozzleLabel(d.ext) : SimState.levelText(k, v, SimLibrary.index);
          if (o.isCached(Object.assign({}, d, K.set(d, v))) === false) b.classList.add("faded");
          b.setAttribute("aria-pressed", String(v === cur));
          b.onclick = () => o.setDevices(Object.assign({}, d, K.set(o.getDevices(), v)));
          chips.appendChild(b);
        });
        box.appendChild(row);
      });
      fixed.textContent = o.fixedText ? o.fixedText() : "";
    }
    return { render, reset, name: () => input.value.trim(), setName: (t) => { input.value = t; }, input };
  }

  // ---------------------------------------------------------------- left column: list
  // o: {active() -> job id | null, onOpen(job), onMain(), onRemove(job), extra?() -> [{id, label, href, on, onOpen, onPin?}]}.
  // extra: page entries after the runs (Main's Dashboard), under a line of their own; onPin runs on a double click.
  // Returns {render(), tick(id, f)}.
  function mountList(host, o) {
    let editing = null, lastExtra = { id: undefined, t: 0 };
    const mark = (j) => (j.status === "done" ? "✓" : j.status === "missing" || j.status === "failed" ? "✗" : j.status === "cancelled" ? "–" : j.status === "solving" ? Math.round(progress(j.id) * 100) + "%" : "⋯");
    const state = (j) => (j.status === "missing" ? "not simulated yet" : j.fdsJob && j.status === "solving" ? "FDS solving" : j.status);
    function entry(href, text, markText, on, click) {
      const a = document.createElement("a");
      a.className = "sim-entry" + (on ? " on" : ""); a.href = href;
      if (on) a.setAttribute("aria-current", "true");
      a.innerHTML = `<span>${esc(text)}</span>` + (markText ? `<span class="ok">${esc(markText)}</span>` : "");
      if (click) a.addEventListener("click", (e) => {
        if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault(); click();
      });
      return a;
    }
    function row(j, on, short) {
      const s = SimState.get();
      const el = document.createElement("div");
      el.className = "sj-row " + j.status + (on ? " on" : "");
      el.dataset.id = j.id;
      if (editing === j.id) {
        el.innerHTML = `<input class="sj-rename" type="text" maxlength="40" spellcheck="false" aria-label="Rename run" value="${esc(j.name)}">`;
        const inp = el.firstChild;
        let done = false;
        const finish = (commit) => {
          if (done) return; done = true; editing = null;
          if (commit && inp.value.trim() !== j.name) SimJobs.rename(j.id, inp.value);
          render();
        };
        inp.onkeydown = (e) => { if (e.key === "Enter") finish(true); else if (e.key === "Escape") finish(false); };
        inp.onblur = () => finish(true);
        setTimeout(() => { inp.focus(); inp.select(); }, 0);
        return el;
      }
      const href = SimState.url(MAIN, Object.assign({}, s, { run: j.run })) + "&job=" + encodeURIComponent(j.id);
      const tip = [j.name, pmText(j) === j.name ? "" : pmText(j), state(j)].filter(Boolean).join("\n");
      el.innerHTML = `<a class="sj-job" href="${esc(href)}"${on ? ' aria-current="true"' : ""} aria-label="${esc(tip.replace(/\n/g, " · "))}" data-tip="${esc(tip)}">
          <span class="nm">${esc(short || j.name)}</span><span class="mk">${esc(mark(j))}</span></a>
        <span class="sj-acts"><button type="button" class="sj-ren" title="Rename" aria-label="Rename ${esc(j.name)}">&#9998;</button><button type="button" class="sj-del" title="Remove" aria-label="Remove ${esc(j.name)}">&times;</button></span>
        <i class="sj-bar"><b style="width:${Math.round(progress(j.id) * 100)}%"></b></i>`;
      const a = el.querySelector(".sj-job");
      a.addEventListener("click", (e) => {
        if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault(); o.onOpen(get(j.id));
      });
      // double click: o.onPin (open as a kept tab, VS Code style) when the page has tabs, else rename; F2 renames
      a.addEventListener("dblclick", (e) => {
        e.preventDefault();
        if (typeof o.onPin === "function") o.onPin(get(j.id)); else { editing = j.id; render(); }
      });
      a.addEventListener("keydown", (e) => { if (e.key === "F2") { e.preventDefault(); editing = j.id; render(); } });
      el.querySelector(".sj-ren").onclick = () => { editing = j.id; render(); };
      el.querySelector(".sj-del").onclick = () => o.onRemove(get(j.id));
      return el;
    }
    // the list: ⌂ Main pinned at the top, then "saved runs" and "saved dashboards" (page entries, extra()), each with
    // its count and its own scroll, so a long list of either is scrolled through without moving the other
    // a group's header is a button that folds it (the arrow turns), as the sections of Claude's sidebar; the folded
    // groups are remembered in localStorage "sim-list-folded"
    const FOLD_KEY = "sim-list-folded";
    let folded = {};
    try { folded = JSON.parse(localStorage.getItem(FOLD_KEY) || "{}") || {}; } catch (e) { folded = {}; }
    function group(cls, label, n) {
      const g = document.createElement("div"), shut = !!folded[cls];
      g.className = "sim-group " + cls + (shut ? " folded" : "");
      g.innerHTML = `<button type="button" class="sim-gh" aria-expanded="${!shut}" data-group="${cls}"><span>${esc(label)}</span>` +
        `<svg class="chev" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 4l4 4-4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>` +
        `<span class="n">${n}</span></button><div class="sim-glist"></div>`;
      g.firstChild.onclick = () => {
        folded[cls] = !folded[cls];
        if (!folded[cls]) delete folded[cls];
        try { localStorage.setItem(FOLD_KEY, JSON.stringify(folded)); } catch (e) { /* this page only */ }
        g.classList.toggle("folded", !!folded[cls]);
        g.firstChild.setAttribute("aria-expanded", String(!folded[cls]));
      };
      host.appendChild(g);
      return g.lastChild;
    }
    function render() {
      const s = SimState.get(), act = o.active();
      host.innerHTML = "";
      host.classList.add("sj-list");
      host.appendChild(entry(SimState.url(MAIN, Object.assign({}, s, { run: null })), "⌂ Main", "", !act, () => o.onMain()));
      // (the old SWEEPn links to the DoE page are not listed: Main turns them into sweep groups, mir_main.js)
      // the group appears once the user has a run of their own (no empty "saved runs" box)
      const runs = jobs.length ? group("runs", "saved runs", jobs.length) : document.createElement("div");
      // a recommended sweep's runs (job.sweep = {id, name}) sit under one parent row where the first of them would be,
      // indented, each named by its row (R1 …); the parent folds them, as sub-sessions in Claude's sidebar
      const done = new Set();
      jobs.forEach((j) => {
        if (!j.sweep || !j.sweep.id) { runs.appendChild(row(j, j.id === act)); return; }
        if (done.has(j.sweep.id)) return;
        done.add(j.sweep.id);
        const kids = jobs.filter((x) => x.sweep && x.sweep.id === j.sweep.id), key = "sweep:" + j.sweep.id, shut = !!folded[key];
        const finished = kids.filter((x) => x.status === "done").length, hasOn = kids.some((x) => x.id === act);
        const box = document.createElement("div");
        box.className = "sj-sweep" + (shut ? " folded" : "") + (hasOn ? " has-on" : "");
        box.dataset.sweep = j.sweep.id;
        box.innerHTML = `<button type="button" class="sj-swh" aria-expanded="${!shut}" data-tip="${esc(j.sweep.name + "\nsweep · " + kids.length + " runs · " + finished + " done")}">` +
          `<svg class="chev" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 4l4 4-4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>` +
          `<span class="nm">${esc(j.sweep.name)}</span><span class="mk">${finished}/${kids.length}${finished === kids.length ? " ✓" : ""}</span></button><div class="sj-kids"></div>`;
        box.firstChild.onclick = () => {
          folded[key] = !folded[key];
          if (!folded[key]) delete folded[key];
          try { localStorage.setItem(FOLD_KEY, JSON.stringify(folded)); } catch (e) { /* this page only */ }
          box.classList.toggle("folded", !!folded[key]);
          box.firstChild.setAttribute("aria-expanded", String(!folded[key]));
        };
        const list = box.lastChild;
        kids.forEach((k) => list.appendChild(row(k, k.id === act, k.label || (k.name.indexOf(j.sweep.name + " · ") === 0 ? k.name.slice(j.sweep.name.length + 3) : k.name))));
        runs.appendChild(box);
      });
      const extra = typeof o.extra === "function" ? o.extra() || [] : [];
      if (extra.length) {
        const dash = group("dash", "saved dashboards", extra.length);
        extra.forEach((x) => {
          // the first click re-renders the list, so the browser may not see a double click on the new entry: two clicks
          // within 500 ms count as one (as on the tab strip)
          const click = () => {
            const now = Date.now(), dbl = lastExtra.id === x.id && now - lastExtra.t < 500;
            lastExtra = { id: x.id, t: dbl ? 0 : now };
            if (dbl && typeof x.onPin === "function") x.onPin(); else if (typeof x.onOpen === "function") x.onOpen();
          };
          const a = entry(x.href || "#", x.label, "", !!x.on, click); a.classList.add("sim-extra"); a.dataset.id = x.id || "";
          a.dataset.tip = x.label + (x.href && x.href !== "#" ? "\n" + x.href : "");
          if (typeof x.onPin === "function") a.addEventListener("dblclick", (e) => { e.preventDefault(); x.onPin(); });
          dash.appendChild(a);
        });
      }
      // the open entry stays in view inside its scrolling group
      const on = host.querySelector(".sim-glist .on");
      if (on && on.scrollIntoView) on.scrollIntoView({ block: "nearest" });
    }
    // progress only: no rebuild, so a rename in progress keeps its focus
    function tick(id, f) {
      const el = host.querySelector(`.sj-row[data-id="${id}"]`);
      if (!el) return;
      const pct = Math.round(f * 100);
      const b = el.querySelector(".sj-bar b"), m = el.querySelector(".mk");
      if (b) b.style.width = pct + "%";
      if (m && el.classList.contains("solving")) m.textContent = pct + "%";
    }
    // hover: the full name (and the setting and state) in a small tooltip beside the column, after 0.3 s; the rows
    // themselves cut long names with "…"
    let tipEl = null, tipT = 0;
    const hideTip = () => { clearTimeout(tipT); if (tipEl) tipEl.hidden = true; };
    host.addEventListener("pointerover", (e) => {
      const t = e.target.closest("[data-tip]");
      if (!t || !host.contains(t)) return;
      clearTimeout(tipT);
      tipT = setTimeout(() => {
        if (!t.isConnected) return;
        if (!tipEl) { tipEl = document.createElement("div"); tipEl.className = "sj-tip"; tipEl.setAttribute("role", "tooltip"); document.body.appendChild(tipEl); }
        const [first, ...rest] = String(t.dataset.tip).split("\n");
        tipEl.innerHTML = `<b>${esc(first)}</b>` + rest.map((l) => `<span>${esc(l)}</span>`).join("");
        tipEl.hidden = false;
        const r = t.getBoundingClientRect(), w = tipEl.offsetWidth, h = tipEl.offsetHeight;
        const left = Math.min(r.right + 8, window.innerWidth - w - 8), top = Math.max(8, Math.min(r.top + r.height / 2 - h / 2, window.innerHeight - h - 8));
        tipEl.style.left = left + "px"; tipEl.style.top = top + "px";
      }, 300);
    });
    host.addEventListener("pointerout", (e) => { const t = e.target.closest("[data-tip]"); if (t && !t.contains(e.relatedTarget)) hideTip(); });
    host.addEventListener("scroll", hideTip, true);
    host.addEventListener("pointerdown", hideTip);
    return { render, tick };
  }

  // ---------------------------------------------------------------- the solver monitor
  const fin = (v) => typeof v === "number" && isFinite(v);
  const fixd = (v, d) => (fin(v) ? v.toFixed(d) : "–");
  const sci = (v) => (fin(v) ? (v === 0 ? "0" : Math.abs(v) < 0.01 || Math.abs(v) >= 1000 ? v.toExponential(1).replace("e+", "e") : String(+v.toPrecision(2))) : "–");
  const tidy = (x) => { const e = Math.pow(10, Math.floor(Math.log10(x))), f = x / e; return e * (f <= 1 ? 1 : f <= 1.5 ? 1.5 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 3 ? 3 : f <= 4 ? 4 : f <= 5 ? 5 : f <= 6 ? 6 : f <= 8 ? 8 : 10); };
  const tickText = (v) => (v >= 100 ? String(Math.round(v)) : String(+v.toPrecision(2)));

  // value of a [[t, v]] series at t: linear between points, held outside
  function at(pts, t) {
    if (!pts.length) return null;
    if (t <= pts[0][0]) return pts[0][1];
    for (let i = 1; i < pts.length; i++) {
      if (t <= pts[i][0]) { const a = pts[i - 1], b = pts[i], w = b[0] === a[0] ? 1 : (t - a[0]) / (b[0] - a[0]); return a[1] + w * (b[1] - a[1]); }
    }
    return pts[pts.length - 1][1];
  }
  const upto = (pts, t) => { const out = pts.filter((p) => p[0] <= t); const v = at(pts, t); if (v != null && (!out.length || out[out.length - 1][0] < t)) out.push([t, v]); return out; };

  const W = 260, H = 116, L = 34, R = 8, TOP = 12, BOT = 18;
  function chart(title, unit, pts, tcur, T, band) {
    if (!pts.length) return `<div class="sj-ch"><div class="t">${esc(title)}<span>${esc(unit)}</span></div><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}: no data yet"><line x1="${L}" x2="${W - R}" y1="${H - BOT}" y2="${H - BOT}" stroke="var(--line)"/><text x="${L}" y="${H - 5}">0</text><text x="${W - R}" y="${H - 5}" text-anchor="end">${Math.round(T || 0)} s</text><text x="${(L + W - R) / 2}" y="${(H - BOT) / 2 + TOP}" text-anchor="middle">waiting for data</text></svg></div>`;
    const ymax = tidy(Math.max.apply(null, pts.map((p) => p[1])) * 1.05 || 1);
    const x = (t) => L + (t / T) * (W - L - R), y = (v) => TOP + (1 - v / ymax) * (H - TOP - BOT);
    const done = upto(pts, tcur), last = done[done.length - 1];
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}">`;
    if (band && fin(band[0])) s += `<rect x="${x(band[0]).toFixed(1)}" y="${TOP}" width="${Math.max(2, x(band[0] + (band[1] || 0)) - x(band[0])).toFixed(1)}" height="${H - TOP - BOT}" fill="var(--agent-soft)" stroke="var(--agent-line)"/>`;
    [0, ymax / 2, ymax].forEach((v) => { s += `<line x1="${L}" x2="${W - R}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" stroke="var(--line)"/><text x="${L - 4}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end">${tickText(v)}</text>`; });
    s += `<text x="${L}" y="${H - 5}">0</text><text x="${W - R}" y="${H - 5}" text-anchor="end">${Math.round(T)} s</text>`;
    s += `<path d="${done.map((p, i) => (i ? "L" : "M") + x(p[0]).toFixed(1) + " " + y(p[1]).toFixed(1)).join("")}" fill="none" stroke="var(--fire)" stroke-width="1.8"/>`;
    s += `<circle cx="${x(last[0]).toFixed(1)}" cy="${y(last[1]).toFixed(1)}" r="3" fill="var(--fire)"/></svg>`;
    return `<div class="sj-ch"><div class="t">${esc(title)}<span>${esc(unit)}</span></div>${s}</div>`;
  }

  // o: {title}. data comes from setData(run, solve); draw(f, label) paints the replay at fraction f (0..1) of the run.
  // The settings a run was solved with, as a table beside the solve log: scenario, fire, ventilation, extinguisher,
  // solver. From the run's params, the library index (case, positions, grid) and the parsed solve log.
  function setupTable(run, solve) {
    const P = (run && run.params) || {}, X = P.ext, IX = (window.SimLibrary && window.SimLibrary.index) || {}, G = IX.geometry || {};
    const num = (v, d) => (fin(v) ? (+v).toFixed(d) : null);
    const xyz = (a) => (Array.isArray(a) && a.length === 3 ? "(" + a.map((v) => num(v, 1)).join(", ") + ") m" : null);
    const pos = X && IX.positions && IX.positions[X.position];
    const atm = P.atmosphere && IX.atmospheres && IX.atmospheres[P.atmosphere];
    const sections = [
      ["Scenario", [
        ["Case", IX.case === "mir_kvant1_1997" ? "Mir 1997 · Kvant-1" : IX.case],
        ["Run", run && SimState.runLabel(run)],
        ["Atmosphere", atm && atm.label ? atm.label : P.atmosphere],
        ["O₂", fin(P.o2) ? num(P.o2 * 100, 0) + " %" : null],
        ["Pressure", fin(P.p_kpa) ? num(P.p_kpa, 1) + " kPa" : null]]],
      ["Fire", [
        ["Heat release", fin(P.hrr_kw) ? num(P.hrr_kw, 0) + " kW" : null],
        ["Burn time", fin(P.burn_s) ? num(P.burn_s, 0) + " s" : null]]],
      ["Ventilation", [
        ["Cabin fan", P.fan_on == null ? null : P.fan_on ? "On" : "Off"],
        ["Fan flow", P.fan_on && fin(P.fan_flow_m3_s) ? num(P.fan_flow_m3_s, 3) + " m³/s" : null],
        ["Soyuz hatch", P.dm_hatch ? P.dm_hatch.charAt(0).toUpperCase() + P.dm_hatch.slice(1) : null]]],
      ["Extinguisher", X ? [
        ["Agent", SimState.levelText("ext_agent", X.agent)],
        ["Flow", fin(X.flow_l_s) ? num(X.flow_l_s, 0) + " L/s" : null],
        ["Discharge", fin(X.start_s) ? num(X.start_s, 0) + "–" + num(X.start_s + (X.duration_s || 0), 0) + " s" : null],
        ["Nozzle", xyz(Array.isArray(X.xyz) ? X.xyz : pos && (pos.xyz_m || pos.xyz))],
        ["Aim", X.aim || (pos && (pos.aim || pos.dir))]] : [["Extinguisher", "None"]]],
      ["Solver", [
        ["Code", solve && solve.version ? solve.version.replace(/-0-g[0-9a-f]+-release$/, "") : null],
        ["End time", fin((solve && solve.t_end_s) || P.t_end_s) ? num((solve && solve.t_end_s) || P.t_end_s, 0) + " s" : null],
        ["Grid", fin(G.dx) ? num(G.dx, 2) + " m" + (Array.isArray(G.shape) ? " · " + G.shape.join(" × ") : "") : null],
        ["Cells", solve && fin(solve.cells) ? solve.cells.toLocaleString("en-US") + (solve.meshes ? " in " + solve.meshes.length + " meshes" : "") : null],
        ["Processes", solve && fin(solve.processes) ? String(solve.processes) : null],
        ["Wall time", solve && fin(solve.wall_total_s) ? num(solve.wall_total_s, 0) + " s" : null]]],
    ];
    const body = sections.map(([h, rows]) => {
      const r = rows.filter(([, v]) => v != null && v !== "");
      return r.length ? `<tr class="sec"><th colspan="2">${esc(h)}</th></tr>` + r.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("") : "";
    }).join("");
    return `<h4>Run settings</h4><table class="sj-set">${body}</table>`;
  }

  function monitor(host, o) {
    host.innerHTML = `<div class="sj-mon">
      <div class="sj-mhead"><h3>${esc((o && o.title) || "")}</h3><span class="sj-mstat"></span><button type="button" class="mir-btn sj-replay" hidden>&#9654; Replay</button></div>
      <div class="sj-prog"><b></b></div>
      <div class="sj-mbody">
        <div class="sj-mmain">
          <div class="mir-kv sj-tiles"></div>
          <div class="sj-charts"></div>
          <div class="sj-mesh"></div>
        </div>
        <aside class="sj-setup" aria-label="Run settings"></aside>
      </div>
    </div>`;
    const q = (c) => host.querySelector(c);
    const stat = q(".sj-mstat"), bar = q(".sj-prog b"), tiles = q(".sj-tiles"), charts = q(".sj-charts"), mesh = q(".sj-mesh"), replayBtn = q(".sj-replay"), setup = q(".sj-setup");
    let run = null, solve = null, f = 0, label = "", anim = null, alive = true;
    const tile = (k, v) => `<div><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div></div>`;

    function draw(frac, text) {
      if (!alive) return;
      f = Math.max(0, Math.min(1, frac)); label = text == null ? label : text;
      stat.textContent = label;
      bar.style.width = (f * 100).toFixed(1) + "%";
      const steps = (solve && solve.steps) || [];
      const hrr = (run && run.series && run.series.hrr) || [];
      const T = (solve && solve.t_end_s) || (steps.length && steps[steps.length - 1].t) || (run && run.params && run.params.t_end_s) || (hrr.length && hrr[hrr.length - 1][0]) || 1;
      const t = f * T;
      const wallPts = [[0, 0]].concat(steps.filter((s) => fin(s.wall)).map((s) => [s.t, s.wall]));
      const stepPts = [[0, 0]].concat(steps.map((s) => [s.t, s.step]));
      const dtPts = steps.filter((s) => fin(s.dt)).map((s) => [s.t, s.dt]);
      const cflPts = steps.filter((s) => fin(s.cfl)).map((s) => [s.t, s.cfl]);
      const wall = wallPts.length > 1 ? at(wallPts, t) : null;
      const held = steps.filter((s) => s.t <= t).pop() || steps[0] || null;   // the last logged block at or before t
      const h = hrr.length ? at(hrr, t) : null;
      const dt = dtPts.length ? at(dtPts, t) : null;
      tiles.innerHTML = tile("Sim time", t.toFixed(0) + " s") +
        tile("Wall clock", fin(wall) ? wall.toFixed(0) + " s" : "–") +
        tile("Speed", fin(wall) && wall > 0 ? (t / wall).toFixed(2) + "×" : "–") +
        tile("Time step", fin(dt) ? dt.toFixed(3) + " s" : "–") +
        tile("Step", wallPts.length > 1 ? String(Math.round(at(stepPts, t))) : "–") +
        tile("Heat release", fin(h) ? h.toFixed(1) + " kW" : "–");
      const ext = run && run.params && run.params.ext;
      charts.innerHTML = chart("Heat release", "kW", hrr, t, T, ext ? [ext.start_s, ext.duration_s] : null) +
        chart("Time step", "s", dtPts, t, T) + chart("Max CFL", "", cflPts, t, T);
      if (held && held.meshes && held.meshes.length) {
        mesh.innerHTML = `<table class="mir-table"><thead><tr><th>Mesh</th><th>Max CFL</th><th>Max VN</th><th>Max div</th><th>Min div</th></tr></thead><tbody>` +
          held.meshes.map((m) => `<tr><td>${m.mesh}</td><td class="num">${sci(m.cfl)}</td><td class="num">${sci(m.vn)}</td><td class="num">${sci(m.div_max)}</td><td class="num">${sci(m.div_min)}</td></tr>`).join("") +
          `</tbody></table><div class="sj-foot">velocity error ${sci(held.vel_err)} &middot; pressure error ${sci(held.p_err)} &middot; pressure iterations ${held.iters == null ? "–" : held.iters}</div>`;
      } else mesh.innerHTML = "";
    }
    function stop() { if (anim) { cancelAnimationFrame(anim); anim = null; } }
    // replay from the start over replayMs; label "Replaying N%"; onEnd() after the last frame
    function play(onEnd) {
      stop();
      replayBtn.disabled = true;
      const t0 = performance.now();
      const frame = (now) => {
        if (!alive) return;
        const k = Math.min(1, (now - t0) / api.replayMs);
        draw(k, k < 1 ? "Replaying " + Math.round(k * 100) + "%" : "Done");
        if (k < 1) anim = requestAnimationFrame(frame); else { anim = null; replayBtn.disabled = false; if (onEnd) onEnd(); }
      };
      anim = requestAnimationFrame(frame);
    }
    replayBtn.onclick = () => play();
    return {
      setData(r, s) { run = r; solve = s; setup.innerHTML = r ? setupTable(r, s) : ""; draw(f); },
      draw, play, stop,
      showReplay(on) { replayBtn.hidden = !on; },
      destroy() { alive = false; stop(); host.innerHTML = ""; },
    };
  }

  // ---------------------------------------------------------------- the live FDS monitor
  // The charts of a running FDS job: GET /api/mir/jobs/<id>/progress series (hrr [[t, kW]] + one [[t, v]] per DEVC), drawn
  // over the fixed range [0, t_end] so they grow from the left as the solver steps on.
  const LIVE_CHARTS = (window.SimCase && window.SimCase.isMoon) ? [   // the moon case's probes (simulation/moon conditions.json)
    ["Heat release", "kW", "hrr", 1],
    ["Visibility · stairwell top", "m", "stair_top_visibility", 1],
    ["Visibility · airlock hatch", "m", "airlock_hatch_visibility", 1],
    ["O₂ · upper level", "%", "upper_crew_oxygen", 100],
    ["Temperature · upper ceiling", "°C", "upper_ceiling_temperature", 1],
  ] : [
    ["Heat release", "kW", "hrr", 1],
    ["Crew CO₂ · core hatch", "%", "core_hatch_carbon_dioxide", 100],
    ["Crew O₂ · core hatch", "%", "core_hatch_oxygen", 100],
    ["Agent at the flame base", "%", "flame_base_agent", 100],
    ["Temperature · module centre", "°C", "module_center_temperature", 1],
  ];
  const clock = (s) => { if (!fin(s)) return "–"; s = Math.round(s); const m = Math.floor(s / 60); return (m ? m + " min " : "") + (s % 60) + " s"; };
  function liveMonitor(host, o) {
    o = o || {};
    host.innerHTML = `<div class="sj-mon sj-live">
      <div class="sj-mhead"><h3>${esc(o.title || "")}</h3><span class="sj-mstat">Starting FDS…</span><button type="button" class="mir-btn sj-cancel">Cancel</button></div>
      <div class="sj-prog"><b></b></div>
      <div class="sj-mbody"><div class="sj-mmain">
        <div class="mir-note sj-lmsg" hidden></div>
        <div class="mir-kv sj-tiles"></div>
        <div class="sj-charts"></div>
      </div></div>
    </div>`;
    const q = (c) => host.querySelector(c);
    const stat = q(".sj-mstat"), bar = q(".sj-prog b"), tiles = q(".sj-tiles"), charts = q(".sj-charts"), msg = q(".sj-lmsg"), btn = q(".sj-cancel");
    let alive = true;
    btn.onclick = () => { btn.disabled = true; if (o.onCancel) o.onCancel(); };
    const tile = (k, v) => `<div><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div></div>`;
    function update(p) {
      if (!alive) return;
      p = p || { status: "queued", series: {} };
      const T = fin(p.t_end) && p.t_end > 0 ? p.t_end : 360, t = fin(p.t_sim) ? p.t_sim : 0, S = p.series || {};
      const pct = fin(p.pct) ? p.pct : 0, st = p.status;
      bar.style.width = Math.max(0, Math.min(100, pct)).toFixed(1) + "%";
      stat.textContent = st === "running" ? `Solving ${Math.round(pct)} % · t = ${Math.round(t)} / ${Math.round(T)} s`
        : st === "done" ? `Done · t = ${Math.round(T)} s` : st === "queued" ? "Queued on the server" : st === "failed" ? "Failed" : st === "cancelled" ? "Cancelled" : st || "";
      btn.hidden = !(st === "running" || st === "queued");
      const bad = st === "failed" || st === "cancelled";
      msg.hidden = !bad; msg.className = "mir-note sj-lmsg" + (st === "failed" ? " warn" : "");
      msg.textContent = bad ? p.message || st : "";
      const speed = fin(p.wall_s) && p.wall_s > 0 && t > 0 ? t / p.wall_s : null;
      const left = speed && st === "running" ? (T - t) / speed : null;
      const h = S.hrr && S.hrr.length ? S.hrr[S.hrr.length - 1][1] : null;
      tiles.innerHTML = tile("Sim time", Math.round(t) + " / " + Math.round(T) + " s") + tile("Wall clock", clock(p.wall_s)) +
        tile("Speed", fin(speed) ? speed.toFixed(2) + "× real time" : "–") + tile("Time left", left != null ? "≈ " + clock(left) : "–") +
        tile("Heat release", fin(h) ? h.toFixed(1) + " kW" : "–");
      const band = o.band && fin(o.band[0]) ? [o.band[0], Math.max(0, T - o.band[0])] : null;   // the discharge, to t_end
      charts.innerHTML = LIVE_CHARTS.map(([title, unit, key, k]) => {
        const pts = (S[key] || []).map((r) => [r[0], r[1] * k]);
        return chart(title, unit, pts, pts.length ? pts[pts.length - 1][0] : 0, T, band);
      }).join("");
    }
    update(o.initial || null);
    return { update, destroy() { alive = false; host.innerHTML = ""; } };
  }

  Object.assign(api, { list, get, add, seed, seedRuns, rename, remove, patch, nextName, nextSweepName, nameTaken, paramText, progress, live, cancel, on, onTick, loadSolve, mountForm, mountList, monitor, liveMonitor, knobs: knobsOf });
  window.SimJobs = api;
  runner();
})();
