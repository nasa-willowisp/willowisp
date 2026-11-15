// Dashboard, the PSI side of the sweep (/mir/dashboard?f&s&sel&d): one block per dataset, FLEX (PSI-69) with the
// sweep's best runs as "model" rows on top, BASS (PSI-26) once, Saffire once. d=psi-69|psi-26|saffire shows only that
// block (a Backed-by chip on DoE); no d shows all three (Explore data). Evidence comes from the static Lab files (/graph/data/psi-69|psi-26|saffire.json), so no database is needed.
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
  const OUTCOME = { out: "Put out", relit: "Knocked down, re-lit", reduced: "Reduced", none: "No effect" };
  const OUTCOME_RANK = { out: 0, relit: 1, reduced: 2, none: 3 };

  const num = (v) => typeof v === "number" && isFinite(v);
  const labHref = (base, id) => base + "#" + encodeURIComponent(id);
  const towerFor = (psi) => (psi === "PSI-69" ? TOWER.flex : null);

  function outcomeOf(row) {
    const m = row.metrics || {};
    if (m.outcome !== undefined) return m.outcome;
    if (m.t_out_after_discharge_s != null) return m.reignited_s != null ? "relit" : "out";
    return null;
  }

  // done runs with an extinguisher, best outcome first, then most knock-down
  function bestRuns(rows, n) {
    const rank = (r) => { const o = outcomeOf(r); return o in OUTCOME_RANK ? OUTCOME_RANK[o] : 9; };
    const knock = (r) => { const k = (r.metrics || {}).knockdown_pct; return num(k) ? k : -1; };
    return (rows || []).filter((r) => r.status === "done" && r.params && r.params.ext)
      .sort((a, b) => rank(a) - rank(b) || knock(b) - knock(a))
      .slice(0, n == null ? 3 : n);
  }

  // every run shows FLEX and Saffire; BASS (a GN2 jet at the flame) only for jet-style nozzle spots
  const wantsBass = (row) => JET_POSITIONS.includes(((row.params || {}).ext || {}).position);

  function byId(data) { const m = {}; for (const t of (data && data.tests) || []) m[t.id] = t; return m; }

  function flexTests(agent, data) {
    const m = byId(data);
    return (FLEX[agent] || []).filter((id) => m[id]).map((id) => {
      const t = m[id];
      const a = agent === "CO2" ? t.co2 : agent === "He" ? t.he : null;
      return { id, fuel: t.fuel, o2: t.o2, agent: a, href: labHref(LAB.flex, id) };
    });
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

  // The FLEX limit for an agent: its value in the lowest-O2 test (null when the study gives none, e.g. N2 balance)
  function flexLimit(agent, data) {
    const t = flexTests(agent, data).filter((x) => num(x.o2) && num(x.agent)).sort((a, b) => a.o2 - b.o2)[0];
    return t ? t.agent : null;
  }

  const DATASETS = { "psi-69": "flex", "psi-26": "bass", "saffire": "saffire" };

  // ---------------------------------------------------------------- run cards (pure: string in, HTML out)
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const pct = (v, d) => (num(v) ? (v * 100).toFixed(d == null ? 1 : d) + " %" : "–");
  const AGENT_SUB = { CO2: "CO&#8322;", N2: "N&#8322;", He: "He" };
  let library = {};

  // FLEX: the sweep's best runs as "model" rows, then the lowest-O2 tests per agent
  function flexBlock(best, flex) {
    const agent = best.length ? best[0].params.ext.agent : "CO2", sub = AGENT_SUB[agent] || esc(agent);
    const tests = flex ? flexTests(agent, flex) : [];
    let h = `<section class="panel db-block"><div class="panel-h"><a class="psi" href="${TOWER.flex}">PSI-69</a><h2>FLEX</h2><span class="sub">${sub} at the flame</span></div><div class="panel-b">`;
    h += `<div class="mir-table-wrap"><table class="mir-table"><thead><tr><th>Test</th><th>Fuel</th><th>O&#8322;</th><th>${sub}</th></tr></thead><tbody>`;
    for (const r of best) {
      const m = r.metrics || {};
      h += `<tr class="run"><td>${esc(r.params.ext.position)} (model)</td><td>model</td><td class="num">${pct(m.flame_base_min_o2)}</td><td class="num">${pct(m.flame_base_max_agent)}</td></tr>`;
    }
    for (const t of tests) {
      h += `<tr><td><a href="${esc(t.href)}">${esc(t.id)}</a></td><td>${esc(t.fuel)}</td><td class="num">${num(t.o2) ? t.o2 + " %" : "–"}</td>` +
        `<td class="num">${num(t.agent) ? t.agent + " %" : agent === "N2" ? "balance" : "–"}</td></tr>`;
    }
    if (!tests.length) h += `<tr><td colspan="4">${flex ? "–" : "FLEX data not available"}</td></tr>`;
    return h + `</tbody></table></div></div></section>`;
  }

  function bassBlock(bass) {
    let h = `<section class="panel db-block"><div class="panel-h"><a class="psi" href="${LAB.bass}">PSI-26</a><h2>BASS</h2><span class="sub">N&#8322; jet</span></div><div class="panel-b">`;
    if (!bass) return h + `<div class="db-count">BASS data not available</div></div></section>`;
    const tests = bassJetTests(bass), c = (k) => tests.filter((t) => t.result === k).length;
    h += `<div class="db-count"><b class="out">${c("out")} put out</b> · <b class="partial">${c("partial")} partly</b> · <b>${c("not")} not</b> of ${tests.length}</div><div class="db-chips">`;
    for (const t of tests) {
      const tip = `${t.n2} · ${t.fuel || ""} · air ${num(t.air) ? t.air + " cm/s" : "–"} · O2 ${num(t.o2) ? t.o2 + " %" : "–"}`;
      h += `<a class="${t.result === "not" ? "" : t.result}" href="${esc(t.href)}" title="${esc(tip)}">${esc(t.id.replace(/^\d{4}_/, ""))}</a>`;
    }
    return h + `</div></div></section>`;
  }

  function saffireBlock(fanOn, saffire) {
    let h = `<section class="panel db-block"><div class="panel-h"><a class="psi" href="${LAB.saffire}">PSI-98/99/100</a><h2>Saffire</h2><span class="sub">fan ${fanOn ? "on" : "off"} in these runs</span></div><div class="panel-b">`;
    if (!saffire) return h + `<div class="db-count">Saffire data not available</div></div></section>`;
    const tests = saffireTests(saffire);
    h += `<div class="db-count"><b class="fan">${tests.filter((t) => t.fan).length} ended by the fan stop</b></div><div class="db-chips">`;
    for (const t of tests) {
      const tip = `${t.mission} · ${t.dir} · ${t.fuel} · ${num(t.air) ? t.air + " cm/s" : "–"}${num(t.spread) ? " · spread " + t.spread + " mm/s" : ""} · ${t.end || ""}`;
      h += `<a class="${t.fan ? "fan" : ""}" href="${esc(t.href)}" title="${esc(tip)}">${esc(t.id)} · ${num(t.air) ? t.air + " cm/s" : "–"}</a>`;
    }
    return h + `</div></div></section>`;
  }

  // The page body: best = the sweep's best runs, ev = {flex, bass, saffire} (each the Lab file or null),
  // d = "psi-69" | "psi-26" | "saffire" for one block, anything else for all three
  function blocksHtml(best, ev, d) {
    const one = DATASETS[d] || null, want = (k) => !one || one === k;
    const fanOn = !best.length || best.every((r) => r.params.fan_on !== false);
    return (want("flex") ? flexBlock(best, ev.flex) : "") + (want("bass") ? bassBlock(ev.bass) : "") +
      (want("saffire") ? saffireBlock(fanOn, ev.saffire) : "");
  }

  const API = { FLEX, JET_POSITIONS, SAFFIRE_FAN, TOWER, LAB, bestRuns, wantsBass, flexTests, bassJetTests,
    saffireTests, doeHref, flexLimit, towerFor, outcomeOf, blocksHtml };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof document === "undefined") return;
  window.MirDashboard = API;                          // DoE reads flexLimit from here
  if (!document.getElementById("db-runs")) return;    // loaded by DoE as a helper: no page to draw

  // ---------------------------------------------------------------- page
  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const dset = (params.get("d") || "").toLowerCase();
  let mock = false;

  function decodeFactors(s) {
    if (!s) return null;
    try {
      let b = s.replace(/-/g, "+").replace(/_/g, "/");
      while (b.length % 4) b += "=";
      const f = JSON.parse(decodeURIComponent(escape(atob(b))));
      if (!f || typeof f !== "object" || Array.isArray(f) || !Object.keys(f).length) return null;
      for (const k of Object.keys(f)) if (!Array.isArray(f[k]) || !f[k].length) return null;
      return f;
    } catch (e) { return null; }
  }
  // top bar: back to Start, the environment chip, "↩ SWEEPn" back to DoE, the Synthetic data badge
  function renderHead() {
    const w = window.SimState ? SimState.sweeps().find((x) => x.f === params.get("f")) : null;
    $("db-back").hidden = !params.get("f");
    $("db-back").href = doeHref(location.search);
    $("db-back").textContent = "↩ " + (w ? "SWEEP" + w.n : "Sweep");
    $("db-mock").hidden = !mock;
  }
  function fail(msg) {
    renderHead();
    $("db-msg").innerHTML = `<div class="mir-note warn"><b>${esc(msg)}</b></div>`;
  }

  async function getJSON(url) {
    try { const r = await fetch(url); return r.ok ? await r.json() : null; } catch (e) { return null; }
  }

  async function load() {
    const f = decodeFactors(params.get("f"));
    if (!f) { fail("This sweep link is not valid."); return; }
    renderHead();
    let sweepRes;
    const evP = Promise.all(["psi-69", "psi-26", "saffire"].map((k) => getJSON("/graph/data/" + k + ".json")));
    const libP = fetch("/api/sim/library").catch(() => null);
    try {
      sweepRes = await fetch("/api/sim/sweep", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ factors: f }) });
    } catch (e) { fail("Could not reach the run library."); return; }
    if (!sweepRes.ok) { fail("The run library could not answer this sweep."); return; }
    const data = await sweepRes.json();
    const libRes = await libP;
    if (libRes && libRes.ok) { try { library = await libRes.json(); } catch (e) { /* mock flag only */ } }
    mock = sweepRes.headers.get("X-Sim-Mock") === "1" || !!library.mock;
    renderHead();
    const best = bestRuns(data.rows, 3);
    const [flex, bass, saffire] = await evP;
    $("db-runs").innerHTML = blocksHtml(best, { flex, bass, saffire }, dset);
  }
  load();
})();
