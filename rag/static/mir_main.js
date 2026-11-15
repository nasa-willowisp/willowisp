// Main page of the Mir flow: 3D viewer + devices + run + Q&A. Contract: see simulation/mir/library/README.md.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const params = new URLSearchParams(location.search);
  const env = params.get("env") === "moon" ? "moon" : "mir";
  const urlQ = (params.get("q") || "").trim();

  // ---------- state ----------
  const DEF_EXT = { position: "P2", agent: "CO2", flow_l_s: 20, start_s: 60 };
  const settings = { env, fan_on: true, hrr_kw: 20, ext: Object.assign({}, DEF_EXT) };
  let lastExt = Object.assign({}, DEF_EXT);
  let library = null, mock = false, mode = "current", lastQuestion = urlQ;
  let has3d = [], viewerReady = false, pendingScenario = null, shownRunId = null;
  const POS = ["P1", "P2", "P3", "P4", "P5", "P6"];
  const HIST_KEY = "mir-main-history-" + env;
  let history = [];
  try { history = JSON.parse(sessionStorage.getItem(HIST_KEY) || "[]"); } catch (e) { history = []; }
  let activeExp = -1;
  const runCache = {};
  let sweepApi = null, sweepSeq = 0;

  const getSettings = () => JSON.parse(JSON.stringify(settings));
  function settingsToQuery(s) {
    const q = {
      atmosphere: s.env === "moon" ? "moon" : "cabin", fan_on: s.fan_on, hrr_kw: s.hrr_kw,
      ext_position: s.ext ? s.ext.position : "none",
    };
    if (s.ext) { q.ext_agent = s.ext.agent; q.ext_flow_l_s = s.ext.flow_l_s; q.discharge_start_s = s.ext.start_s; }
    return q;
  }
  function encodeFactors(f) {
    return btoa(unescape(encodeURIComponent(JSON.stringify(f)))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  // ---------- context strip ----------
  function renderContext() {
    const el = $("ctx");
    if (env === "moon") {
      el.className = "mir-note moon";
      el.textContent = "Moon Base what-if: 30% O2 at 70.3 kPa in the same module. Only 64 NASA tests match these conditions (PSI-20, PSI-159) and none tested suppression.";
    } else {
      el.className = "mir-note";
      el.textContent = "Mir Kvant-1, 23 Feb 1997: oxygen-candle fire";
    }
  }
  function setMock(on) { if (on) mock = true; $("mockBadge").hidden = !mock; }
  async function api(url, opts) {
    const r = await fetch(url, opts);
    if (r.headers.get("X-Sim-Mock") === "1") setMock(true);
    if (!r.ok) {
      let msg = r.status + " " + r.statusText;
      try { const j = await r.json(); if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch (e) {}
      throw new Error(msg);
    }
    return r.json();
  }

  // ---------- devices ----------
  function chipGroup(label, opts, isOn, onPick, disabled, cls) {
    const wrap = document.createElement("div");
    wrap.className = "mm-chips"; wrap.setAttribute("role", "group"); wrap.setAttribute("aria-label", label);
    opts.forEach((o) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "mir-chip " + (cls || ""); b.innerHTML = o.html || esc(o.text);
      b.setAttribute("aria-pressed", isOn(o.v) ? "true" : "false");
      if (o.title) b.title = o.title;
      if (disabled) b.disabled = true;
      b.onclick = () => onPick(o.v);
      wrap.appendChild(b);
    });
    return wrap;
  }
  function field(label, content, hint) {
    const d = document.createElement("div"); d.className = "mir-field";
    const l = document.createElement("div"); l.className = "lab"; l.textContent = label;
    d.appendChild(l); d.appendChild(content);
    if (hint) { const h = document.createElement("div"); h.className = "hint"; h.textContent = hint; d.appendChild(h); }
    return d;
  }
  function posLabel(p) { return library && library.positions && library.positions[p] ? library.positions[p].label : ""; }
  function renderDevices() {
    const root = $("devices"); root.innerHTML = "";
    const ext = settings.ext, off = !ext;
    root.appendChild(field("V1 Cabin fan", chipGroup("Cabin fan", [{ v: true, text: "On" }, { v: false, text: "Off" }],
      (v) => settings.fan_on === v, (v) => { settings.fan_on = v; renderDevices(); }), "blows 0.1 m³/s in from the core-module hatch"));
    const fs = document.createElement("div");
    const t = document.createElement("div"); t.className = "mm-fixed"; t.textContent = "TGK oxygen candle (where it really happened)"; fs.appendChild(t);
    const sz = chipGroup("Fire size", [{ v: 20, text: "20 kW" }, { v: 40, text: "40 kW" }], (v) => settings.hrr_kw === v,
      (v) => { settings.hrr_kw = v; renderDevices(); }); sz.style.marginTop = "6px"; fs.appendChild(sz);
    root.appendChild(field("Flame source", fs));

    const posOpts = [{ v: null, text: "None" }].concat(POS.map((p) => ({ v: p, text: p, title: posLabel(p) || p })));
    const pw = document.createElement("div");
    pw.appendChild(chipGroup("Extinguisher position", posOpts, (v) => (ext ? ext.position === v : v === null), setPosition));
    const about = document.createElement("div"); about.className = "mm-about";
    if (ext) {
      const info = library && library.positions && library.positions[ext.position];
      about.textContent = info ? info.label + (info.about ? ": " + info.about : "") : ext.position;
    } else about.textContent = "No extinguisher: the fire burns on.";
    pw.appendChild(about);
    root.appendChild(field("EX1 Extinguisher", pw));
    const agents = [{ v: "CO2", html: "CO₂" }, { v: "N2", html: "N₂" }, { v: "He", text: "He" }];
    root.appendChild(field("Agent", chipGroup("Agent", agents, (v) => ext && ext.agent === v, (v) => { ext.agent = v; lastExt = Object.assign({}, ext); renderDevices(); }, off, "agent")));
    root.appendChild(field("Flow", chipGroup("Flow", [2, 6, 20, 60].map((v) => ({ v, text: v + " L/s" })), (v) => ext && ext.flow_l_s === v, (v) => { ext.flow_l_s = v; lastExt = Object.assign({}, ext); renderDevices(); }, off)));
    root.appendChild(field("Discharge", chipGroup("Discharge start", [{ v: 60, text: "60 s (30 s after ignition)" }, { v: 150, text: "150 s (late)" }], (v) => ext && ext.start_s === v, (v) => { ext.start_s = v; lastExt = Object.assign({}, ext); renderDevices(); }, off)));
    const add = document.createElement("button");
    add.type = "button"; add.className = "mir-btn"; add.disabled = true; add.title = "One extinguisher in this version"; add.textContent = "+ Add device";
    root.appendChild(field("", add));
    if (env === "moon") {
      const n = document.createElement("div"); n.className = "mir-note moon"; n.style.marginTop = "10px";
      n.textContent = "Only 2 Moon runs exist: no extinguisher, and P1 CO₂ at 20 L/s. Other settings show the nearest of those.";
      root.appendChild(n);
    }
  }
  function setPosition(p, fromViewer) {
    if (p === null || p === undefined) { if (settings.ext) lastExt = Object.assign({}, settings.ext); settings.ext = null; }
    else if (POS.indexOf(p) < 0) return;
    else { settings.ext = Object.assign({}, lastExt, { position: p }); lastExt = Object.assign({}, settings.ext); }
    renderDevices();
    if (!fromViewer) post({ type: "mir:highlight", position: settings.ext ? settings.ext.position : null });
    else post({ type: "mir:highlight", position: settings.ext ? settings.ext.position : null });
  }

  // ---------- viewer ----------
  const frame = $("viewer");
  function post(m) { try { if (frame.contentWindow) frame.contentWindow.postMessage(m, location.origin); } catch (e) {} }
  window.addEventListener("message", (e) => {
    if (e.source !== frame.contentWindow || !e.data) return;
    const d = e.data;
    if (d.type === "mir:ready") {
      viewerReady = true; has3d = d.scenarios || [];
      post({ type: "mir:highlight", position: settings.ext ? settings.ext.position : null });
      if (pendingScenario) showScenario(pendingScenario);
    } else if (d.type === "mir:pick" && d.position) setPosition(d.position, true);
  });
  function showScenario(id) {
    pendingScenario = id;
    if (!viewerReady) return;
    if (has3d.indexOf(id) >= 0) { post({ type: "mir:setScenario", id }); $("viewerNote").textContent = ""; }
    else $("viewerNote").textContent = "No 3D result for this run yet.";
  }

  // ---------- run card ----------
  const OUT = { out: ["out", "Put out"], relit: ["relit", "Knocked down, re-lit"], reduced: ["reduced", "Reduced"], none: ["none", "No effect"] };
  function outcomeOf(run) {
    const m = run.metrics || {};
    if (m.outcome !== undefined) return m.outcome;
    if (!run.params || !run.params.ext) return null;
    if (m.t_out_after_discharge_s != null) return m.reignited_s != null ? "relit" : "out";
    if (m.mean_hrr_after_discharge_kw != null) return m.mean_hrr_after_discharge_kw < 0.5 * (run.params.hrr_kw || 20) ? "reduced" : "none";
    return null;
  }
  const num = (v, d) => (v == null || isNaN(v) ? null : Number(v).toFixed(d == null ? 1 : d));
  const FN = { atmosphere: "environment", fan_on: "cabin fan", hrr_kw: "fire size", ext_position: "extinguisher position", ext_agent: "agent", ext_flow_l_s: "flow", discharge_start_s: "discharge start" };
  function fv(f, v) {
    if (v === null || v === "none") return "none";
    if (f === "fan_on") return v ? "on" : "off";
    if (f === "hrr_kw") return v + " kW";
    if (f === "ext_flow_l_s") return v + " L/s";
    if (f === "discharge_start_s") return v + " s";
    if (f === "atmosphere") return v === "moon" ? "Moon Base" : "Mir cabin";
    return String(v);
  }
  function diffText(diffs) { return (diffs || []).map((d) => (FN[d.factor] || d.factor) + " " + fv(d.factor, d.asked) + " → " + fv(d.factor, d.got)).join("; "); }

  function kv(k, v, small) { return `<div><div class="k">${esc(k)}</div><div class="v">${v}${small ? ` <small>${small}</small>` : ""}</div></div>`; }
  function tiles(run) {
    const m = run.metrics || {}, ext = run.params && run.params.ext;
    const dash = "–";
    if (!ext) {
      return kv("Peak fire size", m.peak_hrr_kw != null ? num(m.peak_hrr_kw) + " kW" : dash, "no extinguisher") +
        kv("Smoke at module centre", visText(m)) + kv("Soyuz hatch", soyuzText(m)) +
        kv("CO₂ at core hatch", m.core_hatch_max_co2 != null ? num(m.core_hatch_max_co2 * 100, 2) + " %" : dash);
    }
    const kd = m.knockdown_pct != null ? Math.round(m.knockdown_pct * 100) + " %" : dash;
    const lo = m.min_hrr_after_discharge_kw != null ? num(m.min_hrr_after_discharge_kw) + " kW" : dash;
    const ex = m.crew_co2_excess != null ? (m.crew_co2_excess >= 0 ? "+" : "") + num(m.crew_co2_excess * 100, 2) + " pts" : "";
    return kv("Fire knocked down", kd, "in 60 s") + kv("Lowest fire size", lo, "vs ~19 kW") +
      kv("Agent used", m.agent_kg != null ? num(m.agent_kg, 2) + " kg" : dash) +
      kv("Crew CO₂ at core hatch", m.core_hatch_max_co2 != null ? num(m.core_hatch_max_co2 * 100, 2) + " %" : dash, ex) +
      kv("Smoke at module centre", visText(m)) + kv("Soyuz hatch", soyuzText(m));
  }
  function visText(m) {
    if (m.module_center_vis_below_3m_s === undefined) return "–";
    return m.module_center_vis_below_3m_s == null ? "stays clear" : "smoky from " + Math.round(m.module_center_vis_below_3m_s) + " s";
  }
  function soyuzText(m) { return m.soyuz_hatch_min_vis_m == null ? "–" : m.soyuz_hatch_min_vis_m < 3 ? "smoky" : "clear"; }

  function chartSvg(series, ctrl, run) {
    const W = 520, H = 170, L = 36, R = 10, T = 8, B = 22;
    const pts = series && series.length ? series : null;
    if (!pts) return '<div class="mir-note">No fire-size curve for this run.</div>';
    const tmax = Math.max.apply(null, pts.map((p) => p[0]).concat(ctrl ? ctrl.map((p) => p[0]) : [0]));
    const ymax = Math.max(25, Math.ceil(Math.max.apply(null, pts.map((p) => p[1]).concat(ctrl ? ctrl.map((p) => p[1]) : [0])) / 5) * 5);
    const x = (t) => L + (t / tmax) * (W - L - R), y = (v) => T + (1 - v / ymax) * (H - T - B);
    const path = (a) => a.map((p, i) => (i ? "L" : "M") + x(p[0]).toFixed(1) + " " + y(p[1]).toFixed(1)).join("");
    const ext = run.params && run.params.ext;
    let s = `<svg class="mm-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Fire size over time">`;
    if (ext) s += `<rect x="${x(ext.start_s)}" y="${T}" width="${Math.max(2, x(ext.start_s + (ext.duration_s || 20)) - x(ext.start_s))}" height="${H - T - B}" fill="var(--agent-soft)" stroke="var(--agent-line)"/>`;
    [0, ymax / 2, ymax].forEach((v) => { s += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="${L - 4}" y="${y(v) + 3}" text-anchor="end">${Math.round(v)}</text>`; });
    for (let t = 0; t <= tmax; t += tmax > 400 ? 120 : 60) s += `<text x="${x(t)}" y="${H - 6}" text-anchor="middle">${t}</text>`;
    s += `<text x="${W - R}" y="${H - 6}" text-anchor="end">s</text><text x="${L + 2}" y="${T + 9}">kW</text>`;
    if (ctrl) s += `<path d="${path(ctrl)}" fill="none" stroke="var(--muted)" stroke-width="1.6" stroke-dasharray="5 4"/>`;
    s += `<path d="${path(pts)}" fill="none" stroke="var(--fire)" stroke-width="2"/></svg>`;
    return s;
  }
  async function getRun(id) {
    if (!runCache[id]) runCache[id] = api("/api/sim/run/" + encodeURIComponent(id)).catch((e) => { delete runCache[id]; throw e; });
    return runCache[id];
  }

  const MOON_WAIT = "The Moon Base runs are still computing; showing the nearest Mir cabin run instead.";
  function moonPending() {
    const mr = library && library.runs ? library.runs.filter((r) => r.group === "moon" || (r.params && r.params.atmosphere === "moon")) : [];
    return mr.some((r) => r.status !== "done");
  }
  function emptyState() {
    activeExp = -1; shownRunId = null;
    const tabs = history.map((h, i) => `<button type="button" data-i="${i}" aria-pressed="false" title="${esc(h.run.label)}">EXP${h.n}</button>`).join("");
    $("runOut").innerHTML = '<div class="mm-empty" style="margin-top:14px">Press Run to see the nearest precomputed result</div>' +
      (tabs ? `<div class="mm-card-wrap"><div class="mm-tabs" role="group" aria-label="Saved earlier runs" style="flex-direction:row;flex-wrap:wrap"><span class="muted" style="font-size:12px;align-self:center">Saved earlier runs:</span>${tabs}</div></div>` : "");
    $("runOut").querySelectorAll(".mm-tabs button").forEach((b) => (b.onclick = () => showCard(history[+b.dataset.i], +b.dataset.i, true)));
  }
  async function showCard(entry, idx, saved) {
    activeExp = idx;
    const run = entry.run, out = outcomeOf(run);
    const box = $("runOut");
    const badge = run.status !== "done" ? `<span class="mir-badge pending">${esc(run.status === "running" || run.status === "failed" ? "still computing" : "not computed")}</span>`
      : out && OUT[out] ? `<span class="mir-badge ${OUT[out][0]}">${OUT[out][1]}</span>` : `<span class="mir-badge none">${run.params && run.params.ext ? "no result" : "control"}</span>`;
    let src;
    const moonFallback = env === "moon" && !saved && ((run.params && run.params.atmosphere !== "moon") || moonPending());
    const diffs = (entry.differences || []).filter((d) => !(moonFallback && d.factor === "atmosphere"));
    if (saved) {
      const cur = settingsToQuery(settings), ask = entry.asked || {}, ch = [];
      Object.keys(FN).forEach((f) => { if (f in cur || f in ask) { const a = ask[f] === undefined ? "none" : ask[f], c = cur[f] === undefined ? "none" : cur[f]; if (a !== c) ch.push({ factor: f, asked: a, got: c }); } });
      src = "Saved earlier run (EXP" + entry.n + ")." + (!entry.asked || ch.length ? " Its settings differ from the current ones" + (ch.length ? ": " + esc(ch.map((d) => (FN[d.factor] || d.factor) + " " + fv(d.factor, d.asked) + " (now " + fv(d.factor, d.got) + ")").join("; ")) : "") + "." : " It was run with the current settings.");
    } else if (moonFallback) src = MOON_WAIT + (run.status === "done" && diffs.length ? " Also differs in: " + esc(diffText(diffs)) : "");
    else if (run.status !== "done") src = "This run is still computing; showing its setup only.";
    else if (entry.match === "exact") src = "Precomputed run matching your setting.";
    else src = "Nearest precomputed run — differs in: " + esc(diffText(entry.differences) || "setup");
    const tabs = history.map((h, i) => `<button type="button" data-i="${i}" aria-pressed="${i === idx}" title="${esc(h.run.label)}">EXP${h.n}</button>`).join("");
    box.innerHTML = `<div class="mm-card-wrap"><div class="mm-card">
      <div class="mir-row">${badge}${run.group === "moon" || (run.params && run.params.atmosphere === "moon") ? '<span class="mir-badge none">Moon</span>' : ""}</div>
      <h3>${esc(run.label)}</h3><div class="muted" style="font-size:12.5px">${src}</div>
      ${run.status === "done" ? `<div class="mir-kv">${tiles(run)}</div><div id="mmChart"><div class="muted" style="font-size:12px">Loading fire-size curve…</div></div>` : ""}
      <div class="mir-row"><a class="mir-btn" target="_blank" rel="noopener" href="/mir/viewer/?scenario=${encodeURIComponent(run.id)}">Open full 3D view</a></div>
    </div><div class="mm-tabs" role="group" aria-label="Run history">${tabs}</div></div>`;
    box.querySelectorAll(".mm-tabs button").forEach((b) => (b.onclick = () => showCard(history[+b.dataset.i], +b.dataset.i, true)));
    shownRunId = run.id; showScenario(run.id);
    if (run.status !== "done") return;
    try {
      const [full, ctrl] = await Promise.all([getRun(run.id), run.id === "ext_control" ? null : getRun("ext_control").catch(() => null)]);
      if (shownRunId !== run.id || !$("mmChart")) return;
      $("mmChart").innerHTML = chartSvg(full.series && full.series.hrr, ctrl && ctrl.series && ctrl.series.hrr, run) +
        `<div class="mm-legend"><span><i></i>this run</span>${ctrl ? '<span><i class="d"></i>no discharge (control)</span>' : ""}${run.params && run.params.ext ? '<span><i class="s"></i>agent discharge</span>' : ""}</div>`;
    } catch (e) { if ($("mmChart")) $("mmChart").innerHTML = '<div class="muted" style="font-size:12px">Fire-size curve unavailable.</div>'; }
  }

  function pushHistory(entry) {
    const n = (history.length ? Math.max.apply(null, history.map((h) => h.n)) : 0) + 1;
    entry.n = n; history.push(entry);
    if (history.length > 8) history.shift();
    try { sessionStorage.setItem(HIST_KEY, JSON.stringify(history)); } catch (e) {}
    return history.length - 1;
  }
  async function runCurrent() {
    $("runOut").innerHTML = '<div class="mm-empty" style="margin-top:14px"><span class="mm-spin"></span>Finding the nearest precomputed run…</div>';
    try {
      const qs = new URLSearchParams(); const q = settingsToQuery(settings);
      Object.keys(q).forEach((k) => { if (q[k] !== undefined) qs.set(k, q[k]); });
      const r = await api("/api/sim/nearest?" + qs);
      if (r.mock) setMock(true);
      const entry = { run: { id: r.run.id, label: r.run.label, group: r.run.group, status: r.run.status, params: r.run.params, metrics: r.run.metrics, flow: r.run.flow },
        match: r.match, differences: r.differences, asked: settingsToQuery(settings) };
      const i = pushHistory(entry);
      await showCard(entry, i);
    } catch (e) {
      $("runOut").innerHTML = `<div class="mir-note warn" style="margin-top:14px">Could not look up a run: ${esc(e.message)}</div>`;
    }
  }

  // ---------- recommended experiment ----------
  async function runRecommended() {
    const panel = $("sweepPanel"), body = $("sweepBody");
    const q = (lastQuestion || "").trim();
    panel.hidden = false;
    if (!q) { body.innerHTML = '<div class="mir-note warn">Type a question in the Ask box first, then press Run again. Claude plans the experiment around your question.</div>';  return; }
    const seq = ++sweepSeq;
    body.innerHTML = '<div class="mm-ph"><span class="mm-spin"></span>Claude is planning an experiment for your question…</div>';
    let spec;
    try {
      spec = await api("/api/sim/recommend", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: q, settings: getSettings() }) });
    } catch (e) {
      if (seq !== sweepSeq) return;
      body.innerHTML = `<div class="mir-note warn">Could not get a recommendation: ${esc(e.message)}. Try again in a moment.</div>`; return;
    }
    if (seq !== sweepSeq) return;
    body.innerHTML = "";
    const host = document.createElement("div"); body.appendChild(host);
    if (!window.MirSweep || !library) { host.innerHTML = '<div class="mir-note warn">The parameter table is not available yet.</div>'; return; }
    try {
      sweepApi = window.MirSweep.mount(host, { library, settings: getSettings(), spec, onRun: (factors) => {
        location.href = "/mir/doe?env=" + env + "&q=" + encodeURIComponent(q) + "&f=" + encodeFactors(factors);
      } });
    } catch (e) { host.innerHTML = `<div class="mir-note warn">Parameter table failed: ${esc(e.message)}</div>`; }
    panel.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  // ---------- wiring ----------
  function updateRunHint() {
    $("runHint").textContent = mode === "rec" ? (lastQuestion ? "Claude proposes a set of runs" : "needs a question in the Ask box") : "shows the nearest precomputed run";
  }
  document.querySelectorAll('input[name="mode"]').forEach((r) => (r.onchange = () => { mode = r.value; if (mode === "current") $("sweepPanel").hidden = true; updateRunHint(); }));
  $("runBtn").onclick = () => { if (mode === "rec") runRecommended(); else { $("sweepPanel").hidden = true; runCurrent(); } };
  document.addEventListener("mir:question", (e) => { const q = e.detail && e.detail.question; if (q) { lastQuestion = q; updateRunHint(); } });

  renderContext(); renderDevices(); updateRunHint();
  emptyState();

  const qaHost = $("qa");
  if (window.MirQA) {
    try { window.MirQA.mount(qaHost, { getSettings, initialQuestion: urlQ, autoAsk: !!urlQ }); }
    catch (e) { qaHost.innerHTML = '<div class="mm-ph">The Q&amp;A panel failed to start: ' + esc(e.message) + "</div>"; }
  } else qaHost.innerHTML = '<div class="mm-ph">The Q&amp;A panel is not available yet.</div>';

  api("/api/sim/library").then((lib) => {
    library = lib; if (lib.mock) setMock(true);
    renderDevices();
  }).catch((e) => {
    const n = document.createElement("div"); n.className = "mir-note warn"; n.textContent = "Could not load the run library: " + e.message;
    $("strip").appendChild(n);
  });
})();
