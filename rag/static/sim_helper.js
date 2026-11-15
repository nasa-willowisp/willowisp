// Helper AI of the Mir sim (global SimHelper). Ask a question; the LLM answers it from the PSI evidence and proposes 3-5
// candidate nozzle points, and the page shows, top to bottom: the candidates as a table, the Kvant-1 geometry with the
// candidates placed in it (the preset spots are taken out), the answer with its citations, the answer path (question ->
// PSI studies -> bottom line, the DAG the Ask page draws, with every test behind it), and the charts: the candidates on
// plan and side views of the module, the library's simulated spots, and the FLEX, BASS and Saffire evidence.
// Classic script; load after sim_state.js, sim_library.js, sim_viewer.js, charts.js (WW) and path.js (WWPath).
// Styles: sim_helper.css. Route: POST /api/sim/helper/ask (rag/sim_helper.py).
//
//   const h = SimHelper.mount(centre, {onClose, onRun});   appends the view's host (<section class="sh-host">) to the centre
//     onClose()   back to Main's setup;  onRun()   "Run": Main's own Run on the placed candidate
//   h.open(state)   show the view for state = {question, devices}; asks at once when the question is new
//   h.render()      redraw;  h.result  the last answer (or null)
// sessionStorage "sim-helper" keeps the last answer while moving between pages; a reload clears it.
(function () {
  "use strict";
  const esc = SimState.esc, KEY = "sim-helper";
  const PLOTLY = "https://cdnjs.cloudflare.com/ajax/libs/plotly.js/2.34.0/plotly-basic.min.js";
  const AG = { CO2: "CO₂", N2: "N₂", He: "He" };
  const PAL = ["--o2", "--ok", "--fire", "--accent", "--agent", "--warn"];   // one colour per candidate, from the theme
  const STEPS = ["Reading the question", "Searching FLEX, BASS and Saffire for what puts a flame out", "Laying the candidates on the 0.2 m grid",
    "Checking each point is in open air", "Looking up which candidates the library has run", "Drawing the answer path"];
  const num = (v) => typeof v === "number" && isFinite(v);
  const pct = (v) => (num(v) ? Math.round(v * 100) + " %" : "–");
  const mtr = (v) => (num(v) ? (Math.abs(v) < 0.05 ? "0.0" : v.toFixed(1)).replace("-", "−") : "–");
  const el = (tag, cls) => { const e = document.createElement(tag); if (cls) e.className = cls; return e; };
  const isPoint = (p) => typeof p === "string" && p.charAt(0) === "{";

  // ---------------------------------------------------------------- theme colours (read at draw time) and Plotly
  const tok = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  function hexOf(name) {   // a token as #rrggbb (the 3D viewer takes plain colours)
    const v = tok(name); if (!v) return "";
    const c = document.createElement("canvas").getContext("2d"); c.fillStyle = v;
    return /^#[0-9a-f]{6}$/i.test(c.fillStyle) ? c.fillStyle : "";
  }
  const colOf = (k) => tok(PAL[k % PAL.length]) || tok("--accent");
  function theme() {
    return { ink: tok("--ink-2") || "gray", line: tok("--line") || "silver", muted: tok("--muted") || "gray", soft: tok("--soft") || tok("--line"),
      accent: tok("--accent"), fire: tok("--fire"), agent: tok("--agent") || tok("--o2"), ok: tok("--ok"), warn: tok("--warn"), o2: tok("--o2"), panel: tok("--panel") };
  }
  let plotlyP = null;
  function plotly() {
    if (window.Plotly) return Promise.resolve(window.Plotly);
    if (!plotlyP) plotlyP = new Promise((res, rej) => {
      const s = document.createElement("script"); s.src = PLOTLY;
      s.onload = () => (window.Plotly ? res(window.Plotly) : rej(new Error("chart library did not load")));
      s.onerror = () => { plotlyP = null; rej(new Error("chart library did not load")); };
      document.head.appendChild(s);
    });
    return plotlyP;
  }
  function layout(t, extra) {
    const ax = { gridcolor: t.line, zerolinecolor: t.line, linecolor: t.line, tickfont: { size: 11 } };
    return Object.assign({ paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)", font: { family: "Inter, system-ui, sans-serif", size: 12, color: t.ink },
      margin: { l: 48, r: 10, t: 6, b: 38 }, showlegend: true, legend: { orientation: "h", y: 1.14, font: { size: 11 } } },
      extra, { xaxis: Object.assign({}, ax, extra.xaxis), yaxis: Object.assign({}, ax, extra.yaxis) });
  }
  function draw(node, traces, lay) {
    if (!node) return Promise.resolve();
    return plotly().then((P) => {
      node.innerHTML = "";
      P.react(node, traces, lay, { displayModeBar: false, responsive: true });
      if (!node._shClick) { node._shClick = true; node.on("plotly_click", (e) => { const p = e && e.points && e.points[0], href = p && p.customdata && p.customdata.lab; if (href) window.open(href, "_blank", "noopener"); }); }
    }).catch((e) => { node.innerHTML = `<div class="sh-cmsg">${esc(e.message)}</div>`; });
  }

  // ---------------------------------------------------------------- charts
  // the module seen from above (x along the module, y across) or from the side (x, z): equipment, the candle and its jet,
  // the hatches, and the candidates with the direction each blows
  const DIR = { "+x": [1, 0, 0], "-x": [-1, 0, 0], "+y": [0, 1, 0], "-y": [0, -1, 0], "+z": [0, 0, 1], "-z": [0, 0, -1] };
  function moduleView(node, r, side, sel) {
    const t = theme(), c = (r.geometry && r.geometry.candle_xyz) || [2.8, 1.1, -0.7], k = side ? 2 : 1;
    const box = (x0, x1, y0, y1, fill, line) => ({ type: "rect", x0, x1, y0, y1, fillcolor: fill, opacity: 0.35, line: { color: line || t.line, width: 1 }, layer: "below" });
    const shapes = side
      ? [box(-0.3, 6.1, -1.9, -0.87, t.soft), box(-0.3, 6.1, 1.0, 1.9, t.soft), box(c[0] - 0.1, c[0] + 0.1, c[2] - 0.1, c[2] + 0.1, t.fire, t.fire)]
      : [box(-0.3, 6.1, 1.5, 1.95, t.soft), box(-0.3, 6.1, -1.95, -1.5, t.soft), box(c[0] - 0.1, c[0] + 0.1, c[1], c[1] + 0.4, t.fire, t.fire)];
    shapes.push({ type: "line", x0: 0, x1: 0, y0: -1.95, y1: 1.95, line: { color: t.muted, width: 1.2, dash: "dot" } },
      { type: "line", x0: 5.8, x1: 5.8, y0: -1.95, y1: 1.95, line: { color: t.muted, width: 1.2, dash: "dot" } });
    const notes = [
      { x: 0.05, y: 1.75, text: "core hatch · fan →", showarrow: false, xanchor: "left", font: { size: 10, color: t.muted } },
      { x: 5.75, y: 1.75, text: "Soyuz hatch", showarrow: false, xanchor: "right", font: { size: 10, color: t.muted } },
    ];
    if (!side) notes.push({ x: c[0], y: c[1] - 1.0, ax: c[0], ay: c[1], axref: "x", ayref: "y", xref: "x", yref: "y", text: "flame jet",
      showarrow: true, arrowhead: 2, arrowwidth: 3, arrowcolor: t.fire, font: { size: 10, color: t.fire } });
    const traces = [{ type: "scatter", mode: "markers+text", x: [c[0]], y: [side ? c[2] : c[1]], text: ["candle"], textposition: "top center", name: "TGK candle",
      marker: { symbol: "square", size: 11, color: t.fire }, textfont: { size: 10, color: t.fire }, hoverinfo: "skip" }];
    r.candidates.forEach((cd, n) => {
      const x = cd.xyz[0], y = cd.xyz[k], d = DIR[cd.aim] || [0, 0, 0], col = colOf(n), on = cd.id === sel;
      traces.push({ type: "scatter", mode: "markers+text", x: [x], y: [y], text: [cd.id], textposition: "top center", name: `${cd.id} ${cd.label}`,
        marker: { size: on ? 16 : 12, color: col, line: { width: on ? 2.5 : 1, color: t.panel } }, textfont: { size: 11, color: col },
        hovertemplate: `<b>${esc(cd.id)} · ${esc(cd.label)}</b><br>(${cd.xyz.map((v) => (+v).toFixed(1)).join(", ")}) m · blows ${esc(cd.aim)}<extra></extra>` });
      if (d[0] || d[k]) notes.push({ x: x + d[0] * 0.5, y: y + d[k] * 0.5, ax: x, ay: y, axref: "x", ayref: "y", xref: "x", yref: "y", text: "", showarrow: true,
        arrowhead: 2, arrowwidth: 2, arrowcolor: col });
    });
    return draw(node, traces, layout(t, { shapes, annotations: notes, showlegend: false, margin: { l: 40, r: 8, t: 6, b: 34 },
      xaxis: { title: "x along the module (m)", range: [-0.3, 6.1] }, yaxis: { title: side ? "z up (m)" : "y across (m)", range: [-1.95, 1.95] } }));
  }
  // what the library already simulated: CO2 at the flame base per preset spot, the badge levels, the candidates that are runs
  function libraryChart(node, r) {
    const t = theme(), rows = (r.charts.library || []).filter((p) => num(p.agent_at_flame));
    if (!rows.length) { node.innerHTML = `<div class="sh-cmsg">No simulated spots in the library yet</div>`; return; }
    const hit = {}; r.candidates.forEach((cd, n) => { if (cd.cached && cd.position && !isPoint(cd.position)) hit[cd.position] = { id: cd.id, col: colOf(n) }; });
    const traces = [{ type: "bar", x: rows.map((p) => p.label), y: rows.map((p) => p.agent_at_flame * 100),
      marker: { color: rows.map((p) => (hit[p.id] ? hit[p.id].col : t.line)), line: { width: 0 } },
      text: rows.map((p) => (hit[p.id] ? hit[p.id].id : "")), textposition: "outside", textfont: { size: 11, color: t.ink },
      hovertemplate: "%{x}: %{y:.0f} % CO₂ at the flame<extra></extra>" }];
    const shapes = [{ type: "line", xref: "paper", x0: 0, x1: 1, y0: 20, y1: 20, line: { color: t.ok, width: 1.3, dash: "dash" } },
      { type: "line", xref: "paper", x0: 0, x1: 1, y0: 5, y1: 5, line: { color: t.warn, width: 1, dash: "dot" } }];
    const notes = [{ xref: "paper", x: 1, xanchor: "right", y: 20, yanchor: "bottom", text: "reached (FLEX CO₂ level)", showarrow: false, font: { size: 10, color: t.ok } }];
    return draw(node, traces, layout(t, { shapes, annotations: notes, showlegend: false, xaxis: { tickangle: -25 }, yaxis: { title: "CO₂ at the flame (%)", rangemode: "tozero" }, margin: { l: 48, r: 10, t: 6, b: 70 } }));
  }
  const OUT = { se: "went out by itself", ft: "burned until the flow was cut", none: "no sustained flame" };
  const SYM = { se: "circle", ft: "circle-open", none: "x-thin-open" };
  function flexChart(node, c, agents) {
    const t = theme(), col = { CO2: t.agent, N2: t.muted, He: t.accent }, traces = [];
    ["CO2", "N2", "He"].forEach((a) => Object.keys(SYM).forEach((o) => {
      const pts = c.points.filter((p) => p.agent === a && p.out === o);
      if (!pts.length) return;
      traces.push({ type: "scatter", mode: "markers", name: `${AG[a]} · ${OUT[o]}`, x: pts.map((p) => p.x), y: pts.map((p) => p.o2),
        marker: { symbol: SYM[o], size: agents.includes(a) ? 8 : 6, color: col[a], opacity: agents.includes(a) ? 1 : 0.45, line: { width: 1.2, color: col[a] } },
        customdata: pts.map((p) => ({ lab: p.lab, fuel: p.fuel, id: p.id })), hovertemplate: "%{customdata.fuel} · %{y:g} % O₂ · %{x:g} % " + AG[a] + "<br>" + OUT[o] + "<br>%{customdata.id}<extra></extra>" });
    }));
    const lim = c.limits || [];
    if (lim.length) traces.push({ type: "scatter", mode: "markers+text", name: "lowest O₂ still burning", x: lim.map((l) => l.agent_pct), y: lim.map((l) => l.o2), text: lim.map((l) => l.fuel),
      textposition: "bottom center", textfont: { size: 10, color: t.ink }, marker: { symbol: "star", size: 13, color: lim.map((l) => col[l.agent]), line: { width: 1, color: t.ink } },
      customdata: lim.map((l) => ({ lab: l.lab, fuel: l.fuel, id: l.id })), hovertemplate: "%{customdata.fuel} limit · %{y:g} % O₂ · %{x:g} %<br>%{customdata.id}<extra></extra>" });
    const shapes = [{ type: "line", yref: "paper", x0: c.reached_pct, x1: c.reached_pct, y0: 0, y1: 1, line: { color: t.ok, width: 1.3, dash: "dash" } }];
    return draw(node, traces, layout(t, { shapes, xaxis: { title: "agent in the atmosphere (%)", rangemode: "tozero" }, yaxis: { title: "O₂ (%)" } }));
  }
  function jetsChart(node, c) {
    const t = theme(), cls = { out: ["put the flame out", t.ok, "circle"], partial: ["blew part of it off", t.warn, "diamond"], not: ["did not put it out", t.fire, "x-thin-open"] }, traces = [];
    Object.keys(cls).forEach((k) => {
      const pts = c.jets.filter((j) => j.result === k && num(j.air) && num(j.o2));
      if (!pts.length) return;
      traces.push({ type: "scatter", mode: "markers", name: `N₂ jet ${cls[k][0]} (${pts.length})`, x: pts.map((j) => j.air), y: pts.map((j) => j.o2),
        marker: { symbol: cls[k][2], size: 10, color: cls[k][1], line: { width: 1.2, color: cls[k][1] } }, customdata: pts.map((j) => ({ lab: j.lab, text: j.text, fuel: j.fuel })),
        hovertemplate: "%{customdata.fuel} · %{x:g} cm/s air · %{y:.1f} % O₂<br>%{customdata.text}<extra></extra>" });
    });
    return draw(node, traces, layout(t, { xaxis: { title: "air speed past the sample (cm/s)", rangemode: "tozero" }, yaxis: { title: "O₂ (%)" } }));
  }
  function airChart(node, c, flows) {
    const t = theme(), x = (v) => Math.max(0.5, v), traces = [];
    const klass = (e) => (e.indexOf("out:") === 0 || e === "went out by itself" ? "out" : e === "no flame" ? "none" : "burned");
    const cls = { out: ["went out when the air was lowered or stopped", t.ok, "circle"], burned: ["burned out", t.fire, "circle-open"], none: ["no flame", t.muted, "x-thin-open"] };
    Object.keys(cls).forEach((k) => {
      const pts = c.burns.filter((b) => klass(b.end) === k);
      if (!pts.length) return;
      traces.push({ type: "scatter", mode: "markers", name: `BASS ${cls[k][0]} (${pts.length})`, x: pts.map((b) => x(b.air)), y: pts.map((b) => b.o2),
        marker: { symbol: cls[k][2], size: 8, color: cls[k][1], line: { width: 1.1, color: cls[k][1] } }, customdata: pts.map((b) => ({ lab: b.lab, fuel: b.fuel, end: b.end, dir: b.dir })),
        hovertemplate: "%{customdata.fuel} (%{customdata.dir}) · %{x:g} cm/s · %{y:.1f} % O₂<br>%{customdata.end}<extra></extra>" });
    });
    const sf = (c.saffire || []).filter((s) => num(s.o2));
    if (sf.length) traces.push({ type: "scatter", mode: "markers", name: `Saffire (${sf.length})`, x: sf.map((s) => x(s.air)), y: sf.map((s) => s.o2),
      marker: { symbol: "diamond", size: 10, color: t.o2 }, customdata: sf.map((s) => ({ lab: s.lab, fuel: s.mission + " " + s.fuel, end: s.end, dir: s.dir })),
      hovertemplate: "%{customdata.fuel} (%{customdata.dir}) · %{x:g} cm/s · %{y:.1f} % O₂<br>%{customdata.end}<extra></extra>" });
    const shapes = [], notes = [];
    const line = (v, color, text, dash, w) => {   // log axis: shapes and annotations take log10 of the value
      shapes.push({ type: "line", yref: "paper", x0: Math.log10(v), x1: Math.log10(v), y0: 0, y1: 1, line: { color, width: w || 1.2, dash } });
      notes.push({ x: Math.log10(v), xref: "x", y: 1, yref: "paper", yanchor: "bottom", text, showarrow: false, font: { size: 10, color }, textangle: -90, xanchor: "left" });
    };
    if (num(c.cabin_air_cm_s)) line(x(c.cabin_air_cm_s), t.muted, `cabin air ${c.cabin_air_cm_s} cm/s`, "dot");
    Object.keys(c.jet_cm_s || {}).forEach((q) => { const on = flows.includes(+q); line(c.jet_cm_s[q], t.agent, `nozzle ${q} L/s`, on ? "solid" : "dash", on ? 2.2 : 1); });
    return draw(node, traces, layout(t, { shapes, annotations: notes, xaxis: { title: "air or jet speed (cm/s, log)", type: "log", range: [Math.log10(0.4), Math.log10(260)] }, yaxis: { title: "O₂ (%)" } }));
  }

  // ---------------------------------------------------------------- text
  function cites(text, byN) {
    return esc(text).replace(/\[(\d+)\]/g, (x, n) => {
      const e = byN[n];
      if (!e) return "";
      return `<a class="sh-cite" href="${esc(e.doc || e.lab)}" target="_blank" rel="noopener" title="${esc(e.study + ": " + e.label)}">${n}</a>`;
    });
  }
  const paras = (text, byN) => String(text || "").split(/\n{2,}/).map((p) => `<p class="sh-text">${cites(p.trim(), byN)}</p>`).join("");
  function evidenceHtml(items) {
    if (!items.length) return "";
    return `<details class="sh-ev"><summary>Evidence cited (${items.length})</summary><ol>` + items.map((e) =>
      `<li value="${e.n}">${esc(e.label)} <a href="${esc(e.lab)}" target="_blank" rel="noopener">Lab ▸</a>` +
      (e.doc ? `<a class="doc" href="${esc(e.doc)}" target="_blank" rel="noopener">${esc(e.doc_name || "source")}</a>` : "") + `</li>`).join("") + "</ol></details>";
  }

  // ---------------------------------------------------------------- the view
  function mount(centre, opts) {
    opts = opts || {};
    const host = el("section", "sh-host");
    host.setAttribute("aria-label", "Helper");
    centre.appendChild(host);
    let result = null, question = "", loading = false, error = "", viewer = null, seq = 0, sel = null, placed = null, stepTimer = null, step = 0, byN = {};

    if (SimState.reloaded) { try { sessionStorage.removeItem(KEY); } catch (e) { /* nothing stored */ } }   // a reload starts empty
    try { const d = JSON.parse(sessionStorage.getItem(KEY) || "null"); if (d && d.result && Array.isArray(d.result.candidates)) { result = d.result; question = d.question || ""; sel = d.sel || null; } } catch (e) { /* none */ }
    const store = () => { try { sessionStorage.setItem(KEY, JSON.stringify({ question, result, sel })); } catch (e) { /* this page only */ } };

    function open(state) {
      state = state || SimState.get();
      const q = String(state.question || "").trim();
      if (q && q !== question) ask(q, state.devices); else render();
    }
    async function ask(q, devices) {
      q = String(q || "").trim();
      const my = ++seq;
      question = q; loading = true; error = ""; placed = null; sel = null; step = 0; render();
      clearInterval(stepTimer);
      stepTimer = setInterval(() => { if (step < STEPS.length - 1) { step++; paintSteps(); } }, 2600);
      try {
        const r = await fetch("/api/sim/helper/ask", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question: q, settings: { devices: devices || SimState.get().devices } }) });
        let j = null;
        try { j = await r.json(); } catch (e) { j = null; }
        if (!r.ok) throw new Error((j && typeof j.detail === "string" && j.detail) || "the server answered " + r.status);
        if (my !== seq) return;
        result = j; question = j.question || q; sel = j.candidates.length ? j.candidates[0].id : null; store();
      } catch (e) {
        if (my !== seq) return;
        error = e.message || "the helper could not answer";
      }
      clearInterval(stepTimer); loading = false; render();
    }
    function paintSteps() {
      const box = host.querySelector(".sh-steps");
      if (box) box.innerHTML = STEPS.map((s, i) => `<li class="${i < step ? "done" : i === step ? "now" : ""}">${esc(s)}${i === step ? "…" : ""}</li>`).join("");
    }

    const cand = (id) => (result ? result.candidates.find((c) => c.id === id) : null);
    function place(id) {
      const c = cand(id); if (!c) return;
      const d = SimState.get().devices;
      SimState.set({ devices: Object.assign({}, d, { ext: { position: c.position, agent: c.agent, flow_l_s: c.flow_l_s, start_s: result.fixed.discharge_start_s } }) });
      placed = id;
      host.querySelectorAll("[data-placed]").forEach((x) => { x.textContent = x.dataset.placed === id ? "in the setup ✓" : ""; });
    }
    const viewerList = () => result.candidates.map((c, n) => ({ id: c.id, u: c.u, v: c.v, w: c.w, aim: c.aim_asked || "auto", label: c.label, color: hexOf(PAL[n % PAL.length]) }));
    function select(id) {
      if (!cand(id)) return;
      sel = id; store();
      host.querySelectorAll(".sh-ctab tbody tr").forEach((tr) => tr.classList.toggle("sel", tr.dataset.id === id));
      if (viewer) viewer.setCandidates(viewerList(), id);
      const c = cand(id), info = host.querySelector(".sh-3dinfo");
      if (info) info.innerHTML = `<b style="color:${colOf(result.candidates.indexOf(c))}">${esc(c.id)}</b> ${esc(c.label)} · (${c.xyz.map((v) => (+v).toFixed(1)).join(", ")}) m · blows ${esc(c.aim)}`;
      paintModule();
    }

    function tableHtml() {
      const rows = result.candidates.map((c, n) => {
        const col = colOf(n), o = c.outcome && SimState.OUTCOME[c.outcome];
        const lib = c.cached ? `${pct(c.at_flame)} at the flame${o ? ` <span class="mir-badge ${o.badge}">${esc(o.label)}</span>` : ""}` : `<span class="sh-dim">not simulated yet</span>`;
        return `<tr data-id="${esc(c.id)}" class="${c.id === sel ? "sel" : ""}" tabindex="0">
          <td><span class="sh-dot" style="background:${col}"></span><b>${esc(c.id)}</b></td>
          <td><b>${esc(c.label)}</b>${c.role ? `<div class="sh-role">${esc(c.role)}</div>` : ""}</td>
          <td class="num">${mtr(c.u)}</td><td class="num">${mtr(c.v)}</td><td class="num">${mtr(c.w)}</td><td>${esc(c.aim)}</td>
          <td>${esc(AG[c.agent] || c.agent)} ${esc(String(c.flow_l_s))} L/s</td>
          <td class="sh-whycell">${cites(c.why || "", byN)}</td><td>${lib}</td>
          <td class="sh-btns"><button type="button" class="mir-btn" data-place="${esc(c.id)}">Place</button><button type="button" class="mir-btn fire" data-run="${esc(c.id)}">&#9654; Run</button>
            <span class="sh-cached" data-placed="${esc(c.id)}">${placed === c.id ? "in the setup ✓" : ""}</span></td></tr>`;
      }).join("");
      return `<section class="panel sh-cands"><div class="sh-sech"><h4>Candidates</h4><span class="sh-src${result.source === "claude" ? " claude" : ""}">${result.source === "claude" ? "proposed by Claude" : "built-in rules"}</span>
          ${result.mock ? '<span class="mir-badge mock">Synthetic data</span>' : ""}<span class="sh-hint">u, v, w in metres from the candle face · click a row to see it in the geometry</span></div>
        <div class="sh-bottom">${esc(result.bottom_line || "")}</div>
        <div class="mir-table-wrap"><table class="mir-table sh-ctab"><thead><tr><th></th><th>Spot</th><th>u aft</th><th>v jet</th><th>w up</th><th>Blows</th><th>Agent</th><th>Why</th><th>Library</th><th></th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
    }

    function render() {
      if (viewer) { viewer.destroy(); viewer = null; }
      byN = {}; ((result && result.evidence) || []).forEach((e) => { byN[e.n] = e; });
      const done = result && !loading;
      host.innerHTML = `<div class="sh">
        <div class="panel sh-head"><h3>Helper</h3><span class="sh-q">Ask where the extinguisher should go. The answer lists candidates and places them in the geometry.</span>
          <button type="button" class="mir-btn sh-x" data-x>Back to Main</button></div>
        <form class="panel sh-ask"><textarea rows="2" maxlength="2000" aria-label="Question" placeholder="Where should the extinguisher go, and which gas?">${esc(question)}</textarea>
          <button type="submit" class="mir-btn primary" ${loading ? "disabled" : ""}>Ask</button></form>
        ${loading ? `<div class="panel sh-thinking"><ol class="sh-steps"></ol></div>` : ""}
        ${error ? `<div class="panel sh-status warn">${esc(error)}</div>` : ""}
        ${done ? tableHtml() + `
          <section class="panel sh-geo"><div class="sh-sech"><h4>In the geometry</h4><span class="sh-3dinfo"></span></div><div class="sh-3d" aria-label="The candidates in the Kvant-1 geometry"></div></section>
          <section class="panel sh-answer"><div class="sh-sech"><h4>Answer</h4></div>${paras(result.answer, byN)}${evidenceHtml(result.evidence || [])}
            ${result.note ? `<div class="sh-note">${esc(result.note)}</div>` : ""}</section>
          ${result.path ? `<section class="panel sh-pathbox"><div class="sh-sech"><h4>How the answer was built</h4><span class="sh-hint">your question → the PSI studies → the bottom line</span></div><div class="sh-path"></div>
            <div class="sh-evmap-h">Every test behind it</div><div class="sh-evmap"></div></section>` : ""}
          <div class="sh-charts">
            <section class="panel sh-chartbox"><h4>Candidates from above</h4><div class="sh-chart" data-c="plan"></div><div class="sh-cap">Kvant-1 seen from above: the candle on the left wall, its jet across the aisle, the fan blowing in at the core hatch.</div></section>
            <section class="panel sh-chartbox"><h4>Candidates from the side</h4><div class="sh-chart" data-c="side"></div><div class="sh-cap">The same, seen from the side: the floor and ceiling equipment shaded.</div></section>
            <section class="panel sh-chartbox"><h4>What the library has simulated</h4><div class="sh-chart" data-c="lib"></div><div class="sh-cap">CO₂ that reached the flame base for each spot already run (CO₂ 20 L/s). Coloured bars are this answer's candidates.</div></section>
            <section class="panel sh-chartbox"><h4>Which gas: FLEX droplets (PSI-69)</h4><div class="sh-chart" data-c="flex"></div><div class="sh-cap">Each dot is a droplet burned in orbit at 1 atm. Stars: the lowest O₂ at which each fuel still burned.</div></section>
            <section class="panel sh-chartbox"><h4>Does a gas jet work: BASS (PSI-26)</h4><div class="sh-chart" data-c="jets"></div><div class="sh-cap">The nitrogen jet fired at burning samples in orbit.</div></section>
            <section class="panel sh-chartbox"><h4>How fast is the flow: BASS and Saffire</h4><div class="sh-chart" data-c="air"></div><div class="sh-cap">Every burn by the air speed past it. Lines: this cabin's air and each nozzle flow's jet speed.</div></section>
          </div>` : ""}
      </div>`;
      wire();
      if (loading) paintSteps();
      if (!done) return;
      // the candidates in the geometry: the preset spots are taken out and these placed instead
      viewer = SimViewer.mount(host.querySelector(".sh-3d"), { q: "both" });
      viewer.on("pickCandidate", (id) => select(id));
      if (!cand(sel)) sel = result.candidates.length ? result.candidates[0].id : null;
      viewer.setCandidates(viewerList(), sel);
      select(sel);
      if (result.path && window.WWPath) {
        const box = host.querySelector(".sh-path");
        try { WWPath.answerPath(box, result.path, { onCite: () => {} }); } catch (e) { box.innerHTML = `<div class="sh-cmsg">The answer path could not be drawn</div>`; }
        const ev = result.path.evidence, map = host.querySelector(".sh-evmap");
        if (ev && ev.points && ev.points.length && window.WW) plotly().then(() => WW.evidenceMap(map, ev, { height: 340, compact: true })).catch(() => { map.remove(); });
        else { map.remove(); const h = host.querySelector(".sh-evmap-h"); if (h) h.remove(); }
      }
      const q = (k) => host.querySelector(`[data-c="${k}"]`);
      libraryChart(q("lib"), result);
      flexChart(q("flex"), result.charts.flex, result.candidates.map((c) => c.agent));
      jetsChart(q("jets"), result.charts.jets);
      airChart(q("air"), result.charts.air, result.candidates.map((c) => +c.flow_l_s));
    }
    function paintModule() {
      if (!result) return;
      moduleView(host.querySelector('[data-c="plan"]'), result, false, sel);
      moduleView(host.querySelector('[data-c="side"]'), result, true, sel);
    }
    function wire() {
      const x = host.querySelector("[data-x]"); if (x) x.onclick = () => { if (typeof opts.onClose === "function") opts.onClose(); };
      const form = host.querySelector("form.sh-ask"), ta = form.querySelector("textarea");
      form.onsubmit = (e) => { e.preventDefault(); const q = ta.value.trim(); if (q) { SimState.set({ question: q }); ask(q); } };
      ta.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.onsubmit(e); } };
      host.querySelectorAll("[data-place]").forEach((b) => { b.onclick = (e) => { e.stopPropagation(); place(b.dataset.place); }; });
      host.querySelectorAll("[data-run]").forEach((b) => { b.onclick = (e) => { e.stopPropagation(); place(b.dataset.run); if (typeof opts.onRun === "function") opts.onRun(); }; });
      host.querySelectorAll(".sh-ctab tbody tr").forEach((tr) => {
        tr.onclick = () => select(tr.dataset.id);
        tr.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(tr.dataset.id); } };
      });
    }

    render();
    return { open, render, ask, get result() { return result; }, get host() { return host; } };
  }

  window.SimHelper = { mount, isPoint };
})();
