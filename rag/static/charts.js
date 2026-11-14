// Shared chart rendering for Willowisp (chat answers + Explore page). Needs Plotly (basic bundle).
// Colors come from CSS custom properties so light/dark both work; marks also differ by shape,
// so outcome is never encoded by color alone.
(function () {
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  const STATES = {
    burning:            { label: "Flame sustained",                      color: "--series-1", symbol: "circle",        size: 9 },
    quenched_below:     { label: "Survived to here, out at lower flow",  color: "--series-2", symbol: "triangle-down", size: 11 },
    extinguished:       { label: "Went out at this flow",                color: "--series-2", symbol: "x-thin-open",   size: 11 },
    blowoff:            { label: "Blown out at this flow",               color: "--series-3", symbol: "diamond",       size: 10 },
    no_sustained_flame: { label: "No sustained flame",                   color: "--neutral",  symbol: "circle-open",   size: 10 },
  };

  function hash(s) { let h = 0; for (const c of s) h = (h * 31 + c.charCodeAt(0)) | 0; return Math.abs(h); }

  function baseLayout(height) {
    const ink = css("--muted"), grid = css("--grid"), text = css("--ink");
    const axis = { gridcolor: grid, zerolinecolor: grid, linecolor: grid, tickfont: { color: ink, size: 12 },
                   titlefont: { color: ink, size: 13 }, automargin: true };
    return {
      height, margin: { l: 56, r: 16, t: 8, b: 48 }, paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
      font: { family: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif", color: text, size: 12.5 },
      hoverlabel: { bgcolor: css("--panel"), bordercolor: grid, font: { color: text, size: 13 } },
      legend: { orientation: "h", x: 0, y: 1.02, yanchor: "bottom", font: { color: ink, size: 12 } },
      xaxis: { ...axis }, yaxis: { ...axis }, dragmode: "zoom",
    };
  }
  const CONFIG = { displaylogo: false, responsive: true, modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d"] };

  // points: [{air_speed_cm_s, o2_pct, state, id, test, acronym, sample_label, sample_group, flow_direction, ...}]
  function flammabilityMap(el, points, opts = {}) {
    const traces = [];
    for (const [state, st] of Object.entries(STATES)) {
      const ps = points.filter((p) => p.state === state);
      if (!ps.length) continue;
      const color = css(st.color);
      traces.push({
        type: "scatter", mode: "markers", name: `${st.label} (${ps.length})`,
        x: ps.map((p) => p.air_speed_cm_s + ((hash(p.id) % 7) - 3) * 0.06),  // tiny jitter: separates repeats, < sensor resolution
        y: ps.map((p) => p.o2_pct),
        customdata: ps.map((p) => [p.air_speed_cm_s, p.o2_pct, `${p.acronym} ${p.test}`, p.sample_label, p.flow_direction, st.label]),
        hovertemplate: "<b>%{customdata[1]}% O₂ · %{customdata[0]} cm/s</b><br>%{customdata[2]} · %{customdata[3]}<br>%{customdata[4]} flow · %{customdata[5]}<extra></extra>",
        // open symbols are stroked with marker.color; filled ones get a thin surface ring for overlaps
        marker: { symbol: st.symbol, size: st.size, color,
                  line: st.symbol.includes("open") ? { color, width: 2 } : { color: css("--panel"), width: 1 } },
        _points: ps,
      });
    }
    const layout = baseLayout(opts.height || 420);
    layout.showlegend = opts.legend !== false;
    if (!layout.showlegend) layout.margin.t = 12;
    layout.xaxis.title = { text: "Air speed, cm/s (anemometer, ±0.5)" };
    layout.yaxis.title = { text: "O₂ at start of test, vol %" };
    layout.xaxis.rangemode = "tozero";
    const XMAX = opts.xmax ?? 22;
    const beyond = points.filter((p) => p.air_speed_cm_s > XMAX).length;
    if (beyond && !opts.fullRange) {
      layout.xaxis.range = [-0.8, XMAX];
      layout.xaxis.autorange = false;
    }
    layout.shapes = []; layout.annotations = [];
    if (typeof opts.highlight_o2 === "number") {
      layout.shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, y0: opts.highlight_o2, y1: opts.highlight_o2,
                           line: { color: css("--muted"), width: 1.5, dash: "dash" } });
      layout.annotations.push({ xref: "paper", x: 1, y: opts.highlight_o2, yanchor: "bottom", xanchor: "right",
                                text: `${opts.highlight_o2}% O₂`, showarrow: false, font: { color: css("--muted"), size: 12 } });
    }
    layout.shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, y0: 20.9, y1: 20.9, line: { color: css("--grid"), width: 1 } });
    layout.annotations.push({ xref: "paper", x: 1, xanchor: "right", y: 20.9, yanchor: "top", text: "Earth air 20.9%",
                              showarrow: false, font: { color: css("--muted"), size: 11 } });
    if (beyond && !opts.fullRange)
      layout.annotations.push({ xref: "paper", yref: "paper", x: 1, y: 0, xanchor: "right", yanchor: "bottom",
                                text: `+${beyond} point${beyond > 1 ? "s" : ""} above ${XMAX} cm/s · double-tap to show all`,
                                showarrow: false, font: { color: css("--muted"), size: 11 }, bgcolor: css("--panel") });
    Plotly.react(el, traces, layout, CONFIG);
    if (opts.onPick && !el._wwPick) {
      el._wwPick = true;
      el.on("plotly_click", (ev) => {
        const pt = ev.points && ev.points[0];
        if (pt) opts.onPick(pt.data._points[pt.pointIndex]);
      });
    }
  }

  // rows: [{sample_group, lowest_sustained, highest_failed, n, n_sustained, *_tests}]
  function o2Limits(el, rows, opts = {}) {
    rows = rows.slice().sort((a, b) => (a.lowest_sustained ?? 99) - (b.lowest_sustained ?? 99));
    const ys = rows.map((r) => `${r.sample_group} (${r.n})`);
    const blue = css("--series-1"), gray = css("--neutral");
    const seg = { type: "scatter", mode: "lines", hoverinfo: "skip", showlegend: false, line: { color: css("--grid"), width: 6 },
                  x: [], y: [] };
    rows.forEach((r, i) => {
      if (r.lowest_sustained != null && r.highest_failed != null) { seg.x.push(r.lowest_sustained, r.highest_failed, null); seg.y.push(ys[i], ys[i], null); }
    });
    const sus = rows.map((r, i) => [r, i]).filter(([r]) => r.lowest_sustained != null);
    const fail = rows.map((r, i) => [r, i]).filter(([r]) => r.highest_failed != null);
    const traces = [seg,
      { type: "scatter", mode: "markers", name: "Lowest O₂ with a sustained flame", x: sus.map(([r]) => r.lowest_sustained),
        y: sus.map(([, i]) => ys[i]), marker: { size: 12, color: blue, line: { color: css("--panel"), width: 2 } },
        customdata: sus.map(([r]) => (r.lowest_sustained_tests || []).join(", ")),
        hovertemplate: "<b>%{x}% O₂</b> lowest with a sustained flame<br>%{y}<br>tests: %{customdata}<extra></extra>" },
      { type: "scatter", mode: "markers", name: "Highest O₂ with no sustained flame", x: fail.map(([r]) => r.highest_failed),
        y: fail.map(([, i]) => ys[i]), marker: { size: 12, symbol: "circle-open", color: gray, line: { color: gray, width: 2.5 } },
        customdata: fail.map(([r]) => (r.highest_failed_tests || []).join(", ")),
        hovertemplate: "<b>%{x}% O₂</b> highest that failed to sustain<br>%{y}<br>tests: %{customdata}<extra></extra>" }];
    const layout = baseLayout(opts.height || Math.max(220, 70 + rows.length * 44));
    layout.margin.l = 8;
    layout.xaxis.title = { text: "O₂ at start of test, vol %" };
    layout.yaxis.autorange = "reversed";
    layout.yaxis.automargin = true;
    layout.shapes = [];
    if (typeof opts.highlight_o2 === "number")
      layout.shapes.push({ type: "line", yref: "paper", y0: 0, y1: 1, x0: opts.highlight_o2, x1: opts.highlight_o2,
                           line: { color: css("--muted"), width: 1.5, dash: "dash" } });
    Plotly.react(el, traces, layout, CONFIG);
  }

  // Every test in every investigation: pressure (log) vs O2, colour = fuel phase, hollow = Claude-extracted.
  const PHASES = { solid: ["Solid fuels", "--series-1"], liquid: ["Liquid / droplets", "--series-2"],
                   gas: ["Gaseous fuels", "--series-3"], unknown: ["Fuel phase not stated", "--neutral"] };
  function conditionsMap(el, tests, opts = {}) {
    const pts = tests.filter((t) => t.o2_pct != null && t.pressure_kpa != null && t.pressure_kpa > 0);
    const traces = [];
    for (const [ph, [label, color]] of Object.entries(PHASES)) {
      for (const verified of [true, false]) {
        const ps = pts.filter((t) => (t.fuel_phase || "unknown") === ph && !!t.verified === verified);
        if (!ps.length) continue;
        const c = css(color);
        traces.push({
          type: "scatter", mode: "markers", name: `${label}${verified ? " · verified" : ""} (${ps.length})`,
          x: ps.map((t) => t.pressure_kpa * (1 + ((hash(t.test_id + t.investigation) % 9) - 4) * 0.004)),
          y: ps.map((t) => t.o2_pct + ((hash(t.investigation + t.test_id) % 7) - 3) * 0.04),
          customdata: ps.map((t) => [t.acronym, t.test_id, t.fuel, t.o2_pct, t.pressure_kpa, t.outcome || "", verified ? "verified" : "Claude-extracted"]),
          hovertemplate: "<b>%{customdata[0]} %{customdata[1]}</b><br>%{customdata[2]}<br>%{customdata[3]}% O₂ · %{customdata[4]} kPa<br>%{customdata[5]}<br><i>%{customdata[6]}</i><extra></extra>",
          marker: { size: verified ? 7 : 8, color: verified ? c : "rgba(0,0,0,0)", opacity: verified ? 0.85 : 0.9,
                    line: { color: c, width: verified ? 0 : 1.6 } },
          _points: ps,
        });
      }
    }
    const refs = [["ISS cabin", 101.3, 20.9], ["Exploration atmosphere (Moon/Mars)", 56.5, 34]];
    traces.push({ type: "scatter", mode: "markers+text", name: "Mission atmospheres", x: refs.map((r) => r[1]), y: refs.map((r) => r[2]),
      text: refs.map((r) => r[0]), textposition: ["bottom right", "top right"], textfont: { color: css("--ink"), size: 12 },
      marker: { symbol: "star", size: 16, color: css("--warn"), line: { color: css("--panel"), width: 1.5 } }, hoverinfo: "skip" });
    const layout = baseLayout(opts.height || 460);
    layout.xaxis.type = "log";
    layout.xaxis.title = { text: "Pressure, kPa (log scale)" };
    layout.xaxis.tickvals = [10, 20, 50, 100, 200, 500, 1000];
    layout.yaxis.title = { text: "Oxygen, vol %" };
    layout.shapes = [{ type: "rect", xref: "x", yref: "y", x0: 45, x1: 70, y0: 30, y1: 38, line: { width: 1, color: css("--warn"), dash: "dot" },
                       fillcolor: "rgba(0,0,0,0)" }];
    layout.annotations = [{ xref: "paper", yref: "paper", x: 1, y: 0, xanchor: "right", yanchor: "bottom", showarrow: false,
      text: `${pts.length} of ${tests.length} tests state both O₂ and pressure`, font: { color: css("--muted"), size: 11 }, bgcolor: css("--panel") }];
    Plotly.react(el, traces, layout, CONFIG);
    if (opts.onPick && !el._wwPick) {
      el._wwPick = true;
      el.on("plotly_click", (ev) => { const pt = ev.points && ev.points[0]; if (pt && pt.data._points) opts.onPick(pt.data._points[pt.pointIndex]); });
    }
  }

  // ---- 3D: what one experiment tested, and where the asked-about condition sits -----------------------
  // The page loads Plotly's basic bundle (no 3D). The full bundle is a superset, so it is loaded once,
  // on first use, and replaces window.Plotly; charts drawn before keep working.
  const FULL = "https://cdnjs.cloudflare.com/ajax/libs/plotly.js/2.34.0/plotly.min.js";
  let fullLoading = null;
  function ensure3d() {
    if (window.Plotly && window.Plotly.__ww3d) return Promise.resolve();
    fullLoading = fullLoading || new Promise((ok, fail) => {
      const s = document.createElement("script");
      s.src = FULL; s.onload = () => { window.Plotly.__ww3d = true; ok(); }; s.onerror = () => fail(new Error("3D chart library failed to load"));
      document.head.append(s);
    });
    return fullLoading;
  }

  // 3D scatter supports only these symbols; shape and color both carry the category.
  const CAT = [["--series-1", "circle"], ["--series-2", "diamond"], ["--series-3", "square"], ["--neutral", "circle-open"],
               ["--accent", "cross"], ["--muted", "x"]];
  const AXES = ["x", "y", "z"];
  const axOf = (spec, k) => (typeof spec.axes[k] === "string" ? { title: spec.axes[k], unit: "" } : spec.axes[k]);
  const axTitle = (a) => a.title + (a.unit ? `, ${a.unit}` : "");
  const sig = (v) => (v == null ? "—" : String(+Number(v).toPrecision(3)));
  const withUnit = (a, v) => `${sig(v)}${a.unit ? (a.unit === "%" ? "%" : " " + a.unit) : ""}` +
    (a.alt ? ` (${sig(v * a.alt.factor)} ${a.alt.unit})` : "");
  const safe = (t) => String(t ?? "").replace(/</g, "&lt;");

  // Category groups (most common first, "not recorded" last, extras folded into "other"), shared by the 3D and flat views.
  function groups(spec) {
    const key = (p) => (p.c == null || p.c === "" ? "not recorded" : String(p.c));
    const counts = {};
    for (const p of spec.points) counts[key(p)] = (counts[key(p)] || 0) + 1;
    const cats = Object.keys(counts).sort((a, b) => (a === "not recorded") - (b === "not recorded") || counts[b] - counts[a]);
    const shown = cats.slice(0, CAT.length - 1);
    const names = [...shown, ...(cats.length > shown.length ? ["other"] : [])];
    return names.map((c, i) => {
      const [color, symbol] = c === "not recorded" || c === "other" ? ["--neutral", "circle-open"] : CAT[i];
      return { name: c, color: css(color), symbol, pts: spec.points.filter((p) => (shown.includes(key(p)) ? key(p) : "other") === c) };
    });
  }
  function hoverText(spec, p, extra) {
    return `<b>${safe(p.id)}</b>${p.tip ? "<br>" + safe(p.tip) : ""}` +
      AXES.filter((k) => spec.axes[k]).map((k) => `<br>${safe(axOf(spec, k).title)}: ${withUnit(axOf(spec, k), p[k])}`).join("") + (extra || "");
  }
  function queryText(spec) {
    const q = spec.query || {};
    return `<b>${safe(q.label || "Your question")}</b>` + AXES.filter((k) => spec.axes[k]).map((k) => `<br>${safe(axOf(spec, k).title)}: ` +
      (q[k] == null ? "not fixed by the question" : withUnit(axOf(spec, k), q[k]))).join("");
  }
  function ellipsoid(c, r, nu = 14, nv = 20) {
    const x = [], y = [], z = [];
    for (let i = 0; i <= nu; i++) for (let j = 0; j < nv; j++) {
      const u = Math.PI * i / nu, v = 2 * Math.PI * j / nv;
      x.push(c.x + r.x * Math.sin(u) * Math.cos(v)); y.push(c.y + r.y * Math.sin(u) * Math.sin(v)); z.push(c.z + r.z * Math.cos(u));
    }
    return { x, y, z };
  }

  // spec: {points:[{x,y,z,c,id,n,tip}], axes:{x,y,z:{title,unit,alt?}}, query:{x,y,z,label}, near_radius:{x,y,z}, nearest:[ids]}
  // opts.onPick(point) is called when a test dot is clicked.
  async function conditions3d(el, spec, opts = {}) {
    await ensure3d();
    const pts = spec.points, q = spec.query || {}, near = new Set(spec.nearest || []);
    const warn = css("--warn"), muted = css("--muted");
    const traces = [];
    for (const g of groups(spec)) {
      traces.push({ type: "scatter3d", mode: "markers", name: `${spec.color_by ? g.name : "tests"} (${g.pts.length})`,
        x: g.pts.map((p) => p.x), y: g.pts.map((p) => p.y), z: g.pts.map((p) => p.z),
        text: g.pts.map((p) => hoverText(spec, p)), hovertemplate: "%{text}<extra></extra>",
        marker: { size: 4, symbol: g.symbol, color: g.color, opacity: 0.9, line: { width: 0 } }, _points: g.pts });
    }
    const zs = pts.map((p) => p.z).concat(q.z != null ? [q.z] : []);
    const floor = Math.min(...zs);
    const np = pts.filter((p) => near.has(p.id));
    const drops = (list, color, width, name) => {
      const x = [], y = [], z = [];
      for (const p of list) { x.push(p.x, p.x, null); y.push(p.y, p.y, null); z.push(p.z, floor, null); }
      return { type: "scatter3d", mode: "lines", name, x, y, z, hoverinfo: "skip", showlegend: false, line: { color, width } };
    };
    if (np.length) {
      // depth cue: each nearby test is tied to the floor, where its O2 x pressure position can be read
      traces.push(drops(np, muted, 1.5, "drop lines"));
      traces.push({ type: "scatter3d", mode: "markers", name: `Nearby tests (${np.length})`,
        x: np.map((p) => p.x), y: np.map((p) => p.y), z: np.map((p) => p.z),
        text: np.map((p) => hoverText(spec, p, "<br><i>near the condition you asked about</i>")), hovertemplate: "%{text}<extra></extra>",
        marker: { size: 9, symbol: "circle-open", color: warn, line: { width: 3, color: warn } }, _points: np });
    }
    // the asked-about condition: a point, or a line along the axis the question leaves open
    const rng = (k) => { const v = pts.map((p) => p[k]); return [Math.min(...v), Math.max(...v)]; };
    const open = AXES.filter((k) => q[k] == null);
    if (open.length === 0) {
      const r = spec.near_radius;
      if (r) traces.push({ type: "mesh3d", name: "Nearby region", ...ellipsoid(q, r), alphahull: 0, color: warn, opacity: 0.08,
        hoverinfo: "skip", showlegend: true, flatshading: true, lighting: { ambient: 1, diffuse: 0, specular: 0 } });
      traces.push(drops([q], warn, 4, "drop line"));
      traces.push({ type: "scatter3d", mode: "markers", x: [q.x], y: [q.y], z: [floor], hoverinfo: "skip", showlegend: false,
        marker: { size: 6, symbol: "diamond-open", color: warn, line: { width: 2, color: warn } } });
      traces.push({ type: "scatter3d", mode: "markers", name: q.label || "Your question", x: [q.x], y: [q.y], z: [q.z],
        text: [queryText(spec)], hovertemplate: "%{text}<extra></extra>",
        marker: { size: 10, symbol: "diamond", color: warn, line: { width: 1, color: css("--panel") } } });
    } else if (open.length === 1) {
      const k = open[0], [a, b] = rng(k), at = (j, v) => (j === k ? v : q[j]);
      traces.push({ type: "scatter3d", mode: "lines", name: q.label || "Your question",
        x: [at("x", a), at("x", b)], y: [at("y", a), at("y", b)], z: [at("z", a), at("z", b)],
        text: [queryText(spec), queryText(spec)], hovertemplate: "%{text}<extra></extra>", line: { color: warn, width: 7 } });
    }
    const ink = css("--muted"), grid = css("--grid");
    const axis = (k) => ({ title: { text: axTitle(axOf(spec, k)), font: { color: css("--ink"), size: 12 } }, gridcolor: grid, zerolinecolor: grid,
      tickfont: { color: ink, size: 11 }, ticksuffix: axOf(spec, k).unit === "%" ? "%" : "", showbackground: false, showspikes: false });
    const layout = baseLayout(opts.height || 460);
    delete layout.xaxis; delete layout.yaxis;
    layout.margin = { l: 0, r: 0, t: 0, b: 0 };
    layout.scene = { xaxis: axis("x"), yaxis: axis("y"), zaxis: axis("z"), camera: { eye: { x: 1.55, y: -1.65, z: 0.75 } }, aspectmode: "cube" };
    layout.legend = { orientation: "h", x: 0, y: 1, yanchor: "top", font: { color: ink, size: 11.5 }, bgcolor: "rgba(0,0,0,0)" };
    Plotly.react(el, traces, layout, { ...CONFIG, modeBarButtonsToRemove: ["resetCameraLastSave3d", "orbitRotation", "tableRotation"] });
    if (opts.onPick && !el._wwPick) {
      el._wwPick = true;
      el.on("plotly_click", (ev) => { const pt = ev.points && ev.points[0]; const p = pt && pt.data._points && pt.data._points[pt.pointNumber]; if (p) opts.onPick(p); });
    }
  }

  // The same data as three flat views (x-y, x-z, y-z): easier to read exact positions than the 3D view.
  function conditionsSides(el, spec, opts = {}) {
    const q = spec.query || {}, near = new Set(spec.nearest || []), warn = css("--warn"), r = spec.near_radius || {};
    el.replaceChildren();
    const flat = !spec.axes.z;   // 2D chart: this is the whole chart, so it gets a legend and full size
    el.classList.toggle("one", flat);
    for (const [a, b] of flat ? [["x", "y"]] : [["x", "y"], ["x", "z"], ["y", "z"]]) {
      const div = document.createElement("div");
      el.append(div);
      const traces = groups(spec).map((g) => ({ type: "scatter", mode: "markers", name: `${spec.color_by ? g.name : "tests"} (${g.pts.length})`,
        x: g.pts.map((p) => p[a]), y: g.pts.map((p) => p[b]),
        text: g.pts.map((p) => hoverText(spec, p)), hovertemplate: "%{text}<extra></extra>",
        marker: { size: flat ? 9 : 6, symbol: g.symbol, color: g.symbol.includes("open") ? "rgba(0,0,0,0)" : g.color, opacity: flat ? 0.7 : 0.85,
                  line: { color: g.color, width: g.symbol.includes("open") ? 1.5 : 0 } }, _points: g.pts }));
      const np = spec.points.filter((p) => near.has(p.id));
      if (np.length) traces.push({ type: "scatter", mode: "markers", name: `${opts.ringLabel || "Nearby tests"} (${np.length})`, x: np.map((p) => p[a]), y: np.map((p) => p[b]),
        hoverinfo: "skip", marker: { size: flat ? 17 : 12, symbol: "circle-open", color: warn, line: { color: warn, width: 2 } } });
      const layout = baseLayout(flat ? opts.flatHeight || 440 : opts.height || 200);
      layout.showlegend = flat;
      layout.margin = flat ? { l: 56, r: 12, t: 8, b: 46 } : { l: 44, r: 8, t: 6, b: 38 };
      for (const [ax, k] of [[layout.xaxis, a], [layout.yaxis, b]]) {
        ax.title = { text: axTitle(axOf(spec, k)), font: { size: flat ? 13 : 11, color: css("--ink") }, standoff: 4 };
        ax.tickfont = { size: flat ? 12 : 10, color: css("--muted") }; ax.ticksuffix = axOf(spec, k).unit === "%" ? "%" : "";
        if (!flat) ax.nticks = 5;
      }
      if (flat && opts.compact) { layout.legend = { orientation: "h", x: 0, y: -0.2, yanchor: "top", font: { color: css("--muted"), size: 10.5 }, entrywidth: 0 }; layout.margin.b = 40; }   // small chart: legend under the plot
      layout.shapes = [];
      const line = { color: warn, width: 2, dash: "dash" };
      if (q[a] != null && q[b] != null) {
        if (r[a] && r[b]) layout.shapes.push({ type: "circle", x0: q[a] - r[a], x1: q[a] + r[a], y0: q[b] - r[b], y1: q[b] + r[b],
          fillcolor: warn, opacity: 0.09, line: { width: 0 }, layer: "below" });
        traces.push({ type: "scatter", mode: "markers", name: q.label || "Your question", x: [q[a]], y: [q[b]], text: [queryText(spec)],
          hovertemplate: "%{text}<extra></extra>", marker: { size: flat ? 18 : 13, symbol: "diamond", color: warn, line: { color: css("--panel"), width: 1.5 } } });
      } else if (q[a] != null) layout.shapes.push({ type: "line", x0: q[a], x1: q[a], yref: "paper", y0: 0, y1: 1, line });
      else if (q[b] != null) layout.shapes.push({ type: "line", y0: q[b], y1: q[b], xref: "paper", x0: 0, x1: 1, line });
      Plotly.react(div, traces, layout, { displaylogo: false, responsive: true, displayModeBar: false });
      if (opts.onPick) div.on("plotly_click", (ev) => { const pt = ev.points && ev.points[0]; const p = pt && pt.data._points && pt.data._points[pt.pointIndex]; if (p) opts.onPick(p); });
    }
  }

  // A clicked dot: the test's full row from its experiment table, shown in the page's <dialog id="dlg">.
  async function openExpRow(spec, p) {
    const d = await fetch(`/api/db/exp-row?investigation=${encodeURIComponent(spec.investigation)}&row=${p.n}`)
      .then((r) => (r.ok ? r.json() : null)).catch(() => null);
    const $ = (id) => document.getElementById(id);
    if (!d || !$("dlg")) return;
    $("dlg-title").textContent = `${d.acronym} ${p.id}${p.tip ? " · " + p.tip : ""}`;
    $("dlg-sub").textContent = `${d.investigation} · ${d.source}`;
    const file = (d.files || []).find((f) => f.includes("psi_tables/"));
    const link = $("dlg-pdf");
    if (file) {
      const [, acc, name] = file.match(/psi_tables\/([^/]+)\/(.+)$/);
      link.href = `/psi-table/${encodeURIComponent(acc)}/${encodeURIComponent(name)}`; link.textContent = "Open table ↗"; link.style.display = "";
    } else link.style.display = "none";
    const val = (v) => (typeof v === "number" ? String(+v.toPrecision(6)) : String(v));
    const body = $("dlg-body"); body.replaceChildren();
    const kv = document.createElement("div"); kv.className = "kv";
    for (const f of d.fields) {
      const k = document.createElement("div"), v = document.createElement("div");
      k.textContent = f.name; v.textContent = val(f.value);
      if (f.meaning) { const m = document.createElement("div"); m.className = "faint"; m.style.fontSize = "11.5px"; m.textContent = f.meaning; v.append(m); }
      kv.append(k, v);
    }
    body.append(kv);
    $("dlg").showModal();
  }

  // The whole experiment chart: axis / color pickers, the 3D view and the three flat views.
  // spec: a conditions_3d spec to start from (Ask page), or null with opts.investigation (Flight data page: default axes).
  // Changing a picker re-requests the points from the server; the asked-about condition is kept for axes it fixes.
  async function experimentChart(root, spec, opts = {}) {
    const inv = spec ? spec.investigation : opts.investigation;
    root.replaceChildren();
    const tools = document.createElement("div"), plot = document.createElement("div"), sides = document.createElement("div");
    tools.className = "chart-tools"; sides.className = "sides";
    root.append(tools, plot, sides);
    const onPick = (p) => openExpRow(state.spec, p);
    const state = { spec, filters: spec ? spec.filters || [] : [] };
    const draw = () => {
      if (opts.ring && opts.ring.length) {   // ring the tests an answer relied on (ids compared without spaces or punctuation)
        const want = new Set(opts.ring.map((t) => String(t).replace(/\W/g, "").toUpperCase()));
        state.spec.nearest = state.spec.points.filter((p) => want.has(String(p.id).replace(/\W/g, "").toUpperCase())).map((p) => p.id);
      }
      conditionsSides(sides, state.spec, { onPick, flatHeight: opts.height ? opts.height + 40 : 440, ringLabel: opts.ringLabel, compact: opts.compact });
      plot._wwPick = false; Plotly.purge(plot);
      if (opts.onSpec) opts.onSpec(state.spec);
      plot.hidden = !state.spec.axes.z;
      if (plot.hidden) return;
      return conditions3d(plot, state.spec, { height: opts.height || 400, onPick }).catch((e) => { plot.textContent = e.message; });
    };
    if (spec) draw();
    if (spec && !spec.columns) return;   // an answer saved before the pickers existed: show it as it was
    const cols = await fetch(`/api/db/exp-columns?investigation=${encodeURIComponent(inv)}`).then((r) => (r.ok ? r.json() : null)).catch(() => null);
    if (!cols || !cols.chartable) { if (!spec) root.textContent = "This experiment's table has too few numeric columns for a 3D chart."; return; }
    const sel = {};
    const picker = (key, label, options, value, none) => {
      const wrap = document.createElement("label"), s = document.createElement("select"), t = document.createElement("span");
      t.textContent = label; s.setAttribute("aria-label", label);
      if (none) s.append(new Option(none, ""));
      for (const o of options) s.append(new Option(o.label.length > 44 ? o.label.slice(0, 43) + "…" : o.label, o.column));
      if (value && ![...s.options].some((o) => o.value === value)) s.append(new Option(value, value));
      s.value = value || "";
      s.onchange = reload; sel[key] = s; wrap.append(t, s); tools.append(wrap);
    };
    const d = cols.defaults, cur = spec ? { ...spec.columns, color: spec.color_col } : d;
    if (!spec && d.filters) state.filters = d.filters;
    picker("x", "X axis", cols.numeric, cur.x); picker("y", "Y axis", cols.numeric, cur.y);
    picker("z", "Third axis", cols.numeric, spec ? cur.z : opts.start3d === false ? "" : cur.z, "none (flat 2D chart)");
    picker("color", "Color", cols.categorical, cur.color, "one color");
    const flame = cols.categorical.find((c) => c.column === "flame_type");
    if (flame && !spec) {  // ACME tables: chamber / burner columns swap meaning between flame types, so show one type at a time
      const wrap = document.createElement("label"), s = document.createElement("select"), t = document.createElement("span");
      t.textContent = "Flame type"; for (const v of flame.values) s.append(new Option(v, v));
      s.value = (state.filters.find((f) => f.column === "flame_type") || {}).value || flame.values[0];
      s.onchange = () => { state.filters = [{ column: "flame_type", op: "=", value: s.value }]; reload(); };
      wrap.append(t, s); tools.append(wrap);
    }
    async function reload() {
      const [x, y, z] = [sel.x.value, sel.y.value, sel.z.value];
      const chosen = [x, y, z].filter(Boolean);
      if (new Set(chosen).size < chosen.length) { tools.dataset.msg = "Pick different columns for each axis."; return; }
      delete tools.dataset.msg;
      const prev = state.spec || {};
      const q = new URLSearchParams({ investigation: inv, x, y, z, color: sel.color.value, filters: JSON.stringify(state.filters),
        q: JSON.stringify(prev.query_raw || {}), label: (prev.query || {}).label || "", title: prev.title || "" });
      const next = await fetch("/api/db/exp-points?" + q).then((r) => (r.ok ? r.json() : null)).catch(() => null);
      if (!next) { tools.dataset.msg = "Could not load those columns."; return; }
      if (!prev.query_raw || !Object.keys(prev.query_raw).length) next.query = { label: "" };  // nothing was asked about: no marker
      state.spec = next; draw();
    }
    if (!spec) reload();
  }

  // "What the nearby tests looked like": stop-motion of NASA's science-camera frames for the tests nearest the
  // asked-about condition. Frames are prepared on the server the first time a test is needed, so this polls until ready.
  function nearbyClips(el, spec) {
    const ids = (spec.nearest || []).map((t) => String(t).replace(/\s+/g, ""));
    if (!ids.length) { el.hidden = true; return; }
    const tips = Object.fromEntries(spec.points.map((p) => [String(p.id).replace(/\s+/g, ""), p]));
    const url = `/api/clips?investigation=${encodeURIComponent(spec.investigation)}&tests=${encodeURIComponent(ids.join(","))}`;
    const axes = AXES.filter((k) => spec.axes[k]);
    const box = el.querySelector(".flame-clips"), cards = new Map();
    let tries = 0;
    function player(c) {   // frames shown in turn, with the time since ignition; click to pause, drag the bar to scrub
      const wrap = document.createElement("div"), img = new Image(), t = document.createElement("span"), bar = document.createElement("input");
      wrap.className = "stopmo"; t.className = "t"; bar.type = "range"; bar.min = 0; bar.max = c.frames.length - 1; bar.value = 0;
      bar.setAttribute("aria-label", "Frame"); img.alt = `Flame in test ${c.test}`;
      for (const f of c.frames) new Image().src = f.url;   // preload
      let i = 0, playing = true;
      const show = (k) => { i = k; img.src = c.frames[k].url; t.textContent = `t = ${Math.max(0, c.frames[k].t).toFixed(0)} s`; bar.value = k; };
      const timer = setInterval(() => { if (playing && wrap.isConnected) show((i + 1) % c.frames.length); else if (!wrap.isConnected) clearInterval(timer); }, 450);
      img.onclick = () => { playing = !playing; wrap.classList.toggle("paused", !playing); };
      bar.oninput = () => { playing = false; wrap.classList.add("paused"); show(+bar.value); };
      show(0); wrap.append(img, t, bar);
      return wrap;
    }
    const render = (d) => {
      if (!d || !d.clips.length) { el.hidden = true; return; }
      el.hidden = false;
      for (const c of d.clips) {
        const prev = cards.get(c.test);
        if (prev && prev.dataset.status === c.status) continue;   // keep a playing card as it is
        const card = document.createElement("figure"), p = tips[c.test];
        card.dataset.status = c.status;
        const where = p ? axes.map((k) => withUnit(axOf(spec, k), p[k])).join(" · ") : "";
        const cap = document.createElement("figcaption");
        cap.innerHTML = `<b>${safe(d.acronym)} ${safe(c.test)}</b><span>${safe([c.fuel, where].filter(Boolean).join(" · "))}</span>` +
          `<span>${safe(c.outcome || "")}${c.flame_s ? ` after ${sig(c.flame_s)} s` : ""}</span>`;
        if (c.status === "ready") card.append(player(c));
        else {
          const w = document.createElement("div"); w.className = "clip-wait";
          w.textContent = c.status === "failed" ? "This test's images could not be prepared." : "Fetching frames from NASA's image archive… (under a minute, first time only)";
          card.append(w);
        }
        card.append(cap);
        if (prev) prev.replaceWith(card); else box.append(card);
        cards.set(c.test, card);
      }
      if (d.clips.some((c) => c.status === "queued" || c.status === "preparing") && tries++ < 60) setTimeout(load, 5000);
    };
    const load = () => fetch(url).then((r) => (r.ok ? r.json() : null)).then(render).catch(() => {});
    load();
  }

  // ---- evidence gathered from several experiments, on the two axes they share ---------------------------------
  // spec.points: [{acronym, test, fuel, phase, o2, p (kPa or null), out: burned|out|none|other, outcome, verified}]
  const EV_OUT = { burned: ["Kept burning", "--series-2"], out: ["Went out", "--series-1"], none: ["Never held a flame", "--neutral"], other: ["Lit, ending not recorded", "--faint"] };
  const EV_SYMBOLS = [["circle", "●"], ["diamond", "◆"], ["square", "■"], ["triangle-up", "▲"], ["cross", "✚"], ["triangle-down", "▼"], ["star", "★"], ["hexagon", "⬢"]];
  const EV_SHAPE = { gas: ["circle", "gas"], liquid: ["diamond", "liquid droplet"], solid: ["square", "solid"], unknown: ["cross", "fuel phase not stated"] };
  function evidenceMap(el, spec, opts = {}) {
    const pts = spec.points || [], asked = spec.asked || {};
    const ps = pts.map((t) => t.p).filter((v) => v > 0).concat(asked.p > 0 ? [asked.p] : []);
    const pmin = Math.min(40, ...ps), pmax = Math.max(120, ...ps), rail = pmin / 1.9;   // the strip for tests with no recorded pressure
    const missing = pts.some((t) => !(t.p > 0));
    const traces = [], order = (spec.groups || []).map((g) => g.investigation);   // shape = which experiment, in the order they are listed under the chart
    for (const [k, [label, color]] of Object.entries(EV_OUT)) {
      const g = pts.filter((t) => t.out === k);
      if (!g.length) continue;
      const c = css(color), hollow = k === "none";
      traces.push({ type: "scatter", mode: "markers", name: `${label} (${g.length})`,
        x: g.map((t) => t.o2 + ((hash(t.test + t.inv) % 9) - 4) * 0.035), y: g.map((t) => (t.p > 0 ? t.p * (1 + ((hash(t.inv + t.test) % 9) - 4) * 0.006) : rail)),
        text: g.map((t) => `<b>${safe(t.acronym)} ${safe(t.test)}</b><br>${safe(t.fuel || "")} · ${EV_SHAPE[t.phase] ? EV_SHAPE[t.phase][1] : t.phase}` +
          `<br>${sig(t.o2)}% O₂ · ${t.p > 0 ? sig(t.p) + " kPa (" + sig(t.p / 6.895) + " psi)" : "pressure not recorded"}<br>${safe(t.outcome || label)}` + (t.verified ? "" : "<br><i>read from a scan by Claude, unverified</i>")),
        hovertemplate: "%{text}<extra></extra>",
        marker: { size: 9, symbol: g.map((t) => EV_SYMBOLS[Math.max(0, order.indexOf(t.inv)) % EV_SYMBOLS.length][0] + (hollow ? "-open" : "")), color: c, opacity: 0.9,
                  line: { color: hollow ? c : css("--panel"), width: hollow ? 1.8 : 1 } }, _points: g });
    }
    const warn = css("--warn");
    const ringed = pts.filter((t) => t.used);   // tests the answer relied on
    if (ringed.length) traces.push({ type: "scatter", mode: "markers", name: `Used in the answer (${ringed.length})`, hoverinfo: "skip",
      x: ringed.map((t) => t.o2 + ((hash(t.test + t.inv) % 9) - 4) * 0.035), y: ringed.map((t) => (t.p > 0 ? t.p * (1 + ((hash(t.inv + t.test) % 9) - 4) * 0.006) : rail)),
      marker: { size: 17, symbol: "circle-open", color: css("--ink"), line: { color: css("--ink"), width: 1.8 } } });
    const RED = "#ff3b3b";   // the query: always a red X
    if (asked.o2 != null && asked.p > 0) traces.push({ type: "scatter", mode: "markers+text", name: (asked.label || "Your question") + (asked.defaulted ? "" : ""), x: [asked.o2], y: [asked.p],
      text: [asked.label || "Your question"], textposition: "top center", textfont: { color: css("--ink"), size: 12 },
      hovertemplate: `<b>${safe(asked.label || "Your question")}</b><br>${sig(asked.o2)}% O₂ · ${sig(asked.p)} kPa (${sig(asked.p / 6.895)} psi)<extra></extra>`,
      marker: { symbol: "x", size: 17, color: RED, line: { color: RED, width: 3.5 } } });
    const layout = baseLayout(opts.height || 430);
    layout.xaxis.title = { text: "Oxygen around the flame, vol %" };
    layout.yaxis.type = "log"; layout.yaxis.title = { text: "Pressure, kPa" };
    const ticks = [20, 30, 50, 70, 100, 150, 200, 300, 500].filter((v) => v >= pmin * 0.9 && v <= pmax * 1.15);
    layout.yaxis.tickvals = (missing ? [rail] : []).concat(ticks); layout.yaxis.ticktext = (missing ? ["not<br>recorded"] : []).concat(ticks.map(String));
    layout.yaxis.range = [Math.log10((missing ? rail : pmin) / 1.25), Math.log10(pmax * 1.25)];
    layout.shapes = []; layout.annotations = [];
    if (missing) layout.shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, y0: pmin / 1.35, y1: pmin / 1.35, line: { color: css("--grid"), width: 1 } });
    const line = { color: "#ff3b3b", width: 1.2, dash: "dot" };
    if (asked.o2 != null) layout.shapes.push({ type: "line", yref: "paper", y0: 0, y1: 1, x0: asked.o2, x1: asked.o2, line });
    if (asked.p > 0) layout.shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, y0: asked.p, y1: asked.p, line });
    layout.legend.font.size = 11.5;
    if (opts.compact) { layout.margin = { l: 48, r: 8, t: 4, b: 40 }; layout.legend = { orientation: "h", x: 0, y: 1.01, yanchor: "bottom", font: { color: css("--muted"), size: 10.5 } }; layout.xaxis.title.font = layout.yaxis.title.font = { size: 11.5, color: css("--muted") }; }
    Plotly.react(el, traces, layout, opts.compact ? { ...CONFIG, displayModeBar: false } : CONFIG);
    if (opts.onPick && !el._wwPick) { el._wwPick = true; el.on("plotly_click", (ev) => { const pt = ev.points && ev.points[0]; const t = pt && pt.data._points && pt.data._points[pt.pointIndex]; if (t) opts.onPick(t); }); }
  }

  window.WW = { evidenceMap, EV_SHAPE, EV_SYMBOLS, nearbyClips, STATES, PHASES, flammabilityMap, o2Limits, conditionsMap, conditions3d, conditionsSides, experimentChart, openExpRow };
})();
