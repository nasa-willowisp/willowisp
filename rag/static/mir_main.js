// Main page of the Mir simulation: 3D view, the extinguisher position chips and Run (exact cached
// run only). Built on SimState, SimLibrary and SimRunCard.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = SimState.esc;
  const chips = $("devices"), runBtn = $("runBtn"), out = $("runOut");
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

  async function showRun(id) {
    const my = seq;
    if (!id) { out.innerHTML = ""; return; }
    try {
      const run = await SimLibrary.run(id);
      const control = await SimLibrary.control(run.params && run.params.atmosphere).catch(() => null);
      if (my !== seq || SimState.get().run !== id) return;
      SimRunCard.render(out, { run, control, mock: SimLibrary.mock });
    } catch (e) {
      if (my === seq) showError(e.message);
    }
  }

  async function runCurrent() {
    const my = ++seq, s = SimState.get();
    runBtn.disabled = true;
    try {
      const r = await SimLibrary.lookup(s);
      if (my !== seq) return;
      if (r.status === "done" && r.run) {
        if (SimState.get().run === r.run.id) showRun(r.run.id);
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
  });
  runBtn.onclick = runCurrent;

  SimLibrary.load().then(renderChips, (e) => {
    chips.innerHTML = `<div class="mir-note warn">${esc(e.message)}</div>`;
  });
})();
