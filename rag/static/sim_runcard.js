// Run card (global SimRunCard): one run's outcome, label, metric tiles, heat release against the
// no-discharge control and the tracer note. Classic script; load after sim_state.js.
//   SimRunCard.render(host, {run, control, mock})   replaces host's content; run and control carry "series"
//                                                   (control may be null); mock adds the Synthetic data badge
//   SimRunCard.renderHead(host, {run, control?, mock, name?, title?, point?, baselineHrr?})
//                                                   the setup as labelled fields (experiment name, extinguisher position, agent, flow, discharge start,
//                                                   fan, hatches, fire) and the key results with units (heat release against the baseline, crew CO₂,
//                                                   crew min O₂, agent mass, jet speed, time out); the Synthetic data badge when mock. No outcome badge.
//   SimRunCard.renderChart(host, {run, control, y?}) the plot alone: a Y select over the series the run has
//                                                   (heat release, crew CO₂, crew O₂, Soyuz-hatch visibility) and the
//                                                   chart of y (default heat release) against the control's
//                                                   When run.fields.series (series.json) is there, its columns join the select, grouped
//                                                   (HRR and energy, mass flows, probes, domain mass).
//   SimRunCard.ySeries(run)                         [{id, label, unit, key, scale}] for the series the run carries
//   SimRunCard.notSimulated(host, settingText)      "<settingText> not simulated yet", nothing else
//   SimRunCard.miniChart({title, unit, series, zero, tmax, band, cursor, onSeek})   a small multiple: <figure class="sw-chart"> with a title, the
//                                                   lines (series = [{pts: [[t, y]], color, w, dash, op}], later ones on top), the discharge
//                                                   band [t0, t1] and a time cursor; fig.setCursor(t) moves it, onSeek(t) is called on a click.
//                                                   big: true draws the enlarged chart (900 x 380, more ticks, "time (s)", ylabel on
//                                                   the y axis, a hover line):
//                                                   fig.timeAt(clientX) -> t, fig.setHover(t | null)
//   SimRunCard.loadSeries(url) / seriesDoc(json, run)   the series.json of a run (fetched once) and the object of that run in it
//   SimRunCard.TRACER                                the candle O₂ tracer note (text)
(function () {
  "use strict";
  const esc = SimState.esc;
  const MOON = () => (window.SimCase && window.SimCase.isMoon ? window.SimCase : null);   // Moon: its own rows and tiles (sim_case.js)
  const DASH = "–";
  const TRACER = "Candle O₂ is a tracer and does not feed the flame: a best case for the extinguisher.";

  const fin = (v) => typeof v === "number" && isFinite(v);
  const fmt = (v, d, unit, scale) => (fin(v) ? (v * (scale || 1)).toFixed(d) + " " + unit : DASH);
  const first = (m, keys) => { for (const k of keys) if (fin(m[k])) return m[k]; return null; };
  const MINUS = "\u2212";
  const num = (v, d) => (v < 0 ? MINUS : "") + Math.abs(v).toFixed(d);

  // ---- setup fields: label muted, value bright
  const field = (k, v) => `<div class="sw-f"><span class="k">${esc(k)}</span><span class="v">${esc(v)}</span></div>`;
  const AGENT = { CO2: "CO₂", N2: "N₂", H2O: "water", water: "water" };
  function positionText(run, opts) {
    const ext = run.params && run.params.ext;
    if (!ext) return "none";
    const p = (opts.point && opts.point.length >= 3 ? opts.point : ext.xyz);
    const xyz = Array.isArray(p) && p.length >= 3 && p.every(fin) ? "(" + p.slice(0, 3).map((x) => num(x, 2)).join(", ") + ") m" : (ext.position ? String(ext.position) : DASH);
    return xyz + (ext.aim ? ", aim " + String(ext.aim).replace("-", MINUS) : "");
  }
  const hatchText = (v) => (v === "closed" ? "closed" : "open");
  function nameOf(run, opts) {
    if (opts.name) return String(opts.name);
    const t = opts.title ? String(opts.title).split(" \u00b7 ")[0] : "";
    return t || SimState.runLabel(run);
  }
  // Moon: Experiment name, Gravity, Heat release, Burn, Fan (no extinguisher, no hatches)
  function moonFields(run, opts) {
    const p = run.params || {};
    const row = [
      field("Experiment name", nameOf(run, opts)),
      field("Gravity", fin(p.gravity_m_s2) ? SimState.levelText("gravity_m_s2", p.gravity_m_s2) : DASH),
      field("Heat release", fin(p.hrr_kw) ? p.hrr_kw + " kW" : DASH),
      field("Burn", fin(p.burn_s) ? p.burn_s + " s" : DASH),
      field("Fan", p.fan_on == null ? DASH : p.fan_on === false ? "off" : "on"),
    ];
    return `<div class="sw-fl">${row.join("")}</div>`;
  }
  function fields(run, control, opts) {
    if (MOON()) return moonFields(run, opts);
    const p = run.params || {}, ext = p.ext, cp = control && control.id !== run.id ? control.params || null : null;
    // two lines: the run and its extinguisher, then its timing, the cabin and the fire
    const line1 = [
      field("Experiment name", nameOf(run, opts)),
      field("Extinguisher position", positionText(run, opts)),
      field("Agent", ext ? AGENT[ext.agent] || ext.agent || DASH : "none"),
      field("Flow", ext && fin(ext.flow_l_s) ? ext.flow_l_s + " L/s" : DASH),
    ];
    const rows = [
      field("Discharge start", ext && fin(ext.start_s) ? ext.start_s + " s" : DASH),
      field("Fan", p.fan_on === false ? "off" : "on"),
      field("Core hatch", hatchText(p.core_hatch)),
    ];
    // only when they differ from the baseline run (or the run has no baseline to compare with: show the fire plainly)
    const diff = (k) => !cp || cp[k] !== p[k];
    if (p.dm_hatch != null && diff("dm_hatch")) rows.push(field("Soyuz hatch", hatchText(p.dm_hatch)));
    if (fin(p.hrr_kw) && diff("hrr_kw")) rows.push(field("Heat release", p.hrr_kw + " kW"));
    if (fin(p.burn_s) && diff("burn_s")) rows.push(field("Burn", p.burn_s + " s"));
    return `<div class="sw-fl">${line1.join("")}</div><div class="sw-fl">${rows.join("")}</div>`;
  }

  // ---- results: tiles with units; "—" for a missing number, nothing invented
  const tile = (k, v, sub) => `<div class="sw-t"><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div>${sub ? `<div class="s">${esc(sub)}</div>` : ""}</div>`;
  const meanAfter = (pts, t0) => {
    const a = (pts || []).filter((q) => q[0] >= t0 && fin(q[1]));
    return a.length ? a.reduce((x, q) => x + q[1], 0) / a.length : null;
  };
  // Mean heat release of the baseline (no-discharge) run over the same window: opts.baselineHrr when given, else
  // the control's series from the discharge start, else the control's own after-discharge metric.
  function baselineHrr(run, control, opts) {
    if (fin(opts.baselineHrr)) return opts.baselineHrr;
    if (!control || control.id === run.id) return null;
    const ext = run.params && run.params.ext, hr = control.series && control.series.hrr;
    const v = ext && fin(ext.start_s) ? meanAfter(hr, ext.start_s) : null;
    return v != null ? v : first(control.metrics || {}, ["mean_hrr_after_discharge_kw"]);
  }
  // Moon tiles from the metrics a Moon run carries (peak_hrr_kw, <probe>_vis_below_3m_s, _max_temp_c, _min_vis_m, _min_o2);
  // a tile whose metric is missing is left out, the peak heat release shows a dash
  const MOON_TILES = [
    ["stair_top_vis_below_3m_s", "Smoke at stairwell top", 0, "s", 1, "run time when visibility first drops under 3 m (ignition at 30 s)"],
    ["airlock_hatch_vis_below_3m_s", "Smoke at airlock hatch", 0, "s", 1, "run time when visibility first drops under 3 m (ignition at 30 s)"],
    ["upper_ceiling_max_temp_c", "Max T upper ceiling", 0, "°C", 1],
    ["above_fire_max_temp_c", "Max T above the fire", 0, "°C", 1],
    ["airlock_hatch_min_vis_m", "Min visibility at airlock hatch", 1, "m", 1],
    ["upper_crew_min_o2", "Min O₂ upper level", 1, "%", 100],
  ];
  function moonTiles(run) {
    const m = run.metrics || {};
    return [tile("Peak heat release", fmt(m.peak_hrr_kw, 1, "kW"))]
      .concat(MOON_TILES.filter((t) => fin(m[t[0]])).map((t) => tile(t[1], fmt(m[t[0]], t[2], t[3], t[4]), t[5]))).join("");
  }
  function tiles(run, control, opts) {
    if (MOON()) return moonTiles(run);
    const m = run.metrics || {}, ext = run.params && run.params.ext;
    const out = [];
    const after = first(m, ["hrr_after", "mean_hrr_after_discharge_kw"]), base = baselineHrr(run, control, opts);
    if (ext) {
      const sub = fin(after) && fin(base) && base > 0 ? `vs ${base.toFixed(1)} kW baseline, ${(after - base) / base < 0 ? MINUS : "+"}${Math.abs((after - base) / base * 100).toFixed(0)} %`
        : fin(base) ? `vs ${base.toFixed(1)} kW baseline` : "";
      out.push(tile("Mean heat release after discharge", fmt(after, 1, "kW"), sub));
    } else out.push(tile("Peak heat release", fmt(first(m, ["peak_hrr", "peak_hrr_kw"]), 1, "kW")));
    out.push(tile("Crew CO₂ (peak)", fmt(first(m, ["crew_co2", "core_hatch_max_co2"]), 2, "%", 100)));
    out.push(tile("Crew O₂ (min)", fmt(first(m, ["crew_min_o2", "core_hatch_min_o2"]), 1, "%", 100)));
    if (ext) {
      out.push(tile("Agent mass", fmt(m.agent_kg, 2, "kg")));
      const js = m.jet_speed_at_flame_cm_s;
      out.push(tile("Jet speed at the flame", fmt(js, 1, "m/s", 0.01)));
      out.push(tile("Agent at the flame (peak)", fmt(first(m, ["agent_at_jet", "flame_base_max_agent"]), 0, "%", 100)));
      out.push(tile("Time to extinguish", fmt(first(m, ["t_out", "t_out_after_discharge_s"]), 0, "s")));
    }
    out.push(tile("Max T module centre / core hatch", tempPair(m.module_center_max_temp_c, m.core_hatch_max_temp_c)));
    out.push(tile("Soyuz-hatch visibility (min)", fmt(m.soyuz_hatch_min_vis_m, 1, "m")));
    return out.join("");
  }
  // Crew-side temperature (desk decision D4): the hottest the module centre and the core hatch get, not the flame.
  const tempPair = (a, b) => (fin(a) || fin(b) ? (fin(a) ? Math.round(a) : DASH) + " / " + (fin(b) ? Math.round(b) : DASH) + " °C" : DASH);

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

  // Extra Y choices: every column of the run's series.json (fields.series), grouped.
  const QTY = { temperature: "temperature", visibility: "visibility", oxygen: "O₂", o2_jet: "candle O₂", carbon_monoxide: "CO", agent: "CO₂" };
  const GROUPS = ["HRR and energy", "Mass flows", "Probes", "Domain mass"];
  const nice = (x) => { const e = Math.pow(10, Math.floor(Math.log10(x))), f = x / e; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * e; };
  const words = (n) => n.replace(/_/g, " ");
  function extraOptions(S) {
    const out = [];
    const add = (group, tbl, j, label, k) => {
      if (!tbl || j < 0) return;
      const pct = tbl.units && tbl.units[j] === "mol/mol", f = pct ? 100 : k || 1;
      out.push({ id: "x:" + group + ":" + tbl.cols[j], extra: true, group, label, unit: pct ? "%" : (tbl.units && tbl.units[j]) || "", title: label,
        col: tbl.cols[j], table: tbl.__key, pts: tbl.data.map((r) => [r[0], r[j] * f]) });
    };
    const tables = (key) => { const t = S[key]; if (t && Array.isArray(t.cols) && Array.isArray(t.data)) { t.__key = key; return t; } return null; };
    const hrr = tables("hrr"), devc = tables("devc"), mass = tables("mass");
    if (hrr) hrr.cols.forEach((c, j) => { if (j && !/^MLR_/.test(c)) add(GROUPS[0], hrr, j, c.replace(/_/g, " ")); });
    if (hrr) hrr.cols.forEach((c, j) => { if (/^MLR_/.test(c)) add(GROUPS[1], hrr, j, "Mass flow " + words(c.slice(4).toLowerCase())); });
    if (devc) devc.cols.forEach((c, j) => {
      if (!j) return;
      const q = Object.keys(QTY).find((k) => c.endsWith("_" + k));
      add(GROUPS[2], devc, j, q ? words(c.slice(0, -q.length - 1)) + " · " + QTY[q] : words(c));
    });
    if (mass) mass.cols.forEach((c, j) => { if (j && !/^LUMPED/.test(c)) add(GROUPS[3], mass, j, c === "Total" ? "Total gas" : words(c.charAt(0) + c.slice(1).toLowerCase())); });
    return out;
  }
  // series.json holds one object per run id, or one run directly.
  const seriesDoc = (j, run) => (j && j.hrr ? j : j && run && j[run.id] ? j[run.id] : j && Object.keys(j).length === 1 ? j[Object.keys(j)[0]] : null);
  const docs = new Map();
  function loadSeries(url) {
    if (!docs.has(url)) {
      docs.set(url, fetch(url).then((r) => { if (!r.ok) throw new Error(String(r.status)); return r.json(); }));
      docs.get(url).catch(() => docs.delete(url));
    }
    return docs.get(url);
  }
  const ptsOfExtra = (S, o) => {
    const t = S && S[o.table], j = t ? t.cols.indexOf(o.col) : -1;
    if (j < 0) return null;
    const f = t.units && t.units[j] === "mol/mol" ? 100 : 1;
    return t.data.map((r) => [r[0], r[j] * f]);
  };

  function chart(run, control, yId, more) {
    const opt = (more || []).find((o) => o.id === yId) || Y_OPTIONS.find((o) => o.id === yId) || Y_OPTIONS[0];
    const pts = opt.extra ? opt.pts : seriesOf(run, opt);
    if (!pts) return "";
    const ctrl = opt.extra ? (opt.ctrl || null) : control && control.id !== run.id ? seriesOf(control, opt) : null;
    const ext = run.params && run.params.ext;
    const W = 520, H = 170, L = opt.extra ? 44 : 36, R = 10, T = 8, B = 22;
    const all = ctrl ? pts.concat(ctrl) : pts;
    const tmax = Math.max.apply(null, all.map((p) => p[0])) || 1;
    const top = Math.max.apply(null, all.map((p) => p[1])), bot = Math.min.apply(null, all.map((p) => p[1]));
    const stepY = opt.id === "hrr" ? 5 : top > 20 ? 5 : top > 4 ? 1 : 0.5;   // round the axis up to a tidy step
    const ymax = opt.extra ? (top > 0 ? nice(top) : 1) : Math.max(stepY, Math.ceil(top / stepY) * stepY);
    const ymin = opt.extra && bot < 0 ? -nice(-bot) : 0;
    const tick = (v) => (opt.extra ? String(+v.toPrecision(3)) : stepY < 1 ? v.toFixed(1) : String(Math.round(v)));
    const x = (t) => L + (t / tmax) * (W - L - R), y = (v) => T + (1 - (v - ymin) / (ymax - ymin)) * (H - T - B);
    const path = (a) => a.map((p, i) => (i ? "L" : "M") + x(p[0]).toFixed(1) + " " + y(p[1]).toFixed(1)).join("");
    let s = `<svg class="sim-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opt.title)} over time">`;
    if (ext && fin(ext.start_s)) {
      const w = Math.max(2, x(ext.start_s + (ext.duration_s || 0)) - x(ext.start_s));
      s += `<rect x="${x(ext.start_s).toFixed(1)}" y="${T}" width="${w.toFixed(1)}" height="${H - T - B}" fill="var(--agent-soft)" stroke="var(--agent-line)"/>`;
    }
    [ymin, (ymin + ymax) / 2, ymax].forEach((v) => { s += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="${L - 4}" y="${y(v) + 3}" text-anchor="end">${tick(v)}</text>`; });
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
    const run = opts.run, control = opts.control || null;
    return `<div class="sw-hh"><span class="sw-ht">Experiment setup</span>${opts.mock ? '<span class="mir-badge mock">Synthetic data</span>' : ""}</div>
      <div class="sw-fields-grid">${fields(run, control, opts)}</div>
      <details class="sw-res"${resultsOpen() ? " open" : ""}><summary class="sw-rh">Results<span class="sw-rsum">${esc(headline(run, control, opts))}</span></summary>
      <div class="sw-tiles">${tiles(run, control, opts)}</div></details>`;
  }

  // Results is a toggle (closed by default, to keep the run's head short); the choice is kept for every run
  // (localStorage "sw-results-open"). Closed, its line still says the main number: heat release against the baseline.
  const RES_KEY = "sw-results-open";
  function resultsOpen() { try { return localStorage.getItem(RES_KEY) === "1"; } catch (e) { return false; } }
  if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("toggle", (e) => {
    const d = e.target;
    if (d && d.classList && d.classList.contains("sw-res")) { try { localStorage.setItem(RES_KEY, d.open ? "1" : "0"); } catch (x) { /* this page only */ } }
  }, true);
  function headline(run, control, opts) {
    const m = run.metrics || {}, ext = run.params && run.params.ext;
    if (MOON()) return "heat release peak " + fmt(m.peak_hrr_kw, 1, "kW") + " · min O₂ upper level " + fmt(m.upper_crew_min_o2, 1, "%", 100);
    if (!ext) return "heat release peak " + fmt(first(m, ["peak_hrr", "peak_hrr_kw"]), 1, "kW");
    const after = first(m, ["hrr_after", "mean_hrr_after_discharge_kw"]), base = baselineHrr(run, control, opts);
    const pct = fin(after) && fin(base) && base > 0 ? `, ${(after - base) / base < 0 ? MINUS : "+"}${Math.abs((after - base) / base * 100).toFixed(0)} % vs baseline` : "";
    return "heat release " + fmt(after, 1, "kW") + pct + " · crew O₂ min " + fmt(first(m, ["crew_min_o2", "core_hatch_min_o2"]), 1, "%", 100);
  }

  // The whole card: head, chart, tracer note.
  function render(host, opts) {
    host.innerHTML = `<div class="sim-card">${head(opts)}${chart(opts.run, opts.control)}${MOON() ? "" : `<div class="sim-note">${esc(TRACER)}</div>`}</div>`;
  }
  // The head alone (title, badges, one row of tiles, tracer note); opts.title replaces the run's label.
  function renderHead(host, opts) {
    host.innerHTML = `<div class="sim-card">${head(opts)}${MOON() ? "" : `<div class="sim-note">${esc(TRACER)}</div>`}</div>`;
  }
  // The plot alone: Y select (only series the run has) over the chart of opts.y against the control's.
  // The choice is kept while the same run stays on screen; a new run starts at heat release.
  function renderChart(host, opts) {
    const base = ySeries(opts.run);
    let more = [], y = base.some((o) => o.id === opts.y) ? opts.y : base.length ? base[0].id : "hrr";
    const my = {};   // identifies this render: a later renderChart on the same host drops the late series
    host.__yChart = my;
    const draw = () => {
      const groups = GROUPS.map((g) => more.filter((o) => o.group === g)).filter((a) => a.length);
      const opt = (o) => `<option value="${esc(o.id)}"${o.id === y ? " selected" : ""}>${esc(o.label)}</option>`;
      host.innerHTML = (base.length || more.length
        ? `<label class="sim-ysel">Y <select aria-label="Y axis">${base.map(opt).join("")}${groups.map((a) => `<optgroup label="${esc(a[0].group)}">${a.map(opt).join("")}</optgroup>`).join("")}</select></label>`
        : "") + chart(opts.run, opts.control, y, more);
      const sel = host.querySelector("select");
      if (sel) sel.onchange = () => { y = sel.value; draw(); const again = host.querySelector("select"); if (again) again.focus(); };
    };
    draw();
    const url = opts.run && opts.run.fields && opts.run.fields.series;
    if (!url) return;
    const ctrlUrl = opts.control && opts.control.id !== opts.run.id && opts.control.fields && opts.control.fields.series;
    Promise.all([loadSeries(url), ctrlUrl ? loadSeries(ctrlUrl).catch(() => null) : null]).then(([j, cj]) => {
      if (host.__yChart !== my) return;
      const S = seriesDoc(j, opts.run), CS = seriesDoc(cj, opts.control);
      if (!S) return;
      more = extraOptions(S);
      if (CS) more.forEach((o) => { o.ctrl = ptsOfExtra(CS, o); });
      const had = host.querySelector("select");
      const focused = had && document.activeElement === had;
      draw();
      if (focused) { const again = host.querySelector("select"); if (again) again.focus(); }
    }).catch(() => {});
  }

  // ---- small multiples (the run workbench): one quantity, a few lines, a shared time cursor
  const tick = (v) => { const a = Math.abs(v); return a >= 100 ? v.toFixed(0) : a >= 1 ? String(+v.toFixed(1)) : a === 0 ? "0" : String(+v.toPrecision(2)); };
  function miniChart(o) {
    const big = !!o.big;
    const W = big ? 900 : 260, H = big ? 380 : 112, L = big ? (o.ylabel ? 76 : 58) : 34, R = big ? 16 : 6, T = big ? 10 : 5, B = big ? 36 : 16;
    const lines = (o.series || []).filter((s) => s && s.pts && s.pts.length > 1);
    let lo = Infinity, hi = -Infinity, tmax = o.tmax || 0;
    lines.forEach((s) => s.pts.forEach((p) => { if (fin(p[1])) { lo = Math.min(lo, p[1]); hi = Math.max(hi, p[1]); } if (!o.tmax) tmax = Math.max(tmax, p[0]); }));
    if (!fin(lo)) { lo = 0; hi = 1; }
    if (o.zero && lo > 0) lo = 0;
    if (hi - lo < 1e-12) { hi += 1; lo -= o.zero ? 0 : 1; }
    const pad = (hi - lo) * 0.06; hi += pad; if (!(o.zero && lo === 0)) lo -= pad;
    tmax = tmax || 1;
    const x = (t) => L + (t / tmax) * (W - L - R), y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
    const path = (a) => a.map((p, i) => (i ? "L" : "M") + x(p[0]).toFixed(1) + " " + y(p[1]).toFixed(1)).join("");
    let g = "";
    if (o.band && fin(o.band[0])) g += `<rect x="${x(o.band[0]).toFixed(1)}" y="${T}" width="${Math.max(2, x(o.band[1]) - x(o.band[0])).toFixed(1)}" height="${H - T - B}" fill="var(--agent-soft)" stroke="var(--agent-line)" stroke-width=".6"/>`;
    const step = nice((hi - lo) / (big ? 6 : 2.5));
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) g += `<line x1="${L}" x2="${W - R}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" stroke="var(--line)"/><text x="${L - (big ? 8 : 4)}" y="${(y(v) + (big ? 4 : 3)).toFixed(1)}" text-anchor="end">${tick(v)}</text>`;
    const tstep = big ? (tmax > 400 ? 60 : 30) : tmax > 400 ? 120 : 60;
    for (let t = 0; t <= tmax; t += tstep) {
      if (big) g += `<line x1="${x(t).toFixed(1)}" x2="${x(t).toFixed(1)}" y1="${T}" y2="${H - B}" stroke="var(--line)" opacity=".5"/>`;
      g += `<text x="${x(t).toFixed(1)}" y="${H - (big ? 18 : 4)}" text-anchor="middle">${t}</text>`;
    }
    if (big) g += `<text class="ax" x="${((L + W - R) / 2).toFixed(1)}" y="${H - 3}" text-anchor="middle">time (s)</text>`;
    if (big && o.ylabel) {
      const cy = ((T + H - B) / 2).toFixed(1);
      g += `<text class="ax" x="14" y="${cy}" text-anchor="middle" transform="rotate(-90 14 ${cy})">${esc(o.ylabel)}</text>`;
    }
    lines.forEach((s) => { g += `<path d="${path(s.pts)}" fill="none" stroke="${s.color || "var(--accent)"}" stroke-width="${s.w || 1.5}"${s.dash ? ` stroke-dasharray="${s.dash}"` : ""}${s.op != null ? ` opacity="${s.op}"` : ""} stroke-linejoin="round"/>`; });
    g += `<line class="cur" x1="${x(0)}" x2="${x(0)}" y1="${T}" y2="${H - B}" stroke="var(--ink)" stroke-width="1.2" opacity=".8" visibility="hidden"/>`;
    if (big) g += `<line class="hov" x1="${x(0)}" x2="${x(0)}" y1="${T}" y2="${H - B}" stroke="var(--muted)" stroke-width="1" stroke-dasharray="3 3" visibility="hidden"/>`;
    const fig = document.createElement("figure");
    fig.className = "sw-chart" + (big ? " big" : "");
    fig.innerHTML = `<figcaption><b>${esc(o.title)}</b><span>${esc(o.unit || "")}</span></figcaption><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(o.title)} over time">${g}</svg>`;
    const svg = fig.querySelector("svg"), cur = fig.querySelector(".cur");
    fig.setCursor = (t) => {
      if (!fin(t)) return;
      const cx = x(Math.max(0, Math.min(tmax, t))).toFixed(1);
      cur.setAttribute("x1", cx); cur.setAttribute("x2", cx); cur.setAttribute("visibility", "visible");
    };
    if (fin(o.cursor)) fig.setCursor(o.cursor);
    fig.timeAt = (clientX) => {
      const r = svg.getBoundingClientRect(), px = (clientX - r.left) / r.width * W;
      return Math.max(0, Math.min(tmax, (px - L) / (W - L - R) * tmax));
    };
    const hov = fig.querySelector(".hov");
    fig.setHover = (t) => {
      if (!hov) return;
      if (!fin(t)) { hov.setAttribute("visibility", "hidden"); return; }
      const hx = x(Math.max(0, Math.min(tmax, t))).toFixed(1);
      hov.setAttribute("x1", hx); hov.setAttribute("x2", hx); hov.setAttribute("visibility", "visible");
    };
    if (typeof o.onSeek === "function") {
      svg.style.cursor = "crosshair";
      svg.addEventListener("click", (e) => o.onSeek(fig.timeAt(e.clientX)));
    }
    return fig;
  }

  function notSimulated(host, settingText) {
    host.innerHTML = `<div class="sim-empty">${esc(settingText)} not simulated yet</div>`;
  }

  window.SimRunCard = { render, renderHead, renderChart, miniChart, loadSeries, seriesDoc, notSimulated, ySeries, TRACER };
})();
