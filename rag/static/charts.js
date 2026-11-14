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

  const CAT = [["--series-1", "circle"], ["--series-2", "diamond"], ["--series-3", "square"], ["--neutral", "circle-open"],
               ["--accent", "cross"], ["--muted", "x"]];

  async function conditions3d(el, spec, opts = {}) {
    await ensure3d();
    const pts = spec.points, q = spec.query || {}, near = new Set(spec.nearest || []);
    const key = (p) => (p.c == null || p.c === "" ? "not recorded" : String(p.c));
    const counts = {};
    for (const p of pts) counts[key(p)] = (counts[key(p)] || 0) + 1;
    // most common categories first, "not recorded" last; anything past the 6 styles is drawn as "other"
    const cats = Object.keys(counts).sort((a, b) => (a === "not recorded") - (b === "not recorded") || counts[b] - counts[a]);
    const shown = new Set(cats.slice(0, CAT.length - 1));
    const group = (p) => (shown.has(key(p)) ? key(p) : "other");
    const traces = [];
    const hov = () => `<b>%{customdata}</b><br>${spec.axes.x}: %{x}<br>${spec.axes.y}: %{y}<br>${spec.axes.z}: %{z}`;
    [...shown, ...(cats.length > shown.size ? ["other"] : [])].forEach((c, i) => {
      const ps = pts.filter((p) => group(p) === c);
      const [color, symbol] = c === "not recorded" || c === "other" ? ["--neutral", "circle-open"] : CAT[i];
      traces.push({ type: "scatter3d", mode: "markers", name: `${spec.color_by ? c : "tests"} (${ps.length})`,
        x: ps.map((p) => p.x), y: ps.map((p) => p.y), z: ps.map((p) => p.z), customdata: ps.map((p) => p.id),
        hovertemplate: hov() + (spec.color_by ? `<br>${spec.color_by}: ${c}` : "") + "<extra></extra>",
        marker: { size: 3.6, symbol, color: css(color), opacity: 0.85, line: { width: 0 } } });
    });
    const np = pts.filter((p) => near.has(p.id));
    if (np.length) traces.push({ type: "scatter3d", mode: "markers", name: `Nearest tests (${np.length})`,
      x: np.map((p) => p.x), y: np.map((p) => p.y), z: np.map((p) => p.z), customdata: np.map((p) => p.id),
      hovertemplate: hov() + "<br><i>nearest to your question</i><extra></extra>",
      marker: { size: 9, symbol: "circle-open", color: css("--warn"), line: { width: 3, color: css("--warn") } } });
    // the asked-about condition: a point, or a line along any axis the question leaves open
    const rng = (k) => { const v = pts.map((p) => p[k]); return [Math.min(...v), Math.max(...v)]; };
    const open = ["x", "y", "z"].filter((k) => q[k] == null);
    if (open.length < 3) {
      const line = open.length === 1;
      const along = line ? rng(open[0]) : null;
      const at = (k, i) => q[k] != null ? q[k] : along ? along[i] : rng(k)[0];
      const xs = line ? [at("x", 0), at("x", 1)] : [at("x", 0)], ys = line ? [at("y", 0), at("y", 1)] : [at("y", 0)],
            zs = line ? [at("z", 0), at("z", 1)] : [at("z", 0)];
      traces.push({ type: "scatter3d", mode: line ? "lines" : "markers", name: q.label || "Your question",
        x: xs, y: ys, z: zs, hovertemplate: `<b>${(q.label || "Your question").replace(/</g, "&lt;")}</b>` +
          (line ? `<br>${spec.axes[open[0]]} not fixed by the question` : "") + "<extra></extra>",
        line: { color: css("--warn"), width: 7, dash: "solid" },
        marker: { size: 11, symbol: "diamond", color: css("--warn"), line: { width: 1, color: css("--panel") } } });
    }
    const ink = css("--muted"), grid = css("--grid");
    const axis = (t) => ({ title: { text: t, font: { color: ink, size: 12 } }, gridcolor: grid, zerolinecolor: grid,
      tickfont: { color: ink, size: 11 }, backgroundcolor: "rgba(0,0,0,0)", showbackground: false });
    const layout = baseLayout(opts.height || 520);
    delete layout.xaxis; delete layout.yaxis;
    layout.margin = { l: 0, r: 0, t: 8, b: 0 };
    layout.scene = { xaxis: axis(spec.axes.x), yaxis: axis(spec.axes.y), zaxis: axis(spec.axes.z),
                     camera: { eye: { x: 1.6, y: -1.6, z: 0.9 } }, aspectmode: "cube" };
    layout.legend = { ...layout.legend, y: 1, yanchor: "top", bgcolor: "rgba(0,0,0,0)" };
    Plotly.react(el, traces, layout, { ...CONFIG, modeBarButtonsToRemove: [] });
  }

  window.WW = { STATES, PHASES, flammabilityMap, o2Limits, conditionsMap, conditions3d };
})();
