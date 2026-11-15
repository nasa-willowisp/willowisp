// Run workbench (global SimWorkbench): the result of one run as a single screen on one clock. Top row: the 3D viewer
// (left) and the field map with its cell inspector (right); below, a grid of small charts. Classic script; load after
// sim_state.js, sim_runcard.js, sim_viewer.js and sim_fields.js (mounted with multi: all three cuts as one ortho view). Styles: sim_workbench.css.
//
//   const wb = SimWorkbench.mount(host, {run, control, runs, mock, title, name?, point?, baselineHrr?});
//     run      the run on screen; run.fields = {meta, data, vel, series} (URLs) when it has field data
//     control  the no-discharge run (or null); drawn dashed in the charts
//     runs     every run of the library (index copy); the others besides run and control are drawn faint in the heat-release chart
//     mock     adds the Synthetic data badge to the run card; name = the experiment name (else the part of title before " · ", else the run's label);
//              point = the nozzle point [x, y, z] in m (else run.params.ext.xyz); baselineHrr = mean heat release (kW) of the no-discharge baseline
//              over the same window (else computed from control.series)
//   wb.setTime(t)   moves the 3D view, the field map and the chart cursors to t (s); wb.time is the clock
//   wb.destroy()    mounting again on the same host destroys the earlier workbench first
//   SimWorkbench.chartSpecs({run, control, series, controlSeries, others})   the chart grid as data: [{id, title, legend?, charts:
//                   [{title, unit, series, band, zero, legend?, wide?}]}] (series.json objects in, SimRunCard.miniChart's options out)
//
// One clock: the 3D playback, the field slider/play and a click in an enlarged chart all move the same time; none echoes back.
// A click (or Enter) on a small chart opens it enlarged in a popup (SimChartZoom, sim_chartzoom.js): hover readout of
// every named line, ‹ › / arrow keys to the other charts, Esc to close.
(function () {
  "use strict";

  const MOON = () => (window.SimCase && window.SimCase.isMoon ? window.SimCase : null);   // Moon: its own probe list and labels
  const MIR_PROBES = ["core_ro", "core_hatch", "module_center", "flame_base", "opposite_wall", "soyuz_hatch", "soyuz_om", "soyuz_dm"];
  const probeList = () => (MOON() ? MOON().probes.map((p) => p.id) : MIR_PROBES);
  const probeName = (id) => { const m = MOON(), p = m && m.probes.find((q) => q.id === id); return p ? p.label : words(id); };
  const PROBE_COL = [1, 2, 3, 4, 5, 6, 7, 8].map((i) => `var(--sw-s${i})`);   // series palette: tokens in sim_workbench.css
  const QTY = [["temperature", "Temperature"], ["visibility", "Visibility"], ["oxygen", "O₂"], ["o2_jet", "Candle O₂"], ["carbon_monoxide", "CO"], ["agent", "CO₂ agent"]];
  const BUDGET = [["HRR", "var(--sw-s4)"], ["Q_RADI", "var(--sw-s6)"], ["Q_CONV", "var(--sw-s2)"], ["Q_COND", "var(--sw-s3)"], ["Q_TOTAL", "var(--sw-s1)"]];
  const ACCENT = "var(--accent)", CTRL = "var(--muted)";
  const words = (n) => n.replace(/_/g, " ");
  const cap = (n) => n.charAt(0) + n.slice(1).toLowerCase();
  const col = (T, n) => (T && T.cols ? T.cols.indexOf(n) : -1);
  const pts = (T, j, k) => T.data.map((r) => [r[0], r[j] * (k || 1)]);
  const unitOf = (u) => (u === "mol/mol" ? "%" : u === "C" ? "°C" : u || "");
  const probeOf = (c) => { const q = QTY.find(([k]) => c.endsWith("_" + k)); return q ? c.slice(0, -q[0].length - 1) : ""; };

  function chartSpecs(o) {
    const S = o.series, C = o.controlSeries && o.control && o.run && o.control.id !== o.run.id ? o.controlSeries : null;
    const ext = o.run && o.run.params && o.run.params.ext, out = [];
    const band = ext && isFinite(ext.start_s) ? [ext.start_s, ext.start_s + (ext.duration_s || 0)] : null;
    const chart = (title, unit, series, extra) => Object.assign({ title, unit, series, band }, extra);
    const ctrlLine = (T, j) => (C && C[T] && j >= 0 ? { pts: pts(C[T], j), color: CTRL, w: 1.3, dash: "4 3" } : null);
    if (!S) return out;

    const H = S.hrr, jh = col(H, "HRR"), heat = [];
    if (H && jh >= 0) {
      const series = [];
      (o.others || []).forEach((r) => { const T = r.series && r.series.hrr, j = col(T, "HRR"); if (j >= 0) series.push({ pts: pts(T, j), color: CTRL, w: 1, op: 0.3 }); });
      const c = ctrlLine("hrr", col(C && C.hrr, "HRR")); if (c) series.push(c);
      series.push({ pts: pts(H, jh), color: ACCENT, w: 1.8 });
      heat.push(chart("Heat release rate", "kW", series, { zero: true }));
      const budget = BUDGET.filter(([n]) => col(H, n) >= 0);
      heat.push(chart("Energy budget", "kW", budget.map(([n, c2]) => ({ pts: pts(H, col(H, n)), color: c2, w: 1.4 })), { legend: budget.slice() }));
    }
    if (heat.length) out.push({ id: "heat", title: "Heat release and energy", charts: heat });

    const flows = H ? H.cols.map((c2, j) => [c2, j]).filter(([c2]) => /^MLR_/.test(c2)) : [];
    if (flows.length) out.push({ id: "flows", title: "Mass flows", charts: flows.map(([c2, j]) => chart("Mass flow " + words(c2.slice(4).toLowerCase()), "kg/s", [{ pts: pts(H, j), color: ACCENT, w: 1.5 }])) });

    const D = S.devc;
    if (D && D.cols) {
      const present = probeList().filter((p) => D.cols.some((c2) => c2.indexOf(p + "_") === 0));
      D.cols.forEach((c2) => { const p = probeOf(c2); if (p && present.indexOf(p) < 0) present.push(p); });
      const charts = [];
      QTY.forEach(([q, label]) => {
        const j0 = D.cols.findIndex((c2) => c2.endsWith("_" + q));
        if (j0 < 0) return;
        const k = D.units[j0] === "mol/mol" ? 100 : 1, series = [];
        present.forEach((p, i) => { const j = col(D, p + "_" + q); if (j >= 0) series.push({ pts: pts(D, j, k), color: PROBE_COL[i % PROBE_COL.length], w: 1.4 }); });
        charts.push(chart(label, unitOf(D.units[j0]), series, { zero: q !== "oxygen" && q !== "temperature" }));
      });
      if (charts.length) out.push({ id: "probes", title: "Probes", legend: present.map((p, i) => [probeName(p), PROBE_COL[i % PROBE_COL.length]]), charts });
    }

    const M = S.mass;
    if (M && M.cols) {
      out.push({ id: "mass", title: "Gas mass" + (C ? " against no discharge" : ""), charts: M.cols.map((c2, j) => [c2, j]).filter(([c2, j]) => j && !/^LUMPED/.test(c2)).map(([c2, j]) => {
        const series = [], cc = ctrlLine("mass", col(C && C.mass, c2));
        if (cc) series.push(cc);
        series.push({ pts: pts(M, j), color: ACCENT, w: 1.6 });
        return chart(c2 === "Total" ? "Total gas" : words(cap(c2)), unitOf((M.units && M.units[j]) || "kg"), series, { zero: true });
      }) });
    }
    return out;
  }

  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const base = (url) => String(url).replace(/[^/]*$/, "");
  const legendHtml = (l) => l.map(([n, c]) => `<span><i style="background:${SimState.esc(c)}"></i>${SimState.esc(n)}</span>`).join("");

  // The other runs' series documents, found through the meta.json file list.
  function othersOf(run, control, runs) {
    const f = run.fields;
    if (!f || !f.meta) return Promise.resolve([]);
    const ids = (runs || []).filter((r) => r && r.id !== run.id && !(control && r.id === control.id) && r.status === "done").map((r) => r.id);
    if (!ids.length) return Promise.resolve([]);
    return fetch(f.meta).then((r) => (r.ok ? r.json() : null)).catch(() => null).then((meta) => Promise.all(ids.map((id) => {
      const name = meta && meta.files && meta.files[id] && meta.files[id].series;
      if (!name) return null;
      return SimRunCard.loadSeries(base(f.meta) + name).then((j) => ({ id, series: SimRunCard.seriesDoc(j, { id }) }), () => null);
    }))).then((a) => a.filter((x) => x && x.series));
  }

  function mount(host, opts) {
    if (host.__wb) host.__wb.destroy();
    const run = opts.run, control = opts.control || null, hasFields = !!(run.fields && run.fields.data);
    let alive = true, clock = typeof opts.time === "number" ? opts.time : 0, viewer = null, fields = null, offField = null;
    const cursors = [];

    // run.flow: the 3D view has its own play bar, so the field map's play / time row is not needed (sim_layout.css)
    const root = el("div", "sw" + (run.flow ? " has-3d-time" : ""));
    root.innerHTML = `<section class="sw-head panel" aria-label="Run"></section>
      <div class="sw-top">
        <div class="sw-3d" role="region" aria-label="3D view"></div>
        <section class="sw-fields" aria-label="Field map and cell inspector"></section>
      </div>
      <section class="sw-charts panel" aria-label="Charts"><div class="sw-msg">Loading charts…</div></section>`;
    host.replaceChildren(root);
    const $ = (c) => root.querySelector(c);
    const head = $(".sw-head"), v3d = $(".sw-3d"), fieldsHost = $(".sw-fields"), charts = $(".sw-charts");

    SimRunCard.renderHead(head, { run, control, mock: opts.mock, title: opts.title, name: opts.name, point: opts.point, baselineHrr: opts.baselineHrr });

    // ---- the clock: whoever moves it tells the others; setTime on a part never calls back
    function moved(t, from) {
      if (!alive || typeof t !== "number" || !isFinite(t)) return;
      clock = t;
      if (from !== "fields" && fields) {                       // the map snaps to a saved time (none before its data loads)
        fields.setTime(t);
        const ft = fields.time;
        if (typeof ft === "number" && isFinite(ft)) clock = ft;
      }
      if (from !== "viewer" && viewer) viewer.setTime(clock);
      cursors.forEach((c) => c.setCursor(clock));
    }

    // ---- 3D
    viewer = SimViewer.mount(v3d, { q: "both" });
    const syncViewer = () => {
      viewer.highlight(run.params && run.params.ext ? run.params.ext.position : null);
      viewer.setScenario(run.flow ? run.id : null);
    };
    syncViewer();
    viewer.on("pick", syncViewer);                              // a run is open: the picked tag snaps back
    viewer.on("time", (t) => moved(t, "viewer"));

    // ---- field map and inspector
    if (hasFields) {
      fields = SimFields.mount(fieldsHost, { run, time: clock, multi: true });
      offField = fields.onTime((t) => moved(t, "fields"));
    } else {
      fieldsHost.appendChild(el("div", "sw-msg", "No field data for this run."));
    }

    // ---- charts: a click on a small chart opens it enlarged (sim_chartzoom.js); a click in the enlarged chart moves the clock
    let zoom = null, zoomItems = [], keyHtml = "";
    // a line's name for the popup's readout: its legend entry (by colour), else what its style says it is
    const nameOf = (c, sec, s) => {
      const hit = (c.legend || sec.legend || []).find(([, col]) => col === s.color);
      if (hit) return words(hit[0]);
      if (s.op != null) return null;                               // the faint other runs: drawn, not listed
      if (s.dash) return "no discharge";
      return s.color === ACCENT ? "this run" : null;
    };
    function openZoom(k) {
      if (!window.SimChartZoom || !alive) return;
      // the series palette is set on .sw; the popup sits outside it, so hand it the resolved colours
      const cs = getComputedStyle(root), vars = {};
      for (let n = 1; n <= 8; n++) vars["--sw-s" + n] = cs.getPropertyValue("--sw-s" + n).trim();
      const z = SimChartZoom.open({ items: zoomItems, index: k, time: clock, key: keyHtml, vars,
        onSeek: (t) => moved(t, "chart"), onClose: () => { const j = cursors.indexOf(proxy); if (j >= 0) cursors.splice(j, 1); if (zoom === z) zoom = null; } });
      const proxy = { setCursor: (t) => z.setCursor(t) };
      cursors.push(proxy); zoom = z;
    }
    function paintCharts(specs) {
      charts.replaceChildren();
      cursors.length = 0;
      if (zoom) zoom.close();
      zoomItems = [];
      specs.forEach((sec) => {
        const s = el("div", "sw-sec"), h = el("div", "sw-sech");
        h.appendChild(el("h4", null, sec.title));
        if (sec.legend) { const l = el("div", "sw-legend"); l.innerHTML = legendHtml(sec.legend); h.appendChild(l); }
        s.appendChild(h);
        const grid = el("div", "sw-grid");
        sec.charts.forEach((c) => {
          const k = zoomItems.push(Object.assign({}, c, { section: sec.title, legend: c.legend || sec.legend,
            series: c.series.map((x) => Object.assign({}, x, { name: nameOf(c, sec, x) })) })) - 1;
          const fig = SimRunCard.miniChart(Object.assign({}, c, { cursor: clock }));
          if (c.legend) { const l = el("div", "sw-legend"); l.innerHTML = legendHtml(c.legend); fig.appendChild(l); }
          fig.classList.add("zoomable");
          fig.tabIndex = 0;
          fig.setAttribute("role", "button");
          fig.setAttribute("aria-label", `Enlarge ${c.title}`);
          fig.title = "Click to enlarge";
          fig.addEventListener("click", () => openZoom(k));
          fig.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openZoom(k); } });
          cursors.push(fig); grid.appendChild(fig);
        });
        s.appendChild(grid);
        if (sec.id === "probes" && !MOON()) s.appendChild(el("div", "sw-note", SimRunCard.TRACER));
        charts.appendChild(s);
      });
      const key = el("div", "sw-key"), ext = run.params && run.params.ext, other = control && control.id !== run.id;
      keyHtml = `<span class="sw-key in-zoom"><span><i class="run"></i>this run</span>` +
        (other ? `<span><i class="ctrl"></i>no discharge</span><span><i class="oth"></i>other runs</span>` : "") +
        (ext ? `<span><i class="band"></i>discharge</span>` : "") + `</span>`;
      key.innerHTML = `<span><i class="run"></i>this run</span>` +
        (other ? `<span><i class="ctrl"></i>no discharge</span><span><i class="oth"></i>other runs</span>` : "") +
        (ext ? `<span><i class="band"></i>discharge</span>` : "") +
        `<span class="sw-hint">Click a chart to enlarge it</span>`;
      charts.prepend(key);
    }
    const url = run.fields && run.fields.series, plain = () => { if (alive) SimRunCard.renderChart(charts, { run, control }); };
    if (!url) plain();                                          // no series.json: the run card's own plot
    else {
      const cUrl = control && control.id !== run.id && control.fields && control.fields.series;
      Promise.all([SimRunCard.loadSeries(url), cUrl ? SimRunCard.loadSeries(cUrl).catch(() => null) : null, othersOf(run, control, opts.runs)]).then(([j, cj, others]) => {
        if (!alive) return;
        const specs = chartSpecs({ run, control, series: SimRunCard.seriesDoc(j, run), controlSeries: SimRunCard.seriesDoc(cj, control), others });
        if (specs.length) paintCharts(specs); else plain();
      }).catch(plain);
    }

    const api = {
      get time() { return clock; },
      setTime(t) { moved(t, "api"); },
      destroy() {
        if (!alive) return;
        alive = false;
        if (zoom) zoom.close();
        if (offField) offField();
        if (fields) fields.destroy();
        if (viewer) viewer.destroy();
        cursors.length = 0;
        if (host.__wb === api) host.__wb = null;
        if (root.parentNode) root.parentNode.removeChild(root);
      },
    };
    host.__wb = api;
    return api;
  }

  window.SimWorkbench = { mount, chartSpecs };
})();
