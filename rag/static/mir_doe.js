// DoE results page (/mir/doe?f&s&q&sel): one row per run (best first, missing combinations as empty
// rows), the selected run in the 3D viewer, heat release against the control and knock-down against
// crew CO2. f = sweep factors, s = Main's settings (passed through), q = question, sel = selected run.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const params = new URLSearchParams(location.search);
  const question = (params.get("q") || "").trim();

  const OUTCOME = { out: "Put out", relit: "Knocked down, re-lit", reduced: "Reduced", none: "No effect" };
  const OUTCOME_RANK = { out: 0, relit: 1, reduced: 2, none: 3 };
  const FACTOR_NAME = {
    atmosphere: "Atmosphere", fan_on: "Cabin fan", hrr_kw: "Fire size", ext_position: "Position",
    ext_agent: "Agent", ext_flow_l_s: "Flow", discharge_start_s: "Burst starts",
  };
  const FACTOR_ORDER = ["ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s", "fan_on", "hrr_kw", "atmosphere"];

  let library = null, data = {}, rows = [], factors = {}, cols = [], selected = null, scenarios = null, mock = false, control = null;

  // ---------------------------------------------------------------- links
  // A link carrying this page's sweep (f), Main's settings (s) and the question (q).
  function link(path, keys, extra) {
    const u = new URLSearchParams();
    for (const k of keys) if (params.get(k)) u.set(k, params.get(k));
    for (const k in extra || {}) if (extra[k] != null) u.set(k, extra[k]);
    return path + "?" + u.toString();
  }
  const mainHref = () => link("/mir/main", ["s", "q"]);
  const dashHref = () => link("/mir/dashboard", ["f", "s", "q"], { sel: selected });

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
      case "ext_flow_l_s": return v == null ? "None" : v + " L/s";
      case "discharge_start_s": return v == null ? "None" : v + " s";
      case "ext_position": return posName(v);
      default: return v == null ? "None" : String(v);
    }
  }
  // value of one factor for a row (library params, or the combination of a missing row)
  function runValue(row, f) {
    if (row.combo) return f in row.combo ? row.combo[f] : undefined;
    const p = row.params || {}, e = p.ext;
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
  const pct = (x) => { const p = (x * 100).toFixed(1); return (p.startsWith("-") && +p !== 0 ? p : "+" + p.replace("-", "")) + " %"; };

  // mean of a piecewise-linear [[t, y]] series over [a, b]
  function interp(s, t) {
    if (t <= s[0][0]) return s[0][1];
    for (let i = 1; i < s.length; i++) {
      if (t <= s[i][0]) { const a = s[i - 1], b = s[i]; return a[1] + (b[1] - a[1]) * (t - a[0]) / ((b[0] - a[0]) || 1); }
    }
    return s[s.length - 1][1];
  }
  function meanWindow(series, a, b) {
    if (!series || series.length < 2) return null;
    let sum = 0, n = 0;
    for (let t = a; t <= b; t += 1) { n++; sum += interp(series, t); }
    return n ? sum / n : null;
  }

  // the numbers shown per run, with fallbacks when the library lacks the newer metrics
  function derive(row) {
    const m = row.metrics || {}, lr = library.byId[row.id] || {}, e = (row.params || {}).ext;
    const d = { done: row.status === "done" };
    if (!d.done) return d;
    const start = e ? e.start_s : null;
    d.outcome = m.outcome !== undefined ? m.outcome : null;
    if (m.outcome === undefined && e && m.t_out_after_discharge_s != null) d.outcome = m.reignited_s != null ? "relit" : "out";
    d.knock = m.knockdown_pct;
    if (d.knock === undefined && e && control && lr.series && control.series) {
      const a = meanWindow(lr.series.hrr, start, start + 60), c = meanWindow(control.series.hrr, start, start + 60);
      d.knock = a != null && c ? Math.max(0, Math.min(1, 1 - a / c)) : null;
    }
    d.agentKg = m.agent_kg;
    d.co2x = m.crew_co2_excess;
    if (d.co2x === undefined && e && control && num(m.core_hatch_max_co2) && num(control.metrics.core_hatch_max_co2)) {
      d.co2x = Math.max(0, m.core_hatch_max_co2 - control.metrics.core_hatch_max_co2);
    }
    d.soyuzVis = m.soyuz_hatch_min_vis_m;
    d.hasRun = !!e;
    return d;
  }

  // done runs best first (outcome, then knock-down), then runs not done, then missing combinations
  function sortRows() {
    const tier = (r) => (r.combo ? 2 : r.d.done ? 0 : 1);
    rows.sort((a, b) => {
      if (tier(a) !== tier(b)) return tier(a) - tier(b);
      const ra = a.d.outcome in OUTCOME_RANK ? OUTCOME_RANK[a.d.outcome] : 9;
      const rb = b.d.outcome in OUTCOME_RANK ? OUTCOME_RANK[b.d.outcome] : 9;
      if (ra !== rb) return ra - rb;
      const ka = num(a.d.knock) ? a.d.knock : -1, kb = num(b.d.knock) ? b.d.knock : -1;
      return kb - ka;
    });
  }

  // ---------------------------------------------------------------- header
  function renderHead() {
    $("doe-head").innerHTML = `<h1 class="title">${question ? esc(question) : "DoE results"}</h1>` +
      (mock ? `<span class="mir-badge mock">synthetic data</span>` : "") +
      `<a class="mir-btn" id="doe-main" href="${esc(mainHref())}">&larr; Main</a>` +
      `<a class="mir-btn primary" id="doe-dash" href="${esc(dashHref())}">Dashboard &rarr;</a>`;
  }
  function fail(msg, detail) {
    renderHead();
    $("doe-msg").innerHTML = `<div class="mir-note warn"><b>${esc(msg)}</b>${detail ? "<br>" + esc(detail) : ""}</div>`;
  }

  // ---------------------------------------------------------------- table
  function outcomeCell(r) {
    const d = r.d;
    if (r.combo) return "";
    if (!d.done) return `<span class="mir-badge pending">${esc(r.status === "failed" ? "failed" : "not computed")}</span>`;
    if (d.outcome in OUTCOME) return `<span class="mir-badge ${d.outcome}">${OUTCOME[d.outcome]}</span>`;
    return `<span class="mir-badge none">${d.hasRun ? "–" : "No burst"}</span>`;
  }
  function renderTable() {
    let h = `<table class="mir-table"><thead><tr>` + cols.map((k) => `<th>${esc(FACTOR_NAME[k] || k)}</th>`).join("") +
      `<th>Outcome</th><th>Knock-down</th><th>Agent</th><th>Crew CO&#8322;</th><th>Soyuz hatch</th></tr></thead><tbody>`;
    for (const r of rows) {
      const d = r.d, show = d.done;
      const soyuz = show && num(d.soyuzVis) ? (d.soyuzVis >= 3 ? `<span class="doe-mark-ok" title="min ${d.soyuzVis} m">&#10003;</span>` : `<span class="doe-mark-no" title="min ${d.soyuzVis} m">&#10007;</span>`) : "";
      const cls = r.combo ? "doe-miss" : (r.id === selected ? "sel" : "") + (show ? "" : " doe-off");
      h += r.combo ? `<tr class="${cls}">` : `<tr data-id="${esc(r.id)}" tabindex="0" class="${cls}" aria-selected="${r.id === selected}">`;
      h += cols.map((k) => { const v = runValue(r, k); return `<td>${v === undefined ? "" : esc(levelText(k, v))}</td>`; }).join("") +
        `<td>${outcomeCell(r)}</td>` +
        `<td class="num">${show && num(d.knock) ? Math.round(d.knock * 100) + " %" : ""}</td>` +
        `<td class="num">${show && num(d.agentKg) ? d.agentKg.toFixed(2) + " kg" : ""}</td>` +
        `<td class="num">${show && num(d.co2x) ? pct(d.co2x) : ""}</td>` +
        `<td>${soyuz}</td></tr>`;
    }
    $("doe-table").innerHTML = h + `</tbody></table>`;
    for (const tr of $("doe-table").querySelectorAll("tbody tr[data-id]")) {
      const go = () => select(tr.dataset.id);
      tr.addEventListener("click", go);
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
    }
    const runs = rows.filter((r) => !r.combo).length;
    const missing = num(data.missing_count) ? data.missing_count : (data.missing || []).length;
    $("doe-count").textContent = `${runs} run${runs === 1 ? "" : "s"} · ${missing} missing`;
  }

  // ---------------------------------------------------------------- viewer
  const frame = () => $("doe-viewer");
  function post(msg) { try { frame().contentWindow.postMessage(msg, location.origin); } catch (e) { /* viewer not ready */ } }
  function showScenario() {
    const row = rows.find((r) => r.id === selected);
    $("doe-sel-label").textContent = row ? (row.label || row.id) : "";
    const has = row && row.d.done && scenarios && scenarios.includes(row.id);
    const note = !row ? "" : !row.d.done ? "Not computed yet" : scenarios && !has ? "No 3D result for this run" : "";
    $("doe-vnote").innerHTML = note ? `<div class="mir-note">${esc(note)}</div>` : "";
    if (has) post({ type: "mir:setScenario", id: row.id });
  }
  function select(id) {
    selected = id;
    for (const tr of $("doe-table").querySelectorAll("tbody tr[data-id]")) {
      const on = tr.dataset.id === id;
      tr.classList.toggle("sel", on); tr.setAttribute("aria-selected", on);
    }
    try {
      const u = new URL(location.href); u.searchParams.set("sel", id);
      history.replaceState(null, "", u.pathname + u.search);
    } catch (e) { /* ignore */ }
    const dash = $("doe-dash"); if (dash) dash.href = dashHref();
    showScenario();
    drawCharts();
  }
  window.addEventListener("message", (ev) => {
    if (ev.origin !== location.origin || ev.source !== frame().contentWindow || !ev.data) return;
    if (ev.data.type === "mir:ready") { scenarios = ev.data.scenarios || []; showScenario(); }
  });

  // ---------------------------------------------------------------- charts
  function css(name, fb) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fb; }
  function theme() {
    return {
      ink: css("--ink-2", "#b8bcc8"), line: css("--line", "#262a36"), muted: css("--muted", "#8a8fa0"), accent: css("--accent", "#ff7a3d"),
      outcome: { out: css("--ok", "#4cd08a"), relit: css("--fire", "#ff7a3d"), reduced: "#ffc65c", none: css("--muted", "#8a8fa0"), null: css("--series-1", "#6ea0ff") },
      series: [css("--series-1", "#6ea0ff"), css("--series-2", "#4cd08a"), css("--series-3", "#c9b8ff"), "#5cc8ff", "#ffc65c", "#ff7a9a", "#7ee0a8", "#e0a0ff"],
    };
  }
  function layout(t, extra) {
    const ax = { gridcolor: t.line, zerolinecolor: t.line, linecolor: t.line };
    return Object.assign({
      paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
      font: { family: "Inter, system-ui, sans-serif", size: 12, color: t.ink },
      margin: { l: 56, r: 12, t: 10, b: 44 }, showlegend: false,
    }, extra, { xaxis: Object.assign({}, ax, extra.xaxis), yaxis: Object.assign({}, ax, extra.yaxis) });
  }
  function chartMsg(id, text) { if (window.Plotly) Plotly.purge(id); $(id).innerHTML = `<div class="doe-chart-note">${esc(text)}</div>`; }
  function plot(id, traces, lay) {
    const el = $(id);
    if (el.querySelector(".doe-chart-note")) el.innerHTML = "";
    Plotly.react(el, traces, lay, { displayModeBar: false, responsive: true });
  }
  const shortName = (r) => cols.map((k) => levelText(k, runValue(r, k)).split(" ")[0]).join(" · ") || r.label || r.id;

  function drawCharts() {
    if (!window.Plotly) { chartMsg("doe-ch-hrr", "Chart library not loaded"); chartMsg("doe-ch-sc", "Chart library not loaded"); return; }
    const t = theme(), done = rows.filter((r) => !r.combo && r.d.done);
    const anySel = done.some((r) => r.id === selected);

    // heat release of each run against the control (dashed); the selected run drawn bold
    const withSeries = done.filter((r) => library.byId[r.id] && library.byId[r.id].series && library.byId[r.id].series.hrr);
    if (!withSeries.length) chartMsg("doe-ch-hrr", "No computed runs");
    else {
      const traces = withSeries.map((r, i) => {
        const s = library.byId[r.id].series.hrr, on = r.id === selected;
        return { x: s.map((p) => p[0]), y: s.map((p) => p[1]), type: "scatter", mode: "lines", name: shortName(r),
          opacity: anySel && !on ? 0.35 : 1, line: { color: t.series[i % t.series.length], width: on ? 3.2 : 1.6 },
          hovertemplate: "%{y:.1f} kW at %{x:.0f} s<extra>" + esc(shortName(r)) + "</extra>" };
      });
      // the selected run on top
      traces.sort((a, b) => (a.line.width > b.line.width) - (b.line.width > a.line.width));
      if (control && control.series && control.series.hrr) {
        const c = control.series.hrr;
        traces.push({ x: c.map((p) => p[0]), y: c.map((p) => p[1]), type: "scatter", mode: "lines", name: "Control", line: { color: t.muted, width: 1.6, dash: "dash" }, hovertemplate: "%{y:.1f} kW at %{x:.0f} s<extra>Control</extra>" });
      }
      plot("doe-ch-hrr", traces, layout(t, {
        showlegend: true, legend: { orientation: "h", y: -0.28, font: { size: 11 } }, margin: { l: 56, r: 12, t: 10, b: 70 },
        xaxis: { title: "Time (s)" }, yaxis: { title: "Heat release (kW)", rangemode: "tozero" },
      }));
    }

    // knock-down against extra crew CO2; the selected run ringed
    const pts = done.filter((r) => r.d.hasRun && num(r.d.knock) && num(r.d.co2x));
    if (!pts.length) chartMsg("doe-ch-sc", "No computed runs");
    else {
      plot("doe-ch-sc", [{
        type: "scatter", mode: "markers+text", x: pts.map((r) => r.d.co2x * 100), y: pts.map((r) => Math.round(r.d.knock * 100)),
        text: pts.map(shortName), textposition: "top center", textfont: { size: 11, color: t.ink },
        marker: {
          size: pts.map((r) => (r.id === selected ? 17 : 11)),
          color: pts.map((r) => t.outcome[r.d.outcome] || t.outcome.null),
          opacity: pts.map((r) => (anySel && r.id !== selected ? 0.45 : 1)),
          line: { width: pts.map((r) => (r.id === selected ? 3 : 1)), color: pts.map((r) => (r.id === selected ? t.accent : t.line)) },
        },
        hovertemplate: "%{text}<br>%{y} % knock-down<br>+%{x:.1f} % CO&#8322;<extra></extra>",
      }], layout(t, { xaxis: { title: "Extra crew CO₂ (% points)", rangemode: "tozero" }, yaxis: { title: "Knock-down (%)", range: [0, 108] } }));
    }
  }

  // ---------------------------------------------------------------- load
  async function load() {
    const fparam = params.get("f");
    const f = decodeFactors(fparam);
    if (!f) { fail(fparam ? "Sweep settings could not be read" : "No sweep settings"); return; }
    factors = f;
    renderHead();
    let sweepRes, libRes;
    try {
      [sweepRes, libRes] = await Promise.all([
        fetch("/api/sim/sweep", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ factors: f }) }),
        fetch("/api/sim/library"),
      ]);
      if (!sweepRes.ok) {
        let detail = ""; try { const j = await sweepRes.json(); detail = j.detail || j.error || ""; } catch (e) { /* ignore */ }
        fail("The run library could not answer this sweep", String(detail)); return;
      }
      if (!libRes.ok) { fail("The run library is not available"); return; }
      data = await sweepRes.json();
      library = await libRes.json();
    } catch (e) { fail("Could not reach the run library", e && e.message); return; }
    mock = sweepRes.headers.get("X-Sim-Mock") === "1" || libRes.headers.get("X-Sim-Mock") === "1" || !!library.mock;
    library.byId = {};
    for (const r of library.runs || []) library.byId[r.id] = r;
    control = library.byId.ext_control || (library.runs || []).find((r) => r.group === "control") || null;
    if (!control) { try { const r = await fetch("/api/sim/run/ext_control"); if (r.ok) control = await r.json(); } catch (e) { /* no control */ } }

    rows = (data.rows || []).map((r) => Object.assign({}, r, { d: {} }));
    // columns: the swept factors plus any factor that differs between the returned runs
    const differs = (k) => new Set(rows.map((r) => JSON.stringify(runValue(r, k)))).size > 1;
    cols = FACTOR_ORDER.filter((k) => (factors[k] && factors[k].length > 1) || differs(k));
    if (!cols.length) cols = ["ext_position"];
    for (const r of rows) r.d = derive(r);
    for (const c of data.missing || []) rows.push({ combo: c, d: {} });
    sortRows();
    renderHead();
    if (!rows.length) { $("doe-msg").innerHTML = `<div class="mir-note warn">No runs</div>`; return; }
    $("doe-grid").hidden = false;
    const runRows = rows.filter((r) => !r.combo);
    const want = params.get("sel");
    selected = runRows.find((r) => r.id === want) ? want : runRows.length ? (runRows.find((r) => r.d.done) || runRows[0]).id : null;
    renderHead();
    renderTable();
    const first = library.byId[selected];
    frame().src = "/mir/viewer/?embed=1&q=both" + (first && first.flow ? "&scenario=" + encodeURIComponent(selected) : "");
    showScenario();
    drawCharts();
  }
  load();
})();
