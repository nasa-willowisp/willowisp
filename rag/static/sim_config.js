// Experiment configuration bar of the Mir sim (global SimConfig): the "Devices" panel along the bottom of Main's centre,
// laid out as on /mir (rag/static/mir/main.js renderDevices), kept bare: one row per factor, a label and square level
// buttons; a level the run library lacks is faded (the button's title says why). One status for the whole setup
// ("cached ✓" / "not simulated yet").
// It reads and writes the shared SimState (so the URL, the job form's Run and the 3D nozzle highlight follow it)
// and marks which levels have a library run (by the nozzle's coordinates, MirGoalA.findRun, on /mir/main). Classic script; load after
// sim_state.js and sim_library.js; styles in sim_config.css.
//
//   const bar = SimConfig.mount(centre)   appends the bar to the centre element (<main class="sim-centre">)
//   bar.el                the bar element          bar.render()   redraw (it also redraws on SimState / library changes)
//   bar.collapsed()       true while it shows only the one-line summary
//   bar.setCollapsed(b)   sets it for the current view
//   SimConfig.levels(f)   the levels of factor f the bar offers: the declared list plus any other level of the library
//   SimConfig.DECLARED    the levels declared here for the factors the library lists with one level only
//
// Goal A (the agent's cards, mir_goal_a.js) can propose any of five agents, any flow in 0.5-100 L/s and any start in
// 0-240 s, a nozzle at a free coordinate and a closed core-module hatch, so the bar can show all of them:
//   - the agents come from the case's catalog (GET /api/mir/inputs, the full app); without it, the levels below
//   - Flow and Start have a number box after their chips (the chips stay as shortcuts; the box takes any value)
//   - there are no nozzle presets: the Extinguisher row offers "none" and the current point "(x, y, z) m · aim" (the
//     applied card's, kept while the extinguisher is off). Points come only from the chat agent's cards
//   - the Cabin card has the core hatch; closing it stops the fan (its duct runs through the hatchway), and
//     switching the fan on opens it again, as on /mir
//
// The bar is collapsed to the one-line summary whenever the centre's data-view is not "setup" (a job or a result
// is open); the expand control opens it for that view.
(function () {
  "use strict";
  const esc = SimState.esc, F = SimState.FIXED;
  const set = (d, p) => Object.assign({}, d, p);
  const withExt = (d, p) => (d.ext ? set(d, { ext: Object.assign({}, d.ext, p) }) : d);

  // Levels the case offers (conditions.json, library README) for the factors the library carries one level of.
  const DECLARED = Object.freeze({
    fan_on: [true, false],
    hrr_kw: [20, 40],
    burn_s: [90, 300, 840],
    dm_hatch: ["open", "closed"],
    ext_agent: ["CO2", "N2", "He"],
    ext_flow_l_s: [2, 6, 20, 60],
    discharge_start_s: [30, 60],
    core_hatch: ["open", "closed"],
  });

  // The case's input catalog (rag/mir_routes.py GET /api/mir/inputs): agents with their PSI backing and crew notes, and
  // the flow / start ranges. Only the full app has it; the bar works without it (the levels above, the ranges below).
  let CAT = null;
  const catalog = (typeof fetch === "function" ? fetch("/api/mir/inputs") : Promise.reject(new Error("no fetch")))
    .then((r) => (r.ok ? r.json() : null)).then((j) => { CAT = j && j.agents ? j : null; return CAT; }, () => null);
  const catInput = (k) => (CAT && Array.isArray(CAT.inputs) ? CAT.inputs.find((i) => i.key === k) : null);
  // number boxes: factor -> the catalog input and the range used without it
  const NUMBER = { ext_flow_l_s: { key: "flow_l_s", min: 0.5, max: 100, unit: "L/s" }, discharge_start_s: { key: "start_s", min: 0, max: 240, unit: "s" } };
  function range(f) {
    const n = NUMBER[f], i = catInput(n.key) || {};
    return { min: typeof i.min === "number" ? i.min : n.min, max: typeof i.max === "number" ? i.max : n.max, unit: n.unit };
  }

  // Factor -> how a setup reads and takes one level (ext detail needs an extinguisher: off = disabled).
  const FACTOR = {
    // the fan duct runs through the core hatchway: fan on opens the core hatch, a closed core hatch stops the fan
    fan_on: { label: "Fan", get: (d) => d.fan_on, set: (d, v) => set(d, v ? { fan_on: true, core_hatch: undefined } : { fan_on: false }) },
    core_hatch: { label: "Core hatch", get: (d) => (d.core_hatch === "closed" ? "closed" : "open"),
      set: (d, v) => set(d, v === "closed" ? { core_hatch: "closed", fan_on: false } : { core_hatch: undefined }) },
    hrr_kw: { label: "Heat release", get: (d) => d.hrr_kw, set: (d, v) => set(d, { hrr_kw: v }) },
    burn_s: { label: "Burn", get: (d) => d.burn_s, set: (d, v) => set(d, { burn_s: v }) },
    dm_hatch: { label: "Soyuz hatch", get: (d) => d.dm_hatch, set: (d, v) => set(d, { dm_hatch: v }) },
    ext_position: { label: "Nozzle", get: (d) => (d.ext ? d.ext.position : null), set: (d, v) => set(d, { ext: SimState.extAt(v, d.ext) }) },
    ext_agent: { label: "Agent", ext: true, get: (d) => d.ext && d.ext.agent, set: (d, v) => withExt(d, { agent: v }) },
    ext_flow_l_s: { label: "Flow", ext: true, get: (d) => d.ext && d.ext.flow_l_s, set: (d, v) => withExt(d, { flow_l_s: v }) },
    discharge_start_s: { label: "Start", ext: true, get: (d) => d.ext && d.ext.start_s, set: (d, v) => withExt(d, { start_s: v }) },
  };

  // The rows, top to bottom, as on /mir's Devices panel: the cabin, the fire, then the extinguisher (its detail rows
  // only while there is one). The longer explanations live in the buttons' titles.
  const ROWS = [
    { f: "fan_on", label: "Cabin fan" },
    { f: "core_hatch", label: "Core hatch" },
    { f: "hrr_kw", label: "Fire" },
    { f: "burn_s", label: "Burn" },
    { f: "dm_hatch", label: "Soyuz hatch" },
    { f: "ext_position", label: "Extinguisher" },
    { f: "ext_agent", label: "Agent", ext: true },
    { f: "ext_flow_l_s", label: "Flow", ext: true },
    { f: "discharge_start_s", label: "Start", ext: true },
  ];

  // The nozzle is a free point set by the agent's cards, not one of a fixed list: the options are "None" and the current point.
  // (SimState's ext.position is only a hidden key for the point; it is never shown.)
  const GA = () => window.MirGoalA;
  function levels(f) {
    if (f === "ext_position") {
      const d = SimState.get().devices, lp = GA() && GA().lastPoint && GA().lastPoint();
      const key = d.ext ? d.ext.position : lp ? lp.key : null;
      return key ? [null, key] : [null];
    }
    const out = (f === "ext_agent" && CAT ? Object.keys(CAT.agents) : DECLARED[f] || []).slice();
    (SimLibrary.levels(f) || []).forEach((v) => { if (v !== null && typeof v !== "object" && out.indexOf(v) < 0) out.push(v); });
    return out;
  }

  function chipText(f, v) {
    if (f === "ext_position") return v === null ? "none" : pointLabel();
    if (f === "ext_flow_l_s" || f === "discharge_start_s") return String(v);   // the unit follows the number box
    return SimState.levelText(f, v, SimLibrary.index);
  }
  function chipTitle(f, v) {
    if (f === "ext_position") return v === null ? "No extinguisher" : "Nozzle point " + pointLabel();
    if (f === "burn_s") return v === 840 ? "14 min" : v + " s";
    if (f === "ext_flow_l_s") return v + " L/s";
    if (f === "hrr_kw") return v + " kW";
    if (f === "discharge_start_s") return v + " s after ignition";
    if (f === "core_hatch") return "Core-module hatch " + v + (v === "closed" ? " · the fan stops with it (its duct runs through the hatchway)" : "");
    if (f === "dm_hatch") return "Soyuz descent-module hatch " + v;
    if (f === "ext_agent" && CAT && CAT.agents[v]) {
      const a = CAT.agents[v];
      return [a.label || v, a.psi ? "PSI-backed (" + a.psi + ")" : "no PSI test used this agent", a.crew_toxic ? "crew-toxic" : "", a.crew_note || ""].filter(Boolean).join(" · ");
    }
    return chipText(f, v);
  }

  // "(x, y, z) m · aim" of the nozzle on the bar (or of the card's last point while the extinguisher is off)
  function pointLabel() {
    const d = SimState.get().devices, g = GA();
    if (!g) return "nozzle point";
    return g.pointText(g.nozzle(d.ext) || g.lastPoint());
  }
  // A setting is cached when a library run matches it (by the nozzle's coordinates when Goal A is on the page).
  function hit(d) { return GA() && GA().findRun ? (SimLibrary.index ? !!GA().findRun(d) : null) : SimLibrary.cached(d); }

  // The summary line: the setup's nozzle point and what differs from the cached family.
  function summary(d) {
    const t = GA() ? GA().paramText(d) : window.SimJobs && SimJobs.paramText ? SimJobs.paramText(d) : "";
    return d.ext ? t : t.replace(/^none/, "No extinguisher");
  }

  function mount(centre) {
    const el = document.createElement("section");
    el.className = "cfg-bar";
    el.setAttribute("aria-label", "Experiment setup");
    centre.appendChild(el);
    let userOpen = null;   // the user's choice for the current view; null = the view's own (open on Main only)
    const isCollapsed = () => (userOpen === null ? centre.dataset.view !== "setup" : !userOpen);

    // one level button: pressed when it is the setting, faded when the library has no run with it (as /mir's .lv);
    // "in the library" is matched by the nozzle's coordinates (hit above)
    const cachedHit = hit;
    function chip(f, v, d) {
      const K = FACTOR[f], on = K.get(d) === v;
      const hit = cachedHit(K.set(d, v));
      const nopsi = f === "ext_agent" && CAT && CAT.agents[v] && !CAT.agents[v].psi;
      return `<button type="button" class="cfg-chip${hit === false ? " faded" : ""}${nopsi ? " nopsi" : ""}" data-f="${f}" data-v="${esc(JSON.stringify(v))}" aria-pressed="${on}" title="${esc(chipTitle(f, v) + (hit ? " · in the library" : hit === false ? " · no library run for this mix" : ""))}">${esc(chipText(f, v))}</button>`;
    }
    function numBox(f, d) {
      const r = range(f), v = FACTOR[f].get(d);
      return `<span class="cfg-numw"><input class="cfg-num" type="number" inputmode="decimal" data-f="${f}" min="${r.min}" max="${r.max}" step="any" value="${v == null ? "" : esc(v)}" aria-label="${esc(FACTOR[f].label)}, ${r.min}-${r.max} ${esc(r.unit)}" title="any value, ${r.min}-${r.max} ${esc(r.unit)}"><small>${esc(r.unit)}</small></span>`;
    }
    function rowHtml(r, d) {
      const K = FACTOR[r.f];
      let v = (NUMBER[r.f] ? numBox(r.f, d) : "") + levels(r.f).map((x) => chip(r.f, x, d)).join("");
      // no point yet: the nozzle comes from the chat agent's cards (Apply in 3D), there is nothing else to pick
      if (r.f === "ext_position" && levels(r.f).length < 2) v += `<span class="cfg-hint">ask the chat agent for a nozzle point, then Apply in 3D</span>`;
      return `<div class="cfg-k">${esc(r.label)}</div><div class="cfg-v" role="group" aria-label="${esc(K.label)}" data-f="${r.f}">${v}</div>`;
    }

    function render() {
      const d = SimState.get().devices, c = hit(d), collapsed = isCollapsed();
      el.classList.toggle("collapsed", collapsed);
      const status = c === null ? "" : c ? "cached ✓" : "not simulated yet";
      el.innerHTML = `<div class="cfg-head">
          <span class="cfg-title">${collapsed ? esc(summary(d)) : "Devices"}</span>
          <span class="cfg-status${c ? " ok" : ""}" role="status">${esc(status)}</span>
          <button type="button" class="cfg-fold" aria-expanded="${!collapsed}" aria-label="${collapsed ? "Expand setup" : "Collapse setup"}">${collapsed ? "▴" : "▾"}</button>
        </div>` + (collapsed ? "" : `<div class="cfg-list">${ROWS.filter((r) => !r.ext || d.ext).map((r) => rowHtml(r, d)).join("")}</div>`);
    }

    el.addEventListener("click", (e) => {
      const fold = e.target.closest(".cfg-fold");
      if (fold) { userOpen = isCollapsed(); render(); return; }
      const b = e.target.closest("button.cfg-chip");
      if (!b || b.disabled) return;
      const f = b.dataset.f, K = FACTOR[f];
      SimState.set({ devices: K.set(SimState.get().devices, JSON.parse(b.dataset.v)) });
    });
    // a number box takes any value in its range on Enter or when it loses focus; out of range, it shows the value again
    el.addEventListener("change", (e) => {
      const box = e.target.closest(".cfg-num");
      if (!box) return;
      const f = box.dataset.f, r = range(f), v = parseFloat(box.value), d = SimState.get().devices, cur = FACTOR[f].get(d);
      if (!isFinite(v) || v < r.min || v > r.max) {
        box.value = cur == null ? "" : cur; box.classList.add("bad"); setTimeout(() => box.classList.remove("bad"), 900); return;
      }
      SimState.set({ devices: FACTOR[f].set(d, +v.toFixed(2)) });
    });
    new MutationObserver(() => { userOpen = null; render(); }).observe(centre, { attributes: true, attributeFilter: ["data-view"] });
    SimState.on(render);
    SimLibrary.load().then(render, () => {});
    catalog.then((c) => { if (c) render(); });
    if (window.MirGoalA && window.MirGoalA.on) window.MirGoalA.on(render);
    render();

    return { el, render, collapsed: isCollapsed, setCollapsed(b) { userOpen = !b; render(); } };
  }

  window.SimConfig = { mount, levels, DECLARED };
})();
