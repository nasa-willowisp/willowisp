// Sim + Dashboard (/mir/dashboard?env&q&f): the sweep's best runs beside the PSI tests behind them.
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

  // DoE link carrying every incoming parameter (sweep, question, settings, selection); sel overrides the selection
  function doeHref(search, sel) {
    const out = new URLSearchParams(search || "");
    if (sel) out.set("sel", sel);
    const s = out.toString();
    return "/mir/doe" + (s ? "?" + s : "");
  }

  // ---------------------------------------------------------------- run cards (pure: string in, HTML out)
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const pct = (v, d) => (num(v) ? (v * 100).toFixed(d == null ? 1 : d) + " %" : "–");
  const AGENT_SUB = { CO2: "CO&#8322;", N2: "N&#8322;", He: "He" };
  let library = { positions: {} };
  function posName(p) {
    const pos = library.positions && library.positions[p];
    return pos && pos.label ? p + " " + pos.label : String(p);
  }
  function runName(r) {
    const e = r.params.ext;
    return `${esc(posName(e.position))} · ${AGENT_SUB[e.agent] || esc(e.agent)} · ${esc(e.flow_l_s)} L/s`;
  }

  function flexBlock(r, flex) {
    const e = r.params.ext, m = r.metrics || {}, sub = AGENT_SUB[e.agent] || esc(e.agent);
    const tests = flex ? flexTests(e.agent, flex) : [];
    let h = `<div><h3><a class="psi" href="${TOWER.flex}">PSI-69</a>FLEX <span class="sub">${sub} at the flame</span></h3>`;
    h += `<div class="mir-table-wrap"><table class="mir-table"><thead><tr><th>Test</th><th>Fuel</th><th>O&#8322;</th><th>${sub}</th></tr></thead><tbody>`;
    h += `<tr class="run"><td>This run</td><td>model</td><td class="num">${pct(m.flame_base_min_o2)}</td><td class="num">${pct(m.flame_base_max_agent)}</td></tr>`;
    for (const t of tests) {
      h += `<tr><td><a href="${esc(t.href)}">${esc(t.id)}</a></td><td>${esc(t.fuel)}</td><td class="num">${num(t.o2) ? t.o2 + " %" : "–"}</td>` +
        `<td class="num">${num(t.agent) ? t.agent + " %" : e.agent === "N2" ? "balance" : "–"}</td></tr>`;
    }
    if (!tests.length) h += `<tr><td colspan="4">${flex ? "–" : "FLEX data not available"}</td></tr>`;
    return h + `</tbody></table></div></div>`;
  }

  function bassBlock(bass) {
    let h = `<div><h3><a class="psi" href="${LAB.bass}">PSI-26</a>BASS <span class="sub">N&#8322; jet</span></h3>`;
    if (!bass) return h + `<div class="db-count">BASS data not available</div></div>`;
    const tests = bassJetTests(bass), c = (k) => tests.filter((t) => t.result === k).length;
    h += `<div class="db-count"><b class="out">${c("out")} put out</b> · <b class="partial">${c("partial")} partly</b> · <b>${c("not")} not</b> of ${tests.length}</div><div class="db-chips">`;
    for (const t of tests) {
      const tip = `${t.n2} · ${t.fuel || ""} · air ${num(t.air) ? t.air + " cm/s" : "–"} · O2 ${num(t.o2) ? t.o2 + " %" : "–"}`;
      h += `<a class="${t.result === "not" ? "" : t.result}" href="${esc(t.href)}" title="${esc(tip)}">${esc(t.id.replace(/^\d{4}_/, ""))}</a>`;
    }
    return h + `</div></div>`;
  }

  function saffireBlock(r, saffire) {
    const fanOn = r.params.fan_on !== false;
    let h = `<div><h3><a class="psi" href="${LAB.saffire}">PSI-98/99/100</a>Saffire <span class="sub">fan ${fanOn ? "on" : "off"} in this run</span></h3>`;
    if (!saffire) return h + `<div class="db-count">Saffire data not available</div></div>`;
    const tests = saffireTests(saffire);
    h += `<div class="db-count"><b class="fan">${tests.filter((t) => t.fan).length} ended by the fan stop</b></div><div class="db-chips">`;
    for (const t of tests) {
      const tip = `${t.mission} · ${t.dir} · ${t.fuel} · ${num(t.air) ? t.air + " cm/s" : "–"}${num(t.spread) ? " · spread " + t.spread + " mm/s" : ""} · ${t.end || ""}`;
      h += `<a class="${t.fan ? "fan" : ""}" href="${esc(t.href)}" title="${esc(tip)}">${esc(t.id)} · ${num(t.air) ? t.air + " cm/s" : "–"}</a>`;
    }
    return h + `</div></div>`;
  }

  // one best run: its numbers beside the evidence blocks (ev = {flex, bass, saffire}, each the Lab file or null)
  function runHtml(r, i, ev, search) {
    const m = r.metrics || {}, o = outcomeOf(r);
    const badge = o in OUTCOME ? `<span class="mir-badge ${o}">${OUTCOME[o]}</span>` : `<span class="mir-badge none">–</span>`;
    return `<section class="panel db-run"><div class="panel-h"><span class="rank">#${i + 1}</span><h2>${runName(r)}</h2>${badge}` +
      `<a href="${esc(doeHref(search, r.id))}">Sweep results &rarr;</a></div><div class="panel-b"><div class="db-pair">` +
      `<div class="mir-kv"><div><div class="k">Knock-down</div><div class="v">${pct(m.knockdown_pct, 0)}</div></div>` +
      `<div><div class="k">Flame O&#8322; min</div><div class="v">${pct(m.flame_base_min_o2)}</div></div>` +
      `<div><div class="k">Flame ${AGENT_SUB[r.params.ext.agent] || "agent"} max</div><div class="v">${pct(m.flame_base_max_agent)}</div></div>` +
      `<div><div class="k">Fan</div><div class="v">${r.params.fan_on === false ? "Off" : "On"}</div></div></div>` +
      `<div class="db-ev">${flexBlock(r, ev.flex)}${wantsBass(r) ? bassBlock(ev.bass) : ""}${saffireBlock(r, ev.saffire)}</div>` +
      `</div></div></section>`;
  }

  const API = { FLEX, JET_POSITIONS, SAFFIRE_FAN, TOWER, LAB, bestRuns, wantsBass, flexTests, bassJetTests,
    saffireTests, doeHref, towerFor, outcomeOf, runHtml };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof document === "undefined") return;

  // ---------------------------------------------------------------- page
  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const env = params.get("env") === "moon" ? "moon" : "mir";
  const question = (params.get("q") || "").trim();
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
  function renderHead() {
    $("db-head").innerHTML = `<div class="eyebrow">Sim + Dashboard · ${env === "moon" ? "Moon base" : "Mir cabin"}</div>` +
      `<h1 class="title">${question ? esc(question) : "Best runs"}</h1>` +
      `<div class="row2"><a class="mir-btn" href="${esc(doeHref(location.search))}">&larr; Sweep results</a>` +
      (mock ? `<span class="mir-badge mock">Synthetic data</span>` : "") + `</div>`;
  }
  function fail(msg) {
    renderHead();
    $("db-msg").innerHTML = `<div class="mir-note warn"><b>${esc(msg)}</b></div>`;
  }

  function renderRuns(best, ev) {
    $("db-runs").innerHTML = best.map((r, i) => runHtml(r, i, ev, location.search)).join("");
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
    if (libRes && libRes.ok) { try { library = await libRes.json(); } catch (e) { /* labels fall back to ids */ } }
    mock = sweepRes.headers.get("X-Sim-Mock") === "1" || !!library.mock;
    renderHead();
    const best = bestRuns(data.rows, 3);
    if (!best.length) { $("db-msg").innerHTML = `<div class="mir-note warn">No computed run in this sweep yet.</div>`; return; }
    const [flex, bass, saffire] = await evP;
    renderRuns(best, { flex, bass, saffire });
  }
  load();
})();
