// Sim + Dashboard (/mir/dashboard?f&s&sel&d): the sweep's runs ranked best first, each beside the PSI tests that back it
// (model next to measurement), inside the sim frame (sim_shell.js: top bar, run column, Q&A). No f, or an unreadable f,
// shows the default sweep: none + P1-P7 at the fixed settings. d=psi-69|psi-26|saffire shows only that evidence.
// Evidence comes from the static Lab files (/graph/data/psi-69|psi-26|saffire.json), so no database is needed.
// Tests: rag/test_mir_dashboard.py (loads this file in node through module.exports).
(function () {
  "use strict";

  // ---------------------------------------------------------------- evidence (agent_notes/sim-app/research/psi-evidence.md)
  // FLEX (PSI-69): the lowest-O2 tests at 1 atm per agent, heptane and methanol (Lab ids).
  const FLEX = {
    CO2: ["C04H101_20110817", "C04H201_20110817", "C07M101_20110112", "C07M201_20110112"],
    N2: ["179F001_20100330", "207F001_20100330", "207F002_20100330", "304F002_20100419", "304R001_20100419",
      "304R002_20100419", "305F002_20100419", "305F003_20100419", "N06M101_20110909", "N06M201_20110909", "N06M202_20110909"],
    He: ["H05H103_20111005", "H08M101_20111011"],
  };
  const JET_POSITIONS = ["P2", "P3", "P4", "P5"];   // nozzle spots that blow a jet at the flame (BASS GN2 jet analog)
  const SAFFIRE_FAN = ["I-S1", "III-S2", "II-2-8", "II-2-9"];        // burns ended by the fan stop
  const SAFFIRE_FLOW = ["II-2-5", "II-2-6", "I-S1", "III-S1"];       // SIBAL concurrent at 20 vs 25 cm/s
  const TOWER = { flex: "/tower/PSI-69" };                            // the only study here with a Tower page
  const LAB = { flex: "/lab?d=psi-69", bass: "/lab?d=psi-26", saffire: "/lab?d=saffire" };
  // Outcome badge (desk decision D3): the peak CO2 agent at the flame (flame_base probe, during the discharge).
  const OUTCOME = { reached: "Agent reached flame", partial: "Partial", missed: "Missed" };
  const AGENT_REACHED = 0.20, AGENT_PARTIAL = 0.05;   // FLEX CO2 level; 5-20 % is partial
  const DATASETS = { "psi-69": "flex", "psi-26": "bass", "saffire": "saffire" };
  const FILTERS = [["", "All"], ["psi-69", "FLEX PSI-69"], ["psi-26", "BASS PSI-26"], ["saffire", "Saffire PSI-98–100"]];
  // the default sweep: every spot plus the control, at the fixed settings (SimState.FIXED)
  const FIXED = { atmosphere: "cabin", fan_on: true, hrr_kw: 20, ext_agent: "CO2", ext_flow_l_s: 20, discharge_start_s: 60 };
  const POSITIONS = ["none", "P1", "P2", "P3", "P4", "P5", "P6", "P7"];

  const num = (v) => typeof v === "number" && isFinite(v);
  const labHref = (base, id) => base + "#" + encodeURIComponent(id);
  const towerFor = (psi) => (psi === "PSI-69" ? TOWER.flex : null);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const pct = (v, d) => (num(v) ? (v * 100).toFixed(d == null ? 1 : d) + " %" : "–");
  const AGENT_SUB = { CO2: "CO&#8322;", N2: "N&#8322;", He: "He" };

  function defaultFactors() {
    const fx = (typeof SimState !== "undefined" && SimState.FIXED) || FIXED, out = { ext_position: POSITIONS.slice() };
    for (const k of Object.keys(FIXED)) out[k] = [k in fx ? fx[k] : FIXED[k]];
    return out;
  }

  // metrics.outcome from the library, else derived from the agent at the flame; null (no badge) when the metric is missing.
  function outcomeOf(row) {
    const m = row.metrics || {};
    if (m.outcome in OUTCOME) return m.outcome;
    if (!(row.params && row.params.ext) || !num(m.flame_base_max_agent)) return null;
    return m.flame_base_max_agent >= AGENT_REACHED ? "reached" : m.flame_base_max_agent >= AGENT_PARTIAL ? "partial" : "missed";
  }

  // Runs with an extinguisher, best first: the agent at the flame, then the least crew CO2 (a run without the agent
  // metric follows). Runs not done follow; the control (no extinguisher) is pinned last.
  function rankRuns(rows) {
    const ext = (r) => !!(r.params && r.params.ext);
    const tier = (r) => (!ext(r) ? 2 : r.status === "done" ? 0 : 1);
    const m = (r, k, d) => { const v = (r.metrics || {})[k]; return num(v) ? v : d; };
    return (rows || []).slice().sort((a, b) => tier(a) - tier(b) || (tier(a) ? 0 :
      m(b, "flame_base_max_agent", -1) - m(a, "flame_base_max_agent", -1) || m(a, "crew_co2_excess", 9) - m(b, "crew_co2_excess", 9)));
  }

  // every run shows FLEX and Saffire; BASS (a GN2 jet at the flame) only for jet-style nozzle spots
  const positionOf = (row) => ((row.params || {}).ext || {}).position;
  const wantsBass = (row) => JET_POSITIONS.includes(positionOf(row));

  function byId(data) { const m = {}; for (const t of (data && data.tests) || []) m[t.id] = t; return m; }

  function flexTests(agent, data) {
    const m = byId(data);
    return (FLEX[agent] || []).filter((id) => m[id]).map((id) => {
      const t = m[id];
      const a = agent === "CO2" ? t.co2 : agent === "He" ? t.he : null;
      return { id, fuel: t.fuel, o2: t.o2, agent: a, href: labHref(LAB.flex, id) };
    });
  }
  // The FLEX limit for an agent: its value in the lowest-O2 test (null when the study gives none, e.g. N2 balance)
  function flexLimit(agent, data) {
    const t = flexTests(agent, data).filter((x) => num(x.o2) && num(x.agent)).sort((a, b) => a.o2 - b.o2)[0];
    return t ? t.agent : null;
  }
  // per fuel: the lowest-O2 test with an agent value, [{fuel, agent, o2, id, href}] (heptane, methanol)
  function flexLimits(agent, data) {
    const best = {};
    for (const t of flexTests(agent, data)) {
      if (!num(t.o2) || !num(t.agent)) continue;
      if (!best[t.fuel] || t.o2 < best[t.fuel].o2) best[t.fuel] = t;
    }
    return Object.keys(best).sort().map((k) => best[k]);
  }

  function bassResult(text) {
    const s = String(text || "").toLowerCase();
    if (s.startsWith("extinguished")) return "out";
    if (s.startsWith("partial")) return "partial";
    return "not";
  }
  function bassJetTests(data) {
    return ((data && data.tests) || []).filter((t) => t.n2).map((t) => ({
      id: t.id, fuel: t.fuel, air: t.air, o2: t.o2, n2: t.n2, result: bassResult(t.n2), href: labHref(LAB.bass, t.id),
    }));
  }

  function saffireTests(data) {
    const m = byId(data), ids = [];
    for (const id of SAFFIRE_FAN.concat(SAFFIRE_FLOW)) if (m[id] && !ids.includes(id)) ids.push(id);
    return ids.map((id) => {
      const t = m[id];
      return { id, mission: t.mission, dir: t.dir, fuel: t.fuel, air: t.air, spread: t.spread, end: t.endDetail,
        fan: SAFFIRE_FAN.includes(id), href: labHref(LAB.saffire, id) };
    });
  }

  // DoE link carrying the sweep (f), the setup and question (s) and the selection (sel); sel overrides the selection
  function doeHref(search, sel) {
    const inp = new URLSearchParams(search || ""), out = new URLSearchParams();
    for (const k of ["f", "s"]) if (inp.get(k)) out.set(k, inp.get(k));
    if (sel || inp.get("sel")) out.set("sel", sel || inp.get("sel"));
    const q = out.toString();
    return "/mir/doe" + (q ? "?" + q : "");
  }

  // ---------------------------------------------------------------- run rows (pure: data in, HTML out)
  const psiChip = (text, href) => `<a class="psi" href="${esc(href)}">${text}</a>`;
  const posText = (row) => { const l = String(row.label || ""); return l ? l.split(" · ")[0] : positionOf(row) || row.id; };

  // FLEX: the run's agent at the flame as a bar, the FLEX limit of each fuel as a dashed line (scale = scaleMax %)
  function flexCell(row, flex, scaleMax) {
    const e = (row.params || {}).ext || {}, agent = e.agent || "CO2", sub = AGENT_SUB[agent] || esc(agent);
    const head = `<div class="db-evh">${psiChip("PSI-69", TOWER.flex)}<span>FLEX &middot; ${sub} limit vs the run at the flame</span></div>`;
    if (!flex) return head + `<div class="db-none">FLEX data not available</div>`;
    const lims = flexLimits(agent, flex), at = (row.metrics || {}).flame_base_max_agent;
    if (!lims.length) {
      const t = flexTests(agent, flex).sort((a, b) => (a.o2 || 99) - (b.o2 || 99))[0];
      return head + `<div class="db-none">${sub} only dilutes here, no agent limit${t ? ` &middot; <a href="${esc(t.href)}">${esc(t.id)}</a>` : ""}</div>`;
    }
    const x = (v) => Math.max(0, Math.min(100, (v / scaleMax) * 100)).toFixed(1);
    let svg = `<svg class="db-gauge" viewBox="0 0 100 18" preserveAspectRatio="none" aria-hidden="true"><rect x="0" y="7" width="100" height="5" class="trk"/>`;
    if (num(at)) svg += `<rect x="0" y="5" width="${x(at * 100)}" height="9" class="bar"/>`;
    for (const l of lims) svg += `<line x1="${x(l.agent)}" x2="${x(l.agent)}" y1="1" y2="17" class="lim"/>`;
    svg += `</svg>`;
    const legend = lims.map((l) => `<a class="lim" href="${esc(l.href)}" title="${esc(l.id)} &middot; O&#8322; ${l.o2} %">${esc(l.fuel)} ${l.agent} %</a>`).join("");
    return head + `<div class="db-gwrap">${svg}<span class="atval">${num(at) ? pct(at) : "–"}</span></div><div class="db-lims">${legend}</div>`;
  }

  function bassCell(row, bass, d) {
    const head = `<div class="db-evh">${psiChip("PSI-26", LAB.bass)}<span>BASS &middot; N&#8322; jet</span></div>`;
    if (!wantsBass(row)) return d === "psi-26" ? head + `<div class="db-none">not a jet-style spot</div>` : "";
    if (!bass) return head + `<div class="db-none">BASS data not available</div>`;
    const tests = bassJetTests(bass), c = (k) => tests.filter((t) => t.result === k).length;
    let h = head + `<div class="db-count"><b class="out">${c("out")} put out</b> &middot; <b class="partial">${c("partial")} partly</b> &middot; ${c("not")} not, of ${tests.length}</div><div class="db-chips sq">`;
    for (const t of tests) {
      const tip = `${t.id} · ${t.n2} · ${t.fuel || ""} · air ${num(t.air) ? t.air + " cm/s" : "–"}`;
      h += `<a class="${t.result === "not" ? "" : t.result}" href="${esc(t.href)}" title="${esc(tip)}" aria-label="${esc(t.id)}"></a>`;
    }
    return h + `</div>`;
  }

  function saffireCell(row, saffire) {
    const fanOn = (row.params || {}).fan_on !== false;
    const head = `<div class="db-evh">${psiChip("PSI-98–100", LAB.saffire)}<span>Saffire &middot; fan ${fanOn ? "on" : "off"} &middot; <b class="fanl">blue</b> fan stop</span></div>`;
    if (!saffire) return head + `<div class="db-none">Saffire data not available</div>`;
    let h = head + `<div class="db-chips">`;
    for (const t of saffireTests(saffire)) {
      const tip = `${t.fan ? "ended by the fan stop · " : ""}${t.mission} · ${t.dir} · ${num(t.air) ? t.air + " cm/s" : "–"} · ${t.fuel} · ${num(t.spread) ? "spread " + t.spread + " mm/s · " : ""}${t.end || ""}`;
      h += `<a class="${t.fan ? "fan" : ""}" href="${esc(t.href)}" title="${esc(tip)}">${esc(t.id)}</a>`;
    }
    return h + `</div>`;
  }

  function evidenceHtml(row, ev, d) {
    const one = DATASETS[d] || null, want = (k) => !one || one === k;
    return (want("flex") ? `<div class="db-ev flex">${flexCell(row, ev.flex, ev.scaleMax || 40)}</div>` : "") +
      (want("bass") ? (wantsBass(row) || one === "bass" ? `<div class="db-ev bass">${bassCell(row, ev.bass, d)}</div>` : "") : "") +
      (want("saffire") ? `<div class="db-ev saffire">${saffireCell(row, ev.saffire)}</div>` : "");
  }

  function numsHtml(row) {
    const m = row.metrics || {}, vis = m.soyuz_hatch_min_vis_m;
    const tile = (k, v) => `<div><span>${k}</span><b>${v}</b></div>`;
    return tile("agent at jet", pct(m.flame_base_max_agent)) + tile("knock-down", pct(m.knockdown_pct, 0)) +
      tile("crew CO&#8322;", num(m.crew_co2_excess) ? (m.crew_co2_excess < 0 ? "" : "+") + pct(m.crew_co2_excess) : "–") +
      tile("Soyuz", num(vis) ? (vis >= 3 ? `<i class="ok">&#10003;</i>` : `<i class="no">&#10007;</i>`) : "–");
  }

  // ev = {flex, bass, saffire} (each the Lab file or null); d = "psi-69" | "psi-26" | "saffire" for one evidence kind, else all;
  // sel = run id to highlight; combos = [{ext_position}] of combinations with no run yet
  function rowsHtml(rows, ev, d, sel, combos) {
    const ranked = rankRuns(rows);
    const lims = [].concat(...["CO2", "He"].map((a) => flexLimits(a, ev.flex)));
    const top = Math.max(40, ...ranked.map((r) => ((r.metrics || {}).flame_base_max_agent || 0) * 100), ...lims.map((l) => l.agent));
    const evx = Object.assign({}, ev, { scaleMax: Math.ceil(top / 10) * 10 });
    let n = 0, h = "";
    for (const r of ranked) {
      const isExt = !!(r.params && r.params.ext), done = r.status === "done", o = outcomeOf(r);
      const rk = isExt && done ? ++n : "";
      if (!done) { h += `<article class="db-run miss" id="run-${esc(r.id)}"><div class="db-main"><div class="db-h"><span class="rk"></span><b>${esc(posText(r))}</b><span class="db-none">not simulated yet</span></div></div></article>`; continue; }
      h += `<article class="db-run${isExt ? "" : " ctl"}${r.id === sel ? " sel" : ""}" id="run-${esc(r.id)}"><div class="db-main"><div class="db-h"><span class="rk">${rk}</span><b>${isExt ? esc(posText(r)) : "none (control)"}</b>` +
        (!isExt ? `<span class="mir-badge none">No discharge</span>` : o in OUTCOME ? `<span class="mir-badge ${o}">${OUTCOME[o]}</span>` : "") + `</div><div class="db-nums">${numsHtml(r)}</div></div>` +
        (isExt ? `<div class="db-evs">${evidenceHtml(r, evx, d)}</div>` : `<div class="db-evs"><div class="db-none">reference run, no extinguisher</div></div>`) + `</article>`;
    }
    for (const c of combos || []) h += `<article class="db-run miss"><div class="db-main"><div class="db-h"><span class="rk"></span><b>${esc(c.ext_position == null ? "none" : c.ext_position)}</b><span class="db-none">not simulated yet</span></div></div></article>`;
    return h;
  }

  const API = { FLEX, JET_POSITIONS, SAFFIRE_FAN, TOWER, LAB, FILTERS, defaultFactors, rankRuns, wantsBass, flexTests, flexLimit, flexLimits,
    bassJetTests, saffireTests, doeHref, towerFor, outcomeOf, rowsHtml };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof document === "undefined") return;
  window.MirDashboard = API;                                   // DoE reads flexLimit from here
  if (document.body.dataset.page !== "dashboard") return;      // loaded by DoE as a helper: no page to draw

  // ---------------------------------------------------------------- page
  const params = new URLSearchParams(location.search);
  let dset = (params.get("d") || "").toLowerCase();
  if (!(dset in DATASETS)) dset = "";
  let mock = false, fparam = null, sweepEntry = null, runs = [], combos = [], ev = {}, selected = params.get("sel");

  const sh = SimShell.mount(document.body, {
    onRun: () => runCurrent(),
    getContextLabel: () => (sweepEntry ? `SWEEP${sweepEntry.n} · ${sweepEntry.runs} runs` : "Sweep"),
    exploreHref: () => "/mir/dashboard" + (fparam ? "?f=" + fparam + "&s=" + SimState.url("/mir/x").split("?s=")[1] : ""),
    getSettings: () => {
      const s = SimState.get(), ext = s.devices.ext;
      return { env: "mir", ext: ext ? { position: ext.position, agent: ext.agent, flow_l_s: ext.flow_l_s } : null, fan_on: s.devices.fan_on, hrr_kw: SimState.FIXED.hrr_kw };
    },
  });
  sh.setView("sweep");
  sh.renderSaved({ main: false, run: null, sweep: null });
  sh.centre.innerHTML = `<div class="db-headrow"><span class="title" id="db-title">Sim + PSI tests</span><span class="db-filter" id="db-filter" role="group" aria-label="Evidence"></span></div>
    <div id="db-msg"></div><div class="db-runs" id="db-runs"></div>`;
  const $ = (id) => document.getElementById(id);

  // top bar: the back link to the sweep goes after the environment chip
  const back = document.createElement("a");
  back.className = "sweep"; back.id = "db-back"; back.hidden = true; back.href = "/mir/doe";
  const env = sh.root.querySelector(".sim-top .env");
  if (env) env.after(back);

  async function runCurrent() {   // Run on the current setup: the cached run opens on Main, else the status line says so
    sh.runBtn.disabled = true;
    try {
      const s = SimState.get(), r = await SimLibrary.lookup(s);
      if (r.status === "done" && r.run) {
        SimState.remember(r.run, s.devices);
        location.href = SimState.url("/mir/main", Object.assign(s, { run: r.run.id }));
      } else sh.setStatus((s.devices.ext ? s.devices.ext.position : "No extinguisher") + " not simulated yet", "warn");
    } catch (e) { sh.setStatus(e.message, "warn"); } finally { sh.runBtn.disabled = false; }
  }

  function draw() {
    $("db-runs").innerHTML = rowsHtml(runs, ev, dset, selected, combos);
    $("db-filter").innerHTML = FILTERS.map(([k, label]) => `<button type="button" data-d="${k}" aria-pressed="${k === dset}">${esc(label)}</button>`).join("");
    const el = selected && $("run-" + selected);
    if (el && el.scrollIntoView) el.scrollIntoView({ block: "nearest" });
  }
  $("db-filter").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-d]");
    if (!b) return;
    dset = b.dataset.d; draw();
    try { const u = new URL(location.href); if (dset) u.searchParams.set("d", dset); else u.searchParams.delete("d"); history.replaceState(null, "", u.pathname + u.search); } catch (err) { /* ignore */ }
  });

  function renderHead() {
    back.hidden = !fparam;
    if (!fparam) return;
    back.href = doeHref("?f=" + fparam + "&s=" + SimState.url("/mir/x").split("?s=")[1] + (selected ? "&sel=" + encodeURIComponent(selected) : ""));
    back.textContent = "↩ " + (sweepEntry ? "SWEEP" + sweepEntry.n : "Sweep");
    $("db-title").textContent = (sweepEntry ? "SWEEP" + sweepEntry.n + " · " : "") + runs.filter((r) => r.params && r.params.ext).length + " spots, best first";
  }
  async function getJSON(url) {
    try { const r = await fetch(url); return r.ok ? await r.json() : null; } catch (e) { return null; }
  }
  async function sweep(f) {
    try {
      const r = await fetch("/api/sim/sweep", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ factors: f }) });
      return r.ok ? { data: await r.json(), mock: r.headers.get("X-Sim-Mock") === "1" } : null;
    } catch (e) { return null; }
  }

  async function load() {
    const evP = Promise.all(["psi-69", "psi-26", "saffire"].map((k) => getJSON("/graph/data/" + k + ".json")));
    let f = SimState.decodeFactors(params.get("f")), res = f ? await sweep(f) : null;
    if (!res) { f = defaultFactors(); res = await sweep(f); }   // no link, an unreadable link or one the library cannot answer
    if (!res) { $("db-msg").innerHTML = `<div class="mir-note warn"><b>The run library is not available</b></div>`; return; }
    try { const lib = await getJSON("/api/sim/library"); mock = res.mock || !!(lib && lib.mock); } catch (e) { mock = res.mock; }
    sh.setMock(mock);
    fparam = SimState.encodeFactors(f);
    runs = res.data.rows || [];
    combos = (res.data.missing || []).map((c) => ({ ext_position: c && c.ext_position }));
    sweepEntry = SimState.rememberSweep(fparam, runs.length + (res.data.missing_count || combos.length));
    sh.renderSaved({ main: false, run: null, sweep: fparam });
    sh.refreshContext();
    const [flex, bass, saffire] = await evP;
    ev = { flex, bass, saffire };
    renderHead();
    if (!runs.length) { $("db-msg").innerHTML = `<div class="mir-note warn">No runs</div>`; return; }
    draw();
  }
  load();
})();
