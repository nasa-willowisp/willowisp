// Run card (global SimRunCard): one run's outcome, label, metric tiles, heat release against the
// no-discharge control and the tracer note. Classic script; load after sim_state.js.
//   SimRunCard.render(host, {run, control, mock})   replaces host's content; run and control carry "series"
//                                                   (control may be null); mock adds the Synthetic data badge
//   SimRunCard.renderHead(host, {run, mock, title?}) title line, badges, tiles, tracer note (no chart)
//   SimRunCard.renderChart(host, {run, control, y?}) the plot alone: a Y select over the series the run has
//                                                   (heat release, crew CO₂, crew O₂, Soyuz-hatch visibility) and the
//                                                   chart of y (default heat release) against the control's
//   SimRunCard.ySeries(run)                         [{id, label, unit, key, scale}] for the series the run carries
//   SimRunCard.notSimulated(host, settingText)      "<settingText> not simulated yet", nothing else
//   SimRunCard.outcomeOf(run)                       "out" | "relit" | "reduced" | "none" | null
(function () {
  "use strict";
  const esc = SimState.esc;
  const DASH = "–";
  const TRACER = "Candle O₂ is a tracer and does not feed the flame: a best case for the extinguisher.";

  // metrics.outcome when present, else derived from the timing metrics (null = unknown).
  function outcomeOf(run) {
    const m = run.metrics || {}, ext = run.params && run.params.ext;
    if (m.outcome != null) return m.outcome;
    if (!ext) return null;
    if (m.t_out_after_discharge_s != null) return m.reignited_s != null ? "relit" : "out";
    if (m.mean_hrr_after_discharge_kw != null) return m.mean_hrr_after_discharge_kw < 0.5 * (run.params.hrr_kw || 20) ? "reduced" : "none";
    return null;
  }

  const fin = (v) => typeof v === "number" && isFinite(v);
  const fmt = (v, d, unit, scale) => (fin(v) ? (v * (scale || 1)).toFixed(d) + " " + unit : DASH);
  const tile = (k, v) => `<div><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div></div>`;

  function tiles(run) {
    const m = run.metrics || {}, ext = run.params && run.params.ext;
    const head = ext
      ? tile("Knock-down", fmt(m.knockdown_pct, 0, "%", 100)) + tile("Agent used", fmt(m.agent_kg, 2, "kg"))
      : tile("Peak fire size", fmt(m.peak_hrr_kw, 1, "kW"));
    return head +
      tile("Crew CO₂ at core hatch", fmt(m.core_hatch_max_co2, 2, "%", 100)) +
      tile("Crew O₂ at core hatch", fmt(m.core_hatch_min_o2, 1, "%", 100)) +
      tile("Soyuz-hatch visibility", fmt(m.soyuz_hatch_min_vis_m, 1, "m"));
  }

  // The plot's Y choices: the first listed series key the run carries, one entry per quantity.
  // CO₂ and O₂ arrive as fractions; the plot shows percent.
  const Y_OPTIONS = [
    { id: "hrr", label: "Heat release", unit: "kW", keys: ["hrr"], title: "Heat release" },
    { id: "co2", label: "Crew CO₂", unit: "%", keys: ["core_hatch_co2", "crew_co2", "co2"], pct: true, title: "Crew CO₂ at the core hatch" },
    { id: "o2", label: "Crew O₂", unit: "%", keys: ["core_hatch_o2", "crew_o2", "o2"], pct: true, title: "Crew O₂ at the core hatch" },
    { id: "vis", label: "Soyuz-hatch visibility", unit: "m", keys: ["soyuz_hatch_visibility", "soyuz_hatch_vis", "visibility", "vis"], title: "Soyuz-hatch visibility" },
  ];
  const usable = (a) => Array.isArray(a) && a.length > 1;
  const seriesOf = (r, o) => {
    const sr = r && r.series;
    const k = sr && o.keys.find((x) => usable(sr[x]));
    if (!k) return null;
    const pts = sr[k], f = o.pct && Math.max.apply(null, pts.map((p) => Math.abs(p[1]))) <= 1.5 ? 100 : 1;
    return f === 1 ? pts : pts.map((p) => [p[0], p[1] * f]);
  };
  function ySeries(run) { return Y_OPTIONS.filter((o) => seriesOf(run, o)); }

  function chart(run, control, yId) {
    const opt = Y_OPTIONS.find((o) => o.id === yId) || Y_OPTIONS[0];
    const pts = seriesOf(run, opt);
    if (!pts) return "";
    const ctrl = control && control.id !== run.id ? seriesOf(control, opt) : null;
    const ext = run.params && run.params.ext;
    const W = 520, H = 170, L = 36, R = 10, T = 8, B = 22;
    const all = ctrl ? pts.concat(ctrl) : pts;
    const tmax = Math.max.apply(null, all.map((p) => p[0])) || 1;
    const top = Math.max.apply(null, all.map((p) => p[1]));
    const stepY = opt.id === "hrr" ? 5 : top > 20 ? 5 : top > 4 ? 1 : 0.5;   // round the axis up to a tidy step
    const ymax = Math.max(stepY, Math.ceil(top / stepY) * stepY);
    const x = (t) => L + (t / tmax) * (W - L - R), y = (v) => T + (1 - v / ymax) * (H - T - B);
    const path = (a) => a.map((p, i) => (i ? "L" : "M") + x(p[0]).toFixed(1) + " " + y(p[1]).toFixed(1)).join("");
    let s = `<svg class="sim-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opt.title)} over time">`;
    if (ext && fin(ext.start_s)) {
      const w = Math.max(2, x(ext.start_s + (ext.duration_s || 0)) - x(ext.start_s));
      s += `<rect x="${x(ext.start_s).toFixed(1)}" y="${T}" width="${w.toFixed(1)}" height="${H - T - B}" fill="var(--agent-soft)" stroke="var(--agent-line)"/>`;
    }
    [0, ymax / 2, ymax].forEach((v) => { s += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="${L - 4}" y="${y(v) + 3}" text-anchor="end">${stepY < 1 ? v.toFixed(1) : Math.round(v)}</text>`; });
    const step = tmax > 400 ? 120 : 60;
    for (let t = 0; t <= tmax; t += step) s += `<text x="${x(t)}" y="${H - 6}" text-anchor="middle">${t}</text>`;
    s += `<text x="${W - R}" y="${H - 6}" text-anchor="end">s</text><text x="${L + 2}" y="${T + 9}">${esc(opt.unit)}</text>`;
    if (ctrl) s += `<path d="${path(ctrl)}" fill="none" stroke="var(--muted)" stroke-width="1.6" stroke-dasharray="5 4"/>`;
    s += `<path d="${path(pts)}" fill="none" stroke="var(--fire)" stroke-width="2"/></svg>`;
    s += `<div class="sim-legend"><span><i></i>this run</span>` +
      (ctrl ? `<span><i class="d"></i>no discharge</span>` : "") +
      (ext ? `<span><i class="s"></i>discharge</span>` : "") + `</div>`;
    return s;
  }

  function head(opts) {
    const run = opts.run, ext = run.params && run.params.ext;
    const out = outcomeOf(run), o = SimState.OUTCOME[out];
    const badge = !ext ? `<span class="mir-badge none">No discharge</span>`
      : o ? `<span class="mir-badge ${o.badge}">${esc(o.label)}</span>` : "";
    return `<div class="mir-row">${badge}${opts.mock ? '<span class="mir-badge mock">Synthetic data</span>' : ""}</div>
      <h3>${esc(opts.title || run.label || run.id)}</h3>
      <div class="mir-kv">${tiles(run)}</div>`;
  }

  // The whole card: head, chart, tracer note.
  function render(host, opts) {
    host.innerHTML = `<div class="sim-card">${head(opts)}${chart(opts.run, opts.control)}<div class="sim-note">${esc(TRACER)}</div></div>`;
  }
  // The head alone (title, badges, one row of tiles, tracer note); opts.title replaces the run's label.
  function renderHead(host, opts) {
    host.innerHTML = `<div class="sim-card">${head(opts)}<div class="sim-note">${esc(TRACER)}</div></div>`;
  }
  // The plot alone: Y select (only series the run has) over the chart of opts.y against the control's.
  // The choice is kept while the same run stays on screen; a new run starts at heat release.
  function renderChart(host, opts) {
    const have = ySeries(opts.run);
    let y = have.some((o) => o.id === opts.y) ? opts.y : have.length ? have[0].id : "hrr";
    const draw = () => {
      host.innerHTML = (have.length
        ? `<label class="sim-ysel">Y <select aria-label="Y axis">${have.map((o) => `<option value="${o.id}"${o.id === y ? " selected" : ""}>${esc(o.label)}</option>`).join("")}</select></label>`
        : "") + chart(opts.run, opts.control, y);
      const sel = host.querySelector("select");
      if (sel) sel.onchange = () => { y = sel.value; draw(); const again = host.querySelector("select"); if (again) again.focus(); };
    };
    draw();
  }

  function notSimulated(host, settingText) {
    host.innerHTML = `<div class="sim-empty">${esc(settingText)} not simulated yet</div>`;
  }

  window.SimRunCard = { render, renderHead, renderChart, notSimulated, outcomeOf, ySeries };
})();
