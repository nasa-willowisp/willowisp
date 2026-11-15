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
    discharge_start_s: [60],
  });

  // Factor -> how a setup reads and takes one level (ext detail needs an extinguisher: off = disabled).
  const FACTOR = {
    fan_on: { label: "Fan", get: (d) => d.fan_on, set: (d, v) => set(d, { fan_on: v }) },
    hrr_kw: { label: "Fire", get: (d) => d.hrr_kw, set: (d, v) => set(d, { hrr_kw: v }) },
    burn_s: { label: "Burn", get: (d) => d.burn_s, set: (d, v) => set(d, { burn_s: v }) },
    dm_hatch: { label: "Hatch", get: (d) => d.dm_hatch, set: (d, v) => set(d, { dm_hatch: v }) },
    ext_position: { label: "Pos", get: (d) => (d.ext ? d.ext.position : null), set: (d, v) => set(d, { ext: SimState.extAt(v, d.ext) }) },
    ext_agent: { label: "Agent", ext: true, get: (d) => d.ext && d.ext.agent, set: (d, v) => withExt(d, { agent: v }) },
    ext_flow_l_s: { label: "Flow", ext: true, get: (d) => d.ext && d.ext.flow_l_s, set: (d, v) => withExt(d, { flow_l_s: v }) },
    discharge_start_s: { label: "Start", ext: true, get: (d) => d.ext && d.ext.start_s, set: (d, v) => withExt(d, { start_s: v }) },
  };

  // The device cards, left to right (a list of cards stacks them). Each card is a tag (as on the plan's Devices
  // panel), a name and its factors; a list of factors in rows shares one line.
  const CARDS = [
    { tag: "FS", name: "Flame source", rows: ["hrr_kw", "burn_s"] },
    [{ tag: "V1", name: "Vent", rows: ["fan_on"] }, { tag: "H1", name: "Soyuz hatch", rows: ["dm_hatch"] }],
    { tag: "EX1", name: "Extinguisher", rows: ["ext_position", ["ext_agent", "ext_flow_l_s", "discharge_start_s"]], wide: true },
  ];

  const isPoint = (v) => typeof v === "string" && v.charAt(0) === "{";
  function levels(f) {
    if (f === "ext_position") {
      const out = [null].concat(SimLibrary.positions().map((p) => p.id)), cur = SimState.get().devices.ext;
      if (cur && isPoint(cur.position)) out.push(cur.position);   // the helper's point, while it is the setting
      return out;
    }
    const out = (DECLARED[f] || []).slice();
    (SimLibrary.levels(f) || []).forEach((v) => { if (v !== null && typeof v !== "object" && out.indexOf(v) < 0) out.push(v); });
    return out;
  }

  function chipText(f, v) {
    if (f === "ext_position") return v === null ? "None" : isPoint(v) && window.SimJobs ? SimJobs.posText(v) : String(v);
    if (f === "ext_flow_l_s") return String(v);
    if (f === "discharge_start_s") return v + " s";
    return SimState.levelText(f, v, SimLibrary.index);
  }
  function chipTitle(f, v) {
    if (f === "ext_position") return v === null ? "No extinguisher" : isPoint(v) ? "point from the helper (u, v, w m from the candle face)" : v + " " + SimLibrary.positionLabel(v);
    if (f === "burn_s") return v === 840 ? "14 min" : v + " s";
    if (f === "ext_flow_l_s") return v + " L/s";
    if (f === "hrr_kw") return v + " kW";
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

    function chip(f, v, d, off) {
      const K = FACTOR[f], on = K.get(d) === v;
      const hit = off ? null : SimLibrary.cached(K.set(d, v));
      return `<button type="button" class="cfg-chip" data-f="${f}" data-v="${esc(JSON.stringify(v))}" aria-pressed="${on}" title="${esc(chipTitle(f, v) + (hit ? " · cached" : ""))}"${off ? " disabled" : ""}>${esc(chipText(f, v))}${hit ? '<i class="cfg-dot" aria-hidden="true"></i>' : ""}</button>`;
    }
    function pair(f, d) {
      const K = FACTOR[f], off = !!K.ext && !d.ext;
      return `<span class="cfg-pair" data-f="${f}"><span class="cfg-lab">${esc(K.label)}</span><span class="cfg-chips" role="group" aria-label="${esc(K.label)}">${levels(f).map((v) => chip(f, v, d, off)).join("")}</span></span>`;
    }
    const row = (r, d) => `<div class="cfg-row">${[].concat(r).map((f) => pair(f, d)).join("")}</div>`;
    const card = (k, d) => `<div class="cfg-card"><div class="cfg-ch"><b>${k.tag}</b>${esc(k.name)}</div>${k.rows.map((r) => row(r, d)).join("")}</div>`;

    function render() {
      const d = SimState.get().devices, c = SimLibrary.cached(d), collapsed = isCollapsed();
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
      const b = e.target.closest(".cfg-chip");
      if (!b || b.disabled) return;
      const f = b.dataset.f, K = FACTOR[f];
      SimState.set({ devices: K.set(SimState.get().devices, JSON.parse(b.dataset.v)) });
    });
    new MutationObserver(() => { userOpen = null; render(); }).observe(centre, { attributes: true, attributeFilter: ["data-view"] });
    SimState.on(render);
    SimLibrary.load().then(render, () => {});
    render();

    return { el, render, collapsed: isCollapsed, setCollapsed(b) { userOpen = !b; render(); } };
  }

  window.SimConfig = { mount, levels, DECLARED };
})();
