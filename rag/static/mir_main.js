// Main page of the Mir simulation: the sim frame (sim_shell.js), then the centre: 3D view (SimViewer), the
// extinguisher position chips (Devices), and, once a run is open, the run card and its plot in place of
// Devices. Run reads the cache only; saved runs (EXP entries) are in the shell's left column. Built on
// SimState, SimLibrary, SimRunCard and SimViewer. A saved run opens without changing the setup;
// the pinned Main entry returns to the setup view.
(function () {
  "use strict";
  const esc = SimState.esc, FIXED = SimState.FIXED;
  let seq = 0;               // bumped on every setting change and Run; stale results are dropped
  let viewing = null;        // {id, label, ext} of the run on screen
  let viewer = null;
  let stage = "3d";          // "3d" | "fields"
  let fields = null;         // SimFields handle while the Fields view is open
  let clock = null;          // run time (s) shared by the 3D playback and the Fields slider; null until one moves

  // ---- frame and centre
  const sh = SimShell.mount(document.body, {
    onRun: () => runCurrent(),
    onMain: () => { if (SimState.get().run) SimState.set({ run: null }); return true; },
    onOpen: (e) => { SimState.set({ run: e.run.id }); return true; },
    getContextLabel: contextLabel,
    // exploreHref: (a) => url for an answer's "Explore data" (a = {text, sources, studies, lab}); DoE passes
    // its dashboard link here later. Unset, the answer links to the Lab on its main study (a.lab).
    getSettings: () => {
      const s = SimState.get(), ext = viewing && s.run ? viewing.ext : s.devices.ext;
      return { env: "mir", ext: ext ? { position: ext.position, agent: ext.agent, flow_l_s: ext.flow_l_s } : null, fan_on: s.devices.fan_on, hrr_kw: FIXED.hrr_kw };
    },
  });
  const centre = sh.centre;
  centre.innerHTML = `<section class="sim-head panel" id="runHead" aria-label="Run"></section>
    <div class="sim-stage">
      <div class="sim-vtoggle" id="vtoggle" role="group" aria-label="View" hidden>
        <button type="button" class="mir-chip" data-v="3d">3D</button><button type="button" class="mir-chip" data-v="fields">Fields</button>
      </div>
      <div class="mir-viewer" id="viewer"></div>
      <div class="sf-host" id="fieldsHost" hidden></div>
    </div>
    <section class="panel sim-devices" aria-label="Devices">
      <span class="lab">Extinguisher</span><span class="mm-chips" id="devices" role="group" aria-label="Extinguisher position"></span>
      <span class="fixed">fan on &middot; CO&#8322; ${FIXED.ext_flow_l_s} L/s &middot; ${FIXED.hrr_kw} kW &middot; ${FIXED.discharge_start_s} s</span>
    </section>
    <section class="sim-plot panel" id="runPlot" aria-label="Plot"></section>`;
  const $ = (id) => document.getElementById(id);
  const chips = $("devices"), head = $("runHead"), plot = $("runPlot");
  const settingText = (s) => (s.devices.ext ? s.devices.ext.position : "No extinguisher");
  const showError = (msg) => { head.innerHTML = `<div class="mir-note warn">${esc(msg)}</div>`; plot.innerHTML = ""; };

  // ---- 3D view
  viewer = SimViewer.mount($("viewer"), { q: "both" });
  viewer.on("pick", (pos) => {
    const s = SimState.get();
    if (s.run) { syncViewer(); return; }                       // a run is open: the picked tag snaps back
    if (pos !== null && !SimLibrary.positions().some((p) => p.id === pos)) { syncViewer(); return; }
    SimState.set({ devices: { fan_on: s.devices.fan_on, ext: SimState.extAt(pos) }, run: null });
  });
  // 3D and Fields follow each other's time; setTime on either side does not echo back.
  viewer.on("time", (t) => { clock = t; if (fields) fields.setTime(t); });
  function syncViewer() {
    const s = SimState.get();
    if (s.run) {
      viewer.highlight(viewing && viewing.id === s.run && viewing.ext ? viewing.ext.position : null);
      viewer.setScenario(viewing && viewing.id === s.run && viewing.flow ? s.run : null);
    } else {
      viewer.setScenario(null);
      viewer.highlight(s.devices.ext ? s.devices.ext.position : null);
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

  // ---- devices
  // A setting is cached when the index holds a done run with exactly its factors (fixed values included).
  function isCached(devices) {
    const idx = SimLibrary.index;
    if (!idx) return null;
    const ext = devices.ext;
    return (idx.runs || []).some((r) => {
      const p = r.params || {};
      if (r.status !== "done" || p.atmosphere !== FIXED.atmosphere || p.fan_on !== devices.fan_on || p.hrr_kw !== FIXED.hrr_kw) return false;
      if (!ext) return !p.ext;
      return !!p.ext && p.ext.position === ext.position && p.ext.agent === ext.agent && p.ext.flow_l_s === ext.flow_l_s && p.ext.start_s === FIXED.discharge_start_s;
    });
  }

  function renderChips() {
    const s = SimState.get(), cur = s.devices.ext ? s.devices.ext.position : null;
    const opts = [{ id: null, text: "None", title: "No extinguisher" }]
      .concat(SimLibrary.positions().map((p) => ({ id: p.id, text: p.id, title: p.label })));
    chips.innerHTML = "";
    opts.forEach((o) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "mir-chip";
      b.textContent = o.text;
      if (o.title) b.title = o.title;
      if (isCached({ fan_on: s.devices.fan_on, ext: SimState.extAt(o.id) }) === false) b.classList.add("faded");
      b.setAttribute("aria-pressed", o.id === cur ? "true" : "false");
      b.onclick = () => {
        const d = SimState.get().devices;
        SimState.set({ devices: { fan_on: d.fan_on, ext: SimState.extAt(o.id) }, run: null });
      };
      chips.appendChild(b);
    });
  }

  // "P2 · cached ✓" / "P3 not simulated yet", from the index; the same line says it after Run on an uncached setting.
  function renderStatus(afterRun) {
    const s = SimState.get(), c = isCached(s.devices);
    if (c === null) { sh.setStatus(""); return; }
    if (c) sh.setStatus(settingText(s) + " · cached ✓", "ok");
    else sh.setStatus(settingText(s) + " not simulated yet", afterRun ? "warn" : "");
  }

  function contextLabel() {
    const s = SimState.get();
    if (s.run && viewing && viewing.id === s.run) {
      const e = SimState.saved().find((x) => x.run.id === s.run);
      // the run's own label already names its position, so it stands alone when the run is not saved
      return e ? "EXP" + e.n + " · " + (viewing.ext ? viewing.ext.position : "none") : viewing.label;
    }
    const x = s.devices.ext;
    return x ? `${x.position} · CO₂ ${x.flow_l_s} L/s · fan ${s.devices.fan_on ? "on" : "off"}` : "No extinguisher";
  }
  const renderContext = () => sh.refreshContext();

  function renderSaved() {
    const s = SimState.get();
    sh.renderSaved({ main: !s.run, run: s.run });
  }

  // ---- a run in place of Devices
  async function showRun(id) {
    const my = seq;
    if (!id) { viewing = null; head.innerHTML = ""; plot.innerHTML = ""; renderStage(null); sh.setView("setup"); syncViewer(); renderContext(); return; }
    sh.setView("run");
    try {
      let run = await SimLibrary.run(id);
      if (run.status !== "done") { if (SimState.get().run === id) SimState.set({ run: null }); return; }
      let control = await SimLibrary.control(run.params && run.params.atmosphere).catch(() => null);
      run = await withFields(run);
      if (control) control = await withFields(control);
      if (my !== seq || SimState.get().run !== id) return;
      const e = SimState.saved().find((x) => x.run.id === id);
      viewing = { id, label: run.label || id, ext: run.params && run.params.ext, flow: !!run.flow, run };
      SimRunCard.renderHead(head, { run, mock: SimLibrary.mock, title: (e ? "EXP" + e.n + " · " : "") + (run.label || id) });
      SimRunCard.renderChart(plot, { run, control });
      renderStage(run); syncViewer(); renderContext();
    } catch (e) {
      if (my !== seq) return;
      if (/^404\b|unknown run id/.test(e.message) && SimState.get().run === id) { SimState.set({ run: null }); return; }   // unknown run in a link
      showError(e.message);
    }
  }

  async function runCurrent() {
    const my = ++seq, s = SimState.get();
    sh.runBtn.disabled = true;
    try {
      const r = await SimLibrary.lookup(s);
      if (my !== seq) return;
      if (r.status === "done" && r.run) {
        SimState.remember(r.run, s.devices);
        if (SimState.get().run === r.run.id) { showRun(r.run.id); renderSaved(); }
        else SimState.set({ run: r.run.id });
      } else {
        SimState.set({ run: null });
        renderStatus(true);
      }
    } catch (e) {
      if (my === seq) sh.setStatus(e.message, "warn");
    } finally {
      if (my === seq) sh.runBtn.disabled = false;
    }
  }

  SimState.on((s, old) => {
    if (JSON.stringify(s.devices) !== JSON.stringify(old.devices)) {
      seq++; sh.runBtn.disabled = false;
      renderChips(); renderStatus();
      if (!s.run) syncViewer();
    }
    if (s.run !== old.run) showRun(s.run);
    renderSaved(); renderContext();
  });

  SimLibrary.load().then(() => {
    sh.setMock(SimLibrary.mock);
    const s = SimState.get();
    if (s.devices.ext && !SimLibrary.positions().some((p) => p.id === s.devices.ext.position)) {
      SimState.set({ devices: { fan_on: s.devices.fan_on, ext: null }, run: null });   // a position the index lacks
    }
    renderChips(); renderStatus(); renderSaved(); renderContext();
    showRun(SimState.get().run);
  }, (e) => {
    chips.innerHTML = `<div class="mir-note warn">${esc(e.message)}</div>`;
  });
  sh.setView(SimState.get().run ? "run" : "setup");
  syncViewer(); renderSaved(); renderContext();
})();
