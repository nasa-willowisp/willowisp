// Mir Main. One page, three columns that never move. The centre shows the setup (3D view + devices), or a run's
// result (run card, 3D result, 2D plot), or a sweep's results. Runs, history and the conversation live on the server
// (/api/mir/*), in one shared demo workspace.
//
// Series contract (data/sim/<library run>/series.json, read by the 2D plot when it exists):
//   { "t": [s...], "ignition_s": 30, "discharge_s": 60, "probes": { "core_hatch": { "co2": [...], "o2": [...], "temp": [...], "vis": [...], "agent": [...] }, ... } }
(function () {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s), $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const AG = { CO2: "CO₂", N2: "N₂", He: "He" };
  const fmt3 = (v) => v == null ? "—" : Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(v < 1 ? 3 : 2);
  const METRICS = [   // one name per measure, everywhere on screen
    ["agent_at_jet", "agent at jet", "vol. frac.", 1], ["crew_co2", "crew CO₂", "core hatch, vol. frac.", -1], ["crew_min_o2", "crew O₂ min", "core hatch, vol. frac.", 1],
    ["module_center_max_temp_c", "temp max · module centre", "°C", -1], ["core_hatch_vis_below_3m_s", "time to smoke at hatch", "s · visibility < 3 m", 1], ["hrr_after", "HRR after discharge", "kW", -1],
  ];
  const PLOT_Y = [["co2", "core_hatch", "CO₂ · core hatch", "crew_co2"], ["o2", "core_hatch", "O₂ · core hatch", "crew_min_o2"], ["agent", "flame_base", "agent at jet", "agent_at_jet"],
    ["temp", "module_center", "temperature · module centre", "module_center_max_temp_c"], ["vis", "core_hatch", "visibility · core hatch", "core_hatch_min_vis_m"], ["co2", "soyuz_hatch", "CO₂ · Soyuz hatch", null]];
  const COLORS = ["var(--accent)", "#58b4e6", "#4cc79a", "#d7b4ff"];

  // Goal A (rag/goal_a.py): discharge is continuous from ignition; the KPI targets are the user's, pass / fail is the server's.
  const START_POINT = { xyz: [2.1, 0.95, -0.95], aim: "+x", label: "start point", source: "default" };   // the nozzle when the page loads: a free point, not a preset
  const S = { lib: null, store: null, legacy: {}, setup: { nozzle: { ...START_POINT, xyz: [...START_POINT.xyz] }, agent: "CO2", flow: 20, fan: true, hatch: "open", fire: 20, discharge: "continuous" },
    jobs: {}, kpiTable: null, check: null,
    view: { kind: "main", id: null }, scene: null, res: null, map: null, loading: {}, series: [], plot: { y: 0 }, swMode: "charts", sweepMetric: "agent_at_jet",
    cmpPick: null, lastBest: {}, busy: false, flex: null, plotX: "time" };

  // ---------------------------------------------------------------- library helpers (mirror of rag/mir_routes.py)
  // The nozzle is a point {xyz, aim}. A library run matches a setup when its `point` (new field on each library run; null = no discharge)
  // is within NEAR_M of the nozzle with the same aim and agent / flow / fan / hatch / fire / discharge are equal.
  const NEAR_M = 0.35;
  const xyzTxt = (xyz) => `(${xyz.map((v) => (+v).toFixed(2)).join(", ")})`;
  const aimOf = (n) => (n && n.aim && n.aim !== "auto" ? n.aim : null);
  const nozTxt = (n) => `${xyzTxt(n.xyz)}${aimOf(n) ? " " + aimOf(n) : ""}`;
  const pointOf = (s) => (s && s.nozzle && s.nozzle.xyz ? { xyz: s.nozzle.xyz, aim: aimOf(s.nozzle) } : null);
  const dist3 = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
  const samePoint = (a, b) => (!a && !b) || (!!a && !!b && a.aim === b.aim && dist3(a.xyz, b.xyz) <= NEAR_M + 1e-9);
  // a library run in the page's setup shape: its point becomes the nozzle
  const lsetup = (r) => { const { spot, ...rest } = r.setup || {}; return { ...rest, nozzle: r.point && r.point.xyz ? { xyz: r.point.xyz, aim: r.point.aim } : null }; };
  const distance = (a, b) => {   // 0 = the library run matches the setup; larger = further away
    let d = 0; const pa = pointOf(a), pb = pointOf(b);
    if (!pa !== !pb) d += 10;
    else if (pa) { const m = dist3(pa.xyz, pb.xyz); if (pa.aim !== pb.aim) d += 1.5; if (m > NEAR_M + 1e-9) d += 1 + m;
      if (a.agent !== b.agent) d += 3; d += Math.abs(Math.log2((a.flow || 20) / (b.flow || 20))); if ((a.discharge || "standard") !== (b.discharge || "standard")) d += 1; }
    if (!!(a.fan ?? true) !== !!(b.fan ?? true)) d += 2;
    if ((a.hatch || "open") !== (b.hatch || "open")) d += 2;
    if ((a.fire || 20) !== (b.fire || 20)) d += 1;
    return d;
  };
  const nearest = (setup) => { let best = null, bd = Infinity; for (const r of S.lib.runs) { const d = distance(setup, lsetup(r)); if (d < bd) { best = r; bd = d; } } return { run: best, d: bd }; };
  const libRun = (id) => S.lib.runs.find((r) => r.id === id);
  // runs saved before the presets went away may carry only `spot`: place them with scene.json's old coordinates
  const legacyNozzle = (spot) => { const n = S.legacy && S.legacy[spot]; return n ? { xyz: n.p, aim: n.dir, label: "earlier run", source: "earlier run" } : null; };
  // Goal A runs (FDS jobs) carry the normalised setup {nozzle, agent, flow_l_s, start_s, mode, fan_on, ...}: map it to the page's shape
  const pageSetup = (s) => { if (!s) return s;
    if ("fan_on" in s) return { agent: s.agent, flow: s.flow_l_s, start_s: s.start_s, fan: s.fan_on, hatch: s.hatch, fire: 20, discharge: "continuous", nozzle: s.nozzle && s.nozzle.xyz ? { xyz: s.nozzle.xyz, aim: s.nozzle.aim, label: s.nozzle.label, source: s.nozzle.source } : null };
    if (!s.nozzle && s.spot) return { ...s, nozzle: legacyNozzle(s.spot) };
    return s; };
  const kn = (k) => pageSetup(k.setup).nozzle;   // a stored run's nozzle point, or null
  const describe = (s0, short) => { const s = pageSetup(s0); return describe0(s, short); };
  const describe0 = (s, short) => !s.nozzle ? (short ? "no discharge" : `no extinguisher · fan ${s.fan ? "on" : "off"} · ${s.fire} kW`)
    : `${nozTxt(s.nozzle)} · ${AG[s.agent] || s.agent} · ${s.flow} L/s` + (short ? "" : ` · fan ${s.fan ? "on" : "off"}${s.hatch === "closed" ? " · hatch closed" : ""}${s.fire !== 20 ? ` · ${s.fire} kW` : ""}${s.discharge === "late" ? " · late" : ""}`);
  const diffs = (a, b) => { const out = [], pa = pointOf(a), pb = pointOf(b);
    if (!pa !== !pb || (pa && !samePoint(pa, pb))) out.push(`nozzle ${a.nozzle ? nozTxt(a.nozzle) : "none"} → ${b.nozzle ? nozTxt(b.nozzle) : "none"}`);
    if (pa && pb && a.agent !== b.agent) out.push(`agent ${AG[a.agent]} → ${AG[b.agent]}`);
    if (pa && pb && a.flow !== b.flow) out.push(`flow ${a.flow} → ${b.flow}`); if (!!a.fan !== !!b.fan) out.push(`fan ${a.fan ? "on" : "off"} → ${b.fan ? "on" : "off"}`); if ((a.hatch || "open") !== (b.hatch || "open")) out.push(`hatch ${a.hatch || "open"} → ${b.hatch || "open"}`); if ((a.fire || 20) !== (b.fire || 20)) out.push(`fire ${a.fire} → ${b.fire} kW`);
    if (pa && pb && (a.discharge || "standard") !== (b.discharge || "standard")) out.push(`discharge ${a.discharge} → ${b.discharge}`); return out; };
  const runOf = (id) => (S.store.runs || []).find((r) => r.id === id);
  // a run computed by an FDS job reads its own result once the job is done; until then the nearest library run stands in
  const jobOf = (run) => run && run.job && S.jobs[run.job];
  const runLib = (run) => { const j = jobOf(run); if (j && j.status === "done") return libRun(j.reused ? j.library_run : "job_" + j.id) || libRun(run.library_run); return run && libRun(run.library_run); };
  const metricsOf = (run) => (runLib(run) || {}).metrics || {};
  const children = (sw) => (sw.children || []).map(runOf).filter(Boolean);

  // ---------------------------------------------------------------- toasts, menu, notes
  const toast = (text, action, onAction) => { const t = document.createElement("div"); t.className = "toast"; t.innerHTML = `<span>${esc(text)}</span>${action ? `<button type="button">${esc(action)}</button>` : ""}`;
    if (action) $("button", t).onclick = () => { onAction(); t.remove(); }; $("#toasts").append(t); setTimeout(() => t.remove(), 9000); };
  const note = (el, title, sub) => { const n = document.createElement("div"); n.className = "note-pop"; n.innerHTML = `${esc(title)}<small>${esc(sub)}</small>`; document.body.append(n);
    const r = el.getBoundingClientRect(); n.style.left = Math.min(innerWidth - 240, r.right + 8) + "px"; n.style.top = Math.max(8, r.top - 6) + "px"; setTimeout(() => n.remove(), 2600); };
  const menu = $("#menu");
  const openMenu = (x, y, items) => { menu.innerHTML = ""; for (const [label, fn, cls] of items) { const b = document.createElement("button"); b.type = "button"; b.textContent = label; if (cls) b.className = cls; b.onclick = () => { closeMenu(); fn(); }; menu.append(b); }
    menu.classList.remove("hid"); menu.style.left = Math.min(x, innerWidth - 150) + "px"; menu.style.top = Math.min(y, innerHeight - 120) + "px"; };
  const closeMenu = () => menu.classList.add("hid");
  document.addEventListener("click", (e) => { if (!e.target.closest("#menu")) closeMenu(); if (!e.target.closest(".series-add")) $("#series-menu").classList.add("hid"); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeMenu(); closeHistory(); } });

  // ---------------------------------------------------------------- the left column
  const api = async (method, url, body) => { const r = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `HTTP ${r.status}`); return r.json(); };
  const reload = async () => { S.store = await api("GET", "/api/mir/store"); renderRuns(); renderRail(); };
  // FDS jobs: poll while any is queued or running; a finished one joins the library (and the KPI table)
  async function pollJobs() {
    try { const r = await api("GET", "/api/mir/jobs"); const before = Object.values(S.jobs).filter((j) => j.status === "done").length; S.fds = { available: r.fds_available, hint: r.fds_hint };
      for (const j of r.jobs) S.jobs[j.id] = j;
      if (Object.values(S.jobs).filter((j) => j.status === "done").length !== before) { S.lib = await api("GET", "/api/mir/library"); syncLibDots(); loadKpi(); }
      renderRuns(); renderRail(); } catch { /* keep the last state */ }
    const active = Object.values(S.jobs).some((j) => j.status === "queued" || j.status === "running");
    setTimeout(pollJobs, active ? 3000 : 20000); }

  function renderRuns() {
    const box = $("#runs"); box.innerHTML = "";
    const home = entry({ id: null, name: "⌂ Main", kind: "home" }, S.view.kind === "main"); home.classList.add("home");
    $(".mark", home).textContent = S.view.kind === "main" ? "open" : "settings"; box.append(home);
    const ey = document.createElement("div"); ey.className = "eyebrow"; ey.textContent = "saved runs"; box.append(ey);
    const runs = (S.store.runs || []).filter((r) => !r.sweep).sort((a, b) => a.created - b.created);
    if (!runs.length) { const e = document.createElement("div"); e.className = "empty-note"; e.textContent = "Name a run and press Run to start."; box.append(e); }
    for (const r of runs) {
      const open = S.view.id === r.id || (r.kind === "sweep" && S.view.kind === "run" && (r.children || []).includes(S.view.id));
      const el = entry(r, S.view.id === r.id); box.append(el);
      if (r.kind === "sweep") {
        const kids = children(r), done = kids.filter((k) => k.status === "done").length;
        $(".name", el).textContent = `${open || r._open ? "▾" : "▸"} ${r.name} · ${done}/${kids.length}`;
        if (open || r._open) for (const k of kids) { const c = entry(k, S.view.id === k.id); c.classList.add("child"); $(".name", c).textContent = k.name.replace(r.name + " · ", ""); box.append(c); }
      }
    }
    $("#left-foot").textContent = S.lib.runs.length ? `${S.lib.runs.length} library runs · ${S.lib.source.split(":")[0]}` : "no library runs on this server";
  }
  function entry(r, open) {
    const el = document.createElement("div"); el.className = "entry" + (open ? " open" : ""); el.tabIndex = 0; el.setAttribute("role", "button");
    const j = jobOf(r), jgo = j && (j.status === "queued" || j.status === "running"), jbad = j && (j.status === "blocked" || j.status === "failed" || j.status === "cancelled");
    const going = r.status === "queued" || r.status === "running" || S.loading[r.id] || jgo;
    el.innerHTML = `<span class="name">${esc(r.name)}</span><span class="mark${r.status === "done" && !going ? " ok" : ""}">${r.kind === "home" ? "" : going ? "" : r.status === "done" ? (open ? "open" : "✓") : r.status === "cancelled" ? "cancelled" : ""}</span>` +
      (r.kind !== "home" ? `<button class="more" type="button" aria-label="More">⋯</button>` : "") +
      (jgo ? `<div class="bar"><i style="width:${Math.round((j.progress || 0) * 100)}%"></i></div><div class="sub">FDS ${j.status}${j.status === "running" ? ` · ${Math.round((j.progress || 0) * 100)} %${j.sim_time_s != null ? ` · t = ${Math.round(j.sim_time_s)} / ${j.t_end_s} s` : ""}` : ` · about ${j.fds_minutes || 6} min`}</div>`
        : going ? `<div class="bar"><i style="width:${Math.round((S.loading[r.id]?.progress ?? r.progress ?? 0) * 100)}%"></i></div><div class="sub">${r.status === "queued" ? "queued" : "loading result files"} · ${Math.round((S.loading[r.id]?.progress ?? r.progress ?? 0) * 100)} %</div>` : "")
      + (jbad ? `<div class="sub bad" title="${esc(j.message || "")}">FDS ${esc(j.status)}${j.status === "blocked" ? ": FDS is not installed on this server" : ""} · the nearest library run stands in</div>` : "");
    el.onclick = (e) => { if (e.target.closest(".more")) { const b = e.target.getBoundingClientRect(); openMenu(b.left, b.bottom + 4, menuFor(r)); return; }
      if (r.kind === "home") return showMain(); if (going) { note(el, `${r.name} is still ${r.status === "queued" ? "queued" : "loading"}`, "opens when it finishes"); return; }
      if (r.status !== "done") return; if (r.kind === "sweep") { r._open = !r._open || S.view.id !== r.id; openSweep(r.id); } else openRun(r.id); };
    el.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); el.click(); } };
    return el;
  }
  const menuFor = (r) => {
    const items = [["Rename", async () => { const n = prompt("New name", r.name); if (n && n.trim() && n.trim() !== r.name) { try { await api("PATCH", `/api/mir/runs/${r.id}`, { name: n.trim() }); await reload(); if (S.view.id === r.id) openCurrent(); } catch (e) { toast(e.message); } } }]];
    if (r.status === "queued" || r.status === "running") items.push(["Cancel", async () => { try { await api("POST", `/api/mir/runs/${r.id}/cancel`); await reload(); } catch (e) { toast(e.message); } }]);
    items.push(["Delete", async () => { if (!confirm(`Delete ${r.name}${r.kind === "sweep" ? " and its runs" : ""}?`)) return; try { await api("DELETE", `/api/mir/runs/${r.id}`); if (S.view.id === r.id || (r.children || []).includes(S.view.id)) showMain(); await reload(); } catch (e) { toast(e.message); } }, "danger"]);
    return items;
  };
  function renderRail() { const d = $("#rail-dots"); d.innerHTML = ""; for (const r of (S.store.runs || []).filter((r) => !r.sweep && r.kind === "run")) { const i = document.createElement("i"); if (r.status !== "done" || S.loading[r.id]) i.className = "going"; i.title = r.name; d.append(i); } }

  // Run: the named run goes into the saved list; the centre does not switch by itself.
  async function run() {
    const name = $("#run-name").value.trim();
    if (!name) { $("#run-name").focus(); return; }
    const mode = $("input[name=mode]:checked").value;
    if (mode === "recommended") return openSweepPopup(name);
    const setup = { ...S.setup }; delete setup.spot; delete setup.mode; if (!setup.nozzle) { setup.agent = null; setup.flow = null; }
    $("#run-btn").disabled = true;
    try {
      // the library is a cache: an exact match is reused, anything else becomes an FDS job (rag/sim_jobs.py)
      const job = await api("POST", "/api/mir/jobs", { edits: setupEdits(S.setup), name });
      S.jobs[job.id] = job; if (job.status !== "done") toast(job.status === "blocked" ? `${name}: case written, but FDS is not installed on this server` : `${name}: FDS run queued (about ${job.fds_minutes || 6} min)`);
      const res = await api("POST", "/api/mir/runs", { name, kind: "run", setup, job: job.id });
      const r = res.made[0]; $("#run-name").value = ""; syncRunButton();
      await settle(r, job.status !== "done");   // a queued FDS run is not finished: the run list shows its progress
    } catch (e) { toast(e.message); } finally { $("#run-btn").disabled = false; syncRunButton(); }
  }
  // The library answers at once, so the bar only covers loading the run's result files (a few seconds at most).
  async function settle(r, quiet) {
    S.loading[r.id] = { progress: .15 }; await reload();
    const lr = libRun(r.library_run);
    const tick = (p) => { if (S.loading[r.id]) { S.loading[r.id].progress = p; renderRuns(); } };
    try {
      tick(.4); if (lr && lr.has_series) await fetch(`/api/mir/library/${lr.id}/series`, { method: "HEAD" }); tick(.75);
      if (lr && lr.has_flow) await fetch(`/api/mir/library/${lr.id}/flow`, { method: "HEAD" }); tick(1);
    } catch { /* the panes say what is missing when the run opens */ }
    await new Promise((res) => setTimeout(res, 350));
    delete S.loading[r.id]; renderRuns(); renderRail();
    if (!quiet) toast(`${r.name} finished`, "Open", () => (r.kind === "sweep" ? openSweep(r.id) : openRun(r.id)));
  }
  function syncRunButton() {
    const name = $("#run-name").value.trim(), b = $("#run-btn"), mode = $("input[name=mode]:checked").value;
    b.textContent = name ? (mode === "recommended" ? "▶ Run recommended" : "▶ Run") : "Name the run first"; b.disabled = !name;
    const hint = $("#run-hint"); hint.className = "run-hint";
    if (mode === "recommended") { hint.textContent = "the LLM proposes a sweep from library levels; you edit and tick"; return; }
    const { run: nr, d } = nearest(S.setup);
    if (!nr) { hint.textContent = "no library runs on this server"; return; }
    if (d === 0) { hint.textContent = "exact library run ✓ (nozzle within 0.35 m, same aim)"; hint.classList.add("ok"); } else { hint.textContent = "nearest: " + diffs(S.setup, lsetup(nr)).join(", "); hint.classList.add("near"); }
  }
  $("#run-name").addEventListener("input", syncRunButton);
  $("#run-name").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); run(); } });
  $$("input[name=mode]").forEach((r) => r.addEventListener("change", syncRunButton));
  $("#run-btn").onclick = run; $("#rail-run").onclick = () => { unfold(); $("#run-name").focus(); };
  $("#rail-home").onclick = showMain; $("#rail-hist").onclick = openHistory;

  // fold / unfold / resize, remembered per browser
  const unfold = () => { document.body.classList.remove("folded"); try { localStorage.setItem("mir-fold", "0"); } catch {} refit(); };
  $("#fold").onclick = () => { document.body.classList.add("folded"); try { localStorage.setItem("mir-fold", "1"); } catch {} refit(); };
  $("#unfold").onclick = unfold;
  try { if (localStorage.getItem("mir-fold") === "1") document.body.classList.add("folded"); const w = +localStorage.getItem("mir-left-w"); if (w >= 140 && w <= 320) document.documentElement.style.setProperty("--left-w", w + "px"); } catch {}
  (function grip() { const g = $("#grip"); let x0 = 0, w0 = 0;
    g.addEventListener("pointerdown", (e) => { g.setPointerCapture(e.pointerId); g.classList.add("on"); x0 = e.clientX; w0 = $("#left").getBoundingClientRect().width; });
    g.addEventListener("pointermove", (e) => { if (!g.classList.contains("on")) return; const w = Math.max(140, Math.min(320, w0 + e.clientX - x0)); document.documentElement.style.setProperty("--left-w", w + "px"); refit(); });
    const up = () => { if (!g.classList.contains("on")) return; g.classList.remove("on"); try { localStorage.setItem("mir-left-w", String(Math.round($("#left").getBoundingClientRect().width))); } catch {} };
    g.addEventListener("pointerup", up); g.addEventListener("pointercancel", up); })();
  const refit = () => { for (const s of [S.scene, S.res, S.map]) if (s) s.refresh(); drawPlot(); drawScatter(); drawSweepFlex(); };

  // ---------------------------------------------------------------- devices (one state with the 3D view)
  // the controls come from conditions.json agent_inputs (GET /api/mir/inputs); LV is the fallback before it loads
  const LV = { agent: ["CO2", "N2", "He"], flow: [2, 6, 20, 60] };
  const inp = (k) => S.inputs && S.inputs.inputs.find((i) => i.key === k);
  const numIn = (key, val, onSet) => { const i = inp(key) || {}, w = document.createElement("span"); w.className = "num";
    w.innerHTML = `<input type="number" min="${i.min ?? ""}" max="${i.max ?? ""}" step="any" value="${val ?? i.default ?? ""}" aria-label="${esc(i.label || key)}"><small>${esc(i.unit || "")}${i.min != null ? ` · ${i.min}–${i.max}` : ""}</small>`;
    const box = $("input", w); box.onchange = () => { const v = parseFloat(box.value); if (!isFinite(v) || v < i.min || v > i.max) { toast(`${i.label || key} must be ${i.min}–${i.max} ${i.unit || ""}`); box.value = val ?? i.default; return; } onSet(v); }; return w; };
  function renderDevices() {
    const d = $("#dev"); d.innerHTML = ""; const s = S.setup;
    const exact = (patch) => { const t = { ...s, ...patch }; if (!t.nozzle) { t.agent = null; t.flow = null; } return S.lib.runs.some((r) => distance(t, lsetup(r)) === 0); };
    const row = (k, sub, btns, noteTxt) => { const kk = document.createElement("div"); kk.className = "k"; kk.innerHTML = esc(k) + (sub ? `<small>${esc(sub)}</small>` : ""); const v = document.createElement("div"); v.className = "v"; btns.forEach((b) => v.append(b));
      if (noteTxt) { const n = document.createElement("span"); n.className = "note"; n.textContent = noteTxt; v.append(n); } d.append(kk, v); };
    const lv = (label, on, faded, fn, title) => { const b = document.createElement("button"); b.type = "button"; b.className = "lv" + (on ? " on" : "") + (faded ? " faded" : ""); b.textContent = label; b.onclick = fn; if (title) b.title = title; b.setAttribute("aria-pressed", String(on)); return b; };
    row("Cabin fan", "0.1 m³/s at the core hatch", [lv("On", s.fan, !exact({ fan: true }), () => set({ fan: true, hatch: "open" }), "opening the fan duct reopens the hatch"), lv("Off", !s.fan, !exact({ fan: false }), () => set({ fan: false }))]);
    row("Core hatch", "to the Mir core module", [lv("Open", s.hatch !== "closed", !exact({ hatch: "open" }), () => set({ hatch: "open" })), lv("Closed", s.hatch === "closed", !exact({ hatch: "closed", fan: false }), () => set({ hatch: "closed", fan: false }), "closing the hatch also stops the fan: its duct runs through the hatchway")],
      s.hatch === "closed" ? "fan off with it: the duct runs through the hatchway" : "");
    row("Fire", "TGK unit, fixed", [20, 40].map((kw) => lv(`${kw} kW`, s.fire === kw, !exact({ fire: kw }), () => set({ fire: kw }))));
    // the nozzle is a free point set by the chat agent's cards (Apply in 3D): read-only here
    const cwrap = document.createElement("div"); cwrap.className = "coord";
    const btn = (label, fn) => { const x = document.createElement("button"); x.type = "button"; x.className = "copy"; x.textContent = label; x.onclick = fn; return x; };
    if (s.nozzle) {
      cwrap.innerHTML = `<b>✦ ${xyzTxt(s.nozzle.xyz)} m, aim ${esc(aimOf(s.nozzle) || "auto")}</b><span>${esc(s.nozzle.label || "nozzle")}${s.nozzle.source ? " · " + esc(s.nozzle.source) : ""}</span>`;
      cwrap.append(btn("copy", () => copyText(coordLine(s))), btn("no discharge", () => set({ nozzle: null })));
    } else {
      cwrap.innerHTML = `<span>no discharge · no extinguisher in the cabin</span>`;
      cwrap.append(btn("start point", () => set({ nozzle: { ...START_POINT, xyz: [...START_POINT.xyz] }, agent: s.agent || "CO2", flow: s.flow || 20 })));
    }
    row("Extinguisher", "nozzle point, x y z in metres · ask the agent to move it", [cwrap]);
    if (s.nozzle) {
      const agents = S.inputs ? S.inputs.agents : Object.fromEntries(LV.agent.map((a) => [a, {}]));
      row("agent", "from the agent catalog", Object.entries(agents).map(([a, info]) => lv(AG[a] || a, s.agent === a, !exact({ agent: a }), () => set({ agent: a }),
        `${info.label || a}${info.crew_toxic ? " · crew-toxic" : ""}${info.psi ? " · PSI: " + info.psi : " · no PSI data"}${info.crew_note ? " · " + info.crew_note : ""}`)),
        agents[s.agent] ? `${agents[s.agent].psi ? "PSI-backed (" + agents[s.agent].psi + ")" : "no PSI test used this agent"}${agents[s.agent].crew_toxic ? " · crew-toxic" : ""}` : "");
      row("flow", "L/s, any value", [numIn("flow_l_s", s.flow, (v) => set({ flow: v })), ...LV.flow.map((f) => lv(String(f), s.flow === f, !exact({ flow: f }), () => set({ flow: f }), "shortcut"))]);
      row("discharge start", "s after ignition", [numIn("start_s", s.start_s, (v) => set({ start_s: v }))], "then continuous to the end of the run, unlimited supply");
    }
    const add = document.createElement("div"); add.className = "add"; add.innerHTML = `<b>+ Add device</b><small>greyed: one extinguisher and a fixed fire in this build</small>`; d.append(add);
  }
  function set(patch) { Object.assign(S.setup, patch); renderDevices(); syncRunButton(); syncScene(); if (S.view.kind === "main") syncContext(); }
  const coordLine = (s) => { const n = s.nozzle;
    return n ? `nozzle xyz ${n.xyz.map((v) => (+v).toFixed(2)).join(" ")} m, aim ${aimOf(n) || "auto"}, ${n.label || "nozzle"} · ${AG[s.agent] || s.agent} ${s.flow} L/s · frame: x along Kvant-1 from the core hatch toward Soyuz, z up` : "no discharge"; };
  const copyText = (t) => { navigator.clipboard?.writeText(t).then(() => toast("copied: " + t.slice(0, 60) + "…")).catch(() => prompt("copy", t)); };
  function syncScene() { if (!S.scene) return; S.scene.setCustom(S.setup.nozzle || null); S.scene.setJet(S.setup.nozzle ? { agent: S.setup.agent, flow: S.setup.flow } : null);
    S.scene.setFan(S.setup.fan); S.scene.setHatch(S.setup.hatch === "closed"); S.scene.setFire(S.setup.fire); }
  // existing library runs as small dots in the 3D view, with a hover title (several runs at one point share a dot)
  function syncLibDots() { if (!S.scene || !S.lib) return; const g = {};
    for (const r of S.lib.runs) { if (!r.point || !r.point.xyz) continue; const m = r.metrics || {}, key = r.point.xyz.join(",") + "|" + r.point.aim;
      (g[key] = g[key] || { xyz: r.point.xyz, aim: r.point.aim, lines: [] }).lines.push(`${r.id} · ${m.outcome || "—"}${m.crew_co2 != null ? " · crew CO₂ " + fmt3(m.crew_co2) : ""}`); }
    S.scene.setLibraryPoints(Object.values(g).map((o) => ({ xyz: o.xyz, aim: o.aim, title: `${xyzTxt(o.xyz)} ${o.aim || ""}\n` + o.lines.join("\n") }))); }

  // ---------------------------------------------------------------- the centre: main / run / sweep
  const show = (ids) => { for (const id of ["pane-3d", "pane-dev", "pane-res", "pane-plot", "pane-sweep"]) $("#" + id).classList.toggle("hid", !ids.includes(id)); $("#centre").classList.toggle("sweep-view", ids.includes("pane-sweep")); };
  function showMain() { S.view = { kind: "main", id: null }; show(["pane-3d", "pane-dev"]); $("#showing").textContent = ""; history.replaceState(null, "", "/mir"); renderRuns(); syncContext(); if (S.scene) S.scene.refresh(); setBack(); }
  const openCurrent = () => (S.view.kind === "run" ? openRun(S.view.id) : S.view.kind === "sweep" ? openSweep(S.view.id) : showMain());

  async function openRun(id) {
    const r = runOf(id); if (!r) return;
    S.view = { kind: "run", id }; show(["pane-res", "pane-plot"]); history.replaceState(null, "", `/mir?run=${id}`);
    $("#showing").textContent = `showing the result of ${r.name}`; renderRuns(); syncContext(); setBack();
    const lr = runLib(r), m = metricsOf(r), jb = jobOf(r), ps = pageSetup(r.setup);
    const card = $("#run-card");
    card.innerHTML = `<div><div class="t">${esc(r.name)} · ${esc(describe(r.setup))}</div><div class="s">${lr ? (r.exact || (jb && jb.status === "done") ? `<span>${jb && jb.status === "done" && !jb.reused ? "computed for this run by FDS" : "exact library run · precomputed"}</span>` : `<span class="near">asked ${esc(describe(r.setup, true))} → showing ${esc(describe(lsetup(lr), true))}</span>`) + `<span>${esc(lr.stage)}</span>` : "<span>no library run</span>"}
      ${m.crew_co2 != null ? `<span>crew CO₂ ${fmt3(m.crew_co2)}</span>` : ""}${m.crew_min_o2 != null ? `<span>crew O₂ min ${fmt3(m.crew_min_o2)}</span>` : ""}${m.soyuz_ok != null ? `<span>Soyuz ${m.soyuz_ok ? "✓" : "✕"}</span>` : ""}${m.jet_speed_at_flame_cm_s != null ? `<span>jet at flame ${fmt3(m.jet_speed_at_flame_cm_s)} cm/s</span>` : ""}${m.agent_kg != null ? `<span>${fmt3(m.agent_kg)} kg agent</span>` : ""}</div>
      ${ps.nozzle ? `<div class="s"><span>✦ nozzle at <b style="color:var(--accent)">${xyzTxt(ps.nozzle.xyz)} m</b>, blows ${esc(aimOf(ps.nozzle) || "auto")}${r.exact || (jb && jb.status === "done") ? "" : ` · the library has no run within 0.35 m, so ${esc(lr ? lr.id : "none")} stands in`}</span><button class="copy" type="button" data-copy>copy coordinate</button></div>` : ""}</div>${badge(m)}`;
    const cp = $("[data-copy]", card); if (cp) cp.onclick = () => copyText(coordLine(ps));
    const kv = lr && kpiOfRun(lr.id); if (kv) card.firstElementChild.insertAdjacentHTML("beforeend", `<div class="s kvals">${kpiChips(kv.kpi)}</div>`);
    if (jb) card.firstElementChild.insertAdjacentHTML("beforeend", `<div class="s"><span>${jb.reused ? `reused library run ${esc(jb.library_run)}` : jb.status === "done" ? `computed by FDS job ${esc(jb.id)}` : `FDS job ${esc(jb.status)}${jb.message ? " · " + esc(jb.message) : ""}`}</span></div>`);
    if (!S.res) { S.res = await MirScene.create($("#res-scene"), { labels: true, pickable: false }); $("#cutres").onclick = () => { S.res.setCut(!S.res.getCut()); $("#cutres").textContent = `Cutaway: ${S.res.getCut() ? "on" : "off"}`; }; $("#homeres").onclick = () => S.res.home(); }
    S.res.setCustom(ps.nozzle || null); S.res.setFan(ps.fan); S.res.setHatch(ps.hatch === "closed"); S.res.setJet(ps.nozzle ? { agent: ps.agent, flow: ps.flow } : null); S.res.setFire(ps.fire); S.res.clearFlow(); stopPlay();
    $("#res-msg").textContent = ""; $("#tslider").max = 0; $("#tlabel").textContent = "–"; $("#play").disabled = true;
    if (lr && lr.has_flow) {
      $("#res-msg").textContent = `Loading ${r.name} results…`;
      try { const info = await S.res.loadFlow(`/api/mir/library/${lr.id}/flow`); S.frames = info.frames; $("#tslider").max = info.frames.length - 1; $("#play").disabled = false; showT(0); $("#res-msg").textContent = "play or scrub; the surfaces follow the time"; }
      catch (e) { $("#res-msg").textContent = `Could not load the 3D result: ${e.message}`; }
    } else $("#res-msg").textContent = lr ? `3D surfaces for ${lr.id} are not on this server yet · the scene shows the setup` : "Results for this run are not on this server yet";
    $("#res-src").textContent = lr ? lr.id : "";
    S.series = [{ run: id, probeIdx: S.plot.y }]; renderSeriesMenu(); await loadSeries(); drawPlot();
  }
  const badge = (m) => { const o = m.outcome || "—"; const cls = /^out/.test(o) ? "out" : o === "not out" || o === "weakened" ? "notout" : "none"; return `<span class="badge ${cls}">${esc(o)}</span>`; };
  // time slider
  let playTimer = 0;
  const showT = (i) => { if (!S.res || !S.frames) return; S.res.showFrame(i); $("#tslider").value = i; $("#tlabel").textContent = `t = ${S.frames[i].toFixed(0)} s`; };
  $("#tslider").addEventListener("input", (e) => showT(+e.target.value));
  const stopPlay = () => { clearInterval(playTimer); playTimer = 0; $("#play").textContent = "▶"; };
  $("#play").onclick = () => { if (playTimer) return stopPlay(); $("#play").textContent = "❚❚"; playTimer = setInterval(() => { const n = +$("#tslider").max; let i = +$("#tslider").value + 1; if (i > n) i = 0; showT(i); }, 400); };
  $("#surface").onchange = (e) => { if (S.res) S.res.setSurface(e.target.value); $("#cbar").className = "cbar " + (e.target.value === "smoke" ? "smoke" : ""); $("#cbar").innerHTML = e.target.value === "smoke" ? "<i></i><span>vis &lt; 3 m</span><span>vis &lt; 10 m</span><span>clear</span>" : "<i></i><span>&gt; 200 °C</span><span>&gt; 60 °C</span><span>ambient</span>"; };

  // ---------------------------------------------------------------- 2D plot: time series when the library has them, else the summary values of the compared runs
  const seriesCache = {};
  async function loadSeries() { for (const s of S.series) { const r = runOf(s.run), lr = r && libRun(r.library_run); if (!lr || !lr.has_series || seriesCache[lr.id] !== undefined) continue;
    try { seriesCache[lr.id] = await (await fetch(`/api/mir/library/${lr.id}/series`)).json(); } catch { seriesCache[lr.id] = null; } } }
  function renderSeriesMenu() {
    const y = $("#plot-y"); y.innerHTML = PLOT_Y.map((p, i) => `<option value="${i}"${i === S.plot.y ? " selected" : ""}>${esc(p[2])}</option>`).join("");
    const mn = $("#series-menu"); mn.innerHTML = "";
    const used = new Set(S.series.map((s) => s.run));
    for (const r of (S.store.runs || []).filter((r) => r.kind === "run" && r.status === "done" && !used.has(r.id))) { const b = document.createElement("button"); b.type = "button"; b.textContent = `${r.name} · ${describe(r.setup, true)}`; b.onclick = async () => { if (S.series.length >= 4) { toast("four series fit; remove one first"); return; } S.series.push({ run: r.id }); mn.classList.add("hid"); renderSeriesMenu(); await loadSeries(); drawPlot(); }; mn.append(b); }
    if (!mn.children.length) mn.innerHTML = `<button type="button" disabled>every finished run is on the plot</button>`;
  }
  $("#add-series").onclick = () => $("#series-menu").classList.toggle("hid");
  $("#plot-y").onchange = (e) => { S.plot.y = +e.target.value; drawPlot(); };
  $("#sub-ctl").onchange = drawPlot;
  const controlRun = () => S.lib.runs.find((r) => r.id === "ext_control") || S.lib.runs.find((r) => !r.point && r.setup.fan && r.setup.fire === 20);
  $("#plot-x").onchange = (e) => { S.plotX = e.target.value; drawPlot(); };
  function drawPlot() {
    const svg = $("#plot"); if ($("#pane-plot").classList.contains("hid")) return;
    if (S.plotX === "flex") { const runs = S.series.map((s) => runOf(s.run)).filter(Boolean), ag = runs[0] && runs[0].setup.agent;
      const all = (S.store.runs || []).filter((r) => r.kind === "run" && r.status === "done");
      drawFlex(svg, $("#plot-legend"), $("#plot-note"), { agent: ag || "all", fuel: "all", p: "1", runs: all, highlight: runs.map((r) => r.id) }); return; }
    const W = svg.clientWidth || 500, H = svg.clientHeight || 220, L = 52, R = 14, T = 26, B = 28; svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.innerHTML = "";
    const [q, probe, label, metric] = PLOT_Y[S.plot.y], sub = $("#sub-ctl").checked, ctl = controlRun();
    const legend = $("#plot-legend"); legend.innerHTML = "";
    const add = (html) => svg.insertAdjacentHTML("beforeend", html);
    const have = S.series.map((s, i) => { const r = runOf(s.run), lr = r && libRun(r.library_run), ser = lr && seriesCache[lr.id]; return { s, r, lr, ser, i }; }).filter((x) => x.r);
    const withSeries = have.filter((x) => x.ser && x.ser.probes && x.ser.probes[probe] && x.ser.probes[probe][q]);
    have.forEach((x) => { const b = document.createElement("button"); b.type = "button"; b.innerHTML = `<i style="border-color:${COLORS[x.i % 4]}"></i>${esc(x.r.name)}${x.i ? " ×" : ""}`; b.title = x.i ? "remove this series" : ""; if (x.i) b.onclick = () => { S.series.splice(x.i, 1); renderSeriesMenu(); drawPlot(); }; legend.append(b); });
    if (withSeries.length) {   // real time series
      const ctlSer = sub && ctl && seriesCache[ctl.id] && seriesCache[ctl.id].probes[probe] && seriesCache[ctl.id].probes[probe][q];
      const pts = withSeries.map((x) => { const t = x.ser.t, v = x.ser.probes[probe][q]; return { x, pts: t.map((tt, k) => [tt, v[k] - (ctlSer ? (ctlSer[k] ?? 0) : 0)]) }; });
      const xs = pts.flatMap((p) => p.pts.map((d) => d[0])), ys = pts.flatMap((p) => p.pts.map((d) => d[1]));
      const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(0, ...ys), y1 = Math.max(...ys) || 1;
      const X = (v) => L + (v - x0) / (x1 - x0 || 1) * (W - L - R), Y = (v) => T + (1 - (v - y0) / (y1 - y0 || 1)) * (H - T - B);
      add(`<line class="axis" x1="${L}" y1="${T}" x2="${L}" y2="${H - B}"/><line class="axis" x1="${L}" y1="${H - B}" x2="${W - R}" y2="${H - B}"/>`);
      for (let k = 0; k <= 4; k++) { const v = y0 + (y1 - y0) * k / 4; add(`<line class="grid" x1="${L}" y1="${Y(v)}" x2="${W - R}" y2="${Y(v)}"/><text x="${L - 6}" y="${Y(v) + 3}" text-anchor="end">${fmt3(v)}</text>`); }
      for (let k = 0; k <= 5; k++) { const v = x0 + (x1 - x0) * k / 5; add(`<text x="${X(v)}" y="${H - 8}" text-anchor="middle">${v.toFixed(0)}</text>`); }
      const disc = withSeries[0].ser.discharge_s; if (disc != null) add(`<line class="disc" x1="${X(disc)}" y1="${T}" x2="${X(disc)}" y2="${H - B}"/><text x="${X(disc) + 4}" y="${T + 10}">discharge</text>`);
      pts.forEach((p) => add(`<path class="ln" stroke="${COLORS[p.x.i % 4]}" d="${p.pts.map((d, k) => (k ? "L" : "M") + X(d[0]).toFixed(1) + "," + Y(d[1]).toFixed(1)).join("")}"/>`));
      if (ctl && !sub && seriesCache[ctl.id] && seriesCache[ctl.id].probes[probe] && seriesCache[ctl.id].probes[probe][q]) { const c = seriesCache[ctl.id]; add(`<path class="ctl" d="${c.t.map((tt, k) => (k ? "L" : "M") + X(tt).toFixed(1) + "," + Y(c.probes[probe][q][k]).toFixed(1)).join("")}"/>`); legend.insertAdjacentHTML("beforeend", `<span><i class="d"></i>control</span>`); }
      add(`<text x="${W - R}" y="${H - 8}" text-anchor="end">time (s)</text>`);
      $("#plot-note").textContent = sub ? "control run subtracted" : ""; return;
    }
    // no time series on this server: the summary value of each compared run, against the control
    if (!metric) { $("#plot-note").textContent = "this probe has no summary value; time series are not on this server yet"; return; }
    const cm = ctl ? ctl.metrics[metric] : null, bars = have.map((x) => ({ x, v: x.lr ? x.lr.metrics[metric] : null })).filter((b) => b.v != null);
    const vals = bars.map((b) => (sub && cm != null ? b.v - cm : b.v)).concat(cm != null && !sub ? [cm] : []);
    if (!vals.length) { add(`<text x="${W / 2}" y="${H / 2}" text-anchor="middle">no value for this quantity in the library summary</text>`); $("#plot-note").textContent = ""; return; }
    const y1 = Math.max(0, ...vals) || 1, y0 = Math.min(0, ...vals), n = bars.length + (cm != null && !sub ? 1 : 0), bw = Math.min(70, (W - L - R) / n * .6);
    const Y = (v) => T + (1 - (v - y0) / (y1 - y0 || 1)) * (H - T - B), X = (k) => L + (k + .5) * (W - L - R) / n;
    add(`<line class="axis" x1="${L}" y1="${T}" x2="${L}" y2="${H - B}"/><line class="axis" x1="${L}" y1="${Y(0)}" x2="${W - R}" y2="${Y(0)}"/>`);
    for (let k = 0; k <= 4; k++) { const v = y0 + (y1 - y0) * k / 4; add(`<line class="grid" x1="${L}" y1="${Y(v)}" x2="${W - R}" y2="${Y(v)}"/><text x="${L - 6}" y="${Y(v) + 3}" text-anchor="end">${fmt3(v)}</text>`); }
    bars.forEach((b, k) => { const v = sub && cm != null ? b.v - cm : b.v; add(`<rect class="bar" x="${X(k) - bw / 2}" y="${Math.min(Y(v), Y(0))}" width="${bw}" height="${Math.abs(Y(0) - Y(v))}" fill="${COLORS[b.x.i % 4]}"/><text class="vl" x="${X(k)}" y="${Math.min(Y(v), Y(0)) - 4}" text-anchor="middle">${fmt3(v)}</text><text x="${X(k)}" y="${H - 8}" text-anchor="middle">${esc(b.x.r.name.slice(0, 14))}</text>`); });
    if (cm != null && !sub) { const k = bars.length; add(`<rect class="bar ctl" x="${X(k) - bw / 2}" y="${Math.min(Y(cm), Y(0))}" width="${bw}" height="${Math.abs(Y(0) - Y(cm))}"/><text class="vl" x="${X(k)}" y="${Math.min(Y(cm), Y(0)) - 4}" text-anchor="middle">${fmt3(cm)}</text><text x="${X(k)}" y="${H - 8}" text-anchor="middle">control</text>`); }
    $("#plot-note").textContent = `${METRICS.find((m) => m[0] === metric)?.[2] || ""} · summary values from the library · time series are not on this server yet` + (sub ? " · control subtracted" : "");
  }

  // ---------------------------------------------------------------- model next to measurement: simulation runs on FLEX's axes
  // x = diluent added beyond air (the simulation's AGENT fraction at the flame base, FLEX's CO2 / He / extra N2), y = O2 fraction.
  const flexData = async () => { if (S.flex) return S.flex; try { S.flex = await api("GET", "/api/mir/flex"); } catch { S.flex = { points: [], source: "FLEX data unavailable" }; } return S.flex; };
  const simPoint = (r) => { const lr = r && libRun(r.library_run), m = lr && lr.metrics; if (!m || m.agent_at_jet == null) return null;
    // flame-base O2 at discharge: the library summary keeps the flame-base minimum O2 only inside the extinguisher block
    const lib = S.lib.runs.find((x) => x.id === lr.id); return { x: m.agent_at_jet, y: m.flame_base_min_o2 ?? lib.metrics.flame_base_min_o2 ?? null, r, lr, m }; };
  async function drawFlex(svg, legendEl, noteEl, opts) {
    const F = await flexData(); if (!svg.isConnected) return;
    const W = svg.clientWidth || 600, H = svg.clientHeight || 260, L = 50, R = 16, T = 18, B = 34; svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.innerHTML = ""; legendEl.innerHTML = "";
    const agent = opts.agent || "all", fuel = opts.fuel || "all", pAll = opts.p === "all";
    const pts = F.points.filter((p) => (agent === "all" || p.agent === agent) && (fuel === "all" || p.fuel === fuel) && (pAll || Math.abs(p.p_atm - 1) < .13));
    const sims = (opts.runs || []).map(simPoint).filter((p) => p && p.y != null);
    const xs = pts.map((p) => p.added).concat(sims.map((p) => p.x), [0.45]), ys = pts.map((p) => p.o2).concat(sims.map((p) => p.y), [0.21]);
    const x1 = Math.min(1, Math.max(...xs) * 1.08), y1 = Math.min(1, Math.max(...ys) * 1.1), y0 = 0;
    const X = (v) => L + v / x1 * (W - L - R), Y = (v) => T + (1 - (v - y0) / (y1 - y0)) * (H - T - B);
    const add = (h) => svg.insertAdjacentHTML("beforeend", h);
    add(`<line class="axis" x1="${L}" y1="${T}" x2="${L}" y2="${H - B}"/><line class="axis" x1="${L}" y1="${H - B}" x2="${W - R}" y2="${H - B}"/>`);
    for (let k = 0; k <= 4; k++) { const v = y0 + (y1 - y0) * k / 4; add(`<line class="grid" x1="${L}" y1="${Y(v)}" x2="${W - R}" y2="${Y(v)}"/><text x="${L - 6}" y="${Y(v) + 3}" text-anchor="end">${v.toFixed(2)}</text>`); const u = x1 * k / 4; add(`<text x="${X(u)}" y="${H - 16}" text-anchor="middle">${u.toFixed(2)}</text>`); }
    add(`<text x="${W - R}" y="${H - 3}" text-anchor="end">diluent added beyond air (mole fraction) →</text><text x="${L + 4}" y="${T - 5}">O₂ mole fraction ↑</text>`);
    add(`<line class="disc" x1="${L}" y1="${Y(0.21)}" x2="${W - R}" y2="${Y(0.21)}"/><text x="${W - R - 4}" y="${Y(0.21) - 4}" text-anchor="end">cabin air, 21 % O₂</text>`);
    const cls = (a) => a === "CO2" ? "co2" : a === "He" ? "he" : "n2";
    const mark = (p) => { const c = cls(p.agent), x = X(p.added), y = Y(p.o2), t = `<title>FLEX ${esc(p.test)} · ${esc(p.fuel)} · ${p.p_atm} atm · O₂ ${p.o2} · ${p.agent} added ${p.added} · ${p.what}${p.dext_d0 != null ? ` · Dext/D0 ${p.dext_d0}` : ""}</title>`;
      if (p.what === "died at once") return `<circle class="fx ${c}" cx="${x}" cy="${y}" r="4" fill="currentColor" stroke="currentColor">${t}</circle>`;
      if (p.what === "burned, then went out") return `<circle class="fx ${c}" cx="${x}" cy="${y}" r="4" fill="none" stroke="currentColor">${t}</circle>`;
      return `<circle class="fx ${c}" cx="${x}" cy="${y}" r="3.5" fill="none" stroke="currentColor" stroke-dasharray="2 2">${t}</circle>`; };
    pts.forEach((p) => add(mark(p)));
    const lim = flexLimit(agent, fuel);
    if (lim) add(`<line class="disc" x1="${X(lim.added)}" y1="${T}" x2="${X(lim.added)}" y2="${H - B}"/><text x="${X(lim.added) + 4}" y="${T + 10}" style="fill:var(--accent)">FLEX: first flame that died at once · ${lim.agent} ${lim.added.toFixed(2)} (${esc(lim.fuel)})</text>`);
    sims.forEach((p) => { const hi = opts.highlight && opts.highlight.includes(p.r.id), x = X(p.x), y = Y(p.y), s = hi ? 7 : 5.5;
      add(`<rect class="sim${hi ? " hi" : ""}" x="${x - s}" y="${y - s}" width="${2 * s}" height="${2 * s}" transform="rotate(45 ${x} ${y})" fill="${/^out/.test(p.m.outcome) ? "var(--ok)" : "var(--panel)"}" style="cursor:pointer"><title>${esc(p.r.name)} · ${esc(describe(p.r.setup, true))} · flame base: O₂ min ${fmt3(p.y)}, agent peak ${fmt3(p.x)} · ${esc(p.m.outcome)}</title></rect><text class="simlab" x="${x + s + 3}" y="${y + 4}">${esc(p.r.name)}</text>`); });
    $$("rect.sim", svg).forEach((el, i) => { el.onclick = () => openRun(sims[i].r.id); });
    const counts = { "died at once": 0, "burned, then went out": 0, "burned out": 0 }; pts.forEach((p) => { if (p.what in counts) counts[p.what]++; });
    legendEl.innerHTML = `<span class="c1"><span class="sw f"></span>CO₂</span><span class="c2"><span class="sw f"></span>N₂</span><span class="c3"><span class="sw f"></span>He</span><span>·</span>
      <span><span class="sw f"></span>flame died at once (${counts["died at once"]})</span><span><span class="sw h"></span>burned, then went out (${counts["burned, then went out"]})</span><span><span class="sw d"></span>burned out (${counts["burned out"]})</span>
      <span>·</span><span><span class="sw dia"></span>simulation run: flame-base O₂ min and agent peak at discharge, filled green when out</span>`;
    const stage1 = sims.some((p) => /stage 1/.test(p.lr.stage || ""));
    noteEl.textContent = `${pts.length} FLEX tests${sims.length ? ` · ${sims.length} simulation runs` : " · no simulation run has a flame-base value yet"} · ${F.note || ""}` +
      (stage1 ? " · stage-1 probe sat inside the fuel jet (jet_core), so its O₂ is fuel-side; the post-fix library reads the flame base where air meets the jet" : "");
  }
  // the lowest added-diluent fraction at which a FLEX flame died at once, at 1 atm, for the chosen agent and fuel
  function flexLimit(agent, fuel) { if (!S.flex) return null; const ag = agent === "all" ? "CO2" : agent;
    const c = S.flex.points.filter((p) => p.agent === ag && (fuel === "all" || p.fuel === fuel) && Math.abs(p.p_atm - 1) < .13 && p.what === "died at once").sort((a, b) => a.added - b.added)[0];
    return c ? { agent: ag === "CO2" ? "CO₂" : ag === "N2" ? "N₂" : "He", added: c.added, fuel: c.fuel } : null; }
  const flexOpts = () => ({ agent: $("#flex-agent").value, fuel: $("#flex-fuel").value, p: $("#flex-p").value });
  const drawSweepFlex = () => { if (!S.sweepRows || $("#pane-sweep").classList.contains("hid")) return; const sw = runOf(S.view.id); const all = (S.store.runs || []).filter((r) => r.kind === "run" && r.status === "done");
    drawFlex($("#flex-svg"), $("#flex-legend"), $("#flex-note"), { ...flexOpts(), runs: all, highlight: children(sw).map((k) => k.id) }); };
  ["#flex-agent", "#flex-fuel", "#flex-p"].forEach((id) => { $(id).onchange = drawSweepFlex; });

  // ---------------------------------------------------------------- 4b-2: sweep results in the centre
  async function openSweep(id) {
    const sw = runOf(id); if (!sw) return;
    S.view = { kind: "sweep", id }; show(["pane-sweep"]); history.replaceState(null, "", `/mir?run=${id}`);
    const kids = children(sw), done = kids.filter((k) => k.status === "done");
    $("#showing").textContent = `showing the results of ${sw.name}`; $("#sweep-title").textContent = `Sweep results · ${sw.name}`; renderRuns(); syncContext(); setBack();
    const ms = $("#sweep-metric"); if (!ms.children.length) { ms.innerHTML = METRICS.map((m) => `<option value="${m[0]}"${m[0] === S.sweepMetric ? " selected" : ""}>${esc(m[1])}</option>`).join(""); ms.onchange = () => { S.sweepMetric = ms.value; openSweep(S.view.id); }; }
    const metric = METRICS.find((m) => m[0] === S.sweepMetric), sign = metric[3];
    const scored = done.filter((k) => kn(k) && metricsOf(k)[S.sweepMetric] != null).sort((a, b) => sign * (metricsOf(b)[S.sweepMetric] - metricsOf(a)[S.sweepMetric]));
    const best = scored[0], second = scored[1], bm = best ? metricsOf(best) : {};
    const close = best && second && Math.abs(metricsOf(second)[S.sweepMetric] - bm[S.sweepMetric]) <= Math.abs(bm[S.sweepMetric]) * .08;
    const changed = S.lastBest[id] && best && S.lastBest[id] !== best.id; if (best) S.lastBest[id] = best.id;
    const chips = [["FLEX PSI-69 · diluent limits", "/lab?d=psi-69"], ["BASS PSI-26 · N₂ jet, 2/18 out", "/lab?d=psi-26"]];
    $("#banner").innerHTML = !best ? `<div class="top-l"><span>${done.length} of ${kids.length} done</span></div><div class="best"><b>no result yet</b><span>${kids.length ? "the sweep's runs have no library value for this measure" : "this sweep has no runs"}</span></div>` :
      `<div class="top-l"><span>${done.length < kids.length ? `best so far · ${done.length} of ${kids.length} done` : "best setting"} · by ${esc(metric[1])}</span>${second ? `<span>runner-up ${esc(nozTxt(kn(second)))}${close ? " · within noise at a 0.1 m grid" : ""}</span>` : ""}${changed ? `<span class="chg">the answer moved</span>` : ""}</div>
       <div class="best"><b>${esc(describe(best.setup, true))}</b><span>${esc(metric[1])} ${fmt3(bm[S.sweepMetric])} · crew CO₂ ${fmt3(bm.crew_co2)} · Soyuz ${bm.soyuz_ok ? "✓" : "✕"}</span>${badge(bm)}</div>
       <div class="backed">backed by ${chips.map(([t, h]) => `<a class="chip" href="${h}" data-back>${esc(t)}</a>`).join("")}<span>chip → Lab, filtered to that dataset · <a href="/explore" data-back style="color:var(--accent)">Explore Data</a></span></div>`;
    if (sw.goal) $("#banner").insertAdjacentHTML("afterbegin", `<div class="top-l"><span>goal · ${esc(sw.goal)}</span></div>`);
    // table
    const rows = [...scored, ...done.filter((k) => kn(k) && !scored.includes(k))], wait = kids.filter((k) => k.status !== "done"), ctl = done.find((k) => !kn(k));
    const td = (v, num) => `<td${num ? ' class="num"' : ""}>${v == null || v === "" ? "—" : esc(v)}</td>`;
    $("#sweep-table").innerHTML = `<thead><tr><th>run</th><th>nozzle point</th><th>agent</th><th class="num">flow</th><th>outcome</th><th class="num">HRR after</th><th class="num">kg</th><th class="num">at jet</th><th class="num">crew CO₂</th><th class="num">crew O₂</th><th>Soyuz</th><th>library</th></tr></thead><tbody>` +
      rows.map((k) => { const m = metricsOf(k); return `<tr class="row${k === best ? " best" : ""}" data-id="${k.id}"><td>${esc(k.name.replace(sw.name + " · ", ""))}</td>${td(kn(k) ? nozTxt(kn(k)) : null)}${td(AG[pageSetup(k.setup).agent])}${td(pageSetup(k.setup).flow, 1)}<td>${badge(m)}</td>${td(fmt3(m.hrr_after), 1)}${td(fmt3(m.agent_kg), 1)}${td(fmt3(m.agent_at_jet), 1)}${td(fmt3(m.crew_co2), 1)}${td(fmt3(m.crew_min_o2), 1)}<td>${m.soyuz_ok ? "✓" : "✕"}</td><td>${k.exact ? "exact" : "nearest"}</td></tr>`; }).join("") +
      (wait.length ? `<tr class="wait"><td colspan="12">${wait.map((k) => `${esc(kn(k) ? nozTxt(kn(k)) : "control")} ${k.status}`).join(" · ")} · fills in when done</td></tr>` : "") +
      (ctl ? `<tr class="row ctl" data-id="${ctl.id}"><td>control</td><td>—</td><td>—</td><td class="num">—</td><td>no discharge</td>${td(fmt3(metricsOf(ctl).peak_hrr), 1)}<td class="num">—</td><td class="num">—</td>${td(fmt3(metricsOf(ctl).crew_co2), 1)}${td(fmt3(metricsOf(ctl).crew_min_o2), 1)}<td>${metricsOf(ctl).soyuz_ok ? "✓" : "✕"}</td><td>pinned reference</td></tr>` : "") + "</tbody>";
    $$("#sweep-table tr.row").forEach((tr) => { tr.onclick = () => openRun(tr.dataset.id); });
    S.sweepRows = { rows, ctl, best, metric }; drawScatter(); drawKnobs(kids.filter((k) => k.status === "done"));
    const agents = new Set(done.map((k) => k.setup.agent).filter(Boolean)); if (agents.size === 1) $("#flex-agent").value = [...agents][0];
    drawSweepFlex();
    if (S.swMode === "3d") await drawSpotMap();
  }
  function drawScatter() {
    const svg = $("#scatter"); if (!S.sweepRows || $("#pane-sweep").classList.contains("hid")) return;
    const { rows, ctl, best, metric } = S.sweepRows, W = svg.clientWidth || 400, H = svg.clientHeight || 200, L = 46, R = 14, T = 26, B = 30; svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.innerHTML = "";
    const pts = rows.map((k) => ({ k, m: metricsOf(k) })).filter((p) => p.m.crew_co2 != null && p.m[S.sweepMetric] != null);
    $("#chartA-meta").textContent = `↑ ${metric[1]} · crew CO₂ →`;
    if (!pts.length) { svg.innerHTML = `<text x="${W / 2}" y="${H / 2}" text-anchor="middle">no values yet</text>`; return; }
    const xs = pts.map((p) => p.m.crew_co2).concat(ctl ? [metricsOf(ctl).crew_co2 || 0] : []), ys = pts.map((p) => p.m[S.sweepMetric]);
    const x1 = Math.max(...xs) * 1.1 || 1, y0 = Math.min(0, ...ys), y1 = Math.max(...ys) * 1.15 || 1;
    const X = (v) => L + v / x1 * (W - L - R), Y = (v) => T + (1 - (v - y0) / (y1 - y0 || 1)) * (H - T - B);
    const add = (h) => svg.insertAdjacentHTML("beforeend", h);
    add(`<rect x="${L}" y="${T}" width="${(W - L - R) * .3}" height="${(H - T - B) * .3}" fill="var(--ok)" opacity=".1"/><text x="${L + 4}" y="${T + (H - T - B) * .3 - 4}" fill="var(--ok)" style="fill:var(--ok)">${metric[3] > 0 ? "better" : "worse"}</text>`);
    add(`<line class="axis" x1="${L}" y1="${T}" x2="${L}" y2="${H - B}"/><line class="axis" x1="${L}" y1="${H - B}" x2="${W - R}" y2="${H - B}"/>`);
    for (let k = 0; k <= 3; k++) { const v = y0 + (y1 - y0) * k / 3; add(`<text x="${L - 6}" y="${Y(v) + 3}" text-anchor="end">${fmt3(v)}</text>`); const u = x1 * k / 3; add(`<text x="${X(u)}" y="${H - 10}" text-anchor="middle">${fmt3(u)}</text>`); }
    if (S.sweepMetric === "agent_at_jet") { const lim = flexLimit("CO2", "all"), v = lim ? lim.added : 0.2; if (v <= y1) add(`<line x1="${L}" y1="${Y(v)}" x2="${W - R}" y2="${Y(v)}" stroke="var(--accent)" stroke-dasharray="5 4"/><text x="${W - R}" y="${Y(v) - 4}" text-anchor="end" style="fill:var(--accent)">context: FLEX, first CO₂ flame that died at once · ${v.toFixed(2)}${lim ? " (" + esc(lim.fuel) + ")" : ""}</text>`); }
    if (ctl) { const cm = metricsOf(ctl); add(`<circle cx="${X(cm.crew_co2 || 0)}" cy="${Y(y0)}" r="4.5" fill="var(--panel)" stroke="var(--muted)" stroke-width="1.5"/><text x="${X(cm.crew_co2 || 0) + 7}" y="${Y(y0) - 4}">ctl</text>`); }
    pts.forEach((p) => { const b = p.k === best; add(`<circle cx="${X(p.m.crew_co2)}" cy="${Y(p.m[S.sweepMetric])}" r="${b ? 6 : 4.5}" fill="${b ? "var(--accent)" : "#58b4e6"}" style="cursor:pointer"><title>${esc(describe(p.k.setup, true))}</title></circle><text x="${X(p.m.crew_co2) + 8}" y="${Y(p.m[S.sweepMetric]) + 4}" style="fill:${b ? "var(--accent)" : "var(--ink-2)"}">${esc(xyzTxt(kn(p.k).xyz))}</text>`); });
    $$("circle", svg).forEach((c, i) => { if (ctl && i === 0) return; const p = pts[ctl ? i - 1 : i]; if (p) c.onclick = () => openRun(p.k.id); });
    
  }
  // one bar per knob: the spread of the metric where only that knob changes among the sweep's runs
  function drawKnobs(done) {
    const box = $("#knobs"); box.innerHTML = "";
    const knobs = [["nozzle", "nozzle point"], ["agent", "agent"], ["flow", "flow"], ["fan", "fan"], ["fire", "fire"], ["discharge", "discharge"]];
    const pts = done.filter((k) => kn(k) && metricsOf(k)[S.sweepMetric] != null);
    const res = knobs.map(([key, label]) => { const groups = {}; for (const p of pts) { const o = { ...pageSetup(p.setup) }; o.nozzle = o.nozzle ? nozTxt(o.nozzle) : null; delete o.start_s; delete o[key]; const g = JSON.stringify(o); (groups[g] = groups[g] || []).push(metricsOf(p)[S.sweepMetric]); }
      let spread = null; for (const g of Object.values(groups)) if (g.length > 1) spread = Math.max(spread ?? 0, Math.max(...g) - Math.min(...g)); return { key, label, spread }; });
    const max = Math.max(...res.map((r) => r.spread || 0)) || 1;
    res.sort((a, b) => (b.spread ?? -1) - (a.spread ?? -1));
    for (const r of res) box.insertAdjacentHTML("beforeend", `<div class="kn">${esc(r.label)}</div>` + (r.spread == null ? `<div class="kb wait" title="this knob did not change in this sweep"></div><div class="kv">not swept</div>` : `<div class="kb" style="width:${Math.max(3, r.spread / max * 100)}%"></div><div class="kv">spread ${fmt3(r.spread)} ${esc(S.sweepRows?.metric[2] || "")}</div>`));
    box.insertAdjacentHTML("beforeend", `<div class="kf">bar = spread when only that knob changes; largest first · dashed = not swept</div>`);
  }
  $("#sw-charts").onclick = () => setSwMode("charts"); $("#sw-3d").onclick = () => setSwMode("3d");
  async function setSwMode(m) { S.swMode = m; $("#sw-charts").classList.toggle("on", m === "charts"); $("#sw-3d").classList.toggle("on", m === "3d"); $("#charts2").classList.toggle("hid", m !== "charts"); $("#charts3d").classList.toggle("hid", m !== "3d"); if (m === "3d") await drawSpotMap(); else drawScatter(); }
  async function drawSpotMap() {
    if (!S.sweepRows) return; const { rows, best, metric } = S.sweepRows;
    if (!S.map) S.map = await MirScene.create($("#map-scene"), { labels: false, onPick: (id) => { S.cmpPick = id; drawCompare(); }, onScale: () => { $("#map-msg").textContent = "click a point to compare it with the best"; } });
    const vals = {}, cands = []; for (const k of rows) { const n = kn(k), v = metricsOf(k)[S.sweepMetric]; if (!n || v == null) continue; vals[k.id] = { value: v, label: fmt3(v), run: k }; cands.push({ id: k.id, xyz: n.xyz, aim: aimOf(n), label: fmt3(v) }); }
    S.mapVals = vals; S.map.setCandidates(cands); S.map.setSelected(best ? best.id : null); S.map.refresh(); $("#map-meta").textContent = `${metric[1]} · one point per run`; drawCompare();
  }
  function drawCompare() {
    const { best, metric } = S.sweepRows || {}; const box = $("#compare"); if (!best) { box.innerHTML = ""; return; }
    const pick = S.cmpPick && S.mapVals && S.mapVals[S.cmpPick] ? S.mapVals[S.cmpPick].run : null, pt = (k) => (kn(k) ? nozTxt(kn(k)) : "no discharge");
    const side = (k, cls, title) => { const m = metricsOf(k), lr = libRun(k.library_run); return `<div class="side ${cls}"><div class="h">${esc(pt(k))} · ${title}</div><div>${esc(describe(k.setup, true))}</div>
      ${METRICS.map((mm) => `<div class="m"><span>${esc(mm[1])}</span><b>${fmt3(m[mm[0]])}</b></div>`).join("")}<div class="m"><span>Soyuz hatch</span><b>${m.soyuz_ok ? "clear ✓" : "smoke ✕"}</b></div><div class="m"><span>3D surfaces</span><b>${lr && lr.has_flow ? "available" : "not on this server yet"}</b></div></div>`; };
    box.innerHTML = `<div class="pane-f" style="border:0">${pick ? `${esc(pt(best))} best · ${esc(pt(pick))} picked · by ${esc(metric[1])}` : "the best run; click another point on the map to compare"}</div><div class="two">${side(best, "best", "best")}${pick && pick !== best ? side(pick, "", "picked") : `<div class="side"><div class="h">pick a point</div><div style="color:var(--muted)">each dot is one run of the sweep, labelled with its value</div></div>`}</div>
      <div class="pane-f">one time slider would drive both views once the 3D files are on this server</div>`;
    $("#cmp-meta").textContent = pick ? `${pt(best)} vs ${pt(pick)}` : "click a point on the left";
  }

  // ---------------------------------------------------------------- 4b-1: the recommended sweep popup
  const dlg = $("#sweep-dlg"); let sweepName = "", sweepRows = [], editing = false, dirty = false;
  async function openSweepPopup(name) {
    sweepName = name; editing = false; dirty = false; $("#sweep-edit").textContent = "✎ Edit"; $("#sweep-edit").setAttribute("aria-pressed", "false"); $("#add-row").disabled = true;
    $("#sweep-goal").innerHTML = `<span class="status"><span class="spin"></span>Thinking…</span>`; $("#sweep-rows").innerHTML = ""; $("#sweep-src").textContent = "library levels only"; $("#sweep-count").textContent = "";
    dlg.showModal();
    try { const rec = await api("POST", "/api/mir/recommend", { setup: { ...S.setup, agent: S.setup.agent || "CO2", flow: S.setup.flow || 20 }, question: lastQuestion || null });
      sweepRows = rec.rows.map((r, i) => ({ ...r, on: true })); $("#sweep-goal").innerHTML = `Goal: ${esc(rec.goal)}<small>${esc(rec.source)} · fan and fire as set unless a row says otherwise</small>`; $("#sweep-src").textContent = rec.source.split(" · ")[0]; }
    catch (e) { $("#sweep-goal").innerHTML = `<span class="error">Could not get a recommendation: ${esc(e.message)}</span>`; sweepRows = []; }
    renderSweepRows();
  }
  function renderSweepRows() {
    const t = $("#sweep-rows"); const cols = [["agent", LV.agent], ["flow", LV.flow], ["fan", [true, false]], ["fire", [20, 40]], ["discharge", ["standard", "late"]]];
    const lab = (k, v) => k === "agent" ? AG[v] || v : k === "fan" ? (v ? "on" : "off") : k === "fire" ? `${v} kW` : String(v);
    t.innerHTML = `<thead><tr><th>✓</th><th>run</th><th>nozzle point</th>${cols.map((c) => `<th>${c[0]}${c[0] === "flow" ? " L/s" : ""} ▾</th>`).join("")}<th>in library</th></tr></thead><tbody>` + sweepRows.map((r, i) => { const { run: nr, d } = nearest(r); const miss = d > 0;
      return `<tr class="${miss ? "missing" : ""}"><td><input type="checkbox" data-i="${i}" ${r.on && !miss ? "checked" : ""} ${miss ? "disabled" : ""} aria-label="run R${i + 1}"></td><td>R${i + 1}</td><td class="mono">${r.nozzle ? esc(nozTxt(r.nozzle)) : "none"}</td>${cols.map(([k, lv]) => `<td><select data-i="${i}" data-k="${k}" ${editing ? "" : "disabled"}>${lv.map((v) => `<option value="${v}"${String(r[k]) === String(v) ? " selected" : ""}>${lab(k, v)}</option>`).join("")}</select></td>`).join("")}
      <td>${miss ? `<span class="miss">✕ not in library</span> <span style="color:var(--muted)">nearest: ${nr ? esc(describe(lsetup(nr), true)) : "—"}</span>` : `<span class="ok">✓</span>`}</td></tr>`; }).join("") + "</tbody>";
    $$("select", t).forEach((s) => { s.onchange = () => { const r = sweepRows[+s.dataset.i], k = s.dataset.k; r[k] = k === "fan" ? s.value === "true" : k === "flow" || k === "fire" ? +s.value : s.value; dirty = true; renderSweepRows(); }; });
    $$("input[type=checkbox]", t).forEach((c) => { c.onchange = () => { sweepRows[+c.dataset.i].on = c.checked; countSel(); }; });
    countSel();
  }
  const selected = () => sweepRows.filter((r) => r.on && nearest(r).d === 0);
  const countSel = () => { const n = selected().length; $("#sweep-count").textContent = `${n} selected · they join the saved runs as one sweep, "${sweepName}"`; $("#sweep-run").textContent = `▶ Run selected (${n})`; $("#sweep-run").disabled = !n; };
  $("#sweep-edit").onclick = () => { editing = !editing; $("#sweep-edit").textContent = editing ? "✎ Editing" : "✎ Edit"; $("#sweep-edit").setAttribute("aria-pressed", String(editing)); $("#add-row").disabled = !editing; renderSweepRows(); };
  $("#add-row").onclick = () => { const last = sweepRows[sweepRows.length - 1] || { ...S.setup, agent: S.setup.agent || "CO2", flow: S.setup.flow || 20 }; sweepRows.push({ ...last, on: true }); dirty = true; renderSweepRows(); };
  const closeSweep = () => { if (dirty && !confirm("Discard the edited sweep?")) return; dlg.close(); };
  $("#sweep-x").onclick = closeSweep; $("#sweep-cancel").onclick = closeSweep;
  dlg.addEventListener("cancel", (e) => { if (dirty) { e.preventDefault(); closeSweep(); } });
  dlg.addEventListener("click", (e) => { if (e.target === dlg) closeSweep(); });
  $("#sweep-run").onclick = async () => { const rows = selected().map((r) => { const { on, ...s } = r; return s; }); if (!rows.length) return; $("#sweep-run").disabled = true;
    try { const res = await api("POST", "/api/mir/runs", { name: sweepName, kind: "sweep", goal: $("#sweep-goal").textContent.replace(/^Goal:\s*/, "").split("\n")[0].slice(0, 300), rows }); dirty = false; dlg.close(); $("#run-name").value = ""; syncRunButton();
      const sw = res.made.find((m) => m.kind === "sweep"); await settle(sw); }
    catch (e) { toast(e.message); $("#sweep-run").disabled = false; } };

  // ---------------------------------------------------------------- history drawer
  let histFilter = "all";
  function openHistory() { $("#hist").classList.remove("hid"); $("#hist-scrim").classList.remove("hid"); renderHistory(); }
  function closeHistory() { $("#hist").classList.add("hid"); $("#hist-scrim").classList.add("hid"); }
  $("#hist-btn").onclick = openHistory; $("#hist-x").onclick = closeHistory; $("#hist-scrim").onclick = closeHistory;
  $$("#hist-filters button").forEach((b) => { b.onclick = () => { histFilter = b.dataset.f; $$("#hist-filters button").forEach((x) => x.classList.toggle("on", x === b)); renderHistory(); }; });
  function renderHistory() {
    const items = [...(S.store.history || []).map((h) => ({ kind: "q", at: h.at * 1000, q: h.q, inv: h.inv })), ...(S.store.runs || []).filter((r) => !r.sweep).map((r) => ({ kind: "r", at: r.created * 1000, r }))]
      .filter((i) => histFilter === "all" || i.kind === histFilter).sort((a, b) => b.at - a.at);
    const box = $("#hlist"); box.innerHTML = "";
    if (!items.length) { box.innerHTML = `<div class="empty-note">Your questions and runs show here.</div>`; return; }
    const day = (t) => { const d = new Date(t), now = new Date(), diff = Math.floor((new Date(now.getFullYear(), now.getMonth(), now.getDate()) - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 864e5); return diff <= 0 ? "Today" : diff === 1 ? "Yesterday" : "Older"; };
    let last = "";
    for (const it of items) { const dd = day(it.at); if (dd !== last) { last = dd; box.insertAdjacentHTML("beforeend", `<div class="day">${dd}</div>`); }
      if (it.kind === "q") { const a = document.createElement("a"); a.className = "hitem"; a.href = "/?ask=" + encodeURIComponent(it.q) + (it.inv ? "&inv=" + encodeURIComponent(it.inv) : ""); a.innerHTML = `<span class="ic">Q</span><span class="tx">${esc(it.q)}</span>`; box.append(a); }
      else { const r = it.r, going = r.status !== "done" || S.loading[r.id]; const b = document.createElement("button"); b.type = "button"; b.className = "hitem"; b.innerHTML = `<span class="ic r">▶</span><span class="tx">${esc(r.name)} · Mir${r.kind === "run" ? " · " + esc(describe(r.setup, true)) : " · sweep"}</span>${going ? `<div class="bar"><i style="width:${Math.round((r.progress || 0) * 100)}%"></i></div>` : ""}`;
        b.onclick = () => { closeHistory(); if (going) { note(b, `${r.name} is still going`, "opens when it finishes"); return; } r.kind === "sweep" ? openSweep(r.id) : openRun(r.id); }; box.append(b); } }
  }

  // ---------------------------------------------------------------- Goal A: KPI targets, the server's check of the setup, the agent's cards
  const modeOf = (s) => (!s.nozzle ? "none" : s.hatch === "closed" ? "hatch_closed" : !s.fan ? "fan_off" : "discharge");
  const setupEdits = (s) => { const mode = modeOf(s);
    if (mode === "none") return { mode };
    return { nozzle: { xyz: s.nozzle.xyz, aim: aimOf(s.nozzle) || "+x" }, agent: s.agent || "CO2", flow_l_s: s.flow || 20, start_s: s.start_s ?? (inp("start_s") || {}).default ?? 30, mode }; };
  // the setup that goes with a chat question (rag/goal_a.py reads setup.nozzle {xyz, aim})
  const goalSetup = () => { const s = S.setup; return { nozzle: s.nozzle ? { xyz: s.nozzle.xyz, aim: aimOf(s.nozzle) || "+x" } : null, agent: s.nozzle ? s.agent : null, flow: s.nozzle ? s.flow : null, start_s: s.start_s, fan: s.fan, hatch: s.hatch, mode: modeOf(s) }; };
  // measured values always; a ✓ / ✕ only when the user's goals gave a target (the server judges, the page never does)
  const passTxt = (k, label, extra) => { if (!k) return ""; const v = k.value_pct; const judged = k.target != null && k.pass != null;
    const cls = judged ? (k.pass ? "pass" : "fail") : "na";
    return `<span class="kp ${cls}" title="${k.target ? "target " + esc(k.target) : "no target stated"}${k.meaning ? " · " + esc(k.meaning) : ""}">${esc(label)} ${v == null ? "—" : fmt3(v) + "%"}${v == null ? "" : esc(extra || "")}${judged ? (k.pass ? " ✓" : " ✕") : ""}</span>`; };
  // HRR vs baseline: heat release LEFT as a share of the no-discharge baseline (87 % = only 13 % less), not a reduction
  const kpiChips = (k) => k ? passTxt(k.hrr_vs_baseline, "HRR vs baseline", k.hrr_vs_baseline && k.hrr_vs_baseline.reduction_pct ? ` (−${fmt3(k.hrr_vs_baseline.reduction_pct)} %)` : "") + passTxt(k.crew_co2, "crew CO₂") + passTxt(k.crew_min_o2, "crew O₂ min") : "";
  const kpiOfRun = (id) => ((S.kpiTable && S.kpiTable.runs) || []).find((r) => r.id === id);
  // measured values of every library run (no targets: goals are stated in chat, and the agent passes them to the server)
  async function loadKpi() { try { S.kpiTable = await api("POST", "/api/mir/kpi", {}); } catch { S.kpiTable = null; } if (S.view.kind === "run") openRun(S.view.id); }
  // one card per proposed run: its edits, PSI reason, library status; "Apply in 3D" uses the device panel's set()
  function renderCards(el, cards) {
    let box = $(".cards", el); if (!box) { box = document.createElement("div"); box.className = "cards"; el.append(box); }
    const sw = (cards.find((c) => c.sweep) || {}).sweep;   // a one-variable sweep: only this input changes from card to card
    const swTxt = sw ? ` · sweep of ${{ agent: "agent", flow_l_s: "flow", nozzle: "nozzle position" }[sw.vary] || sw.vary}, everything else as the reference` : "";
    box.innerHTML = `<div class="ch">proposed runs${esc(swTxt)} · apply one, then name it and press Run</div>`;
    cards.forEach((c) => { const d = document.createElement("div"); d.className = "card" + (c.accepted ? "" : " refused");
      const g = c.geometry || {};
      const flags = !c.accepted ? `<span class="bad">✕ refused: ${esc(c.reason)}</span>`
        : `<span class="${c.card_library === "exists" ? "ok" : "new"}">${c.card_library === "exists" ? "✓ in the run library" : `new FDS run · about ${c.fds_minutes} min`}</span>`
          + (g.checked ? `<span class="${g.snapped_from ? "warn" : "ok"}">${g.snapped_from ? `moved from ${xyzTxt(g.snapped_from)} to ${xyzTxt(g.xyz)}` : "✓ open cabin air"}${g.wall_adjacent ? ", next to a wall" : ""}</span>` : "")
          + (c.agent_kg_per_min != null ? `<span>${fmt3(c.agent_kg_per_min)} kg/min of agent</span>` : "")
          + (c.agent_info ? (c.agent_info.psi_backed ? `<span class="ok">PSI-backed agent</span>` : `<span class="bad">no PSI data for this agent</span>`)
            + (c.agent_info.crew_toxic ? `<span class="bad">crew-toxic</span>` : "") : "");
      d.innerHTML = `<div class="cn"><b>${esc(c.name)}</b><span>${esc(c.describe || "")}</span></div><div class="cw">${esc(c.why || "")}</div><div class="cf">${flags}</div>${c.kpi ? `<div class="cf">${kpiChips(c.kpi)}</div>` : ""}
        <button type="button" class="apply" ${c.accepted ? "" : "disabled"}>Apply in 3D</button>`;
      $(".apply", d).onclick = () => applyCard(c, d); box.append(d); });
  }
  function applyCard(c, d) {
    if (S.view.kind !== "main") showMain();
    const a = { ...c.apply }; delete a.spot; delete a.mode; if (!a.nozzle) a.nozzle = null; else { a.agent = a.agent || S.setup.agent || "CO2"; a.flow = a.flow || S.setup.flow || 20; }
    set(a); $$(".card.on").forEach((x) => x.classList.remove("on")); if (d) d.classList.add("on");
    if (!$("#run-name").value.trim()) { $("#run-name").value = c.name.slice(0, 60); syncRunButton(); }
    toast(`${c.name} applied in 3D · ${c.card_library === "exists" ? "in the library" : "a new FDS run"}`);
  }

  // ---------------------------------------------------------------- chat (one conversation across Main, 4a and 4b-2)
  let lastQuestion = "";
  const context = () => { if (S.view.kind === "run") { const r = runOf(S.view.id), m = metricsOf(r); return `${r.name} · ${describe(r.setup, true)}${m.crew_co2 != null ? ` · crew CO₂ ${fmt3(m.crew_co2)}` : ""}${m.agent_at_jet != null ? ` · agent at jet ${fmt3(m.agent_at_jet)}` : ""} · ${PLOT_Y[S.plot.y][2]} on the plot`; }
    if (S.view.kind === "sweep") { const sw = runOf(S.view.id), kids = children(sw); return `${sw.name} · ${kids.filter((k) => k.status === "done").length} of ${kids.length} done · ${S.sweepRows?.best ? "best " + describe(S.sweepRows.best.setup, true) : ""}`; }
    return `setup ${describe(S.setup)}`; };
  const syncContext = () => { $("#ctx").textContent = context(); $("#chat-q").placeholder = S.view.kind === "sweep" ? "Ask about this sweep…" : S.view.kind === "run" ? "Ask about this run…" : "Ask about this setup…"; };
  const renderMd = (text) => { const mark = (h) => h.replace(/==(?=\S)([^=<>\n]{2,160}?)==/g, "<mark>$1</mark>"); const cites = (h) => h.replace(/\[(\d+(?:\s*[,–-]\s*\d+)*)\]/g, (m0, inner) => inner.split(/\s*,\s*/).flatMap((p) => { const r = p.split(/\s*[–-]\s*/).map(Number); return r.length === 2 && r[1] >= r[0] && r[1] - r[0] < 20 ? Array.from({ length: r[1] - r[0] + 1 }, (_, k) => r[0] + k) : r; }).map((n) => `<button class="cite" data-n="${n}" type="button">${n}</button>`).join(""));
    return window.marked && window.DOMPurify ? cites(mark(DOMPurify.sanitize(marked.parse(text)))) : cites(esc(text).replace(/\n/g, "<br>")); };
  function addMsg(role, html, ctx) { const m = document.createElement("div"); m.className = "msg " + (role === "user" ? "q" : "a"); m.innerHTML = role === "user" ? esc(html) + (ctx ? `<span class="ctxl">${esc(ctx)}</span>` : "") : html; $("#msgs").append(m); $("#msgs").scrollTop = 1e9; return m; }
  // New chat: empties the shared conversation only (runs and question history stay)
  if (window.AnswerViz) { const hd = $(".chat-head"); if (hd) { const h = document.createElement("span"); hd.insertBefore(h, $("#new-chat")); try { window.AnswerViz.replayControl(h); } catch (e) { console.error(e); } } }
  $("#new-chat").onclick = async () => { if (S.busy) return; if (!confirm("Start a new chat? The conversation is cleared for everyone; runs and history stay.")) return;
    try { await api("DELETE", "/api/mir/conversation"); S.store.conversation = []; lastQuestion = ""; renderConversation(); } catch (e) { toast("Could not clear the chat: " + e.message); } };
  // AnswerViz pieces of one answer (answer_viz.js): badge, path diagram, trace, pin button; one container per message
  const avBox = (el) => { let b = $(".av", el); if (!b) { b = document.createElement("div"); b.className = "av"; b.innerHTML = '<div class="av-badge-host"></div><div class="av-path-host" hidden></div><div class="av-trace-host" hidden></div><div class="av-bar av-pinbar"></div>'; const c = $(".cards", el); c ? el.insertBefore(b, c) : el.append(b); } return b; };
  const avDo = (el, fn) => { if (!window.AnswerViz) return; try { fn(window.AnswerViz, avBox(el)); } catch (e) { console.error(e); } };
  function renderConversation() { const box = $("#msgs"); box.innerHTML = ""; const conv = S.store.conversation || [];
    if (!conv.length) { box.innerHTML = `<div class="chat-empty"><b>Ask about what is on screen.</b> Each question goes out with the current setup (the chip below), and the answer cites the PSI tests. State your goals in your own words, e.g. <i>keep crew CO₂ under 2% and cut heat release by a third: where should the nozzle go?</i> The agent proposes runs as cards you can apply in 3D.</div>`; return; }
    for (const m of conv) { if (m.role === "user") addMsg("user", m.text, m.context); else { const el = addMsg("assistant", `<div class="alab">A</div>${renderMd(m.text)}`); wireCites(el, m.sources || []); if (m.cards && m.cards.length) renderCards(el, m.cards); if (m.path) avDo(el, (A, b) => A.path($(".av-path-host", b), m.path, m.cards || [])); if (m.trace && m.trace.length) avDo(el, (A, b) => A.trace($(".av-trace-host", b), m.trace)); if (m.noPsi) avDo(el, (A, b) => A.badge($(".av-badge-host", b), "No PSI evidence")); } } }
  function wireCites(el, sources) { el.addEventListener("click", (e) => { const c = e.target.closest("button.cite, .srcs button"); if (!c) return; const s = sources.find((x) => x.n === +c.dataset.n); if (s) openSource(s); }); }
  async function ask(question) {
    if (!question || S.busy) return; S.busy = true; $("#chat-send").disabled = true; $("#chat-q").value = ""; autosize(); lastQuestion = question;
    const ctx = context(); $(".chat-empty")?.remove(); addMsg("user", question, ctx);
    api("POST", "/api/mir/conversation", { role: "user", text: question, context: ctx }).catch(() => {});
    const el = addMsg("assistant", `<div class="alab">A<span class="m" data-meta>searching…</span></div><div class="status"><span class="spin"></span>Thinking…</div>`);
    const body = $(".status", el), meta = $("[data-meta]", el); let text = "", sources = [], pending = false, charts = 0, cards = [], turn = null, pathSpec = null, steps = [], noPsi = false;
    const paint = () => { pending = false; let b = $(".body", el); if (!b) { body.remove(); b = document.createElement("div"); b.className = "body"; el.insertBefore(b, $(".av", el) || $(".cards", el)); } b.innerHTML = renderMd(text); $("#msgs").scrollTop = 1e9; };
    try {
      const res = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, context: ctx, include_tests: true, goal: { goal: "A", setup: goalSetup(), history: (S.store.conversation || []).slice(-12).map((m) => ({ role: m.role, text: String(m.text || "").slice(0, 1500) })) } }) });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `HTTP ${res.status}`);
      const reader = res.body.getReader(), dec = new TextDecoder(); let buf = "";
      for (;;) { const { value, done } = await reader.read(); if (done) break; buf += dec.decode(value, { stream: true }); let i;
        while ((i = buf.indexOf("\n\n")) >= 0) { const raw = buf.slice(0, i); buf = buf.slice(i + 2); const ev = /^event: (.*)$/m.exec(raw)?.[1], data = JSON.parse(/^data: (.*)$/m.exec(raw)?.[1] ?? "null");
          if (ev === "sources" || ev === "more_sources") { sources = data; meta.textContent = `reading ${sources.length} excerpts`; }
          else if (ev === "delta") { $("[data-sb]", el)?.remove(); text += data; meta.textContent = "writing…"; if (!pending) { pending = true; requestAnimationFrame(paint); } }
          else if (ev === "chart") { if (data && data.type === "answer_path") { pathSpec = data; avDo(el, (A, b) => A.path($(".av-path-host", b), data, cards)); } else charts++; }
          else if (ev === "turn") { if (data && data.id) turn = { id: data.id, key: data.key, pinned: !!data.pinned }; }
          else if (ev === "trace") { if (data) { steps.push(data); avDo(el, (A, b) => A.trace($(".av-trace-host", b), steps)); } }
          else if (ev === "sendback") { text = ""; const bd = $(".body", el); if (bd) bd.innerHTML = ""; body.remove(); if (!$("[data-sb]", el)) { const n = document.createElement("div"); n.className = "status"; n.dataset.sb = "1"; n.textContent = "checking PSI evidence…"; el.insertBefore(n, avBox(el)); } }
          else if (ev === "no_psi") { noPsi = true; avDo(el, (A, b) => A.badge($(".av-badge-host", b), "No PSI evidence")); }
          else if (ev === "setup_runs") { cards = data; renderCards(el, cards); if (pathSpec) avDo(el, (A, b) => A.path($(".av-path-host", b), pathSpec, cards)); meta.textContent = `${cards.length} proposed run${cards.length === 1 ? "" : "s"}`; }
          else if (ev === "error") { paint(); el.insertAdjacentHTML("beforeend", `<div class="error">${esc(data)} <button class="sbtn" type="button" data-retry>Retry</button></div>`); $("[data-retry]", el).onclick = () => { el.remove(); ask(question); }; } } }
      if (text) paint();
      const cited = [...new Set([...text.matchAll(/\[(\d+)/g)].map((m) => +m[1]))].filter((n) => sources.some((s) => s.n === n));
      const accs = [...new Set(sources.filter((s) => cited.includes(s.n)).flatMap((s) => s.accessions || []))];
      const chips = cited.slice(0, 8).map((n) => { const s = sources.find((x) => x.n === n); return `<button type="button" data-n="${n}" title="${esc(s.title)}">[${n}] ${esc((s.acronyms || [])[0] || (s.accessions || [])[0] || "source")}</button>`; }).join("");
      const labs = accs.map((a) => `<a class="chip" href="/lab?d=${encodeURIComponent(a.toLowerCase())}" data-back>${esc(a)} in Lab</a>`).join("");
      el.insertAdjacentHTML("beforeend", `<div class="srcs">${chips}${labs}</div><a class="explore" href="/explore" data-back>▸ Explore Data</a>`);
      if (turn && text) avDo(el, (A, b) => A.pinButton($(".av-pinbar", b), turn));
      meta.textContent = `${cited.length}/${sources.length} sources cited${charts ? ` · ${charts} chart${charts > 1 ? "s" : ""} (open the Ask page to see them)` : ""}`;
      wireCites(el, sources);
      if (cards.length) el.append($(".cards", el));   // cards after the sources row
      api("POST", "/api/mir/conversation", { role: "assistant", text: text || "(proposed runs)", context: ctx, cards }).catch(() => {});
      S.store.conversation = [...(S.store.conversation || []), { role: "user", text: question, context: ctx }, { role: "assistant", text, context: ctx, sources, cards, path: pathSpec, trace: steps, noPsi }];
    } catch (e) { body.remove(); el.insertAdjacentHTML("beforeend", `<div class="error">Request failed: ${esc(e.message)} <button class="sbtn" type="button" data-retry>Retry</button></div>`); $("[data-retry]", el).onclick = () => { el.remove(); ask(question); }; }
    finally { S.busy = false; $("#chat-send").disabled = false; $("#chat-q").focus(); }
  }
  const ta = $("#chat-q"); const autosize = () => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 140) + "px"; };
  ta.addEventListener("input", autosize); ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(ta.value.trim()); } });
  $("#chat-form").onsubmit = (e) => { e.preventDefault(); ask(ta.value.trim()); };
  // sources: the page image and the text Claude read, as on the Ask page
  function openSource(s) { const d = $("#src-dlg"); $("#src-title").textContent = `[${s.n}] ${s.title}`; $("#src-sub").textContent = `${(s.acronyms || []).join(", ")}${s.page ? " · p." + s.page : ""}`; const body = $("#src-body"); body.innerHTML = "";
    const table = s.doc_type === "data_table" || s.doc_type === "test_table";
    if (s.path && table) { const [, acc, file] = s.path.match(/psi_tables\/([^/]+)\/(.+)$/) || []; $("#src-open").href = `/psi-table/${encodeURIComponent(acc)}/${encodeURIComponent(file)}`; body.innerHTML = `<pre>${esc(s.text)}</pre>`; }
    else if (s.path) { $("#src-open").href = "/pdf/" + s.path.split("/").map(encodeURIComponent).join("/") + `#page=${s.page}`; const img = new Image(); img.alt = `Page ${s.page}`; img.src = `/api/page.png?path=${encodeURIComponent(s.path)}&page=${s.page}`; body.append(img); body.insertAdjacentHTML("beforeend", `<details><summary>Extracted text sent to Claude</summary><pre>${esc(s.text)}</pre></details>`); }
    else { $("#src-open").removeAttribute("href"); body.innerHTML = `<pre>${esc(s.text)}</pre>`; }
    d.showModal(); }
  $("#src-x").onclick = () => $("#src-dlg").close(); $("#src-dlg").addEventListener("click", (e) => { if (e.target === $("#src-dlg")) $("#src-dlg").close(); });
  // leaving for the Lab / Explore: the rail's "Back to your question" brings you back here
  const setBack = () => { try { localStorage.setItem("ww-last-q", JSON.stringify({ q: S.view.kind === "main" ? "Mir simulation · " + describe(S.setup, true) : (runOf(S.view.id) || {}).name + " · Mir simulation", href: location.pathname + location.search, at: Date.now() })); } catch {} };
  document.addEventListener("click", (e) => { if (e.target.closest("[data-back]")) setBack(); });

  // ---------------------------------------------------------------- init
  async function init() {
    try { [S.lib, S.store, S.inputs] = await Promise.all([api("GET", "/api/mir/library"), api("GET", "/api/mir/store"), api("GET", "/api/mir/inputs").catch(() => null)]);
      if (S.inputs && S.setup.start_s == null) S.setup.start_s = (inp("start_s") || {}).default ?? 30; }
    catch (e) { $("#dev").innerHTML = `<div class="empty-note">Could not load the run library: ${esc(e.message)}</div>`; return; }
    try { S.legacy = (await MirScene.load()).nozzles || {}; } catch { S.legacy = {}; }
    renderDevices(); syncRunButton(); renderRuns(); renderRail(); renderConversation(); syncContext(); renderSeriesMenu(); loadKpi(); pollJobs();
    try {
      S.scene = await MirScene.create($("#scene"), {});
      $("#scene-loading").remove(); syncScene(); syncLibDots();
      $("#cut3d").onclick = () => { S.scene.setCut(!S.scene.getCut()); $("#cut3d").textContent = `Cutaway: ${S.scene.getCut() ? "on" : "off"}`; }; $("#home3d").onclick = () => S.scene.home();
    } catch (e) { $("#scene-loading").textContent = `No 3D view (${e.message}). The device panel still shows the nozzle point.`; }
    const q = new URLSearchParams(location.search), runId = q.get("run"), first = q.get("q");
    if (runId && runOf(runId)) { const r = runOf(runId); r.kind === "sweep" ? openSweep(runId) : openRun(runId); } else showMain();
    if (first) { history.replaceState(null, "", location.pathname + (runId ? `?run=${runId}` : "")); ask(first); }
    window.addEventListener("resize", () => { drawPlot(); drawScatter(); drawSweepFlex(); });
  }
  init();
})();
