// Main page of the Mir simulation: 3D view, the extinguisher position chips, Run (exact cached run
// only) and the saved runs (EXP tabs). Built on SimState, SimLibrary and SimRunCard. Behaviour only:
// it finds its elements by id (devices, runBtn, exp, runOut), so the page's layout can move them.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = SimState.esc;
  const chips = $("devices"), runBtn = $("runBtn"), out = $("runOut"), exp = $("exp");
  let seq = 0;   // bumped on every setting change and Run; stale results are dropped

  const settingText = (s) => (s.devices.ext ? s.devices.ext.position : "No extinguisher");
  const showError = (msg) => { out.innerHTML = `<div class="mir-note warn">${esc(msg)}</div>`; };

  function renderChips() {
    const s = SimState.get(), cur = s.devices.ext ? s.devices.ext.position : null;
    const opts = [{ id: null, text: "None", title: "No extinguisher" }]
      .concat(SimLibrary.positions().map((p) => ({ id: p.id, text: p.id, title: p.label })));
    chips.innerHTML = "";
    opts.forEach((o) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "mir-chip"; b.textContent = o.text;
      if (o.title) b.title = o.title;
      b.setAttribute("aria-pressed", o.id === cur ? "true" : "false");
      b.onclick = () => {
        const d = SimState.get().devices;
        SimState.set({ devices: { fan_on: d.fan_on, ext: SimState.extAt(o.id) }, run: null });
      };
      chips.appendChild(b);
    });
  }

  function renderTabs() {
    const cur = SimState.get().run;
    exp.innerHTML = "";
    SimState.saved().forEach((e) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "mir-chip"; b.textContent = "EXP" + e.n; b.title = e.run.label;
      b.setAttribute("aria-pressed", e.run.id === cur ? "true" : "false");
      b.onclick = () => SimState.set({ devices: e.devices, run: e.run.id });
      exp.appendChild(b);
    });
  }

  async function showRun(id) {
    const my = seq;
    if (!id) { out.innerHTML = ""; return; }
    try {
      const run = await SimLibrary.run(id);
      if (run.status !== "done") { if (SimState.get().run === id) SimState.set({ run: null }); return; }
      const control = await SimLibrary.control(run.params && run.params.atmosphere).catch(() => null);
      if (my !== seq || SimState.get().run !== id) return;
      SimRunCard.render(out, { run, control, mock: SimLibrary.mock });
    } catch (e) {
      if (my !== seq) return;
      if (/^404\b|unknown run id/.test(e.message) && SimState.get().run === id) { SimState.set({ run: null }); return; }   // unknown run in a link
      showError(e.message);
    }
  }

  async function runCurrent() {
    const my = ++seq, s = SimState.get();
    runBtn.disabled = true;
    try {
      const r = await SimLibrary.lookup(s);
      if (my !== seq) return;
      if (r.status === "done" && r.run) {
        SimState.remember(r.run, s.devices);
        if (SimState.get().run === r.run.id) { showRun(r.run.id); renderTabs(); }
        else SimState.set({ run: r.run.id });
      } else {
        SimState.set({ run: null });
        SimRunCard.notSimulated(out, settingText(s));
      }
    } catch (e) {
      if (my === seq) showError(e.message);
    } finally {
      if (my === seq) runBtn.disabled = false;
    }
  }

  SimState.on((s, old) => {
    if (JSON.stringify(s.devices) !== JSON.stringify(old.devices)) {
      seq++; runBtn.disabled = false; out.innerHTML = "";
      renderChips();
    }
    if (s.run !== old.run) showRun(s.run);
    renderTabs();
  });
  runBtn.onclick = runCurrent;

  SimLibrary.load().then(() => {
    const s = SimState.get();
    if (s.devices.ext && !SimLibrary.positions().some((p) => p.id === s.devices.ext.position)) {
      SimState.set({ devices: { fan_on: s.devices.fan_on, ext: null }, run: null });   // a position the index lacks
    }
    renderChips(); renderTabs();
    if (SimState.get().run) showRun(SimState.get().run);
  }, (e) => {
    chips.innerHTML = `<div class="mir-note warn">${esc(e.message)}</div>`;
  });
})();
