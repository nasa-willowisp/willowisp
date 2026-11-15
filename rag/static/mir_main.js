// Main page of the Mir simulation: the sim frame (sim_shell.js), then the centre. The left column is the case
// tree (sim_jobs.js): a run name, the parameters the library offers, Run, and the named jobs. Run starts a job that
// replays the run's cached FDS solve (queued, solving N%, done; "not simulated yet" for a setting the library
// lacks, SA-3). A job opens in the centre as the solver monitor, then, once done, as the result: the run
// workbench (sim_workbench.js: run card, 3D, field map with cell inspector, chart grid), with a "Solve log" tab. Main (pinned) is the 3D setup view.
// The settings are on the configuration bar docked under the centre (sim_config.js). Built on SimState, SimLibrary,
// SimJobs, SimConfig, SimRunCard, SimViewer and SimFields. The open job is in the URL (job=),
// the open run in s.run. Run in "recommended" mode (or a question carried from Start, or helper=1) opens the helper
// (sim_helper.js) in the centre: the LLM answers the question from the PSI evidence and places one nozzle coordinate.
(function () {
  "use strict";
  const esc = SimState.esc, FIXED = SimState.FIXED;
  let seq = 0;               // bumped on every render; a late result of an older one is dropped
  let viewing = null;        // {id, label, ext, flow, run} of the run on screen
  let viewer = null;
  let stage = "3d";          // "3d" | "fields"
  let fields = null;         // SimFields handle while the Fields view is open
  let bench = null;          // SimWorkbench handle while a result is open
  let active = null;         // id of the job open in the centre; null = Main (setup)
  let tab = "result";        // "result" | "solve": which view of a done job
  let mon = null, live = false;   // the solver monitor on screen; live = it follows a job that is not done yet
  let clock = null;          // run time (s) shared by the 3D playback and the Fields slider; null until one moves
  let planOpen = false;      // the helper (sim_helper.js) fills the centre; URL helper=1

  // ---- frame and centre
  const sh = SimShell.mount(document.body, {
    onRun: () => runCurrent(),
    onRecommended: () => openPlan(),   // Run in "recommended" mode: the helper in the centre
    getContextLabel: contextLabel,
    // exploreHref: (a) => url for an answer's "Explore data" (a = {text, sources, studies, lab}); DoE passes
    // its dashboard link here later. Unset, the answer links to the Lab on its main study (a.lab).
    getSettings: () => {
      const s = SimState.get(), j = openJob(), d = j ? j.devices : s.devices, ext = d.ext;
      return { env: "mir", ext: ext ? { position: ext.position, agent: ext.agent, flow_l_s: ext.flow_l_s } : null, fan_on: d.fan_on, hrr_kw: d.hrr_kw != null ? d.hrr_kw : FIXED.hrr_kw };
    },
  });
  const centre = sh.centre;
  centre.innerHTML = `<div class="sim-tabs" id="jobTabs" role="group" aria-label="Job view" hidden>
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
    <section class="sim-solve panel" id="solveHost" aria-label="Solve" hidden></section>`;
  const $ = (id) => document.getElementById(id);
  const head = $("runHead"), plot = $("runPlot"), solveHost = $("solveHost"), tabsEl = $("jobTabs");
  // the helper view (its host is a child of the centre, shown by data-view="plan")
  const helper = SimHelper.mount(centre, {
    onClose: () => { planOpen = false; render(); },
    onRun: () => { planOpen = false; render(); runCurrent(); },   // "Place and run": the placed setting as a named job
  });
  function openPlan() { planOpen = true; active = null; render(); helper.open(SimState.get()); }
  const showError = (msg) => { head.innerHTML = `<div class="mir-note warn">${esc(msg)}</div>`; plot.innerHTML = ""; };
  const titleOf = (j) => (SimJobs.paramText(j.devices) === j.name ? j.name : j.name + " \u00b7 " + SimJobs.paramText(j.devices));
  const openJob = () => (active ? SimJobs.get(active) : null);

  // ---- 3D view
  viewer = SimViewer.mount($("viewer"), { q: "both" });
  viewer.on("pick", (pos) => {
    const s = SimState.get();
    if (s.run) { syncViewer(); return; }                       // a run is open: the picked tag snaps back
    if (pos !== null && !SimLibrary.positions().some((p) => p.id === pos)) { syncViewer(); return; }
    SimState.set({ devices: Object.assign({}, s.devices, { ext: SimState.extAt(pos, s.devices.ext) }) });
  });
  // 3D and Fields follow each other's time; setTime on either side does not echo back.
  viewer.on("time", (t) => { clock = t; if (fields) fields.setTime(t); });
  function syncViewer() {
    const s = SimState.get();
    if (s.run) {
      viewer.highlight(null); viewer.setScenario(null);          // the workbench has its own 3D view
    } else {
      viewer.setScenario(null);
      const pos = s.devices.ext ? s.devices.ext.position : null;
      if (pos && pos.charAt(0) === "{") {   // a free point from the helper: {u, v, w, aim}
        let pt = null;
        try { pt = JSON.parse(pos); } catch (e) { pt = null; }
        if (pt) viewer.setPosition(pt); else viewer.highlight(null);
      } else viewer.highlight(pos);
    }
  }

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
  const isCached = (devices) => SimLibrary.cached(devices);
  const form = SimJobs.mountForm(document.createElement("div"), {
    getDevices: () => SimState.get().devices,
    setDevices: (d) => SimState.set({ devices: d }),
    isCached, knobs: false,   // the settings are on the configuration bar below
  });
  const formEl = form.input.parentNode;
  sh.runBtn.before(formEl);
  const jobList = SimJobs.mountList(sh.list, {
    active: () => active,
    onOpen: (j) => { planOpen = false; active = j.id; tab = j.status === "done" ? "result" : "solve"; render(); },
    onMain: () => { planOpen = false; active = null; render(); },
    onRemove: (j) => SimJobs.remove(j.id),
  });

  // The setup's "cached ✓" / "not simulated yet" is on the configuration bar; the Run box shows only warnings.
  function renderStatus() { sh.setStatus(""); }

  function contextLabel() {
    const j = openJob();
    if (j) return titleOf(j);
    const d = SimState.get().devices, x = d.ext, t = SimJobs.paramText(d);
    return x ? `${t} · ${SimState.levelText("ext_agent", x.agent)} ${x.flow_l_s} L/s` : t.replace(/^none/, "No extinguisher");
  }
  const renderContext = () => sh.refreshContext();

  // ---- the centre: setup, solver monitor, result
  function stopMon() { if (mon) { mon.destroy(); mon = null; } live = false; }
  function clearResult() { viewing = null; head.innerHTML = ""; plot.innerHTML = ""; renderStage(null); if (bench) { bench.destroy(); bench = null; } }
  const setRun = (id) => { if (SimState.get().run !== id) SimState.set({ run: id }); };
  function setJobParam(id) {
    try {
      const u = new URL(location.href);
      if (id) u.searchParams.set("job", id); else u.searchParams.delete("job");
      history.replaceState(history.state, "", u.pathname + u.search + u.hash);
    } catch (e) { /* the page still works */ }
  }

  function setPlanParam(on) {
    try {
      const u = new URL(location.href);
      if (on) u.searchParams.set("helper", "1"); else u.searchParams.delete("helper");
      history.replaceState(history.state, "", u.pathname + u.search + u.hash);
    } catch (e) { /* the page still works */ }
  }

  function render() {
    const my = ++seq, j = openJob();
    if (active && !j) active = null;
    stopMon();
    if (planOpen) {   // the helper takes the centre; no job is open
      active = null; tabsEl.hidden = true; setRun(null); clearResult(); solveHost.hidden = true;
      sh.setView("plan"); syncViewer(); setJobParam(null); setPlanParam(true);
      jobList.render(); renderStatus(); renderContext(); helper.render();
      return;
    }
    setPlanParam(false);
    tabsEl.hidden = !(j && j.status === "done");
    [...tabsEl.children].forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.t === tab)));
    if (!j) {
      setRun(null); clearResult(); solveHost.hidden = true; sh.setView("setup"); syncViewer();
    } else if (j.status === "done" && tab === "result") {
      solveHost.hidden = true; setRun(j.run); showRun(j, my);
    } else {
      setRun(null); clearResult(); solveHost.hidden = false; sh.setView("solve"); showSolve(j, my);
    }
    setJobParam(active);
    jobList.render(); renderStatus(); renderContext();
  }

  function showSolve(j, my) {
    if (j.status === "missing" || !j.run) { SimRunCard.notSimulated(solveHost, SimJobs.paramText(j.devices)); return; }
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
      let run = await SimLibrary.run(id);
      if (run.status !== "done") throw new Error("404 unknown run id");
      let control = await SimLibrary.control(run.params && run.params.atmosphere).catch(() => null);
      run = await withFields(run);
      if (control) control = await withFields(control);
      if (my !== seq || SimState.get().run !== id) return;
      viewing = { id, label: run.label || id, ext: run.params && run.params.ext, flow: !!run.flow, run };
      bench = SimWorkbench.mount($("workbench"), { run, control, runs: (SimLibrary.index && SimLibrary.index.runs) || [], mock: SimLibrary.mock,
        title: (SimJobs.paramText(j.devices) === j.name ? "" : j.name + " \u00b7 ") + (run.label || id) });
      syncViewer(); renderContext();
    } catch (e) {
      if (my !== seq) return;
      if (/^404\b|unknown run id/.test(e.message)) { SimJobs.patch(j.id, { status: "missing", run: null }); render(); return; }   // a run the library lacks
      showError(e.message);
    }
  }

  tabsEl.onclick = (e) => {
    const b = e.target.closest("button[data-t]");
    if (b && b.dataset.t !== tab) { tab = b.dataset.t; render(); }
  };

  // ---- Run: a new named job
  async function runCurrent() {
    const s = SimState.get(), name = form.name() || SimJobs.nextName();
    if (SimJobs.nameTaken(name)) { sh.setStatus(name + " is taken", "warn"); form.input.focus(); return; }
    sh.runBtn.disabled = true;
    try {
      const r = await SimLibrary.lookup(s), ok = r.status === "done" && !!r.run;
      const j = SimJobs.add({ name, devices: s.devices, run: ok ? r.run.id : null, status: ok ? "queued" : "missing" });
      form.reset();
      active = j.id; tab = "solve"; render();
    } catch (e) {
      sh.setStatus(e.message, "warn");
    } finally {
      sh.runBtn.disabled = false;
    }
  }

  // ---- reactions
  SimJobs.on(() => {
    const j = openJob();
    if (active && !j) { active = null; render(); return; }
    jobList.render();
    if (!j || !mon || !live) return;
    paintMon(j);
    if (j.status === "done") {
      const id = j.id, m = mon;
      setTimeout(() => { if (active === id && mon === m && live) { tab = "result"; render(); } }, 700);   // the solve ends in the result
    }
  });
  SimJobs.onTick((id, f) => {
    jobList.tick(id, f);
    if (mon && live && active === id) mon.draw(f, "Solving " + Math.round(f * 100) + "%");
  });
  SimState.on((s, old) => {
    if (JSON.stringify(s.devices) !== JSON.stringify(old.devices)) {
      form.render(); renderStatus();
      if (!s.run) syncViewer();
    }
    renderContext();
  });

  SimLibrary.load().then(() => {
    sh.setMock(SimLibrary.mock);
    const s = SimState.get();
    if (s.devices.ext && s.devices.ext.position.charAt(0) !== "{" && !SimLibrary.positions().some((p) => p.id === s.devices.ext.position)) {
      SimState.set({ devices: Object.assign({}, s.devices, { ext: null }) });   // a position the index lacks
    }
    form.render(); renderStatus(); jobList.render(); renderContext();
  }, (e) => {
    formEl.insertAdjacentHTML("beforeend", `<div class="mir-note warn">${esc(e.message)}</div>`);
  });

  // ---- experiment configuration bar (sim_config.js): docked along the bottom of the centre; it follows the centre's
  // data-view and shows only a one-line summary (with an expand control) while a job or a result is open
  SimConfig.mount(centre);

  // ---- first view: the job in the URL, else the job of the run in the URL (a link from DoE), else Main
  (function start() {
    let id = null;
    try { id = new URLSearchParams(location.search).get("job"); } catch (e) { /* none */ }
    const s = SimState.get();
    if (!(id && SimJobs.get(id))) {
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
    active = id;
    const j = openJob();
    tab = j && j.status === "done" ? "result" : "solve";
    form.render();
    let wantPlan = false;
    try { wantPlan = new URLSearchParams(location.search).get("helper") === "1"; } catch (e) { /* none */ }
    if (!j && (wantPlan || (s.question && !s.run))) { openPlan(); return; }   // a question from Start goes to the helper first
    render();
  })();
})();
