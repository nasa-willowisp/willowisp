// Helper AI of the Mir sim (global SimHelper): the plan view in Main's centre. The helper reads the PSI evidence and
// proposes what to simulate (agent, nozzle position, flow), each with the reason cited to the tests behind it and
// the tests drawn beside the words; "Run" starts the cached candidates as jobs (sim_jobs.js); when they are done it
// summarises the results next to the same evidence. Classic script; load after sim_state.js, sim_library.js,
// sim_jobs.js and sim_viewer.js. Styles: sim_helper.css. Routes: rag/sim_helper.py.
//
//   const h = SimHelper.mount(centre, {onClose, onOpenJob});   appends the view's host (<section class="sh-host">) to the centre
//     onClose()        the user left the plan (back to Main's setup)
//     onOpenJob(id)    the user opened one of the plan's jobs
//   h.open(state)      fetch the plan for state = {question, devices} (the stored plan when it is the same question and
//                      setup) and draw it; the page sets the centre's data-view to "plan" (CSS shows the host then)
//   h.render()         redraw;  h.plan  the plan on screen (or null)
// sessionStorage "sim-helper" keeps the plan, its jobs and the summary, so a reload or a trip to a job comes back to it.
(function () {
  "use strict";
  const esc = SimState.esc, MAIN = "/mir/main";
  const KEY = "sim-helper";
  const PLOTLY = "https://cdnjs.cloudflare.com/ajax/libs/plotly.js/2.34.0/plotly-basic.min.js";
  const AG = { CO2: "CO₂", N2: "N₂", He: "He" };
  const OUT = { se: "went out by itself", ft: "burned until the flow was cut", none: "no sustained flame" };
  const SYM = { se: "circle", ft: "circle-open", none: "x-thin-open" };
  const OUTCOME = SimState.OUTCOME;
  const num = (v) => typeof v === "number" && isFinite(v);
  const pct = (v, d) => (num(v) ? (v * 100).toFixed(d == null ? 0 : d) + " %" : "–");
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  // ---------------------------------------------------------------- Plotly, loaded when the first chart needs it
  let plotlyP = null;
  function plotly() {
    if (window.Plotly) return Promise.resolve(window.Plotly);
    if (!plotlyP) {
      plotlyP = new Promise((res, rej) => {
        const s = document.createElement("script"); s.src = PLOTLY;
        s.onload = () => (window.Plotly ? res(window.Plotly) : rej(new Error("chart library did not load")));
        s.onerror = () => { plotlyP = null; rej(new Error("chart library did not load")); };
        document.head.appendChild(s);
      });
    }
    return plotlyP;
  }
  // theme colours, read at draw time (no literals here: the tokens are the sim theme's)
  const tok = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  function theme() {
    return { ink: tok("--ink-2") || "gray", line: tok("--line") || "silver", muted: tok("--muted") || "gray", accent: tok("--accent") || "orange",
      fire: tok("--fire") || "orangered", agent: tok("--agent") || tok("--o2") || "steelblue", ok: tok("--ok") || "seagreen", warn: tok("--warn") || "goldenrod", o2: tok("--o2") || "teal" };
  }
  function layout(t, extra) {
    const ax = { gridcolor: t.line, zerolinecolor: t.line, linecolor: t.line, tickfont: { size: 11 } };
    return Object.assign({ paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)", font: { family: "Inter, system-ui, sans-serif", size: 12, color: t.ink },
      margin: { l: 48, r: 10, t: 6, b: 38 }, showlegend: true, legend: { orientation: "h", y: 1.12, font: { size: 11 } } },
      extra, { xaxis: Object.assign({}, ax, extra.xaxis), yaxis: Object.assign({}, ax, extra.yaxis) });
  }
  function draw(node, traces, lay) {
    node.innerHTML = "";
    return plotly().then((P) => {
      P.react(node, traces, lay, { displayModeBar: false, responsive: true });
      node.on("plotly_click", (e) => { const p = e && e.points && e.points[0], href = p && p.customdata && p.customdata.lab; if (href) window.open(href, "_blank", "noopener"); });
    }).catch((e) => { node.innerHTML = `<div class="sh-cmsg">${esc(e.message)}</div>`; });
  }

  // ---------------------------------------------------------------- the three evidence charts
  // FLEX droplets: agent in the atmosphere against O2, outcome by marker; the per-fuel limits starred; the badge level dashed
  function flexChart(node, c) {
    const t = theme(), col = { CO2: t.agent, N2: t.muted, He: t.accent }, traces = [];
    ["CO2", "N2", "He"].forEach((a) => {
      Object.keys(SYM).forEach((o) => {
        const pts = c.points.filter((p) => p.agent === a && p.out === o);
        if (!pts.length) return;
        traces.push({ type: "scatter", mode: "markers", name: `${AG[a]} · ${OUT[o]}`, x: pts.map((p) => p.x), y: pts.map((p) => p.o2),
          marker: { symbol: SYM[o], size: 8, color: col[a], line: { width: 1.2, color: col[a] } }, customdata: pts.map((p) => ({ lab: p.lab, fuel: p.fuel, id: p.id })),
          hovertemplate: "%{customdata.fuel} · %{y:g} % O₂ · %{x:g} % " + AG[a] + "<br>" + OUT[o] + "<br>%{customdata.id}<extra></extra>" });
      });
    });
    const lim = c.limits || [];
    if (lim.length) traces.push({ type: "scatter", mode: "markers+text", name: "lowest O₂ still burning", x: lim.map((l) => l.agent_pct), y: lim.map((l) => l.o2),
      text: lim.map((l) => l.fuel), textposition: "bottom center", textfont: { size: 10, color: t.ink }, marker: { symbol: "star", size: 13, color: lim.map((l) => col[l.agent]), line: { width: 1, color: t.ink } },
      customdata: lim.map((l) => ({ lab: l.lab, fuel: l.fuel, id: l.id })), hovertemplate: "%{customdata.fuel} limit · %{y:g} % O₂ · %{x:g} %<br>%{customdata.id}<extra></extra>" });
    const shapes = [{ type: "line", yref: "paper", x0: c.reached_pct, x1: c.reached_pct, y0: 0, y1: 1, line: { color: t.ok, width: 1.3, dash: "dash" } }];
    const notes = [{ x: c.reached_pct, xref: "x", y: 1, yref: "paper", yanchor: "bottom", text: `badge "reached": ${c.reached_pct} % CO₂ at the flame`, showarrow: false, font: { size: 10, color: t.ok } }];
    return draw(node, traces, layout(t, { shapes, annotations: notes, xaxis: { title: "agent in the atmosphere (%)", rangemode: "tozero" }, yaxis: { title: "O₂ (%)" } }));
  }
  // BASS nitrogen jets at a burning sample: air speed against O2, what the jet did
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
  // flows in orbit: every BASS burn and the Saffire burns by air speed and how they ended; the cabin air and the
  // nozzle-face speed of each flow level as lines (log axis; still air drawn at 0.5 cm/s)
  function airChart(node, c) {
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
      marker: { symbol: "diamond", size: 10, color: t.o2, line: { width: 1.2, color: t.o2 } }, customdata: sf.map((s) => ({ lab: s.lab, fuel: s.mission + " " + s.fuel, end: s.end, dir: s.dir })),
      hovertemplate: "%{customdata.fuel} (%{customdata.dir}) · %{x:g} cm/s · %{y:.1f} % O₂<br>%{customdata.end}<extra></extra>" });
    const shapes = [], notes = [];
    const line = (v, color, text, dash, w) => {   // log axis: shapes and annotations take log10 of the value
      shapes.push({ type: "line", yref: "paper", x0: Math.log10(v), x1: Math.log10(v), y0: 0, y1: 1, line: { color, width: w || 1.2, dash } });
      notes.push({ x: Math.log10(v), xref: "x", y: 1, yref: "paper", yanchor: "bottom", text, showarrow: false, font: { size: 10, color }, textangle: -90, xanchor: "left" });
    };
    if (num(c.cabin_air_cm_s)) line(x(c.cabin_air_cm_s), t.muted, `cabin air ${c.cabin_air_cm_s} cm/s`, "dot");
    Object.keys(c.jet_cm_s || {}).forEach((q) => { const on = String(c.pick) === q; line(c.jet_cm_s[q], t.agent, `nozzle ${q} L/s`, on ? "solid" : "dash", on ? 2.2 : 1); });
    return draw(node, traces, layout(t, { shapes, annotations: notes, xaxis: { title: "air or jet speed (cm/s, log)", type: "log", range: [Math.log10(0.4), Math.log10(260)] }, yaxis: { title: "O₂ (%)" } }));
  }
  // the batch's result next to FLEX: CO2 at the flame base per run, badge colours, the FLEX CO2 limits as lines
  function resultChart(node, s) {
    const t = theme(), rows = s.rows.filter((r) => r.status === "done" && !r.control && num(r.flame_base_max_agent));
    const colour = (r) => (r.outcome === "reached" ? t.ok : r.outcome === "partial" ? t.warn : t.fire);
    const traces = [{ type: "bar", name: "CO₂ at the flame base", x: rows.map((r) => r.position), y: rows.map((r) => r.flame_base_max_agent * 100), marker: { color: rows.map(colour) },
      customdata: rows.map((r) => ({ co2: num(r.crew_co2_excess) ? (r.crew_co2_excess * 100).toFixed(2) : "–", k: num(r.knockdown_pct) ? Math.round(r.knockdown_pct * 100) : "–", o: (OUTCOME[r.outcome] || {}).label || "" })),
      hovertemplate: "%{x}: %{y:.1f} % at the flame<br>%{customdata.o}<br>crew CO₂ +%{customdata.co2} % · knock-down %{customdata.k} %<extra></extra>" }];
    const shapes = [], notes = [];
    (s.flex_limits || []).filter((l) => l.agent === "CO2").forEach((l) => {
      shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, y0: l.agent_pct, y1: l.agent_pct, line: { color: t.accent, width: 1.3, dash: "dash" } });
      notes.push({ xref: "paper", x: 1, xanchor: "right", y: l.agent_pct, yanchor: "bottom", text: `FLEX ${l.fuel}: ${l.agent_pct} %`, showarrow: false, font: { size: 10, color: t.accent } });
    });
    shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, y0: s.thresholds.partial * 100, y1: s.thresholds.partial * 100, line: { color: t.warn, width: 1, dash: "dot" } });
    return draw(node, traces, layout(t, { shapes, annotations: notes, showlegend: false, xaxis: { title: "nozzle position" }, yaxis: { title: "CO₂ at the flame (%)", rangemode: "tozero" } }));
  }

  // ---------------------------------------------------------------- text with citations
  function cites(text, byN) {
    return esc(text).replace(/\[(\d+)\]/g, (m, n) => {
      const e = byN[n];
      if (!e) return "";
      const href = e.doc || e.lab;
      return `<a class="sh-cite" href="${esc(href)}" target="_blank" rel="noopener" title="${esc(e.study + ": " + e.label)}">${n}</a>`;
    });
  }
  function evidenceHtml(items) {
    if (!items.length) return "";
    return `<details class="sh-ev"><summary>Evidence (${items.length})</summary><ol>` + items.map((e) =>
      `<li value="${e.n}">${esc(e.label)} <a href="${esc(e.lab)}" target="_blank" rel="noopener">Lab ▸</a>` +
      (e.doc ? `<a class="doc" href="${esc(e.doc)}" target="_blank" rel="noopener">${esc(e.doc_name || "source")}</a>` : "") + `</li>`).join("") + "</ol></details>";
  }

  // ---------------------------------------------------------------- the view
  function mount(centre, opts) {
    opts = opts || {};
    const host = el("section", "sh-host");
    host.setAttribute("aria-label", "Helper plan");
    centre.appendChild(host);
    let plan = null, jobs = [], summary = null, loading = false, error = "", viewer = null, seq = 0, summaryP = null;

    // ---- storage
    function load() {
      try {
        const d = JSON.parse(sessionStorage.getItem(KEY) || "null");
        if (d && d.plan) { plan = d.plan; jobs = Array.isArray(d.jobs) ? d.jobs : []; summary = d.summary || null; }
      } catch (e) { /* no stored plan */ }
    }
    function store() {
      try { sessionStorage.setItem(KEY, JSON.stringify({ plan, jobs, summary })); } catch (e) { /* this page only */ }
    }
    load();

    const fixedOf = (d) => ({ fan_on: d.fan_on, hrr_kw: d.hrr_kw, burn_s: d.burn_s, dm_hatch: d.dm_hatch });
    const keyOf = (q, d) => JSON.stringify([q || "", fixedOf(d)]);

    async function open(state) {
      state = state || SimState.get();
      const key = keyOf(state.question, state.devices);
      if (plan && plan.key === key) { if (!host.querySelector(".sh-sec")) render(); return; }   // the same plan, already on screen
      const my = ++seq;
      loading = true; error = ""; render();
      try {
        const r = await fetch("/api/sim/helper/plan", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question: state.question || "", settings: { devices: state.devices } }) });
        let j = null;
        try { j = await r.json(); } catch (e) { j = null; }
        if (!r.ok) throw new Error((j && typeof j.detail === "string" && j.detail) || "the server answered " + r.status);
        if (my !== seq) return;
        j.key = key; plan = j; jobs = []; summary = null; store();
      } catch (e) {
        if (my !== seq) return;
        error = e.message || "the plan could not be loaded";
      }
      loading = false; render();
    }

    // ---- candidate runs and their jobs
    const runKey = (r) => [r.ext_position, r.ext_agent, r.ext_flow_l_s].join("|");
    const liveJobs = () => jobs.filter((j) => SimJobs.get(j.id));
    const jobOf = (r) => { const j = liveJobs().find((x) => x.key === runKey(r)); return j ? SimJobs.get(j.id) : null; };
    const devicesOf = (r) => SimState.devicesOf(Object.assign({}, plan.fixed, {
      ext: r.ext_position === "none" ? null : { position: r.ext_position, agent: r.ext_agent, flow_l_s: r.ext_flow_l_s, start_s: plan.fixed.discharge_start_s } }));
    function startRuns() {
      const n = liveJobs().length ? Math.max.apply(null, liveJobs().map((j) => j.n || 0)) + 1 : 1;
      plan.runs.forEach((r) => {
        if (!r.cached || jobOf(r)) return;
        let name = `help-${r.ext_position}`, i = 2;
        while (SimJobs.nameTaken(name)) name = `help-${r.ext_position}-${i++}`;
        const j = SimJobs.add({ name, devices: devicesOf(r), run: r.run, status: "queued" });
        jobs.push({ key: runKey(r), id: j.id, n });
      });
      summary = null; store(); renderRuns();
    }
    function allDone() {
      const live = liveJobs();
      return live.length > 0 && live.every((j) => { const x = SimJobs.get(j.id); return x && x.status === "done"; });
    }
    function fetchSummary() {
      if (summary || summaryP || !plan || !allDone()) return;
      const ids = liveJobs().map((j) => SimJobs.get(j.id).run).filter(Boolean);
      if (!ids.length) return;
      summaryP = fetch("/api/sim/helper/summary", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ run_ids: ids, question: plan.question || "" }) })
        .then((r) => r.json().then((j) => { if (!r.ok) throw new Error((j && j.detail) || "the server answered " + r.status); return j; }))
        .then((j) => { summary = j; store(); renderResults(); }, (e) => { summary = { error: e.message || "no summary" }; renderResults(); })
        .then(() => { summaryP = null; });
    }
    const showing = () => !!plan && centre.dataset.view === "plan";
    SimJobs.on(() => { if (showing()) { renderRuns(); fetchSummary(); } });
    SimJobs.onTick((id) => {   // progress text of a solving candidate
      if (!showing()) return;
      const j = SimJobs.get(id), cell = j && host.querySelector(`.sh-runs .st.solving[data-job="${id}"]`);
      if (cell) cell.textContent = "solving " + Math.round(SimJobs.progress(id) * 100) + " %";
    });

    // ---- chips: the pick in ink, the others clickable; a dot = the library has a run with that level
    function chipsHtml(sec) {
      const f = sec.id;
      const cachedLevel = (v) => (f === "position" ? (v === "none" ? plan.runs.some((r) => r.ext_position === "none" && r.cached) : (plan.positions || []).some((p) => p.id === v && p.cached))
        : (SimLibrary.levels(f === "agent" ? "ext_agent" : "ext_flow_l_s") || []).some((x) => String(x) === String(v)));
      const text = (v) => (f === "agent" ? AG[v] || v : f === "flow" ? v + " L/s" : v === "none" ? "No extinguisher" : v + (SimLibrary.positionLabel(v) ? " " + SimLibrary.positionLabel(v) : ""));
      return `<div class="sh-chips" role="group" aria-label="${esc(sec.title)} candidates">` + sec.candidates.map((v) => {
        const on = String(v) === String(sec.pick), c = cachedLevel(v);
        return `<button type="button" class="sh-chip cand${on ? " pick" : ""}${c ? "" : " dim"}" data-f="${f}" data-v="${esc(JSON.stringify(v))}" title="${c ? "in the library" : "not simulated yet"}${on ? " · recommended first" : ""}">${esc(text(v))}${c ? "<i></i>" : ""}</button>`;
      }).join("") + "</div>";
    }

    function sectionHtml(sec, byN) {
      const ev = (sec.cites || []).map((n) => byN[n]).filter(Boolean);
      const cap = { agent: "FLEX (PSI-69): heptane and methanol droplets at 1 atm, by the agent in the atmosphere. Stars: the lowest O₂ at which each fuel still burned.",
        position: "BASS (PSI-26): the nitrogen jet fired at burning samples in orbit, by the air speed past the sample.",
        flow: "BASS (PSI-26) and Saffire: every burn by the air speed past the sample; the lines are this cabin's air and the nozzle-face speed of each flow level." }[sec.id];
      return `<section class="panel sh-sec" data-sec="${sec.id}">
        <div class="sh-sech"><h4>${esc(sec.title)}</h4>${chipsHtml(sec)}<a class="sh-lab" href="${esc(sec.chart.lab)}" target="_blank" rel="noopener">Lab ▸</a></div>
        <div class="sh-left"><p class="sh-text">${cites(sec.rationale, byN)}</p>${evidenceHtml(ev)}${sec.id === "position" ? '<div class="sh-3d" aria-label="Nozzle positions"></div>' : ""}</div>
        <div class="sh-right"><div class="sh-chart"></div><div class="sh-cap">${esc(cap)}</div></div>
      </section>`;
    }

    function runsHtml() {
      const cached = plan.runs.filter((r) => r.cached), todo = cached.filter((r) => !jobOf(r));
      const rows = plan.runs.map((r) => {
        const j = jobOf(r), setting = (r.ext_position === "none" ? "No extinguisher" : `${r.ext_position} · ${AG[r.ext_agent] || r.ext_agent} ${r.ext_flow_l_s} L/s`);
        const st = !r.cached ? `<span class="st">not simulated yet</span>` : !j ? `<span class="st">ready</span>`
          : `<span class="st ${j.status}" data-job="${esc(j.id)}">${j.status === "solving" ? "solving " + Math.round(SimJobs.progress(j.id) * 100) + " %" : j.status}</span>`;
        const open = j && j.status === "done" ? `<a class="open" href="${esc(SimState.url(MAIN, Object.assign({}, SimState.get(), { run: j.run })) + "&job=" + encodeURIComponent(j.id))}" data-job="${esc(j.id)}">Open ▸</a>` : "";
        return `<tr class="${r.cached ? "" : "miss"}"><td>${esc(setting)}</td><td>${r.cached ? '<span style="color:var(--ok)">&#10003;</span> ' + esc(r.run) : "–"}</td><td>${st}</td><td>${open}</td></tr>`;
      }).join("");
      return `<section class="panel sh-runs"><div class="sh-rh"><h4>Candidate runs</h4><span class="n">${cached.length} of ${plan.runs.length} in the library</span>
          <button type="button" class="mir-btn fire sh-run" ${todo.length ? "" : "disabled"}>&#9654; Run ${todo.length ? todo.length + " candidate" + (todo.length > 1 ? "s" : "") : "candidates"}</button></div>
        <div class="mir-table-wrap"><table class="mir-table"><thead><tr><th>Setting</th><th>Library run</th><th>Status</th><th></th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
    }

    function resultsHtml() {
      if (!liveJobs().length) return "";
      if (!allDone()) return `<section class="panel sh-res" data-res><div class="sh-sech"><h4>Results</h4></div><div class="sh-status">Replaying the cached solves…</div></section>`;
      if (!summary) return `<section class="panel sh-res" data-res><div class="sh-sech"><h4>Results</h4></div><div class="sh-status">Reading the results…</div></section>`;
      if (summary.error) return `<section class="panel sh-res" data-res><div class="sh-sech"><h4>Results</h4></div><div class="sh-status warn">${esc(summary.error)}</div></section>`;
      const byN = {}; (summary.evidence || []).forEach((e) => { byN[e.n] = e; });
      const byId = {}; summary.rows.forEach((r) => { byId[r.id] = r; });
      const best = summary.best && byId[summary.best];
      const jobFor = (rid) => { const j = liveJobs().find((x) => { const s = SimJobs.get(x.id); return s && s.run === rid; }); return j ? SimJobs.get(j.id) : null; };
      const rows = summary.ranking.map((rid) => byId[rid]).filter(Boolean).map((r) => {
        const o = OUTCOME[r.outcome], j = jobFor(r.id);
        const badge = r.control ? '<span class="mir-badge none">No discharge</span>' : o ? `<span class="mir-badge ${o.badge}">${esc(o.label)}</span>` : "";
        return `<tr><td>${esc(r.control ? "No extinguisher" : r.position)}</td><td>${badge}</td><td class="num">${r.control ? "–" : pct(r.flame_base_max_agent)}</td><td class="num">${r.control ? "–" : pct(r.knockdown_pct)}</td>` +
          `<td class="num">${num(r.crew_co2_excess) ? (r.crew_co2_excess >= 0 ? "+" : "") + (r.crew_co2_excess * 100).toFixed(2) + " %" : "–"}</td><td class="num">${num(r.soyuz_hatch_min_vis_m) ? r.soyuz_hatch_min_vis_m.toFixed(1) + " m" : "–"}</td>` +
          `<td>${j ? `<a class="open" href="${esc(SimState.url(MAIN, Object.assign({}, SimState.get(), { run: r.id })) + "&job=" + encodeURIComponent(j.id))}" data-job="${esc(j.id)}">Open ▸</a>` : ""}</td></tr>`;
      }).join("");
      return `<section class="panel sh-res" data-res>
        <div class="sh-sech"><h4>Results</h4>${best ? `<span class="sh-best">best <b>${esc(best.position)}</b>${OUTCOME[best.outcome] ? `<span class="mir-badge ${OUTCOME[best.outcome].badge}">${esc(OUTCOME[best.outcome].label)}</span>` : ""}</span>` : ""}
          <span class="sh-src${summary.source === "claude" ? " claude" : ""}" style="margin-left:auto">${summary.source === "claude" ? "Claude" : "rules"}</span></div>
        <div class="sh-left"><p class="sh-text">${cites(summary.summary, byN)}</p>${evidenceHtml((summary.evidence || []))}
          <div class="mir-table-wrap"><table class="mir-table"><thead><tr><th>Run</th><th>Outcome</th><th>At flame</th><th>Knock-down</th><th>Crew CO₂</th><th>Soyuz vis.</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>
          ${summary.note ? `<div class="sh-note" style="padding:0">${esc(summary.note)}</div>` : ""}</div>
        <div class="sh-right"><div class="sh-chart" data-chart="result"></div><div class="sh-cap">Model next to measurement: the CO₂ fraction each run put at the flame base against the FLEX droplet limits; the dotted line is the "partial" level.</div></div>
      </section>`;
    }

    // ---- paint
    function render() {
      if (viewer) { viewer.destroy(); viewer = null; }
      if (loading) { host.innerHTML = `<div class="sh"><div class="panel sh-head"><h3>Helper</h3><span class="sh-q">${esc((plan && plan.question) || "")}</span></div><div class="panel sh-status">Reading the PSI evidence and planning…</div></div>`; return; }
      if (error) { host.innerHTML = `<div class="sh"><div class="panel sh-head"><h3>Helper</h3><button type="button" class="mir-btn sh-x" data-x>Back to Main</button></div><div class="panel sh-status warn">${esc(error)}</div></div>`; wire(); return; }
      if (!plan) { host.innerHTML = `<div class="sh"><div class="panel sh-status">No plan yet. Pick "recommended" and press Run.</div></div>`; return; }
      const byN = {}; (plan.evidence || []).forEach((e) => { byN[e.n] = e; });
      host.innerHTML = `<div class="sh">
        <div class="panel sh-head"><h3>Helper</h3><span class="sh-q" title="${esc(plan.question || "")}">${esc(plan.question || "What to simulate next")}</span>
          <span class="sh-src${plan.source === "claude" ? " claude" : ""}">${plan.source === "claude" ? "Claude" : "rules"}</span>${plan.mock ? '<span class="mir-badge mock">Synthetic data</span>' : ""}
          <button type="button" class="mir-btn sh-x" data-x>Back to Main</button></div>
        <div class="sh-bottom">${esc(plan.bottom_line || "")}</div><div class="sh-note">${esc(plan.note || "")}</div>
        ${plan.sections.map((s) => sectionHtml(s, byN)).join("")}
        <div data-runs>${runsHtml()}</div><div data-results>${resultsHtml()}</div>
      </div>`;
      wire();
      plan.sections.forEach((s) => {
        const node = host.querySelector(`.sh-sec[data-sec="${s.id}"] .sh-chart`);
        if (!node) return;
        (s.id === "agent" ? flexChart : s.id === "position" ? jetsChart : airChart)(node, s.chart);
      });
      const v3 = host.querySelector(".sh-3d");
      if (v3) {
        viewer = SimViewer.mount(v3, { q: "both" });
        const pos = plan.sections.find((s) => s.id === "position");
        viewer.highlight(pos && pos.pick !== "none" ? pos.pick : null);
      }
      paintResultChart();
    }
    function renderRuns() {
      const box = host.querySelector("[data-runs]");
      if (box) { box.innerHTML = runsHtml(); wire(); }
      renderResults();
    }
    function renderResults() {
      const box = host.querySelector("[data-results]");
      if (!box) return;
      box.innerHTML = resultsHtml();
      wire(); paintResultChart();
    }
    function paintResultChart() {
      const node = host.querySelector('[data-chart="result"]');
      if (node && summary && !summary.error) resultChart(node, summary);
    }
    function wire() {
      host.querySelectorAll("[data-x]").forEach((b) => { b.onclick = () => { if (typeof opts.onClose === "function") opts.onClose(); }; });
      const run = host.querySelector(".sh-run");
      if (run) run.onclick = startRuns;
      host.querySelectorAll("a.open[data-job]").forEach((a) => {
        a.addEventListener("click", (e) => {
          if (e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || typeof opts.onOpenJob !== "function") return;
          e.preventDefault(); opts.onOpenJob(a.dataset.job);
        });
      });
      host.querySelectorAll(".sh-chip.cand").forEach((b) => {
        const f = b.dataset.f, v = JSON.parse(b.dataset.v);
        if (f === "position") {
          b.onmouseenter = () => { if (viewer) viewer.highlight(v === "none" ? null : v); };
          b.onmouseleave = () => { const pos = plan.sections.find((s) => s.id === "position"); if (viewer) viewer.highlight(pos && pos.pick !== "none" ? pos.pick : null); };
        }
        b.onclick = () => {   // the helper proposes, the user picks: the setup (and the config bar) follows
          const d = SimState.get().devices;
          if (f === "position") SimState.set({ devices: Object.assign({}, d, { ext: SimState.extAt(v === "none" ? null : v, d.ext) }) });
          else if (d.ext) SimState.set({ devices: Object.assign({}, d, { ext: Object.assign({}, d.ext, f === "agent" ? { agent: v } : { flow_l_s: v }) }) });
        };
      });
    }

    render();
    return { open, render, get plan() { return plan; }, get host() { return host; } };
  }

  window.SimHelper = { mount };
})();
