// DoE results page (/mir/doe?env&q&f&sel): sweep table, 3D viewer, charts and NASA PSI evidence.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const params = new URLSearchParams(location.search);
  const env = params.get("env") === "moon" ? "moon" : "mir";
  const question = (params.get("q") || "").trim();
  const backHref = "/mir/main?env=" + env + (question ? "&q=" + encodeURIComponent(question) : "");

  const OUTCOME = { out: "Put out", relit: "Knocked down, re-lit", reduced: "Reduced", none: "No effect" };
  const OUTCOME_RANK = { out: 0, relit: 1, reduced: 2, none: 3 };
  const FACTOR_NAME = {
    atmosphere: "Atmosphere", fan_on: "Cabin fan", hrr_kw: "Fire size", ext_position: "Extinguisher position",
    ext_agent: "Agent", ext_flow_l_s: "Flow", discharge_start_s: "Burst starts",
  };
  const FACTOR_ORDER = ["ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s", "fan_on", "hrr_kw", "atmosphere"];

  let library = null, rows = [], factors = {}, varying = [], selected = null, scenarios = null, mock = false, control = null;

  // ---------------------------------------------------------------- helpers
  function decodeFactors(s) {
    if (!s) return null;
    try {
      let b = s.replace(/-/g, "+").replace(/_/g, "/");
      while (b.length % 4) b += "=";
      const f = JSON.parse(decodeURIComponent(escape(atob(b))));
      if (!f || typeof f !== "object" || Array.isArray(f)) return null;
      const keys = Object.keys(f);
      if (!keys.length) return null;
      for (const k of keys) if (!Array.isArray(f[k]) || !f[k].length) return null;
      return f;
    } catch (e) { return null; }
  }
  function posName(p) {
    if (p == null || p === "none") return "None";
    const pos = library && library.positions && library.positions[p];
    return pos && pos.label ? p + " " + pos.label : String(p);
  }
  function levelText(f, v) {
    switch (f) {
      case "fan_on": return v ? "On" : "Off";
      case "atmosphere": return v === "moon" ? "Moon base" : "Mir cabin";
      case "hrr_kw": return v + " kW";
      case "ext_flow_l_s": return v + " L/s";
      case "discharge_start_s": return v + " s";
      case "ext_position": return posName(v);
      default: return v == null ? "None" : String(v);
    }
  }
  // value of one factor for a run (library params -> sweep factor space)
  function runValue(run, f) {
    const p = run.params || {}, e = p.ext;
    switch (f) {
      case "atmosphere": return p.atmosphere;
      case "fan_on": return p.fan_on;
      case "hrr_kw": return p.hrr_kw;
      case "ext_position": return e ? e.position : "none";
      case "ext_agent": return e ? e.agent : null;
      case "ext_flow_l_s": return e ? e.flow_l_s : null;
      case "discharge_start_s": return e ? e.start_s : null;
    }
    return null;
  }
  const num = (v) => typeof v === "number" && isFinite(v);
  function fmt(v, d, unit) { return num(v) ? v.toFixed(d) + (unit || "") : "–"; }

  // mean of a piecewise-linear [[t, y]] series over [a, b]
  function meanWindow(series, a, b) {
    if (!series || series.length < 2) return null;
    let sum = 0, n = 0;
    for (let t = a; t <= b; t += 1) { n++; sum += interp(series, t); }
    return n ? sum / n : null;
  }
  function interp(s, t) {
    if (t <= s[0][0]) return s[0][1];
    for (let i = 1; i < s.length; i++) {
      if (t <= s[i][0]) { const a = s[i - 1], b = s[i]; return a[1] + (b[1] - a[1]) * (t - a[0]) / ((b[0] - a[0]) || 1); }
    }
    return s[s.length - 1][1];
  }

  // all numbers shown per run, with fallbacks when the library lacks the newer metrics
  function derive(row) {
    const m = row.metrics || {}, lr = library.byId[row.id] || {}, e = (row.params || {}).ext;
    const d = { done: row.status === "done" };
    if (!d.done) return d;
    const start = e ? e.start_s : null;
    d.outcome = m.outcome !== undefined ? m.outcome : null;
    if (m.outcome === undefined && e) {
      if (m.t_out_after_discharge_s != null) d.outcome = m.reignited_s != null ? "relit" : "out";
    }
    d.knock = m.knockdown_pct;
    if (d.knock === undefined && e && control && lr.series && control.series) {
      const a = meanWindow(lr.series.hrr, start, start + 60), c = meanWindow(control.series.hrr, start, start + 60);
      d.knock = a != null && c ? Math.max(0, Math.min(1, 1 - a / c)) : null;
    }
    d.minHrr = m.min_hrr_after_discharge_kw;
    if (d.minHrr === undefined && e && lr.series) {
      const pts = lr.series.hrr.filter((p) => p[0] >= start && p[0] <= start + 120).map((p) => p[1]);
      d.minHrr = pts.length ? Math.min.apply(null, pts) : null;
    }
    d.agentKg = m.agent_kg;
    d.co2x = m.crew_co2_excess;
    if (d.co2x === undefined && e && control && num(m.core_hatch_max_co2) && num(control.metrics.core_hatch_max_co2)) {
      d.co2x = Math.max(0, m.core_hatch_max_co2 - control.metrics.core_hatch_max_co2);
    }
    d.smoke = m.module_center_vis_below_3m_s;      // null = never, undefined = unknown
    d.soyuzVis = m.soyuz_hatch_min_vis_m;
    d.hasRun = !!e;
    return d;
  }

  function sortRows() {
    rows.sort((a, b) => {
      if (a.d.done !== b.d.done) return a.d.done ? -1 : 1;
      const ra = a.d.outcome in OUTCOME_RANK ? OUTCOME_RANK[a.d.outcome] : 9;
      const rb = b.d.outcome in OUTCOME_RANK ? OUTCOME_RANK[b.d.outcome] : 9;
      if (ra !== rb) return ra - rb;
      const ka = num(a.d.knock) ? a.d.knock : -1, kb = num(b.d.knock) ? b.d.knock : -1;
      return kb - ka;
    });
  }

  // ---------------------------------------------------------------- header
  function renderHead(extra) {
    const head = $("doe-head");
    const title = question ? esc(question) : "Sweep results";
    let h = `<div class="eyebrow">Sweep results · ${env === "moon" ? "Moon base" : "Mir cabin"}</div><h1 class="title">${title}</h1>`;
    if (extra) h += extra;
    h += `<div class="row2"><a class="mir-btn" href="${esc(backHref)}">&larr; Back to Main</a><span id="doe-mock"></span></div>`;
    head.innerHTML = h;
  }
  function renderFactorsLine() {
    const keys = FACTOR_ORDER.filter((k) => factors[k]);
    const vary = keys.filter((k) => factors[k].length > 1), fixed = keys.filter((k) => factors[k].length <= 1);
    let h = "";
    if (vary.length) {
      h += `<p class="lede">What changes: ` + vary.map((k) => `<b>${esc(FACTOR_NAME[k])}</b> (${factors[k].map((v) => esc(levelText(k, v))).join(", ")})`).join("; ") + `.</p>`;
    } else h += `<p class="lede">Every setting is fixed, so this sweep has a single run.</p>`;
    if (fixed.length) h += `<div class="doe-fixed"><b>Same in every run:</b> ` + fixed.map((k) => `${esc(FACTOR_NAME[k].toLowerCase())} ${esc(levelText(k, factors[k][0]))}`).join(" · ") + `</div>`;
    const el = document.createElement("div");
    el.innerHTML = h;
    $("doe-head").insertBefore(el, $("doe-head").querySelector(".row2"));
  }
  function setMockBadge() { $("doe-mock").innerHTML = mock ? `<span class="mir-badge mock" title="These runs are made-up numbers for testing the page">Synthetic data</span>` : ""; }

  function fail(msg, detail) {
    renderHead();
    $("doe-msg").innerHTML = `<div class="mir-note warn"><b>${esc(msg)}</b>${detail ? "<br>" + esc(detail) : ""}<br><a href="${esc(backHref)}">Go back to Main</a> and press "Recommended experiment" again.</div>`;
  }

  // ---------------------------------------------------------------- table
  function statusCell(r) {
    const s = r.status;
    if (s === "done") return `<span class="doe-status-ok">computed</span>`;
    if (s === "running") return `<span class="doe-status-run">computing</span>`;
    if (s === "failed") return `<span class="doe-status-bad">failed</span>`;
    return `<span class="doe-status-no">not computed</span>`;
  }
  function renderTable() {
    const cols = varying;
    let h = `<table class="mir-table"><thead><tr><th>Run</th>` + cols.map((k) => `<th>${esc(FACTOR_NAME[k])}</th>`).join("") +
      `<th>Outcome</th><th>Fire knocked down</th><th>Lowest fire</th><th>Agent used</th><th>Crew CO&#8322; excess</th><th>Smoke at module centre</th><th>Soyuz hatch</th><th>Status</th></tr></thead><tbody>`;
    for (const r of rows) {
      const d = r.d;
      let oc;
      if (!d.done) oc = `<span class="mir-badge pending">–</span>`;
      else if (d.outcome in OUTCOME) oc = `<span class="mir-badge ${d.outcome}">${OUTCOME[d.outcome]}</span>`;
      else oc = `<span class="mir-badge none" title="${d.hasRun ? "Not rated yet" : "No extinguisher in this run"}">${d.hasRun ? "–" : "No burst"}</span>`;
      const smoke = d.done ? (d.smoke === undefined ? "–" : d.smoke === null ? "clear" : Math.round(d.smoke) + " s") : "–";
      const soyuz = d.done && num(d.soyuzVis) ? (d.soyuzVis >= 3 ? `<span class="doe-mark-ok" title="Visibility stayed above 3 m (min ${d.soyuzVis} m)">&#10003;</span>` : `<span class="doe-mark-no" title="Visibility fell below 3 m (min ${d.soyuzVis} m)">&#10007;</span>`) : "–";
      h += `<tr data-id="${esc(r.id)}" tabindex="0" class="${r.id === selected ? "sel" : ""}${d.done ? "" : " doe-off"}" aria-selected="${r.id === selected}"><td>${esc(r.label || r.id)}</td>` +
        cols.map((k) => `<td>${esc(levelText(k, runValue(r, k)))}</td>`).join("") +
        `<td>${oc}</td><td class="num">${d.done && num(d.knock) ? Math.round(d.knock * 100) + " %" : "–"}</td>` +
        `<td class="num">${d.done ? fmt(d.minHrr, 1, " kW") : "–"}</td><td class="num">${d.done ? fmt(d.agentKg, 2, " kg") : "–"}</td>` +
        `<td class="num">${d.done && num(d.co2x) ? "+" + (d.co2x * 100).toFixed(1) + " %" : "–"}</td><td class="num">${smoke}</td><td>${soyuz}</td><td>${statusCell(r)}</td></tr>`;
    }
    h += `</tbody></table>`;
    $("doe-table").innerHTML = h;
    for (const tr of $("doe-table").querySelectorAll("tbody tr")) {
      const go = () => select(tr.dataset.id, true);
      tr.addEventListener("click", go);
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
    }
    const done = rows.filter((r) => r.d.done).length, notDone = rows.length - done;
    $("doe-count").textContent = `${rows.length} run${rows.length === 1 ? "" : "s"} · ${done} computed`;
    const parts = [];
    const running = rows.filter((r) => r.status !== "done").length;
    if (notDone) parts.push(`${running} run${running === 1 ? " is" : "s are"} still computing or not computed yet &mdash; reload in a few minutes. They are left out of the charts.`);
    if (data.missing && data.missing.length) parts.push(`${data.missing.length} combination${data.missing.length === 1 ? " has" : "s have"} no run in the library at all.`);
    $("doe-pending").innerHTML = parts.length ? `<div class="mir-note warn" style="margin-top:10px">${parts.join("<br>")}</div>` : "";
  }

  // ---------------------------------------------------------------- viewer
  const frame = () => $("doe-viewer");
  function post(msg) { try { frame().contentWindow.postMessage(msg, "*"); } catch (e) { /* viewer not ready */ } }
  function showScenario() {
    const row = rows.find((r) => r.id === selected);
    $("doe-sel-label").textContent = row ? (row.label || row.id) : "";
    let note = "";
    if (!row) note = "";
    else if (!row.d.done) note = "This run is not computed yet, so there is nothing to show in 3D.";
    else if (scenarios && !scenarios.includes(row.id)) note = "This run has no 3D result in the viewer.";
    $("doe-vnote").innerHTML = note ? `<div class="mir-note">${esc(note)}</div>` : "";
    if (row && row.d.done && scenarios && scenarios.includes(row.id)) post({ type: "mir:setScenario", id: row.id });
  }
  function select(id, fromUser) {
    selected = id;
    for (const tr of $("doe-table").querySelectorAll("tbody tr")) {
      const on = tr.dataset.id === id;
      tr.classList.toggle("sel", on); tr.setAttribute("aria-selected", on);
    }
    if (fromUser) {
      try {
        const u = new URL(location.href); u.searchParams.set("sel", id);
        history.replaceState(null, "", u.pathname + u.search);
      } catch (e) { /* ignore */ }
    }
    showScenario();
  }
  window.addEventListener("message", (ev) => {
    if (ev.source !== frame().contentWindow || !ev.data) return;
    if (ev.data.type === "mir:ready") { scenarios = ev.data.scenarios || []; showScenario(); }
  });

  // ---------------------------------------------------------------- charts
  function css(name, fb) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fb; }
  function theme() {
    const ink = css("--ink-2", "#b8bcc8"), line = css("--line", "#262a36");
    return {
      ink, line, muted: css("--muted", "#8a8fa0"),
      outcome: { out: css("--ok", "#4cd08a"), relit: css("--fire", "#ff7a3d"), reduced: "#ffc65c", none: css("--muted", "#8a8fa0"), null: css("--series-1", "#6ea0ff") },
      series: [css("--series-1", "#6ea0ff"), css("--series-2", "#4cd08a"), css("--series-3", "#c9b8ff"), "#5cc8ff", "#ffc65c", "#ff7a9a", "#7ee0a8", "#e0a0ff"],
    };
  }
  function layout(t, extra) {
    return Object.assign({
      paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
      font: { family: "Inter, system-ui, sans-serif", size: 12, color: t.ink },
      margin: { l: 56, r: 12, t: 10, b: 44 }, showlegend: false,
      xaxis: { gridcolor: t.line, zerolinecolor: t.line, linecolor: t.line },
      yaxis: { gridcolor: t.line, zerolinecolor: t.line, linecolor: t.line },
    }, extra);
  }
  function chartMsg(id, text) { $(id).innerHTML = `<div class="doe-chart-note">${esc(text)}</div>`; }
  function drawCharts() {
    if (!window.Plotly) { for (const id of ["doe-ch-hrr", "doe-ch-bar", "doe-ch-sc"]) chartMsg(id, "The chart library could not be loaded (needs internet)."); return; }
    const t = theme(), cfg = { displayModeBar: false, responsive: true };
    const done = rows.filter((r) => r.d.done);
    const shortName = (r) => {
      const s = varying.map((k) => levelText(k, runValue(r, k)).split(" ")[0]).join(" · ");
      return s || r.label || r.id;
    };

    // HRR overlay
    const withSeries = done.filter((r) => library.byId[r.id] && library.byId[r.id].series);
    if (!withSeries.length) chartMsg("doe-ch-hrr", "No computed runs to draw yet.");
    else {
      $("doe-ch-hrr").innerHTML = "";
      const traces = withSeries.map((r, i) => {
        const s = library.byId[r.id].series.hrr;
        return { x: s.map((p) => p[0]), y: s.map((p) => p[1]), type: "scatter", mode: "lines", name: shortName(r), line: { color: t.series[i % t.series.length], width: r.id === selected ? 3 : 1.8 }, hovertemplate: "%{y:.1f} kW at %{x:.0f} s<extra>" + esc(shortName(r)) + "</extra>" };
      });
      if (control && control.series) traces.push({ x: control.series.hrr.map((p) => p[0]), y: control.series.hrr.map((p) => p[1]), type: "scatter", mode: "lines", name: "No extinguisher", line: { color: t.muted, width: 1.6, dash: "dash" }, hovertemplate: "%{y:.1f} kW at %{x:.0f} s<extra>No extinguisher</extra>" });
      const ext = withSeries.map((r) => (r.params || {}).ext).find(Boolean);
      const shapes = ext ? [{ type: "rect", xref: "x", yref: "paper", x0: ext.start_s, x1: ext.start_s + (ext.duration_s || 20), y0: 0, y1: 1, fillcolor: css("--agent", "#5cc8ff"), opacity: 0.14, line: { width: 0 } }] : [];
      const annotations = ext ? [{ xref: "x", yref: "paper", x: ext.start_s + (ext.duration_s || 20) / 2, y: 1, text: "burst", showarrow: false, yanchor: "bottom", font: { size: 11, color: css("--agent", "#5cc8ff") } }] : [];
      Plotly.newPlot("doe-ch-hrr", traces, layout(t, {
        showlegend: true, legend: { orientation: "h", y: -0.28, font: { size: 11 } }, margin: { l: 56, r: 12, t: 18, b: 70 },
        xaxis: { title: "Time (s)", gridcolor: t.line, zerolinecolor: t.line }, yaxis: { title: "Fire power (kW)", gridcolor: t.line, zerolinecolor: t.line, rangemode: "tozero" }, shapes, annotations,
      }), cfg);
    }

    // knock-down bars
    const bars = done.filter((r) => r.d.hasRun && num(r.d.knock));
    if (!bars.length) chartMsg("doe-ch-bar", "No computed runs with a burst to compare yet.");
    else {
      $("doe-ch-bar").innerHTML = "";
      Plotly.newPlot("doe-ch-bar", [{
        type: "bar", x: bars.map(shortName), y: bars.map((r) => Math.round(r.d.knock * 100)),
        marker: { color: bars.map((r) => t.outcome[r.d.outcome] || t.outcome.null) },
        text: bars.map((r) => (OUTCOME[r.d.outcome] || "")), textposition: "none",
        hovertemplate: "%{y} % knocked down<br>%{customdata}<extra></extra>", customdata: bars.map((r) => OUTCOME[r.d.outcome] || "Not rated"),
      }], layout(t, { yaxis: { title: "Fire knocked down (%)", range: [0, 100], gridcolor: t.line, zerolinecolor: t.line }, margin: { l: 56, r: 12, t: 10, b: 60 } }), cfg);
    }

    // trade-off scatter
    const pts = done.filter((r) => r.d.hasRun && num(r.d.knock) && num(r.d.co2x));
    if (pts.length < 2) chartMsg("doe-ch-sc", pts.length ? "Only one run has both numbers; need at least two to show a trade-off." : "No computed runs with both numbers yet.");
    else {
      $("doe-ch-sc").innerHTML = "";
      Plotly.newPlot("doe-ch-sc", [{
        type: "scatter", mode: "markers+text", x: pts.map((r) => r.d.co2x * 100), y: pts.map((r) => Math.round(r.d.knock * 100)),
        text: pts.map(shortName), textposition: "top center", textfont: { size: 11, color: t.ink },
        marker: { size: 11, color: pts.map((r) => t.outcome[r.d.outcome] || t.outcome.null), line: { width: 1, color: t.line } },
        hovertemplate: "%{text}<br>%{y} % knocked down<br>+%{x:.1f} % CO&#8322; at the crew<extra></extra>",
      }], layout(t, { xaxis: { title: "Extra CO₂ at the crew (% points)", gridcolor: t.line, zerolinecolor: t.line, rangemode: "tozero" }, yaxis: { title: "Fire knocked down (%)", range: [0, 108], gridcolor: t.line, zerolinecolor: t.line } }), cfg);
    }
  }

  // ---------------------------------------------------------------- evidence
  function evidence() {
    const pos = factors.ext_position || [], hasP = (p) => pos.includes(p);
    const vary = (k) => factors[k] && factors[k].length > 1;
    const agentsList = factors.ext_agent || [];
    const links = (ids) => `<div class="links">${ids.map((i) => `<a href="/tower/${encodeURIComponent(i)}">${ids.length > 1 ? "Teardown " + esc(i) : "Teardown"}</a>`).join("")}<a href="/graph">Explore data</a></div>`;
    const card = (cls, id, name, what, means) => { const ids = [].concat(id); return `<article class="doe-card ${cls || ""}"><h3><span class="psi">${esc("PSI-" + ids.map((i) => i.replace(/^PSI-/, "")).join(" / "))}</span>${esc(name)}</h3><p>${what}</p><p class="means"><b>For this sweep:</b> ${means}</p>${links(ids)}</article>`; };
    const out = [];
    if (env === "moon") {
      out.push(card("moon", "PSI-20", "ACME BRE", "44 tests at Moon-like conditions.", "Most of them ignited. None of them tested putting a fire out, so the extinguisher results here have no direct NASA test behind them."));
      out.push(card("moon", "PSI-159", "CFI-G", "20 tests at Moon-like conditions.", "Same gap: most ignited, none tested suppression."));
    }
    const agentMeans = vary("ext_agent")
      ? "this is the closest test of the agent choice. Per mole, CO&#8322; is strongest; per kilogram, helium is far ahead. Compare the agents in the table above."
      : `the sweep uses ${esc(agentsList.map((a) => a).join(", ") || "one agent")}. Droplet flames in small cups are a far simpler fire than the candle jet, so use this for the gas ranking only.`;
    out.push(card("", "PSI-69", "FLEX droplet flames",
      "Burning droplets in nitrogen, CO&#8322; and helium. Nitrogen stopped flames only when oxygen fell to 0.13 (heptane) or 0.12 (methanol) by mole fraction. CO&#8322; reached the limit at 0.17 oxygen with 20 % CO&#8322; for heptane. Helium was weaker per mole for heptane: still burning at 0.16 oxygen with 25 % helium.", agentMeans));
    if (vary("ext_position") || vary("ext_flow_l_s") || !vary("ext_agent"))
      out.push(card("", "PSI-26", "BASS nitrogen jet",
        "A nitrogen jet blown at burning samples in the ISS glovebox: 18 tests, 2 put the fire out and 1 partly.", "gas alone rarely ends a fire in space. Expect a mix of knocked-down and re-lit runs, not clean wins."));
    if (hasP("P1"))
      out.push(card("", ["PSI-106", "PSI-107"], "SPICE and SLICE",
        "Co-flow burners: a flame with gas flowing along it.", "P1 puts the nozzle ring around the candle jet, which is the same layout. These are the closest analog for P1."));
    if (hasP("P4"))
      out.push(card("", "PSI-142", "Counterflow cool flames",
        "Flames in gas that flows toward them.", "P4 blows straight back into the jet, so it is the analog for the head-on case."));
    if (env === "mir" || vary("fan_on"))
      out.push(card("", ["PSI-98", "PSI-99", "PSI-100"], "Saffire",
        "Large burns inside a cargo vehicle, with fans and a gas flow running.", "the closest match to the Kvant-1 cabin, where a fan moves the gas around the fire" + (vary("fan_on") ? " (the sweep also changes the fan)." : ".")));
    $("doe-ev").innerHTML = out.join("");
  }

  // ---------------------------------------------------------------- load
  let data = {};
  async function load() {
    const fparam = params.get("f");
    const f = decodeFactors(fparam);
    if (!f) { fail("This sweep link is not valid.", fparam ? "The settings in the address could not be read." : "The address has no sweep settings."); return; }
    factors = f;
    varying = FACTOR_ORDER.filter((k) => f[k] && f[k].length > 1);
    renderHead();
    renderFactorsLine();
    $("doe-msg").innerHTML = `<div class="doe-chart-note">Loading results&hellip;</div>`;
    let sweepRes, libRes;
    try {
      [sweepRes, libRes] = await Promise.all([
        fetch("/api/sim/sweep", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ factors: f }) }),
        fetch("/api/sim/library"),
      ]);
      if (!sweepRes.ok) {
        let detail = ""; try { const j = await sweepRes.json(); detail = j.detail || j.error || ""; } catch (e) { /* ignore */ }
        fail("The run library could not answer this sweep.", String(detail)); return;
      }
      if (!libRes.ok) { fail("The run library is not available."); return; }
      data = await sweepRes.json();
      library = await libRes.json();
    } catch (e) { fail("Could not reach the run library.", e && e.message); return; }
    mock = sweepRes.headers.get("X-Sim-Mock") === "1" || libRes.headers.get("X-Sim-Mock") === "1" || !!library.mock;
    library.byId = {};
    for (const r of library.runs || []) library.byId[r.id] = r;
    control = library.byId.ext_control || null;
    if (!control) { try { const r = await fetch("/api/sim/run/ext_control"); if (r.ok) control = await r.json(); } catch (e) { /* no control */ } }
    // refresh header factor names now that position labels are known
    renderHead(); renderFactorsLine(); setMockBadge();
    rows = (data.rows || []).map((r) => Object.assign({}, r, { d: {} }));
    for (const r of rows) r.d = derive(r);
    sortRows();
    $("doe-msg").innerHTML = "";
    if (!rows.length) {
      $("doe-msg").innerHTML = `<div class="mir-note warn">No run in the library matches this sweep${data.missing && data.missing.length ? " (" + data.missing.length + " combinations have no run)" : ""}. <a href="${esc(backHref)}">Back to Main</a></div>`;
      return;
    }
    $("doe-grid").hidden = false;
    const want = params.get("sel");
    selected = rows.find((r) => r.id === want) ? want : (rows.find((r) => r.d.done) || rows[0]).id;
    renderTable();
    evidence();
    frame().src = "/mir/viewer/?embed=1&q=both" + (library.byId[selected] && library.byId[selected].flow ? "&scenario=" + encodeURIComponent(selected) : "");
    showScenario();
    drawCharts();
  }
  load();
})();
