// Main page of the Mir simulation: the sim frame (sim_shell.js), then the centre. The left column is the case
// tree (sim_jobs.js): a run name, the parameters the library offers, Run, and the named jobs. Run starts a job that
// replays the run's cached FDS solve (queued, solving N%, done; "not simulated yet" for a setting the library
// lacks, SA-3). A job opens in the centre as the solver monitor, then, once done, as the result: the run
// workbench (sim_workbench.js: run card, 3D, field map with cell inspector, chart grid), with a "Solve log" tab. Main (pinned) is the 3D setup view.
// The settings are on the configuration bar docked under the centre (sim_config.js). Built on SimState, SimLibrary,
// SimJobs, SimConfig, SimRunCard, SimViewer and SimFields. The open job is in the URL (job=),
// the open run in s.run.
// A Goal A setting the library lacks runs as a real FDS job on the server (POST /api/mir/jobs, rag/sim_jobs.py): the
// centre shows its live progress and growing charts (SimJobs.liveMonitor), then its result (GET /api/mir/jobs/<id>/run).
// Without FDS on the server ("blocked") or for a setting the runner cannot express, the old dummy job stands in.
(function () {
  "use strict";
  const esc = SimState.esc, FIXED = SimState.FIXED;
  // the case (sim_case.js): ?case=moon is the Moon base, anything else is Mir; MOON is null for Mir so every branch below is skipped
  const CASE = window.SimCase || { isMoon: false, hide: {}, url: (u) => u }, MOON = CASE.isMoon ? CASE : null, HIDE = CASE.hide || {};
  let seq = 0;               // bumped on every render; a late result of an older one is dropped
  let viewing = null;        // {id, label, ext, flow, run} of the run on screen
  let viewer = null;
  let stage = "3d";          // "3d" | "fields"
  let fields = null;         // SimFields handle while the Fields view is open
  let bench = null;          // SimWorkbench handle while a result is open
  let active = null;         // id of the job open in the centre; null = Main (setup)
  let tab = "result";        // "result" | "solve": which view of a done job
  let mon = null, live = false;   // the solver monitor on screen; live = it follows a job that is not done yet
  let lmon = null;           // the live FDS monitor on screen (SimJobs.liveMonitor), for a job with fdsJob
  let clock = null;          // run time (s) shared by the 3D playback and the Fields slider; null until one moves

  // ---- the environment of this visit: the Mir cabin, or the Moon base (?env=moon from the start page's Moon Base card;
  // ?env=mir switches back). The Moon base changes what the assistant answers for (30 % O2 at 70.3 kPa, NASA's planned
  // lunar cabin); the 3D runs are still the Mir cabin library, which has no Moon runs yet, and the page says so.
  const ENV_KEY = "sim-env";
  let ENV = "mir";
  try {
    const q = new URLSearchParams(location.search).get("env");
    if (q === "moon" || q === "mir") sessionStorage.setItem(ENV_KEY, q);
    ENV = sessionStorage.getItem(ENV_KEY) === "moon" ? "moon" : "mir";
    if (q) { const u = new URL(location.href); u.searchParams.delete("env"); history.replaceState(history.state, "", u.pathname + u.search + u.hash); }
  } catch (e) { /* the Mir cabin */ }
  if (MOON) ENV = "mir";   // ?case=moon is the lunar habitat itself (sim_case.js): this Mir-cabin Moon mode and its note do not apply

  // ---- frame and centre
  const sh = SimShell.mount(document.body, {
    envLabel: ENV === "moon" ? "Moon base · 30 % O₂ · 70.3 kPa" : null,
    runInCentre: true,   // Run, the run name and Sweep run sit in the Setup panel's footer (below), not in the left column
    onRun: () => runCurrent(),
    onRecommend: () => runRecommended(),
    getContextLabel: contextLabel,
    // exploreHref: (a) => url for an answer's "Explore data" (a = {text, sources, studies, lab}); DoE passes
    // its dashboard link here later. Unset, the answer links to the Lab on its main study (a.lab).
    getSettings: () => {
      const s = SimState.get(), j = openJob(), d = j ? j.devices : s.devices, ext = d.ext;
      const nz = ext && window.MirGoalA ? window.MirGoalA.nozzle(ext, j && j.goalA && j.goalA.point) : null;
      if (MOON) return { env: "moon", ext: null, fan_on: true, hrr_kw: d.hrr_kw != null ? d.hrr_kw : MOON.fixed.hrr_kw, gravity_m_s2: d.gravity_m_s2 };
      return { env: ENV, ext: ext ? { position: ext.position, xyz: nz ? nz.xyz : undefined, aim: nz ? nz.aim : undefined, agent: ext.agent, flow_l_s: ext.flow_l_s } : null, fan_on: d.fan_on, hrr_kw: d.hrr_kw != null ? d.hrr_kw : FIXED.hrr_kw };
    },
    // Goal A (mir_goal_a.js): every question carries the setup as Goal A context; the answer's proposed runs show as cards
    extraBody: window.MirGoalA ? () => window.MirGoalA.extraBody() : undefined,
    renderCards: window.MirGoalA ? (t, cards) => window.MirGoalA.renderCards(t, cards) : undefined,
    // the assistant (rag/sim_pipeline.py): the answer, answer-path and graph agents in parallel, then one final response
    // drawn as summary, candidates, graph, DAG, answer, citations (mir_goal_a.js draws the middle three)
    pipeline: !!window.MirGoalA,
    welcome: MOON ? MOON.welcome : "Ask anything about fire safety in this module. I search NASA's PSI flight-test data and can place an extinguisher for you.",
    // no example questions under the greeting (the demo questions still replay their committed answers when typed)
    examples: MOON ? MOON.examples : undefined,
    renderFinal: window.MirGoalA ? (host, f) => window.MirGoalA.drawFinal(host, f) : undefined,
    // History drawer: this browser's runs (the jobs), each opening as a kept tab
    historyRuns: () => SimJobs.list().map((j) => ({ id: j.id, name: j.name, detail: ptxt(j.devices, j), at: j.created,
      status: j.status, progress: SimJobs.progress(j.id) })),
    onHistoryRun: (id) => { if (SimJobs.get(id)) openTab(id, true); },
  });
  const centre = sh.centre;
  // VS Code-style frame: run tabs above the centre (sim_tabs.js) and draggable dividers (sim_layout.js); both are
  // saved in localStorage, so the open tabs, the active one and the pane sizes come back after a reload
  sh.root.classList.add("st-shell");
  SimLayout.mountShell(sh);
  // Lab tabs ("lab:<dataset key>"): a PSI dataset's Lab page in the centre, opened from a study in the chat's diagram
  // the Result tab ("page:result") is framed the same way: the demo answer's candidates, their FDS runs and the PSI tests
  // on one page (/mir/result, rag/sim_result.py)
  const RESULT = "page:result", RESULT_SRC = "/mir/result";
  // a Final report tab ("report:<id>", rag/sim_report.py) is framed the same way too
  const isReport = (id) => typeof id === "string" && id.indexOf("report:") === 0;
  const isLab = (id) => typeof id === "string" && (id.indexOf("lab:") === 0 || id === RESULT || isReport(id));
  const labKey = (id) => id.slice(4);
  const labName = (id) => { if (id === RESULT) return "Result"; if (isReport(id)) return "Final report"; const d = (window.WW_DATASETS || {})[labKey(id)]; return (d && (d.name || d.id) || labKey(id)) + " lab"; };
  // the Dashboard tab (the Lab page, /lab, framed in the centre) has this id; every other tab is a job
  const DASH = "dashboard", DASH_SRC = "/lab";
  // a hidden part (Moon, this pass) is never opened, not even from a saved tab or a ?job= link
  const hiddenTab = (id) => !!id && ((id === DASH && HIDE.dashboard) || (id === RESULT && HIDE.resultPage) || (isReport(id) && HIDE.report));
  const tabs = SimTabs.create({ exists: (id) => !hiddenTab(id) && (id === DASH || isLab(id) || !!SimJobs.get(id)) });
  centre.innerHTML =`<div class="sim-tabs" id="jobTabs" role="group" aria-label="Job view" hidden>
      <button type="button" class="mir-chip" data-t="result">Result</button><button type="button" class="mir-chip" data-t="solve">Solve log</button>
    </div>
    <section class="sim-head panel" id="runHead" aria-label="Run"></section>
    <div class="sim-stage">
      <div class="sim-vtoggle" id="vtoggle" role="group" aria-label="View" hidden>
        <button type="button" class="mir-chip" data-v="3d">3D</button><button type="button" class="mir-chip" data-v="fields">Fields</button>
      </div>
      <div class="mir-viewer" id="viewer"></div>
      <div class="sf-host" id="fieldsHost" hidden></div>
    </div>
    <section class="sim-plot panel" id="runPlot" aria-label="Plot"></section>
    <section class="sw-host" id="workbench" aria-label="Result"></section>
    <section class="sim-solve panel" id="solveHost" aria-label="Solve" hidden></section>
    <section class="sim-dash panel" id="dashHost" aria-label="Dashboard" hidden></section>`;
  const $ = (id) => document.getElementById(id);
  const head = $("runHead"), plot = $("runPlot"), solveHost = $("solveHost"), tabsEl = $("jobTabs");
  const showError = (msg) => { head.innerHTML = `<div class="mir-note warn">${esc(msg)}</div>`; plot.innerHTML = ""; };
  // the setting as text: the nozzle point, never a preset id (SimJobs.paramText starts with the hidden position key)
  const ptxt = (d, j) => (window.MirGoalA ? window.MirGoalA.paramText(d, j && j.goalA && j.goalA.point) : SimJobs.paramText(d));
  const titleOf = (j) => (ptxt(j.devices, j) === j.name ? j.name : j.name + " \u00b7 " + ptxt(j.devices, j));
  const openJob = () => (active ? SimJobs.get(active) : null);

  // ---- 3D view
  viewer = SimViewer.mount($("viewer"), { q: "both" });
  // no nozzle presets: the viewer no longer offers markers to pick, so a pick (an older viewer build) changes nothing
  viewer.on("pick", () => { syncViewer(); });
  // 3D and Fields follow each other's time; setTime on either side does not echo back.
  viewer.on("time", (t) => { clock = t; if (fields) fields.setTime(t); });
  function syncViewer() {
    const s = SimState.get(), x = s.devices.ext;
    if (MOON) {   // no jet, hatches or annotations in the Moon scene
      viewer.highlight(null); viewer.setScenario(null);
      return;
    }
    // the jet arrow follows the agent and flow on the bar; the core hatch follows the bar's Cabin card (open: outline)
    if (viewer.setJet) viewer.setJet(!s.run && x ? { agent: x.agent, flow: x.flow_l_s } : null);
    if (viewer.setCoreHatch) viewer.setCoreHatch(!s.run ? (s.devices.core_hatch === "closed" ? "closed" : "open") : null);
    // the agent view's labels: fan, discharge start and the Soyuz descent hatch of the setup on the bar
    if (viewer.setAnnot) viewer.setAnnot({ fan: s.devices.fan_on !== false, start_s: x && typeof x.start_s === "number" ? x.start_s : null, soyuz: s.devices.dm_hatch === "closed" ? "closed" : "open" });
    if (s.run) {
      viewer.highlight(null); viewer.setScenario(null);          // the workbench has its own 3D view
    } else {
      viewer.setScenario(null);
      const nz = window.MirGoalA && s.devices.ext ? window.MirGoalA.nozzle(s.devices.ext) : null;   // the nozzle is a free point
      if (nz) viewer.setPosition(Object.assign(window.MirGoalA.toViewer(nz.xyz), { aim: nz.aim }));
      else viewer.highlight(null);
    }
  }

  // The Goal A baseline heat release (kW, the no-extinguisher run the agent compares against; POST /api/mir/kpi), for the
  // run card's "vs baseline" line when the library has no control run of its own. Fetched once; null when unavailable.
  let baseP = null;
  const baselineHrr = () => MOON ? Promise.resolve(null) : (baseP = baseP || fetch("/api/mir/kpi", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
    .then((r) => (r.ok ? r.json() : null)).then((j) => (j && j.baseline && typeof j.baseline.hrr_kw === "number" ? j.baseline.hrr_kw : null), () => null));

  // The library's cached copy of a run (the index) has no "fields"; the run endpoint adds it.
  const fieldsOf = {};
  function withFields(run) {
    if (run.fields) return Promise.resolve(run);
    if (!fieldsOf[run.id]) fieldsOf[run.id] = fetch("/api/sim/run/" + encodeURIComponent(run.id)).then((r) => (r.ok ? r.json() : {})).then((j) => j.fields || null, () => null);
    return fieldsOf[run.id].then((f) => (f ? Object.assign({}, run, { fields: f }) : run));
  }

  // ---- 3D | Fields: the toggle shows only for a run that carries field data
  const vtoggle = $("vtoggle"), fieldsHost = $("fieldsHost"), viewerEl = $("viewer");
  function renderStage(run) {
    const has = !!(run && run.fields && run.fields.data);
    if (!has) stage = "3d";
    vtoggle.hidden = !has;
    [...vtoggle.children].forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === stage)));
    viewerEl.hidden = stage === "fields"; fieldsHost.hidden = stage !== "fields";
    if (stage === "fields" && has) {
      if (fields) fields.setRun(run);
      else { fields = SimFields.mount(fieldsHost, { run, time: clock }); fields.onTime((t) => { clock = t; viewer.setTime(t); }); }
    } else if (fields) { fields.destroy(); fields = null; }
  }
  [...vtoggle.children].forEach((b) => { b.onclick = () => { stage = b.dataset.v; renderStage(viewing && viewing.run); }; });

  // ---- left column: the form and the jobs
  // A setting is cached when the index holds a done run with exactly its factors (SimLibrary.cached).
  // (matched by coordinates when Goal A is on the page: the nozzle is a free point, not a preset id)
  const isCached = (devices) => (window.MirGoalA ? (SimLibrary.index ? !!window.MirGoalA.findRun(devices) : null) : SimLibrary.cached(devices));
  const form = SimJobs.mountForm(document.createElement("div"), {
    // the box holds the next name to keep or type over: run3, or sweep2 in "recommended" mode
    suggest: () => (sh.mode() === "recommended" ? SimJobs.nextSweepName() : SimJobs.nextName()),
    getDevices: () => SimState.get().devices,
    setDevices: (d) => SimState.set({ devices: d }),
    isCached, knobs: false,   // the settings are on the configuration bar below
  });
  const formEl = form.input.parentNode;
  sh.runBtn.before(formEl);
  form.reset();
  // switching current setup / recommended swaps a suggested name (runN <-> sweepN); a typed name stays
  sh.root.addEventListener("change", (e) => { if (e.target.name === "simMode" && /^(run|sweep)\d+$/i.test(form.input.value.trim())) form.reset(); });
  // Enter in the name box runs, as on /mir; typing clears the "Enter a run name first" prompt
  form.input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); runCurrent(); } });
  form.input.addEventListener("input", () => { if (form.input.value.trim()) sh.setStatus(""); });
  let savedReports = [];   // [{id, created, title, headline, ...}] newest first, from GET /api/sim/reports
  async function loadReports() {
    try { const r = await fetch("/api/sim/reports?limit=8"); if (r.ok) savedReports = (await r.json()).reports || []; } catch (e) { /* the list still works */ }
    if (typeof jobList !== "undefined" && jobList) { jobList.render(); tabBar.render(); }
  }
  // left list: a single click opens the job in the preview tab, a double click keeps it (VS Code)
  const jobList = SimJobs.mountList(sh.list, {
    active: () => active,
    onOpen: (j) => openTab(j.id, false),
    onPin: (j) => openTab(j.id, true),
    onMain: () => { tabs.activate(null); goTab(null); },
    // under the saved runs: Dashboard opens the Lab page with the runs' rule, a single click in the preview tab and a
    // double click as a kept tab
    extra: () => [{ id: DASH, label: "▦ Dashboard", href: DASH_SRC, on: active === DASH, onOpen: () => openTab(DASH, false), onPin: () => openTab(DASH, true) },
      { id: RESULT, label: "◆ Result", href: RESULT_SRC, on: active === RESULT, onOpen: () => openTab(RESULT, false), onPin: () => openTab(RESULT, true) }]
      .filter((x) => !hiddenTab(x.id))
      .concat((HIDE.report ? [] : savedReports).slice(0, 8).map((r) => { const id = "report:" + r.id;
        return { id, label: "★ " + (r.title || "Final report"), href: "/mir/report?id=" + r.id, on: active === id, onOpen: () => openTab(id, false), onPin: () => openTab(id, true) }; })),
    onRemove: (j) => {
      const next = tabs.has(j.id) ? tabs.close(j.id) : tabs.active();
      if (active === j.id) active = null;            // nothing to save for a job that is going away
      SimJobs.remove(j.id);
      if (next !== active) goTab(next); else tabBar.render();
    },
  });

  // ---- run tabs: Main is always the first tab; each job tab keeps its own view (Result / Solve log, the clock,
  // the scroll positions) while another tab is shown
  // The tab row holds the strip and, at its right end, the open run's Result | Solve log switch (as VS Code puts an
  // editor's own actions at the end of its tab row), so the switch takes no row of its own in the centre.
  const tabRow = document.createElement("div");
  tabRow.className = "st-row";
  sh.root.insertBefore(tabRow, centre);
  const tabBar = tabs.mountBar(tabRow, {
    label(id) {
      if (id === RESULT) return { name: "◆ Result", detail: "Simulation + PSI", mark: "", status: "done" };
      if (isReport(id)) { const r = savedReports.find((x) => "report:" + x.id === id); return { name: "★ " + (r && r.title || "Final report"), detail: "PSI vs simulation", mark: "", status: "done" }; }
      if (isLab(id)) return { name: labName(id), detail: "PSI data", mark: "", status: "done" };
      if (id === DASH) return { name: "▦ Dashboard", detail: "Lab" };
      const j = SimJobs.get(id);
      if (!j) return { name: id };
      const p = ptxt(j.devices, j);
      const mark = j.status === "done" ? "✓" : j.status === "missing" || j.status === "failed" ? "✗" : j.status === "cancelled" ? "–" : j.status === "solving" ? Math.round(SimJobs.progress(j.id) * 100) + "%" : "⋯";
      return { name: j.name, detail: p === j.name ? "" : p, mark, status: j.status };
    },
    onActivate: (id) => goTab(id),
  });
  const tabEnd = document.createElement("div");
  tabEnd.className = "st-end";
  tabEnd.appendChild(tabsEl);
  tabRow.appendChild(tabEnd);
  const wbHost = $("workbench");
  function saveView() {
    if (!active || !tabs.has(active)) return;
    const v = Object.assign({}, tabs.view(active), { tab });
    if (bench && viewing) {
      v.time = bench.time; v.scroll = wbHost.scrollTop;
      const c = wbHost.querySelector(".sw-charts"); v.chartsScroll = c ? c.scrollTop : 0;
    }
    tabs.setView(active, v);
  }
  // show tab id (null = Main); the tab store already has it
  function goTab(id) {
    if (id && id !== DASH && !isLab(id) && !SimJobs.get(id)) id = null;
    if (id === active && (id || centre.dataset.view === "setup")) { tabBar.render(); jobList.render(); return; }
    saveView();
    active = id;
    const j = openJob(), v = active ? tabs.view(active) : null;
    tab = j && j.status === "done" ? (v && v.tab === "solve" ? "solve" : "result") : "solve";
    render();
  }
  function openTab(id, keep) { if (keep) tabs.pin(id); else tabs.preview(id); goTab(id); }
  window.addEventListener("pagehide", saveView);   // the clock and scroll of the open tab survive a reload

  // The setup's "cached ✓" / "not simulated yet" is on the configuration bar; the Run box shows only warnings.
  function renderStatus() { sh.setStatus(""); }

  function contextLabel() {
    if (active === DASH) return "Dashboard (Lab)";
    if (active === RESULT) return "Result (simulation + PSI)";
    const j = openJob();
    if (j) return titleOf(j);
    const d = SimState.get().devices, x = d.ext, t = ptxt(d);
    return x ? `${t} · ${SimState.levelText("ext_agent", x.agent)} ${x.flow_l_s} L/s` : t.replace(/^none/, "No extinguisher");
  }
  const renderContext = () => sh.refreshContext();

  // ---- the centre: setup, solver monitor, result
  function stopMon() { if (mon) { mon.destroy(); mon = null; } if (lmon) { lmon.destroy(); lmon = null; } live = false; }
  function clearResult() { viewing = null; head.innerHTML = ""; plot.innerHTML = ""; renderStage(null); if (bench) { bench.destroy(); bench = null; } }
  const setRun = (id) => { if (SimState.get().run !== id) SimState.set({ run: id }); };
  function setJobParam(id) {
    try {
      const u = new URL(location.href);
      if (id) u.searchParams.set("job", id); else u.searchParams.delete("job");
      history.replaceState(history.state, "", u.pathname + u.search + u.hash);
    } catch (e) { /* the page still works */ }
  }

  // a Lab tab's host: the Lab page of one PSI dataset (main's per-dataset tabs, "lab:<dataset key>")
  const labHost = document.createElement("section");
  labHost.className = "sim-lab"; labHost.setAttribute("aria-label", "PSI dataset"); labHost.hidden = true;
  centre.appendChild(labHost);
  function showLab(id) {   // the Lab page of one dataset, in the centre
    const src = CASE.url(id === RESULT ? RESULT_SRC : isReport(id) ? "/mir/report?id=" + encodeURIComponent(id.slice(7)) : "/lab?pane=1&d=" + encodeURIComponent(labKey(id)));
    const f = labHost.querySelector("iframe");
    if (!f || f.dataset.src !== src) labHost.innerHTML = `<iframe title="${esc(labName(id))}" src="${esc(src)}" data-src="${esc(src)}"></iframe>`;
    labHost.hidden = false;
  }
  window.SimLabTabs = { open(key, acr) { const id = "lab:" + key; tabs.pin(id); goTab(id); } };

  if (ENV === "moon") {   // what the Moon base mode covers, at the top of the chat
    const n = document.createElement("div");
    n.className = "sim-env-note";
    n.innerHTML = `<b>Moon base</b> · answers are for 30 % O₂ at 70.3 kPa (10.2 psi), NASA's planned lunar cabin, from the PSI data.
      The 3D runs are still the Mir cabin library (21 % O₂, 101 kPa): no Moon runs are simulated yet. <a href="/mir/main?env=mir">Switch to the Mir cabin</a>`;
    (sh.chat || centre).prepend(n);   // the chat panel: the centre's layout shows only its own views
  }

  // ---- Final report: every finished run compared with the PSI data, written by the AI (POST /api/sim/report), as a tab.
  // Every report is kept on the server (data/answer_cache/reports); the left list shows the latest ones (GET /api/sim/reports).
  const repBox = document.createElement("div");
  repBox.className = "sim-report";
  // the three steps of a visit: ask first (the chat glows until then), run a setting, then the Final report button appears
  repBox.innerHTML = `<ol class="sim-steps" id="simSteps" aria-label="How to use this page">
      <li data-s="ask"><b>1</b><span>Ask the assistant first<small>right panel · it finds the PSI evidence and places candidates in 3D</small></span></li>
      <li data-s="run"><b>2</b><span>Run a setting<small>a candidate, or your own change in Setup</small></span></li>
      <li data-s="report"><b>3</b><span>Final report<small>appears once you have finished a run</small></span></li></ol>
    <button type="button" class="sim-report-btn" id="reportBtn" hidden><span>★</span> Final report</button>
    <div class="sim-report-note" id="reportNote" hidden></div>`;
  if (!HIDE.report) (sh.root.querySelector(".sim-left") || sh.root).appendChild(repBox);
  const repBtn = repBox.querySelector("#reportBtn"), repNote = repBox.querySelector("#reportNote");
  // the report covers the runs of this visit only: jobs created since the visit began (sessionStorage keeps the start
  // through a reload of this tab; a new visit starts a new report), not the older runs the list still holds
  const VISIT_KEY = "sim-visit-start";
  let visitStart = Date.now();
  try { const v = +sessionStorage.getItem(VISIT_KEY); if (v > 0) visitStart = v; else sessionStorage.setItem(VISIT_KEY, String(visitStart)); } catch (e) { /* this page load */ }
  const currentRuns = () => { const seen = new Set();
    return SimJobs.list().filter((j) => j.status === "done" && j.run && (j.created || 0) >= visitStart && !seen.has(j.run) && seen.add(j.run)).map((j) => ({ id: j.run, name: j.name })); };
  const ASKED_KEY = "sim-visit-asked", qa = HIDE.report ? null : (sh.chat || document.getElementById("qa"));   // no ask-first steps where the report is not offered
  let asked = false;
  try { asked = sessionStorage.getItem(ASKED_KEY) === "1"; } catch (e) { /* this page load */ }
  const badge = document.createElement("div");
  badge.className = "sim-ask-badge"; badge.textContent = "Start here · ask a question first";
  if (qa) qa.prepend(badge);
  const repHint = () => {
    if (!asked && qa && qa.querySelector(".mqa-q")) { asked = true; try { sessionStorage.setItem(ASKED_KEY, "1"); } catch (e) { /* memory */ } }
    const n = currentRuns().length;
    if (qa) qa.classList.toggle("sim-ask-first", !asked);
    badge.hidden = asked;
    const st = { ask: asked ? "done" : "now", run: n ? "done" : asked ? "now" : "next", report: n ? "now" : "next" };
    repBox.querySelectorAll(".sim-steps li").forEach((li) => { li.className = st[li.dataset.s]; });
    repBtn.hidden = !n;
    if (repBtn.disabled) return;   // a report is being written: its note stays
    repNote.hidden = !n;
    repNote.className = "sim-report-note"; repNote.textContent = n ? `Covers the ${n} run${n > 1 ? "s" : ""} you finished in this visit.` : "";
  };
  SimJobs.on(() => repHint());
  if (qa && window.MutationObserver) new MutationObserver(() => { if (!asked) repHint(); }).observe(qa, { childList: true, subtree: true });
  repHint();
  repBtn.addEventListener("click", async () => {
    const runs = currentRuns();
    if (!runs.length) { repNote.textContent = "Run at least one setting in this visit first: the report covers this visit's finished runs."; repNote.className = "sim-report-note warn"; return; }
    repBtn.disabled = true; repBtn.classList.add("busy");
    repNote.className = "sim-report-note"; repNote.textContent = `Writing the report on ${runs.length} run${runs.length > 1 ? "s" : ""}… this takes up to a minute.`;
    try {
      const r = await fetch("/api/sim/report", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ runs: runs.slice(0, 12) }) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j.id) throw new Error(j.detail || "HTTP " + r.status);
      repNote.textContent = j.writer === "ai" ? "Report ready." : "Report ready, written from the numbers (the AI was not available).";
      await loadReports();
      const id = "report:" + j.id; tabs.pin(id); goTab(id);
    } catch (e) {
      repNote.className = "sim-report-note warn"; repNote.textContent = "The report could not be made: " + e.message;
    } finally { repBtn.disabled = false; repBtn.classList.remove("busy"); }
  });
  if (!HIDE.report) loadReports();

  // the Dashboard: the Lab page in a frame, made once and kept while other tabs are shown (it keeps its own state)
  const dashHost = $("dashHost");
  tabs.on(() => { if (!tabs.has(DASH) && dashHost.firstChild) dashHost.innerHTML = ""; });   // its tab closed: drop the page
  function showDash() {
    if (!dashHost.firstChild) {
      const f = document.createElement("iframe");
      f.className = "sim-dash-frame"; f.title = "Dashboard (Lab)"; f.src = CASE.url(DASH_SRC + "?pane=1");   // no site header in the tab (graph.css)
      dashHost.appendChild(f);
    }
    dashHost.hidden = false;
  }

  function render() {
    const my = ++seq;
    // data-view "lab" serves both hosts: only the one the active tab needs is shown
    labHost.hidden = !isLab(active);
    if (isLab(active)) {   // a Lab tab: the dataset's page fills the centre
      stopMon(); dashHost.hidden = true; tabsEl.hidden = true; setRun(null); clearResult(); solveHost.hidden = true; sh.setView("lab"); showLab(active);
      setJobParam(null); jobList.render(); tabBar.render(); renderStatus(); renderContext();
      return;
    }
    const j = openJob();
    if (active && active !== DASH && !j) active = null;
    stopMon();
    dashHost.hidden = active !== DASH;
    if (active === DASH) {
      tabsEl.hidden = true;
      setRun(null); clearResult(); solveHost.hidden = true; sh.setView("lab"); showDash();
      setJobParam(DASH);
      jobList.render(); tabBar.render(); renderStatus(); renderContext();
      return;
    }
    tabsEl.hidden = !(j && j.status === "done");
    [...tabsEl.children].forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.t === tab)));
    if (!j) {
      setRun(null); clearResult(); solveHost.hidden = true; sh.setView("setup"); syncViewer();
    } else if (j.fdsJob && !(j.status === "done" && tab === "result")) {   // a real FDS run on the server: live progress and charts
      setRun(null); clearResult(); solveHost.hidden = false; sh.setView("solve"); showLive(j);
    } else if (j.dummy && window.MirGoalA) {                    // a Goal A setting the library lacks: the dummy FDS job
      tabsEl.hidden = true;
      setRun(null); clearResult(); solveHost.hidden = false; sh.setView("solve");
      window.MirGoalA.renderDummy(solveHost, j, SimJobs.progress(j.id));
    } else if (j.status === "done" && tab === "result") {
      solveHost.hidden = true; setRun(j.run); showRun(j, my);
    } else {
      setRun(null); clearResult(); solveHost.hidden = false; sh.setView("solve"); showSolve(j, my);
    }
    setJobParam(active);
    jobList.render(); tabBar.render(); renderStatus(); renderContext();
  }

  // the live view of an FDS job (rag/sim_jobs.py): progress, wall time and the charts growing as FDS steps on
  function showLive(j) {
    const x = j.devices && j.devices.ext;
    const start = x && typeof x.start_s === "number" ? 30 + x.start_s : null;   // ignition at 30 s; start_s is after ignition
    const m = lmon = SimJobs.liveMonitor(solveHost, { title: titleOf(j), band: start != null ? [start] : null,
      initial: j.status === "failed" || j.status === "cancelled" ? Object.assign({ series: {} }, SimJobs.live(j.id), { status: j.status, message: j.fdsMessage }) : SimJobs.live(j.id),
      onCancel: () => SimJobs.cancel(j.id) });
    m.jobId = j.id;
    if (!SimJobs.live(j.id) && j.fdsJob) {   // a finished, failed or reloaded job: one reply for the charts
      fetch("/api/mir/jobs/" + encodeURIComponent(j.fdsJob) + "/progress").then((r) => (r.ok ? r.json() : null), () => null)
        .then((p) => { if (p && lmon === m) m.update(p); });
    }
  }

  function showSolve(j, my) {
    if (j.status === "missing" || !j.run) { SimRunCard.notSimulated(solveHost, ptxt(j.devices, j)); return; }
    live = j.status !== "done";
    const m = mon = SimJobs.monitor(solveHost, { title: titleOf(j) });
    m.jobId = j.id;
    paintMon(j);
    Promise.all([SimLibrary.run(j.run).catch(() => null), SimJobs.loadSolve(j.run)]).then(([run, solve]) => {
      if (my === seq && mon === m) m.setData(run, solve);
    });
  }
  function paintMon(j) {
    if (!mon) return;
    if (j.status === "done") { mon.draw(1, "Done"); mon.showReplay(true); }
    else if (j.status === "solving") { const f = SimJobs.progress(j.id); mon.draw(f, "Solving " + Math.round(f * 100) + "%"); }
    else mon.draw(0, "Queued");
  }

  async function showRun(j, my) {
    const id = j.run;
    sh.setView("run");
    try {
      // an FDS job's run comes from the job (GET /api/mir/jobs/<id>/run): it is not in the bundle's library
      let run = j.fdsJob && /^job_/.test(id) ? await fdsRun(id.slice(4)) : await SimLibrary.run(id);
      if (run.status !== "done") throw new Error("404 unknown run id");
      let control = await SimLibrary.control(run.params && run.params.atmosphere).catch(() => null);
      run = await withFields(run);
      if (control) control = await withFields(control);
      const baseHrr = await baselineHrr();
      if (my !== seq || SimState.get().run !== id) return;
      viewing = { id, label: SimState.runLabel(run), ext: run.params && run.params.ext, flow: !!run.flow, run };
      // the job's nozzle point: the one saved with the job, else the setting's (the run library's position)
      const gp = j.goalA && j.goalA.point, nz = gp && Array.isArray(gp.xyz) ? gp : window.MirGoalA && j.devices && j.devices.ext ? window.MirGoalA.nozzle(j.devices.ext) : null;
      bench = SimWorkbench.mount(wbHost, { run, control, runs: (SimLibrary.index && SimLibrary.index.runs) || [], mock: SimLibrary.mock,
        name: j.name, point: nz && Array.isArray(nz.xyz) ? nz.xyz : undefined, baselineHrr: baseHrr == null ? undefined : baseHrr,
        title: (ptxt(j.devices, j) === j.name ? "" : j.name + " \u00b7 ") + SimState.runLabel(run) });
      SimLayout.attachWorkbench(wbHost);
      restoreView(j.id);
      syncViewer(); renderContext();
    } catch (e) {
      if (my !== seq) return;
      if (/^404\b|unknown run id/.test(e.message)) { SimJobs.patch(j.id, { status: "missing", run: null }); render(); return; }   // a run the library lacks
      showError(e.message);
    }
  }

  const fdsRuns = {};
  function fdsRun(jid) {
    if (!fdsRuns[jid]) {
      fdsRuns[jid] = fetch("/api/mir/jobs/" + encodeURIComponent(jid) + "/run").then(async (r) => {
        if (!r.ok) throw new Error(r.status === 404 ? "404 unknown run id" : r.status + " " + r.statusText);
        return r.json();
      });
      fdsRuns[jid].catch(() => { delete fdsRuns[jid]; });
    }
    return fdsRuns[jid];
  }

  // a job tab's saved clock and scroll positions, put back on its workbench (the charts load later)
  function restoreView(id) {
    const v = tabs.view(id);
    if (!v || !bench) return;
    if (typeof v.time === "number") bench.setTime(v.time);
    wbHost.scrollTop = v.scroll || 0;
    const c = wbHost.querySelector(".sw-charts");
    if (c && v.chartsScroll) {
      const put = () => { if (c.scrollHeight - c.clientHeight >= v.chartsScroll) { c.scrollTop = v.chartsScroll; return true; } return false; };
      if (!put()) {
        const mo = new MutationObserver(() => { if (put()) mo.disconnect(); });
        mo.observe(c, { childList: true, subtree: true });
        setTimeout(() => mo.disconnect(), 5000);
      }
    }
  }

  tabsEl.onclick = (e) => {
    const b = e.target.closest("button[data-t]");
    if (b && b.dataset.t !== tab) { tab = b.dataset.t; render(); }
  };

  // ---- Run: a new named job
  // the run name, or null after asking for one (both modes of Run need it, as /mir's "Name the run first")
  function runName() {
    const name = form.name();
    if (!name) {
      sh.setStatus("Enter a run name first", "warn");
      form.input.classList.add("need"); form.input.focus();
      return null;
    }
    if (SimJobs.nameTaken(name)) { sh.setStatus(name + " is taken", "warn"); form.input.focus(); return null; }
    return name;
  }
  // The Goal A edits (rag/goal_a.validate -> scenarios.normalise_inputs) for a setting, or {why} when the Goal A runner
  // cannot express it: the nozzle is a free point {xyz, aim} ("auto" aims along the main axis toward the flame, server side),
  // start_s is seconds after ignition; mode is "none" (no extinguisher), "fan_off", "hatch_closed" (core hatch; the fan
  // stops with it) or "discharge". The fire (20 kW, 300 s burn) and the open Soyuz hatch are fixed in Goal A.
  function fdsEdits(devices, pt) {
    const F = FIXED, x = devices.ext;
    if (devices.hrr_kw != null && devices.hrr_kw !== F.hrr_kw) return { why: "the FDS runner has the 20 kW fire only" };
    if (devices.burn_s != null && devices.burn_s !== F.burn_s) return { why: "the FDS runner has the 300 s burn only" };
    if (devices.dm_hatch === "closed") return { why: "the FDS runner has the Soyuz hatch open only" };
    if (!x) return devices.fan_on === false || devices.core_hatch === "closed" ? { why: "a run without an extinguisher is the baseline (fan on, hatches open)" } : { edits: { mode: "none" } };
    if (!pt || !Array.isArray(pt.xyz)) return { why: "the nozzle point is not known" };
    const e = { mode: devices.core_hatch === "closed" ? "hatch_closed" : devices.fan_on === false ? "fan_off" : "discharge",
      nozzle: { xyz: pt.xyz.map(Number), aim: pt.aim || "auto" }, agent: x.agent || F.ext_agent,
      flow_l_s: typeof x.flow_l_s === "number" ? x.flow_l_s : F.ext_flow_l_s };
    if (typeof x.start_s === "number") e.start_s = x.start_s;
    return { edits: e };
  }
  // Moon: the one setting is gravity. The job body carries it as devices.gravity_m_s2 and, for a server that reads the top
  // level, as gravity_m_s2; the edits are the no-extinguisher baseline (nothing of Mir's nozzle / hatch edits applies).
  const moonEdits = () => ({ edits: { mode: "none" } });
  const moonBody = (devices) => { const d = SimState.devicesOf(devices); return { devices: d, gravity_m_s2: d.gravity_m_s2 }; };
  // the cached run of a setting: the page's library first, else the server's exact lookup (POST /api/sim/run); a lookup that
  // fails counts as "not simulated"
  async function moonLookup(devices) {
    const hit = SimLibrary.cachedRun(devices);
    if (hit) return { status: "done", run: hit };
    try { const r = await SimLibrary.lookup({ devices }); return r && r.status === "done" && r.run ? r : { status: "not_simulated", run: null }; } catch (e) { return { status: "not_simulated", run: null }; }
  }
  // POST /api/mir/jobs: the server's job (queued / running / done when the server's library already holds the setup /
  // blocked without FDS), or null when the server has no job runner (an older deploy). A refused setup throws its reason.
  async function submitFds(name, edits, more) {
    let r;
    try {
      r = await fetch("/api/mir/jobs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(Object.assign({ edits, name: String(name).slice(0, 60) }, more || {})) });
    } catch (e) { return null; }
    if (r.status === 404 || r.status === 405) return null;
    let d = null;
    try { d = await r.json(); } catch (e) { d = null; }
    if (!r.ok) throw new Error((d && typeof d.detail === "string" ? d.detail : r.status + " " + r.statusText) + " (FDS run refused)");
    return d;
  }
  // one job for a setting: the library's run when it holds it, else (Goal A on) a real FDS run on the server (o.fds), else a
  // dummy FDS job. With Goal A the library is matched by coordinates (MirGoalA.findRun): a run whose nozzle point is within
  // 0.35 m, with the same aim and every other input equal (a closed core hatch never matches: the library runs have it open).
  // hint: a saved nozzle point. Without FDS on the server (blocked) or a setting the runner cannot express, the dummy job.
  async function addJob(name, devices, hint, o) {
    const GA = window.MirGoalA;
    const pt = GA && devices.ext ? GA.nozzle(devices.ext, hint) : null;
    const hit = GA ? GA.findRun(devices, hint) : null;
    const r = GA ? { status: hit ? "done" : "missing", run: hit } : MOON ? await moonLookup(devices) : await SimLibrary.lookup({ devices }), ok = r.status === "done" && !!r.run;
    const hatch = devices.core_hatch === "closed" ? "closed" : "open";
    const goalA = lastCard && lastCard.devices === JSON.stringify(devices)
      ? { point: pt, describe: lastCard.card.describe, kpi: lastCard.card.kpi, hatch } : { point: pt, hatch };
    let fds = null, why = "";
    if (!ok && (GA || MOON) && o && o.fds) {
      const fe = MOON ? moonEdits(devices) : fdsEdits(devices, pt);
      if (fe.edits) fds = await submitFds(name, fe.edits, MOON ? moonBody(devices) : null); else why = fe.why;
      if (fds && fds.status === "blocked") { why = fds.message || "FDS is not installed on this server"; fds = null; }
      else if (fds && fds.status === "done" && !/^job_/.test(fds.library_run || "")) {   // the server's library has it, the page's does not
        why = "the server's run library has this setup as " + fds.library_run + ", but this page has no data for it"; fds = null;
      }
    }
    if (fds) {   // a real FDS run: SimJobs polls /api/mir/jobs/<id>/progress (a reused job_ result opens at once)
      const done = fds.status === "done";
      const srv = done ? fds.library_run.slice(4) : fds.id;
      const j = SimJobs.add({ name, devices, run: done ? fds.library_run : null, status: done ? "done" : "queued", fdsJob: srv });
      SimJobs.patch(j.id, { goalA, fdsMessage: fds.message || "" });
      return j;
    }
    const dummy = !ok && !!GA;                       // a setting the library lacks runs as a dummy FDS job: progress, no solver
    const j = SimJobs.add({ name, devices, run: ok ? r.run.id : null, status: ok || dummy ? "queued" : "missing" });
    if (ok && pt) SimJobs.patch(j.id, { goalA: { point: pt } });
    if (dummy) SimJobs.patch(j.id, why ? { dummy: true, goalA, fdsBlocked: why } : { dummy: true, goalA });
    if (why) sh.setStatus("No FDS run: " + why + (MOON ? "" : " (dummy run instead)"), "warn");
    return j;
  }
  async function runCurrent() {
    const s = SimState.get(), name = runName();
    if (!name) return;
    sh.runBtn.disabled = true;
    try {
      const j = await addJob(name, s.devices, null, { fds: true });
      form.reset();
      saveView(); tabs.pin(j.id);                     // a new run opens as a kept tab
      active = j.id; tab = "solve"; render();
    } catch (e) {
      sh.setStatus(e.message, "warn");
    } finally {
      sh.runBtn.disabled = false;
    }
  }
  // "recommended": the name first (sweep1 …), then the sweep popup (mir_sweep.js); Run selected adds one run per picked
  // row under the sweep, named by what it varies ("sweep1 · N₂ · 35 L/s"), the first opening as a kept tab
  // given ({rationale, rows: [{name, devices, hint}]}, the chat's ▶ Run sweep): the popup shows those rows instead of
  // asking for a recommendation; each run keeps its row's free nozzle point (hint)
  function runRecommended(given) {
    // the name box holds the next runN by default: a sweep takes the next sweepN instead, a typed name stays
    let name = given ? "" : form.name();
    if (!name || /^run\d+$/i.test(name)) name = SimJobs.nextSweepName();
    if (SimJobs.list().some((j) => j.sweep && String(j.sweep.name).toLowerCase() === name.toLowerCase())) {
      sh.setStatus(name + " is taken", "warn"); form.input.focus(); return;
    }
    window.MirSweep.openRecommended(SimState.get(), {
      name, rows: given ? given.rows : undefined, rationale: given ? given.rationale : undefined,
      onRun: async ({ rows }) => {
        sh.runBtn.disabled = true;
        try {
          let first = null;
          const sweep = { id: "s" + Date.now().toString(36), name };   // the runs sit under one "<name>" row in the list
          for (const r of rows) {
            let nm = (name + " · " + r.label).slice(0, 40);
            if (SimJobs.nameTaken(nm)) nm = (nm.slice(0, 36) + " " + Date.now().toString(36).slice(-3));
            const j = await addJob(nm, r.devices, r.hint || null, { fds: true });
            SimJobs.patch(j.id, { sweep, label: r.label });
            if (!first) first = j;
          }
          form.reset(); sh.setStatus(rows.length + " runs added", "ok");
          if (first) { saveView(); tabs.pin(first.id); active = first.id; tab = "solve"; render(); }
        } catch (e) {
          sh.setStatus(e.message, "warn");
        } finally {
          sh.runBtn.disabled = false;
        }
      },
    });
  }

  // ---- Goal A cards (mir_goal_a.js): "Apply in 3D" sets the devices, names the run and shows Main's 3D view
  let lastCard = null, applying = false;
  if (window.MirGoalA) {
    window.MirGoalA.on(() => { if (!SimState.get().run) syncViewer(); });   // a card point set or dropped: move the 3D nozzle
    window.MirGoalA.onApply((card, devices) => {
      if (active) { saveView(); tabs.activate(null); goTab(null); }
      applying = true;
      try { SimState.set({ devices }); } finally { applying = false; }
      lastCard = { card, devices: JSON.stringify(SimState.get().devices) };
      if (!card.manual) form.setName(String(card.name || "").slice(0, 40));   // a point placed by hand keeps the suggested name
      syncViewer(); renderContext();
      // only the candidate put in the geometry is shown (with its label), not the whole list
      const id = window.MirGoalA.activeId(), one = window.MirGoalA.candidates().filter((c) => c.id === id);
      viewer.setCandidates(one.length ? one : null, id);
    });
    // ▶ Run on a card: the card is in the setup now, run it at once (a name already used gets the next runN)
    window.MirGoalA.onRun(() => {
      const n = form.name();
      if (!n || SimJobs.nameTaken(n)) form.setName(SimJobs.nextName());
      runCurrent();
    });
    // Modify run: the card is in the setup; bring the Setup panel into view and point at its Run
    window.MirGoalA.onModify(() => {
      if (!cfg) return;
      cfg.el.scrollIntoView({ block: "nearest", behavior: "smooth" });
      cfg.el.classList.remove("flash"); void cfg.el.offsetWidth; cfg.el.classList.add("flash");
      sh.setStatus("Change the setup below, then press Run", "");
    });
    // ▶ Run sweep under the candidates: the same sweep popup as the Setup panel's Sweep run, filled with the candidates
    if (window.MirGoalA.onSweep && window.MirSweep) window.MirGoalA.onSweep((given) => runRecommended(given));
    window.MirGoalA.onCards(() => viewer.setCandidates(null));   // a new answer: nothing is placed until a card is pressed
    window.MirGoalA.onClear(() => { viewer.setCandidates(null); form.reset(); syncViewer(); renderContext(); });   // pressed again: taken out
  }

  // ---- reactions
  SimJobs.on(() => {
    tabs.prune();                                    // a job removed elsewhere (another browser tab) closes its tab
    const j = openJob();
    if (active && active !== DASH && !isLab(active) && !j) { active = tabs.active(); render(); return; }
    jobList.render(); tabBar.render();
    if (j && j.fdsJob) {   // a real FDS run: the live view follows SimJobs' polls; done ends in the result, failed shows why
      if (lmon && (j.status === "failed" || j.status === "cancelled")) lmon.update(Object.assign({ series: {} }, SimJobs.live(j.id), { status: j.status, message: j.fdsMessage }));
      if (j.status === "done" && lmon && tab === "solve") {
        const id = j.id, m = lmon;
        if (SimJobs.live(id)) m.update(SimJobs.live(id));
        setTimeout(() => { if (active === id && lmon === m) { tab = "result"; render(); } }, 1200);
      }
      return;
    }
    if (j && j.dummy && window.MirGoalA) { if (j.status === "done" || lmon) render(); return; }   // lmon: an FDS job that turned out blocked
    if (!j || !mon || !live) return;
    paintMon(j);
    if (j.status === "done") {
      const id = j.id, m = mon;
      setTimeout(() => { if (active === id && mon === m && live) { tab = "result"; render(); } }, 700);   // the solve ends in the result
    }
  });
  SimJobs.onTick((id, f) => {
    jobList.tick(id, f); tabBar.tick(id, Math.round(f * 100) + "%");
    const dj = active === id && window.MirGoalA ? openJob() : null;
    if (lmon && lmon.jobId === id && active === id) lmon.update(SimJobs.live(id));
    if (dj && dj.dummy && !dj.fdsJob) window.MirGoalA.renderDummy(solveHost, dj, f);
    if (mon && live && active === id) mon.draw(f, "Solving " + Math.round(f * 100) + "%");
  });
  SimState.on((s, old) => {
    if (JSON.stringify(s.devices) !== JSON.stringify(old.devices)) {
      if (!applying && window.MirGoalA) window.MirGoalA.sync(s.devices.ext);   // another nozzle key: the card point is gone
      form.render(); renderStatus();
      if (!s.run) syncViewer();
    }
    renderContext();
  });

  SimLibrary.load().then(() => {
    sh.setMock(SimLibrary.mock);
    const s = SimState.get();
    const keep = (x) => SimLibrary.positions().some((p) => p.id === x.position) || (window.MirGoalA && !!window.MirGoalA.nozzle(x));
    if (s.devices.ext && !keep(s.devices.ext)) {
      SimState.set({ devices: Object.assign({}, s.devices, { ext: null }) });   // a hidden key the index lacks and no card point backs
    }
    form.render(); renderStatus(); jobList.render(); renderContext();
    if (!SimState.get().run) syncViewer();   // a nozzle kept as a library position key resolves to a point only now
    importOldSweeps();
  }, (e) => {
    formEl.insertAdjacentHTML("beforeend", `<div class="mir-note warn">${esc(e.message)}</div>`);
  });

  // ---- sweeps from the old Run selected (before it stayed on this page) live in this browser session as SWEEPn
  // (SimState.sweeps), each a link to the DoE page (/mir/doe), which has no tabs and its own left column. Each becomes
  // a sweep group here instead, "SWEEPn" with one run per combination of its factors (R1 …); the entries are then
  // dropped from the session (sim_state.js keeps them under "sim-sweeps").
  const hashOf = (s) => { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0; return (h >>> 0).toString(36); };
  async function importOldSweeps() {
    const old = SimState.sweeps();
    for (const w of old) {
      const id = "doe-" + hashOf(String(w.f));
      if (SimJobs.list().some((j) => j.sweep && j.sweep.id === id)) continue;
      const f = SimState.decodeFactors(w.f);
      if (!f) continue;
      let combos = [{}];
      Object.keys(f).filter((k) => k !== "atmosphere").forEach((k) => {
        const next = [];
        combos.forEach((c) => f[k].forEach((v) => next.push(Object.assign({}, c, { [k]: v }))));
        combos = next.slice(0, 24);
      });
      const base = SimState.get().devices, name = "SWEEP" + w.n, sweep = { id, name };
      let i = 0;
      for (const c of combos) {
        const pos = c.ext_position, ext = pos == null || pos === "none" ? null : {
          position: pos, agent: c.ext_agent || (base.ext && base.ext.agent), flow_l_s: c.ext_flow_l_s || (base.ext && base.ext.flow_l_s), start_s: c.discharge_start_s };
        const devices = SimState.devicesOf({ fan_on: c.fan_on, hrr_kw: c.hrr_kw, burn_s: c.burn_s, dm_hatch: c.dm_hatch, ext });
        i += 1;
        let nm = name + " · R" + i;
        if (SimJobs.nameTaken(nm)) nm = (nm + " " + id.slice(-3)).slice(0, 40);
        const j = await addJob(nm, devices, null);
        SimJobs.patch(j.id, { sweep, label: "R" + i });
      }
    }
    // converted: drop the session's SWEEPn entries, so runs removed later do not come back on the next load
    if (old.length) { try { sessionStorage.removeItem("sim-sweeps"); } catch (e) { /* nothing kept */ } }
  }

  // ---- Setup panel (sim_config.js): docked along the bottom of the centre on Main's setup view (hidden on the other
  // views). Hooks into the 3D view (sim_viewer.js; each guarded, so the page works with a viewer that lacks them):
  //   glow(what)      a hovered / focused row lights up its place in 3D: "fan" | "core_hatch" | "soyuz_hatch" | "fire" | "ext" | null
  //   placeMode(on)   "Place in 3D": a click in open cabin air comes back as viewer "placePoint" {xyz} -> cfg.placePoint(xyz);
  //                   Esc in the 3D ("placeCancel") -> cfg.cancelPlace(). Returns false when the viewer cannot take clicks.
  const cfg = SimConfig.mount(centre, {
    glow: (what) => { if (viewer.glow) viewer.glow(what); },
    placeMode: (on) => { if (!viewer.placeMode) return false; viewer.placeMode(!!on); return true; },
  });
  viewer.on("placePoint", (p) => { if (cfg && cfg.placePoint && p && Array.isArray(p.xyz)) cfg.placePoint(p.xyz); });
  viewer.on("placeCancel", () => { if (cfg && cfg.cancelPlace) cfg.cancelPlace(); });
  // the panel's run bar, at its top (the setup belongs to the run): the run name, ▶ Run (the page's only filled button),
  // Sweep run (the recommended sweep popup, mir_sweep.js) and the status line; the left column keeps History and the runs
  if (cfg && cfg.runbar) {
    const parts = [formEl, sh.runBtn];
    if (window.MirSweep && !HIDE.sweep) {
      const sw = document.createElement("button");
      sw.type = "button"; sw.className = "mir-btn cfg-sweep"; sw.id = "sweepBtn";
      sw.textContent = "Sweep run"; sw.title = "Run a recommended sweep around this setup (pick the runs in a popup)";
      sw.onclick = () => runRecommended();
      parts.push(sw);
    }
    parts.push(sh.status);
    cfg.runbar.append(...parts);
  }
  SimLayout.attachSetup(centre);

  // ---- first visit (a bare /mir/main, no ?s= or job=): a setting with no cached run moves to the first run with
  // field data. The library's runs are not listed as saved runs: the list holds only the runs the user starts.
  function firstVisit(idx) {
    const runs = SimJobs.seedRuns(idx && idx.runs), s = SimState.get();
    if (!runs.length) return;
    if (SimLibrary.cached(s.devices) === false) SimState.set({ devices: SimState.devicesOf(runs[0].params) });
  }

  // ---- first view: the job in the URL, else the job of the run in the URL (a link from DoE), else Main.
  // The saved tabs come back either way; a job from the URL that has no tab opens in the preview tab.
  (function start() {
    tabs.prune();
    let id = null;
    try { id = new URLSearchParams(location.search).get("job"); } catch (e) { /* none */ }
    if (hiddenTab(id)) id = null;
    if (!id && !SimState.linked) SimLibrary.load().then(firstVisit, () => {});
    const s = SimState.get();
    if (id !== DASH && !(id && SimJobs.get(id))) {
      id = null;
      if (s.run) {
        let j = SimJobs.list().find((x) => x.run === s.run);
        if (!j) {
          j = SimJobs.add({ name: SimJobs.nextName(), devices: s.devices, run: s.run, status: "done" });
          SimLibrary.load().then((idx) => {   // name the job's setting after the run itself
            const r = (idx.runs || []).find((x) => x.id === s.run), p = r && r.params;
            if (p) SimJobs.patch(j.id, { devices: SimState.devicesOf(p) });
          }, () => {});
        }
        id = j.id;
      }
    }
    if (id) { if (tabs.has(id)) tabs.activate(id); else tabs.preview(id); } else tabs.activate(null);
    active = id;
    const j = openJob(), v = tabs.view(id);
    tab = j && j.status === "done" ? (v && v.tab === "solve" ? "solve" : "result") : "solve";
    form.render();
    render();
  })();
})();
