// DoE results page (/mir/doe?f&s&sel): the sweep inside the sim frame (sim_shell.js: top bar, run column, Q&A).
// Centre: banner (best run), "Backed by" PSI chips, two charts (or the 3D view), the run table. A row click selects
// the run (sel in the URL; the 3D view and both charts follow); Open ▸ on the selected row opens it on Main.
// f = sweep factors, s = Main's setup and question (SimState), sel = selected run id.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = SimState.esc;
  const params = new URLSearchParams(location.search);

  // Outcome badge (desk decision D3): the peak CO2 agent at the flame (flame_base probe, during the discharge).
  const OUTCOME = { reached: "Agent reached flame", partial: "Partial", missed: "Missed" };
  const AGENT_REACHED = 0.20, AGENT_PARTIAL = 0.05;   // FLEX CO2 level; 5-20 % is partial
  const FACTOR_NAME = {
    atmosphere: "Atmosphere", fan_on: "Cabin fan", hrr_kw: "Fire size", ext_position: "Spot",
    ext_agent: "Agent", ext_flow_l_s: "Flow", discharge_start_s: "Burst starts",
  };
  const FACTOR_ORDER = ["ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s", "fan_on", "hrr_kw", "atmosphere"];
  const BACKED = [["psi-69", "FLEX PSI-69"], ["psi-26", "BASS PSI-26"], ["saffire", "Saffire PSI-98–100"]];

  let library = null, data = {}, rows = [], factors = {}, cols = [], selected = null, mock = false, control = null;
  let flexPct = null, sweepEntry = null, viewer = null, view = "charts";

  // ---------------------------------------------------------------- links
  const fparam = params.get("f");
  const stateS = () => SimState.url("/mir/x").split("?s=")[1];
  const openHref = (id) => SimState.url("/mir/main", Object.assign(SimState.get(), { run: id }));
  // Dashboard: the sweep, the setup, the selected run, and d= for one dataset (none = every dataset the sweep cites)
  function dashHref(d) {
    const u = new URLSearchParams();
    u.set("f", fparam); u.set("s", stateS());
    if (selected) u.set("sel", selected);
    if (d) u.set("d", d);
    return "/mir/dashboard?" + u.toString();
  }

  const sh = SimShell.mount(document.body, {
    onRun: () => runCurrent(),
    getContextLabel: () => (sweepEntry ? `SWEEP${sweepEntry.n} · ${sweepEntry.runs} runs` : "Sweep"),
    exploreHref: () => dashHref(null),
    getSettings: () => {
      const s = SimState.get(), ext = s.devices.ext;
      return { env: "mir", ext: ext ? { position: ext.position, agent: ext.agent, flow_l_s: ext.flow_l_s } : null, fan_on: s.devices.fan_on, hrr_kw: SimState.FIXED.hrr_kw };
    },
  });
  sh.setView("sweep");
  const centre = sh.centre;
  centre.innerHTML = `<div class="doe-headrow"><span class="title" id="doe-title"></span>
      <span class="doe-tog" role="group" aria-label="View"><button type="button" id="doe-v-charts" aria-pressed="true">Charts</button><button type="button" id="doe-v-3d" aria-pressed="false">3D view</button></span></div>
    <div class="doe-msg" id="doe-msg"></div>
    <section class="panel doe-banner" id="doe-banner" hidden></section>
    <div class="doe-backed" id="doe-backed"></div>
    <div class="doe-charts" id="doe-grid" hidden>
      <section class="panel"><div class="panel-h"><h2>Fire effect vs crew cost</h2></div><div class="panel-b"><div class="doe-chart" id="doe-ch-sc"></div></div></section>
      <section class="panel"><div class="panel-h"><h2>Heat release vs control</h2></div><div class="panel-b"><div class="doe-chart" id="doe-ch-hrr"></div></div></section>
    </div>
    <div class="doe-3d" id="doe-3d" hidden></div>
    <section class="panel" id="doe-tablebox" hidden><div class="panel-b"><div class="mir-table-wrap" id="doe-table"></div></div></section>`;
  sh.renderSaved({ main: false, run: null, sweep: fparam });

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

  // ---------------------------------------------------------------- helpers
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
    d.control = !e;
    const start = e ? e.start_s : null;
    d.atJet = m.flame_base_max_agent;
    d.outcome = m.outcome in OUTCOME ? m.outcome : null;   // library value; else from the agent at the flame, none if unknown
    if (!d.outcome && e && num(d.atJet)) d.outcome = d.atJet >= AGENT_REACHED ? "reached" : d.atJet >= AGENT_PARTIAL ? "partial" : "missed";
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
    if (d.co2x === undefined && d.control && num(m.core_hatch_max_co2)) d.co2x = 0;   // the control is the reference: no excess over itself
    d.soyuzVis = m.soyuz_hatch_min_vis_m;
    d.hrr = m.mean_hrr_after_discharge_kw;
    d.hasRun = !!e;
    return d;
  }

  // done runs best first (agent at the flame, then least crew CO2), then runs not done, then missing combinations, the control last
  function sortRows() {
    const tier = (r) => (r.combo ? 2 : r.d.control ? 3 : r.d.done ? 0 : 1);   // the control row is pinned last
    rows.sort((a, b) => {
      if (tier(a) !== tier(b)) return tier(a) - tier(b);
      const ja = num(a.d.atJet) ? a.d.atJet : -1, jb = num(b.d.atJet) ? b.d.atJet : -1;
      if (ja !== jb) return jb - ja;
      const ca = num(a.d.co2x) ? a.d.co2x : 9, cb = num(b.d.co2x) ? b.d.co2x : 9;
      return ca - cb;
    });
  }

  const posLabel = (r) => cols.map((k) => levelText(k, runValue(r, k))).join(" · ") || r.label || r.id;
  const best = () => rows.find((r) => !r.combo && r.d.done && !r.d.control && r.d.outcome in OUTCOME) || rows.find((r) => !r.combo && r.d.done && !r.d.control);
  const soyuzMark = (d) => (num(d.soyuzVis) ? (d.soyuzVis >= 3 ? `<span class="doe-mark-ok" title="min ${d.soyuzVis} m">&#10003;</span>` : `<span class="doe-mark-no" title="min ${d.soyuzVis} m">&#10007;</span>`) : "");
  const outBadge = (d) => (d.control ? `<span class="mir-badge none">No discharge</span>` : d.outcome in OUTCOME ? `<span class="mir-badge ${d.outcome}">${OUTCOME[d.outcome]}</span>` : "");
  // above or below the FLEX limit (the agent value at the lowest-O2 FLEX test), from the run's agent at the jet
  const vsFlex = (d) => (flexPct != null && num(d.atJet) ? (d.atJet * 100 >= flexPct ? "above" : "below") : "");

  // ---------------------------------------------------------------- header, banner, Backed by
  function renderHead() {
    const n = sweepEntry ? sweepEntry.n : "";
    const runs = sweepEntry ? sweepEntry.runs : rows.filter((r) => !r.combo).length;
    $("doe-title").textContent = fparam && Object.keys(factors).length ? `SWEEP${n} · nozzle · ${runs} runs` : "Sweep";
    sh.setMock(mock);
  }
  function renderBackedBy() {
    $("doe-backed").innerHTML = BACKED.map(([d, t]) => `<a href="${esc(dashHref(d))}">${esc(t)}</a>`).join("");
  }
  function renderBanner() {
    const b = best(), box = $("doe-banner");
    box.hidden = !b;
    if (!b) return;
    box.innerHTML = `<b>best</b><span>${esc(posLabel(b))}</span>${outBadge(b.d)}` +
      (num(b.d.co2x) ? `<span class="m">crew CO&#8322; ${pct(b.d.co2x)}</span>` : "") + `<span class="m">Soyuz ${soyuzMark(b.d) || "–"}</span>`;
  }
  function fail(msg, detail) {
    renderHead();
    $("doe-msg").innerHTML = `<div class="mir-note warn"><b>${esc(msg)}</b>${detail ? "<br>" + esc(detail) : ""}</div>`;
  }

  // ---------------------------------------------------------------- table
  function renderTable() {
    const withJet = rows.some((r) => num(r.d.atJet));
    let h = `<table class="mir-table"><thead><tr>` + cols.map((k) => `<th>${esc(FACTOR_NAME[k] || k)}</th>`).join("") +
      `<th>Outcome</th><th>HRR kW</th><th>kg</th>${withJet ? "<th>At jet</th><th>vs FLEX</th>" : ""}<th>Crew CO&#8322;</th><th>Soyuz</th><th></th></tr></thead><tbody>`;
    for (const r of rows) {
      const d = r.d, show = d.done, on = r.id === selected;
      const cls = r.combo ? "doe-miss" : (on ? "sel" : "");
      h += r.combo ? `<tr class="${cls}">` : `<tr data-id="${esc(r.id)}" tabindex="0" class="${cls}" aria-selected="${on}">`;
      h += cols.map((k) => { const v = runValue(r, k); return `<td>${v === undefined ? "" : esc(levelText(k, v))}</td>`; }).join("");
      if (r.combo || !show) {
        h += `<td colspan="${6 + (withJet ? 2 : 0)}" style="color:var(--faint)">${r.status === "failed" ? "failed" : "not simulated yet"}</td>`;
      } else {
        h += `<td>${outBadge(d) || '<span class="mir-badge none">–</span>'}</td>` +
          `<td class="num">${num(d.hrr) ? d.hrr.toFixed(1) : ""}</td>` +
          `<td class="num">${num(d.agentKg) ? d.agentKg.toFixed(2) : ""}</td>` +
          (withJet ? `<td class="num">${num(d.atJet) ? d.atJet.toFixed(2) : ""}</td><td>${vsFlex(d)}</td>` : "") +
          `<td class="num">${num(d.co2x) ? pct(d.co2x) : ""}</td>` +
          `<td>${soyuzMark(d)}</td>`;
      }
      h += `<td>${on && !r.combo ? `<a class="open" href="${esc(openHref(r.id))}" data-open="${esc(r.id)}">Open &#9656;</a>` : ""}</td></tr>`;
    }
    $("doe-table").innerHTML = h + `</tbody></table>`;
    for (const tr of $("doe-table").querySelectorAll("tbody tr[data-id]")) {
      const go = () => select(tr.dataset.id);
      tr.addEventListener("click", (e) => { if (!e.target.closest("a.open")) go(); });
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
    }
    const op = $("doe-table").querySelector("a.open");
    if (op) op.addEventListener("click", () => {   // Open ▸ saves the run as an EXP entry; the setup is not changed
      const r = rows.find((x) => x.id === op.dataset.open), e = (r.params || {}).ext;
      SimState.remember({ id: r.id, label: r.label || r.id }, { fan_on: (r.params || {}).fan_on, ext: e ? { position: e.position } : null });
    });
  }

  // ---------------------------------------------------------------- 3D view (sim_viewer.js)
  function showScenario() {
    if (!viewer) return;
    const row = rows.find((r) => r.id === selected), e = row && row.params && row.params.ext;
    viewer.highlight(e ? e.position : null);
    viewer.setScenario(row && row.d.done && library.byId[row.id] && library.byId[row.id].flow ? row.id : null);
  }
  function setView(v) {
    view = v;
    $("doe-v-charts").setAttribute("aria-pressed", v === "charts"); $("doe-v-3d").setAttribute("aria-pressed", v === "3d");
    $("doe-grid").hidden = v !== "charts" || !rows.length; $("doe-3d").hidden = v !== "3d";
    if (v === "3d" && !viewer) { viewer = SimViewer.mount($("doe-3d"), { q: "both" }); showScenario(); }
    if (v === "charts") drawCharts();
  }
  $("doe-v-charts").onclick = () => setView("charts");
  $("doe-v-3d").onclick = () => setView("3d");

  function select(id) {
    selected = id;
    renderTable();
    try {
      const u = new URL(location.href); u.searchParams.set("sel", id);
      history.replaceState(null, "", u.pathname + u.search);
    } catch (e) { /* ignore */ }
    renderBackedBy();
    showScenario();
    drawCharts();
  }

  // ---------------------------------------------------------------- charts
  function css(name, fb) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fb; }
  function theme() {
    return { ink: css("--ink-2", "#b8bcc8"), line: css("--line", "#262a36"), muted: css("--muted", "#8a8fa0"), accent: css("--accent", "#ff9a4d"),
      fire: css("--fire", "#ff7a3d"), agent: css("--agent", "#5cc8ff") };
  }
  function layout(t, extra) {
    const ax = { gridcolor: t.line, zerolinecolor: t.line, linecolor: t.line };
    return Object.assign({
      paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
      font: { family: "Inter, system-ui, sans-serif", size: 12, color: t.ink },
      margin: { l: 52, r: 12, t: 8, b: 40 }, showlegend: false,
    }, extra, { xaxis: Object.assign({}, ax, extra.xaxis), yaxis: Object.assign({}, ax, extra.yaxis) });
  }
  function chartMsg(id, text) { if (window.Plotly) Plotly.purge(id); $(id).innerHTML = `<div class="doe-chart-note">${esc(text)}</div>`; }
  function plot(id, traces, lay) {
    const el = $(id);
    if (el.querySelector(".doe-chart-note")) el.innerHTML = "";
    Plotly.react(el, traces, lay, { displayModeBar: false, responsive: true });
  }

  function drawCharts() {
    if (view !== "charts" || !rows.length) return;
    if (!window.Plotly) { chartMsg("doe-ch-hrr", "Chart library not loaded"); chartMsg("doe-ch-sc", "Chart library not loaded"); return; }
    const t = theme(), done = rows.filter((r) => !r.combo && r.d.done && !r.d.control), b = best();
    const hot = (r) => r.id === selected || (!selected && b && r.id === b.id);   // selected or best run: --fire
    const colour = (r) => (hot(r) ? t.fire : t.agent);

    // fire effect (agent at the jet) vs crew cost (extra crew CO2); the FLEX limit dashed; the control a hollow dot
    const pts = done.filter((r) => num(r.d.atJet) && num(r.d.co2x));
    if (!pts.length) chartMsg("doe-ch-sc", "No computed runs");
    else {
      const traces = [{
        type: "scatter", mode: "markers+text", x: pts.map((r) => r.d.co2x * 100), y: pts.map((r) => r.d.atJet * 100),
        text: pts.map((r) => levelText(cols[0], runValue(r, cols[0])).split(" ")[0]), textposition: "top center", textfont: { size: 11, color: t.ink },
        marker: { size: pts.map((r) => (hot(r) ? 15 : 10)), color: pts.map(colour), line: { width: 1, color: t.line } },
        customdata: pts.map((r) => (num(r.d.knock) ? Math.round(r.d.knock * 100) : "–")),
        hovertemplate: "%{text}<br>%{y:.1f} % agent at jet<br>%{x:+.1f} % CO&#8322;<br>%{customdata} % knock-down<extra></extra>",
      }];
      if (control) traces.push({ type: "scatter", mode: "markers+text", x: [0], y: [0], text: ["ctl"], textposition: "top center", textfont: { size: 11, color: t.muted },
        marker: { size: 10, color: "rgba(0,0,0,0)", line: { width: 1.6, color: t.muted } }, hoverinfo: "skip" });
      const shapes = [], notes = [];
      if (flexPct != null) {
        shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, y0: flexPct, y1: flexPct, line: { color: t.accent, width: 1.4, dash: "dash" } });
        notes.push({ xref: "paper", x: 1, xanchor: "right", y: flexPct, yanchor: "bottom", text: "FLEX limit (context)", showarrow: false, font: { size: 11, color: t.accent } });
      }
      plot("doe-ch-sc", traces, layout(t, { shapes, annotations: notes,
        xaxis: { title: "crew CO₂ (% points)", rangemode: "tozero" }, yaxis: { title: "agent at jet (%)", rangemode: "tozero" } }));
    }

    // heat release of each run against the control (dashed); the selected or best run bold
    const withSeries = done.filter((r) => library.byId[r.id] && library.byId[r.id].series && library.byId[r.id].series.hrr);
    if (!withSeries.length) chartMsg("doe-ch-hrr", "No computed runs");
    else {
      const traces = withSeries.map((r) => {
        const s = library.byId[r.id].series.hrr, on = hot(r);
        return { x: s.map((p) => p[0]), y: s.map((p) => p[1]), type: "scatter", mode: "lines", name: posLabel(r),
          line: { color: colour(r), width: on ? 3 : 1.4 }, opacity: on ? 1 : 0.6,
          hovertemplate: "%{y:.1f} kW at %{x:.0f} s<extra>" + esc(posLabel(r)) + "</extra>" };
      });
      traces.sort((a, b2) => (a.line.width > b2.line.width) - (b2.line.width > a.line.width));
      if (control && control.series && control.series.hrr) {
        const c = control.series.hrr;
        traces.push({ x: c.map((p) => p[0]), y: c.map((p) => p[1]), type: "scatter", mode: "lines", name: "Control", line: { color: t.muted, width: 1.6, dash: "dash" }, hovertemplate: "%{y:.1f} kW at %{x:.0f} s<extra>Control</extra>" });
      }
      plot("doe-ch-hrr", traces, layout(t, { xaxis: { title: "s" }, yaxis: { title: "kW", rangemode: "tozero" } }));
    }
  }

  // ---------------------------------------------------------------- load
  async function load() {
    const f = SimState.decodeFactors(fparam);
    if (!f) { fail("This sweep link is not valid"); return; }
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
    try {   // the FLEX limit, from PSI-69 (mir_dashboard.js)
      const r = await fetch("/graph/data/psi-69.json");
      if (r.ok && window.MirDashboard) flexPct = window.MirDashboard.flexLimit("CO2", await r.json());
    } catch (e) { /* no line */ }

    rows = (data.rows || []).map((r) => Object.assign({}, r, { d: {} }));
    // columns: the swept factors plus any setup factor that differs between the returned runs (the agent, flow and
    // burst start differ only because the control has no extinguisher: they are not columns)
    const differs = (k) => new Set(rows.map((r) => JSON.stringify(runValue(r, k)))).size > 1;
    const ofExt = ["ext_agent", "ext_flow_l_s", "discharge_start_s"];
    cols = FACTOR_ORDER.filter((k) => (factors[k] && factors[k].length > 1) || (!ofExt.includes(k) && differs(k)));
    if (!cols.length) cols = ["ext_position"];
    for (const r of rows) r.d = derive(r);
    for (const c of data.missing || []) rows.push({ combo: c, d: {} });
    sortRows();
    const missing = num(data.missing_count) ? data.missing_count : (data.missing || []).length;
    sweepEntry = SimState.rememberSweep(fparam, rows.filter((r) => !r.combo).length + missing);
    sh.renderSaved({ main: false, run: null, sweep: fparam });
    sh.refreshContext();
    renderHead();
    if (!rows.length) { $("doe-msg").innerHTML = `<div class="mir-note warn">No runs</div>`; return; }
    const runRows = rows.filter((r) => !r.combo);
    const want = params.get("sel");
    selected = runRows.find((r) => r.id === want) ? want : runRows.length ? (runRows.find((r) => r.d.done) || runRows[0]).id : null;
    $("doe-tablebox").hidden = false;
    renderBanner(); renderBackedBy();
    renderTable();
    const listed = rows.filter((r) => r.combo).length;
    if (missing > listed) $("doe-msg").innerHTML = `<div class="mir-note">${listed} of ${missing} not simulated yet are listed.</div>`;   // the route caps the list
    setView(view);
    drawCharts();
  }
  load();
})();
