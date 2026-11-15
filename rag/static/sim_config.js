// Experiment configuration bar of the Mir sim (global SimConfig): one compact card per device along the bottom of
// Main's centre, one chip group per factor, and one status for the whole setup ("cached ✓" / "not simulated yet").
// It reads and writes the shared SimState (so the URL, the job form's Run and the 3D nozzle highlight follow it)
// and marks which levels have a cached run (a dot) from SimLibrary.cached. Classic script; load after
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
//   - Position shows the applied card's point (✦ x, y, z) instead of the nearest preset; a preset chip or × drops it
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
  const goalPoint = (d) => (d.ext && window.MirGoalA ? window.MirGoalA.point() : null);
  const xyzText = (xyz) => xyz.map((v) => (+v).toFixed(2)).join(", ");

  // Factor -> how a setup reads and takes one level (ext detail needs an extinguisher: off = disabled).
  const FACTOR = {
    // the fan duct runs through the core hatchway: fan on opens the core hatch, a closed core hatch stops the fan
    fan_on: { label: "Fan", get: (d) => d.fan_on, set: (d, v) => set(d, v ? { fan_on: true, core_hatch: undefined } : { fan_on: false }) },
    core_hatch: { label: "Core hatch", get: (d) => (d.core_hatch === "closed" ? "closed" : "open"),
      set: (d, v) => set(d, v === "closed" ? { core_hatch: "closed", fan_on: false } : { core_hatch: undefined }) },
    hrr_kw: { label: "Heat release", get: (d) => d.hrr_kw, set: (d, v) => set(d, { hrr_kw: v }) },
    burn_s: { label: "Burn", get: (d) => d.burn_s, set: (d, v) => set(d, { burn_s: v }) },
    dm_hatch: { label: "Soyuz hatch", get: (d) => d.dm_hatch, set: (d, v) => set(d, { dm_hatch: v }) },
    ext_position: { label: "Position", get: (d) => (d.ext ? d.ext.position : null), set: (d, v) => set(d, { ext: SimState.extAt(v, d.ext) }) },
    ext_agent: { label: "Agent", ext: true, get: (d) => d.ext && d.ext.agent, set: (d, v) => withExt(d, { agent: v }) },
    ext_flow_l_s: { label: "Flow", ext: true, get: (d) => d.ext && d.ext.flow_l_s, set: (d, v) => withExt(d, { flow_l_s: v }) },
    discharge_start_s: { label: "Start", ext: true, get: (d) => d.ext && d.ext.start_s, set: (d, v) => withExt(d, { start_s: v }) },
  };

  // The cards, left to right: what burns, the cabin around it, the extinguisher. Each card has its device tags (as on
  // the plan's Devices panel), a name, and one factor per row, so the labels line up in one column (sim_layout.css).
  // A list of factors in one row still shares a line.
  const CARDS = [
    { tag: ["FS"], name: "Fire", rows: ["hrr_kw", "burn_s"] },
    { tag: ["V1", "H1"], name: "Cabin", rows: ["fan_on", "core_hatch", "dm_hatch"] },
    { tag: ["EX1"], name: "Extinguisher", rows: ["ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s"], wide: true },
  ];

  function levels(f) {
    if (f === "ext_position") return [null].concat(SimLibrary.positions().map((p) => p.id));
    const out = (f === "ext_agent" && CAT ? Object.keys(CAT.agents) : DECLARED[f] || []).slice();
    (SimLibrary.levels(f) || []).forEach((v) => { if (v !== null && typeof v !== "object" && out.indexOf(v) < 0) out.push(v); });
    return out;
  }

  function chipText(f, v) {
    if (f === "ext_position") return v === null ? "None" : String(v);
    if (f === "ext_flow_l_s" || f === "discharge_start_s") return String(v);   // the unit follows the number box
    return SimState.levelText(f, v, SimLibrary.index);
  }
  function chipTitle(f, v) {
    if (f === "ext_position") return v === null ? "No extinguisher" : v + " " + SimLibrary.positionLabel(v);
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

  // The summary line: the setup's position and what differs from the cached family.
  function summary(d) {
    return window.SimJobs && SimJobs.paramText ? SimJobs.paramText(d) : d.ext ? d.ext.position : "none";
  }

  function mount(centre) {
    const el = document.createElement("section");
    el.className = "cfg-bar";
    el.setAttribute("aria-label", "Experiment setup");
    centre.appendChild(el);
    let userOpen = null;   // the user's choice for the current view; null = the view's own (open on Main only)
    const isCollapsed = () => (userOpen === null ? centre.dataset.view !== "setup" : !userOpen);

    function chip(f, v, d, off, pt) {
      const K = FACTOR[f], on = K.get(d) === v && !(pt && f === "ext_position");
      const hit = off || pt ? null : SimLibrary.cached(K.set(d, v));
      const nopsi = f === "ext_agent" && CAT && CAT.agents[v] && !CAT.agents[v].psi;
      return `<button type="button" class="cfg-chip${nopsi ? " nopsi" : ""}" data-f="${f}" data-v="${esc(JSON.stringify(v))}" aria-pressed="${on}" title="${esc(chipTitle(f, v) + (hit ? " · cached" : ""))}"${off ? " disabled" : ""}>${esc(chipText(f, v))}${hit ? '<i class="cfg-dot" aria-hidden="true"></i>' : ""}</button>`;
    }
    // the applied Goal A card's nozzle point, pressed in place of its nearest preset; × goes back to that preset
    const pointChip = (pt) => `<span class="cfg-chip cfg-pt" aria-pressed="true" title="${esc((pt.label ? pt.label + " · " : "") + "nozzle at " + xyzText(pt.xyz) + " m, blowing " + pt.aim + (pt.nearest ? " · nearest preset " + pt.nearest : "") + " · not in the run library")}">✦ ${esc(xyzText(pt.xyz))} m · ${esc(pt.aim)}<button type="button" class="cfg-pt-x" aria-label="Back to the preset${pt.nearest ? " " + esc(pt.nearest) : ""}">×</button></span>`;
    function numBox(f, d, off) {
      const r = range(f), v = FACTOR[f].get(d);
      return `<input class="cfg-num" type="number" inputmode="decimal" data-f="${f}" min="${r.min}" max="${r.max}" step="any" value="${off || v == null ? "" : esc(v)}" aria-label="${esc(FACTOR[f].label)}, ${r.min}-${r.max} ${esc(r.unit)}" title="any value, ${r.min}-${r.max} ${esc(r.unit)}"${off ? " disabled" : ""}><span class="cfg-unit">${esc(r.unit)}</span>`;
    }
    function pair(f, d) {
      const K = FACTOR[f], off = !!K.ext && !d.ext, pt = f === "ext_position" ? goalPoint(d) : null;
      return `<span class="cfg-pair" data-f="${f}"><span class="cfg-lab">${esc(K.label)}</span><span class="cfg-chips" role="group" aria-label="${esc(K.label)}">${levels(f).map((v) => chip(f, v, d, off, pt)).join("")}${pt ? pointChip(pt) : ""}${NUMBER[f] ? numBox(f, d, off) : ""}</span></span>`;
    }
    const row = (r, d) => `<div class="cfg-row">${[].concat(r).map((f) => pair(f, d)).join("")}</div>`;
    const card = (k, d) => `<div class="cfg-card${k.wide ? " wide" : ""}"><div class="cfg-ch">${[].concat(k.tag).map((t) => `<b>${esc(t)}</b>`).join("")}${esc(k.name)}</div>${k.rows.map((r) => row(r, d)).join("")}</div>`;

    function render() {
      const d = SimState.get().devices, c = goalPoint(d) ? false : SimLibrary.cached(d), collapsed = isCollapsed();
      el.classList.toggle("collapsed", collapsed);
      const status = c === null ? "" : c ? "cached ✓" : "not simulated yet";
      el.innerHTML = `<div class="cfg-head">
          <span class="cfg-title">${collapsed ? esc(summary(d)) : "Setup"}</span>
          <button type="button" class="cfg-add" disabled>+ Add device</button>
          <span class="cfg-status${c ? " ok" : ""}" role="status">${esc(status)}</span>
          <button type="button" class="cfg-fold" aria-expanded="${!collapsed}" aria-label="${collapsed ? "Expand setup" : "Collapse setup"}">${collapsed ? "▴" : "▾"}</button>
        </div>` + (collapsed ? "" : `<div class="cfg-cards">${CARDS.map((k) =>
          Array.isArray(k) ? `<div class="cfg-stack">${k.map((x) => card(x, d)).join("")}</div>` : card(k, d)).join("")}</div>`);
    }

    el.addEventListener("click", (e) => {
      const fold = e.target.closest(".cfg-fold");
      if (fold) { userOpen = isCollapsed(); render(); return; }
      if (e.target.closest(".cfg-pt-x")) { if (window.MirGoalA) window.MirGoalA.clearPoint(); return; }
      const b = e.target.closest("button.cfg-chip");
      if (!b || b.disabled) return;
      const f = b.dataset.f, K = FACTOR[f];
      if (f === "ext_position" && window.MirGoalA) window.MirGoalA.clearPoint();   // a preset picked by hand replaces a card's point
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
