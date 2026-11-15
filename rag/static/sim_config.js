// Experiment configuration bar of the Mir sim (global SimConfig): the "Devices" panel along the bottom of Main's centre,
// laid out as on /mir (rag/static/mir/main.js renderDevices), kept bare: one row per factor, a label and square level
// buttons; a level the run library lacks is faded (the button's title says why). One status for the whole setup
// ("cached ✓" / "not simulated yet").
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

  // The rows, top to bottom, as on /mir's Devices panel: the cabin, the fire, then the extinguisher (its detail rows
  // only while there is one). The longer explanations live in the buttons' titles.
  const AIM_TEXT = (pos) => { const p = SimLibrary.index && SimLibrary.index.positions && SimLibrary.index.positions[pos]; return p && (p.aim || p.dir) ? " · blows " + (p.aim || p.dir) : ""; };
  const ROWS = [
    { f: "fan_on", label: "Cabin fan" },
    { f: "core_hatch", label: "Core hatch" },
    { f: "hrr_kw", label: "Fire" },
    { f: "burn_s", label: "Burn" },
    { f: "dm_hatch", label: "Soyuz hatch" },
    { f: "ext_position", label: "Extinguisher" },
    { f: "coord", label: "Coordinate", ext: true },
    { f: "ext_agent", label: "Agent", ext: true },
    { f: "ext_flow_l_s", label: "Flow", ext: true },
    { f: "discharge_start_s", label: "Start", ext: true },
  ];

  function levels(f) {
    if (f === "ext_position") return [null].concat(SimLibrary.positions().map((p) => p.id));
    const out = (f === "ext_agent" && CAT ? Object.keys(CAT.agents) : DECLARED[f] || []).slice();
    (SimLibrary.levels(f) || []).forEach((v) => { if (v !== null && typeof v !== "object" && out.indexOf(v) < 0) out.push(v); });
    return out;
  }

  function chipText(f, v) {
    if (f === "ext_position") return v === null ? "none" : String(v);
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

    // one level button: pressed when it is the setting, faded when the library has no run with it (as /mir's .lv)
    function chip(f, v, d, pt) {
      const K = FACTOR[f], on = K.get(d) === v && !(pt && f === "ext_position");
      const hit = pt ? null : SimLibrary.cached(K.set(d, v));
      const nopsi = f === "ext_agent" && CAT && CAT.agents[v] && !CAT.agents[v].psi;
      return `<button type="button" class="cfg-chip${hit === false ? " faded" : ""}${nopsi ? " nopsi" : ""}" data-f="${f}" data-v="${esc(JSON.stringify(v))}" aria-pressed="${on}" title="${esc(chipTitle(f, v) + (hit ? " · in the library" : hit === false ? " · no library run for this mix" : ""))}">${esc(chipText(f, v))}</button>`;
    }
    function numBox(f, d) {
      const r = range(f), v = FACTOR[f].get(d);
      return `<span class="cfg-numw"><input class="cfg-num" type="number" inputmode="decimal" data-f="${f}" min="${r.min}" max="${r.max}" step="any" value="${v == null ? "" : esc(v)}" aria-label="${esc(FACTOR[f].label)}, ${r.min}-${r.max} ${esc(r.unit)}" title="any value, ${r.min}-${r.max} ${esc(r.unit)}"><small>${esc(r.unit)}</small></span>`;
    }
    // the nozzle's coordinate: the applied Goal A card's point (× back to the preset), else the preset's own; then, as on
    // /mir, "✦ Ask the LLM for a coordinate" (MirGoalA.place): its candidates list under the row, each with Use
    let cands = null, candSrc = "", candNote = "", asking = false, askErr = "";
    const askBtn = () => (window.MirGoalA && window.MirGoalA.place
      ? `<button type="button" class="cfg-ask"${asking ? " disabled" : ""}>${asking ? "✦ Thinking…" : cands ? "✦ Ask again" : "✦ Ask the LLM for a coordinate"}</button>` : "");
    function coordCell(d) {
      const pt = goalPoint(d);
      if (pt) return `<span class="cfg-coord" title="${esc((pt.label ? pt.label + " · " : "") + (pt.nearest ? "matched to " + pt.nearest + " · " : "") + "not in the run library")}"><b>✦ ${esc(xyzText(pt.xyz))} m</b><span>blows ${esc(pt.aim)}</span></span>${askBtn()}<button type="button" class="cfg-pt-x">back to the preset</button>`;
      const p = SimLibrary.index && SimLibrary.index.positions && SimLibrary.index.positions[d.ext.position], xyz = p && (p.xyz_m || p.xyz);
      return `<span class="cfg-coord" title="${esc("preset " + d.ext.position + " · " + SimLibrary.positionLabel(d.ext.position))}">${Array.isArray(xyz) ? esc(xyzText(xyz)) + " m" : "preset " + esc(d.ext.position)}${esc(AIM_TEXT(d.ext.position))}</span>${askBtn()}`;
    }
    function candsHtml(d) {
      if (askErr) return `<div class="cfg-cands"><div class="src bad">Could not get coordinates: ${esc(askErr)}</div></div>`;
      if (!cands) return "";
      const pt = goalPoint(d);
      return `<div class="cfg-cands"><div class="src">${esc(candSrc)}${candNote ? " · " + esc(candNote) : ""} · frame: x along the module from the core hatch toward Soyuz, z up</div>` +
        cands.map((c, i) => {
          const bad = c.in_air === false, on = !!pt && xyzText(pt.xyz) === xyzText(c.xyz) && pt.aim === (c.aim || "auto");
          const flags = (!c.checked ? `<span class="warn">not checked against the grid</span>` : bad ? `<span class="bad">✕ not in open air${c.reason ? " · " + esc(c.reason) : ""}</span>` : `<span class="ok">✓ open cabin air${c.wall_adjacent ? ", next to a wall" : ""}</span>`) +
            (c.snapped_from ? `<span class="warn">moved from ${esc(xyzText(c.snapped_from))} to the nearest open cell</span>` : "");
          return `<div class="cfg-cand${bad ? " bad" : ""}${on ? " on" : ""}"><span class="cid">${esc(c.id || "C" + (i + 1))}</span><span class="ct"><b>${esc(c.label || "")}</b>` +
            `<span class="xyz">${esc(xyzText(c.xyz))} m <small>blows ${esc(c.aim || "auto")}${c.nearest_spot ? " · " + (+c.nearest_spot_m || 0).toFixed(2) + " m from /mir's " + esc(c.nearest_spot) : ""}</small></span>` +
            `${c.why ? `<span class="why">${esc(c.why)}</span>` : ""}<span class="flags">${flags}</span></span>` +
            `<button type="button" class="use" data-i="${i}"${bad ? " disabled" : ""}>${on ? "in use" : "Use"}</button></div>`;
        }).join("") + "</div>";
    }
    function askLLM() {
      if (asking || !window.MirGoalA) return;
      asking = true; askErr = ""; render();
      window.MirGoalA.place(null).then((r) => { cands = r.candidates || []; candSrc = r.source || ""; candNote = r.note || ""; },
        (e) => { askErr = e.message || String(e); }).then(() => { asking = false; render(); });
    }
    function rowHtml(r, d) {
      const K = FACTOR[r.f];
      let v;
      if (r.f === "coord") v = coordCell(d);
      else {
        const pt = r.f === "ext_position" ? goalPoint(d) : null;
        v = (NUMBER[r.f] ? numBox(r.f, d) : "") + levels(r.f).map((x) => chip(r.f, x, d, pt)).join("");
      }
      return `<div class="cfg-k">${esc(r.label)}</div><div class="cfg-v" role="group" aria-label="${esc(K ? K.label : r.label)}" data-f="${r.f}">${v}</div>` +
        (r.f === "coord" ? candsHtml(d) : "");
    }

    function render() {
      const d = SimState.get().devices, c = goalPoint(d) ? false : SimLibrary.cached(d), collapsed = isCollapsed();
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
      if (e.target.closest(".cfg-pt-x")) { if (window.MirGoalA) window.MirGoalA.clearPoint(); return; }
      if (e.target.closest(".cfg-ask")) { askLLM(); return; }
      const use = e.target.closest(".cfg-cand .use");
      if (use) { if (!use.disabled && cands && window.MirGoalA) window.MirGoalA.usePoint(cands[+use.dataset.i]); return; }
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
