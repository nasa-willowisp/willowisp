// Experiment setup panel of the Mir sim (global SimConfig): the "Setup" panel along the bottom of Main's centre, on
// the setup view only (the run / solve views have their own status panel; sim_config.css hides it there). Three small
// cards: Cabin (fan, core hatch, Soyuz hatch), Fire (heat release, burn) and Extinguisher (nozzle on/off + "Place in
// 3D", agent, flow, start); each row is a topic label and square level buttons. A level the run library lacks is faded
// (the button's title says why). One status for the whole setup ("cached ✓" / "not simulated yet").
// It reads and writes the shared SimState (so the URL, the job form's Run and the 3D nozzle highlight follow it)
// and marks which levels have a library run (by the nozzle's coordinates, MirGoalA.findRun, on /mir/main). Classic script; load after
// sim_state.js and sim_library.js; styles in sim_config.css.
//
//   const bar = SimConfig.mount(centre, hooks)   appends the panel to the centre element (<main class="sim-centre">)
//     hooks.glow(what)       a row hovered or focused: "fan" | "core_hatch" | "soyuz_hatch" | "fire" | "ext"; null when left
//     hooks.placeMode(on)    "Place in 3D" pressed / done; returns false when the 3D view cannot take clicks
//   bar.el                the panel element      bar.render()   redraw (it also redraws on SimState / library changes)
//   bar.runbar            the run bar on top of the panel (kept across redraws): Main puts the run name, Run and Sweep run there
//   bar.placePoint(xyz)   a click in the 3D view while placing (world metres): checked by POST /api/mir/check_nozzle,
//                         then applied as the nozzle (MirGoalA.applyPoint), or the reason shown and place mode kept
//   bar.cancelPlace()     leave place mode (Esc in the 3D view, Esc on the page, or the button pressed again)
//   SimConfig.levels(f)   the levels of factor f the panel offers: the declared list plus any other level of the library
//   SimConfig.DECLARED    the levels declared here for the factors the library lists with one level only
//   SimConfig.DEFAULT_POINT  the nozzle the "on" chip uses when there is no point yet (the library's aft bracket, P5)
//
// Goal A (the agent's cards, mir_goal_a.js) can propose any of five agents, any flow in 0.5-100 L/s and any start in
// 0-240 s, a nozzle at a free coordinate and a closed core-module hatch, so the panel can show all of them:
//   - the agents come from the case's catalog (GET /api/mir/inputs, the full app); without it, the levels below
//   - Flow and Start have a number box before their chips (the chips stay as shortcuts; the box takes any value)
//   - there are no nozzle presets: the Extinguisher row offers "none" and "on" (the current point, else the last one,
//     else DEFAULT_POINT); switching it off keeps the agent / flow / start, and "on" brings them back. A point comes
//     from the chat agent's cards (Apply in 3D) or from a click in the 3D view (Place in 3D)
//   - the Cabin card has the core hatch; closing it stops the fan (its duct runs through the hatchway), and
//     switching the fan on opens it again, as on /mir
(function () {
  "use strict";
  const esc = SimState.esc;
  const set = (d, p) => Object.assign({}, d, p);
  const MOON = window.SimCase && window.SimCase.isMoon ? window.SimCase : null;   // Moon: one Experiment section, one Gravity row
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
  // the "on" chip without any point yet: the aft bracket (library position P5), which check_nozzle_point accepts (open air,
  // 0.55 m from the flame) and which a library run uses, so it is cached with the default agent / flow / start
  const DEFAULT_POINT = Object.freeze({ xyz: [3.3, 1.1, -0.7], aim: "-x", label: "aft bracket" });

  // The case's input catalog (rag/mir_routes.py GET /api/mir/inputs): agents with their PSI backing and crew notes, and
  // the flow / start ranges. Only the full app has it; the panel works without it (the levels above, the ranges below).
  let CAT = null;
  const catalog = (typeof fetch === "function" && !MOON ? fetch("/api/mir/inputs") : Promise.reject(new Error("no fetch")))
    .then((r) => (r.ok ? r.json() : null)).then((j) => { CAT = j && j.agents ? j : null; return CAT; }, () => null);
  const catInput = (k) => (CAT && Array.isArray(CAT.inputs) ? CAT.inputs.find((i) => i.key === k) : null);
  // number boxes: factor -> the catalog input and the range used without it
  const NUMBER = { ext_flow_l_s: { key: "flow_l_s", min: 0.5, max: 100, unit: "L/s" }, discharge_start_s: { key: "start_s", min: 0, max: 240, unit: "s" } };
  function range(f) {
    const n = NUMBER[f], i = catInput(n.key) || {};
    return { min: typeof i.min === "number" ? i.min : n.min, max: typeof i.max === "number" ? i.max : n.max, unit: n.unit };
  }

  const GA = () => window.MirGoalA;
  // the extinguisher settings last seen on, kept while it is off so "on" brings them back
  let lastExt = null;

  // Factor -> how a setup reads and takes one level (ext detail needs an extinguisher: off = disabled).
  const FACTOR = {
    // the fan duct runs through the core hatchway: fan on opens the core hatch, a closed core hatch stops the fan
    fan_on: { label: "Fan", get: (d) => d.fan_on, set: (d, v) => set(d, v ? { fan_on: true, core_hatch: undefined } : { fan_on: false }) },
    core_hatch: { label: "Core hatch", get: (d) => (d.core_hatch === "closed" ? "closed" : "open"),
      set: (d, v) => set(d, v === "closed" ? { core_hatch: "closed", fan_on: false } : { core_hatch: undefined }) },
    hrr_kw: { label: "Heat release", get: (d) => d.hrr_kw, set: (d, v) => set(d, { hrr_kw: v }) },
    burn_s: { label: "Burn", get: (d) => d.burn_s, set: (d, v) => set(d, { burn_s: v }) },
    dm_hatch: { label: "Soyuz hatch", get: (d) => d.dm_hatch, set: (d, v) => set(d, { dm_hatch: v }) },
    // v = the hidden nozzle key (null = none); the agent / flow / start come from the current or the last extinguisher
    ext_position: { label: "Nozzle", get: (d) => (d.ext ? d.ext.position : null), set: (d, v) => set(d, { ext: v === null ? null : SimState.extAt(v, d.ext || lastExt) }) },
    ext_agent: { label: "Agent", ext: true, get: (d) => d.ext && d.ext.agent, set: (d, v) => withExt(d, { agent: v }) },
    ext_flow_l_s: { label: "Flow", ext: true, get: (d) => d.ext && d.ext.flow_l_s, set: (d, v) => withExt(d, { flow_l_s: v }) },
    discharge_start_s: { label: "Start", ext: true, get: (d) => d.ext && d.ext.start_s, set: (d, v) => withExt(d, { start_s: v }) },
    gravity_m_s2: { label: "Gravity", get: (d) => d.gravity_m_s2, set: (d, v) => set(d, { gravity_m_s2: v }) },   // Moon only
  };

  // The cards, left to right / top to bottom: rows of [factor, topic label, what glows in 3D]. The longer explanations
  // live in the buttons' titles. The extinguisher's detail rows show only while there is one.
  const ICON = {
    cabin: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="1.5" y="4" width="13" height="8" rx="4"/><path d="M5.5 4v8M10.5 4v8"/></svg>',
    fire: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1.8c.4 2.4 3.9 3.9 3.9 7.4A3.9 3.9 0 0 1 4.1 9.2c0-1.6.8-2.6 1.7-3.4.1 1.2.6 2 1.4 2.3-.4-2.3.1-4.6.8-6.3z"/></svg>',
    ext: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="5" y="5" width="6" height="9.5" rx="2"/><path d="M8 5V2.5h3.5M6.5 2.5H8M11.5 2.5l2 1.5"/></svg>',
    experiment: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.5"/><path d="M8 4v4l2.5 1.5"/></svg>',
  };
  const SECTIONS = MOON ? MOON.setup.sections.map((x) => ({ id: x.id, title: x.title, rows: x.rows.map((r) => [r.factor, r.label, r.glow || ""]) })) : [
    { id: "cabin", title: "Cabin", rows: [["fan_on", "Fan", "fan"], ["core_hatch", "Core hatch", "core_hatch"], ["dm_hatch", "Soyuz hatch", "soyuz_hatch"]] },
    { id: "fire", title: "Fire", glow: "fire", rows: [["hrr_kw", "Heat release", "fire"], ["burn_s", "Burn", "fire"]] },
    { id: "ext", title: "Extinguisher", glow: "ext", rows: [["ext_position", "Nozzle", "ext"], ["ext_agent", "Agent", "ext", true],
      ["ext_flow_l_s", "Flow", "ext", true], ["discharge_start_s", "Start", "ext", true]] },
  ];

  // The nozzle is a free point (a card's, a click's, or a library position's), so the options are "none" and "on".
  // (SimState's ext.position is only a hidden key for the point; it is never shown.)
  // The key "on" sets: the current one, else the card point's, else the last extinguisher's (when its point is still
  // known), else the library position at DEFAULT_POINT; null when none of these exists (then "on" places DEFAULT_POINT
  // through MirGoalA.applyPoint).
  function onKey(d) {
    const g = GA(), lp = g && g.lastPoint && g.lastPoint();
    if (d.ext) return d.ext.position;
    if (lp) return lp.key;
    if (lastExt && g && g.nozzle(lastExt)) return lastExt.position;
    const near = g && g.nearestPreset ? g.nearestPreset(DEFAULT_POINT.xyz, DEFAULT_POINT.aim) : null;
    return near && near.d <= 0.35 && near.sameAim ? near.id : null;
  }
  function levels(f) {
    if (MOON && f === MOON.gravity.factor) return MOON.gravity.levels.map((l) => l.v);
    if (f === "ext_position") return [null, onKey(SimState.get().devices) || "pt"];
    const out = (f === "ext_agent" && CAT ? Object.keys(CAT.agents) : DECLARED[f] || []).slice();
    (SimLibrary.levels(f) || []).forEach((v) => { if (v !== null && typeof v !== "object" && out.indexOf(v) < 0) out.push(v); });
    return out;
  }

  // "(3.30, 1.10, −0.70) m · aim −x"
  const minus = (s) => String(s).replace(/-/g, "−");
  const ptLine = (p) => (p && Array.isArray(p.xyz) ? minus(`(${p.xyz.map((v) => (+v).toFixed(2)).join(", ")}) m · aim ${p.aim || "auto"}`) : "");
  // the point "on" would use (or uses): {xyz, aim}
  function onPoint(d) {
    const g = GA();
    if (!g) return null;
    if (d.ext) return g.nozzle(d.ext);
    const lp = g.lastPoint && g.lastPoint();
    if (lp) return lp;
    if (lastExt && g.nozzle(lastExt)) return g.nozzle(lastExt);
    return DEFAULT_POINT;
  }

  function chipText(f, v) {
    if (f === "ext_position") return v === null ? "none" : "on";
    if (f === "ext_flow_l_s" || f === "discharge_start_s") return String(v);   // the unit follows the number box
    return SimState.levelText(f, v, SimLibrary.index);
  }
  function chipTitle(f, v) {
    if (MOON && f === MOON.gravity.factor) { const l = MOON.gravity.levels.find((x) => x.v === v); return l && l.title ? l.title : chipText(f, v); }
    if (f === "ext_position") return v === null ? "No extinguisher (its agent, flow and start are kept)" : "Nozzle at " + ptLine(onPoint(SimState.get().devices));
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
  // A setting is cached when a library run matches it (by the nozzle's coordinates when Goal A is on the page).
  function hit(d) { return GA() && GA().findRun ? (SimLibrary.index ? !!GA().findRun(d) : null) : SimLibrary.cached(d); }

  function mount(centre, hooks) {
    hooks = hooks || {};
    const el = document.createElement("section");
    el.className = "cfg-bar";
    el.setAttribute("aria-label", "Setup");
    centre.appendChild(el);
    // the panel's body is redrawn on every change; the run bar above it (Main puts the run name, Run and Sweep run there) stays
    const runbar = document.createElement("div"), body = document.createElement("div");
    runbar.className = "cfg-runbar"; body.className = "cfg-body";
    // what Run will do with this setup ("cached ✓": the library's run replays; "not simulated yet": a new solve), at the run
    // bar's right end so it reads next to Run
    const cache = document.createElement("span");
    cache.className = "cfg-status"; cache.setAttribute("role", "status");
    runbar.appendChild(cache);
    el.append(runbar, body);
    const isSetup = () => centre.dataset.view === "setup";
    let glowing = null, hoverRow = null;         // what glows in 3D, and the row that asked for it
    let placing = false, msg = null;             // place mode on; the Extinguisher card's message {text, kind}
    const glow = (what, row) => {
      if ((row || null) === hoverRow && what === glowing) return;
      hoverRow = row || null;
      el.querySelectorAll(".cfg-r.hover").forEach((r) => r.classList.remove("hover"));
      if (row) { const r = el.querySelector(`.cfg-r[data-row="${row}"]`); if (r) r.classList.add("hover"); }
      if (what === glowing) return;
      glowing = what;
      if (hooks.glow) { try { hooks.glow(what); } catch (e) { console.error(e); } }
    };

    // one level button: pressed when it is the setting, faded when the library has no run with it (as /mir's .lv);
    // "in the library" is matched by the nozzle's coordinates (hit above)
    function chip(f, v, d) {
      const K = FACTOR[f], on = f === "ext_position" ? (v === null ? !d.ext : !!d.ext) : K.get(d) === v;
      const h = f === "ext_position" && v !== null && !d.ext && !onKey(d) ? null : hit(K.set(d, v));
      const nopsi = f === "ext_agent" && CAT && CAT.agents[v] && !CAT.agents[v].psi;
      const dv = JSON.stringify(v);
      return `<button type="button" class="cfg-chip${h === false ? " faded" : ""}${nopsi ? " nopsi" : ""}" data-f="${f}" data-v="${esc(dv)}" data-k="${esc(f + "|" + dv)}" aria-pressed="${on}" title="${esc(chipTitle(f, v) + (h ? " · in the library" : h === false ? " · no library run for this mix" : ""))}">${esc(chipText(f, v))}</button>`;
    }
    function numBox(f, d) {
      const r = range(f), v = FACTOR[f].get(d);
      return `<span class="cfg-numw"><input class="cfg-num" type="number" inputmode="decimal" data-f="${f}" data-k="${f}|num" min="${r.min}" max="${r.max}" step="any" value="${v == null ? "" : esc(v)}" aria-label="${esc(FACTOR[f].label)}, ${r.min}-${r.max} ${esc(r.unit)}" title="any value, ${r.min}-${r.max} ${esc(r.unit)}"><small>${esc(r.unit)}</small></span>`;
    }
    function rowHtml([f, label, what], d) {
      let v = (NUMBER[f] ? numBox(f, d) : "") + levels(f).map((x) => chip(f, x, d)).join("");
      if (f === "ext_position") {
        v += `<button type="button" class="cfg-place" data-k="place" aria-pressed="${placing}" title="${placing ? "Cancel placing (Esc)" : "Click a point in open cabin air in the 3D view to put the nozzle there"}">${placing ? "✕ Cancel" : "✚ Place in 3D"}</button>`;
      }
      return `<div class="cfg-r${hoverRow === f ? " hover" : ""}" data-row="${f}" data-glow="${what}"><div class="cfg-k">${esc(label)}</div><div class="cfg-v" role="group" aria-label="${esc(FACTOR[f].label)}" data-f="${f}">${v}</div></div>`;
    }
    function extNote(d) {
      const p = onPoint(d), line = ptLine(p);
      const where = d.ext ? `<span class="cfg-pt">${esc(line || "nozzle point")}</span>`
        : `<span class="cfg-pt off">off${line ? " · on uses " + esc(line) : ""}</span>`;
      return `<div class="cfg-note">${where}${msg ? `<span class="cfg-msg ${esc(msg.kind || "")}" role="status">${esc(msg.text)}</span>` : ""}</div>`;
    }

    function render() {
      const d = SimState.get().devices, c = hit(d);
      if (d.ext) lastExt = d.ext;
      // keep the keyboard focus on the same control across the redraw
      const a = document.activeElement, keep = a && el.contains(a) && a.dataset ? a.dataset.k : null;
      const status = c === null ? "" : c ? "cached ✓" : "not simulated yet";
      el.classList.toggle("placing", placing);
      cache.textContent = status; cache.classList.toggle("ok", !!c);
      runbar.appendChild(cache);   // keep it last, after what the page puts in the bar
      body.innerHTML = `<div class="cfg-head">
          <span class="cfg-title">Setup</span>
        </div><div class="cfg-grid">` + SECTIONS.map((s) => `<div class="cfg-sec" data-sec="${s.id}">
          <div class="cfg-sh"${s.glow ? ` data-glow="${s.glow}"` : ""}><span class="cfg-ico">${ICON[s.id]}</span>${esc(s.title)}</div>
          ${s.rows.filter((r) => !r[3] || d.ext).map((r) => rowHtml(r, d)).join("")}${s.id === "ext" ? extNote(d) : ""}
        </div>`).join("") + `</div>`;
      if (keep) { const b = [...el.querySelectorAll("[data-k]")].find((x) => x.dataset.k === keep); if (b) b.focus({ preventScroll: true }); }
    }

    // ---- place mode: "Place in 3D", a click in the 3D view, checked by the server
    function startPlace() {
      const ok = hooks.placeMode ? hooks.placeMode(true) !== false : false;
      if (!ok) { msg = { text: "this 3D view cannot take clicks yet", kind: "warn" }; render(); return; }
      placing = true; msg = { text: "click a point in open cabin air in the 3D view · Esc cancels", kind: "hint" }; render();
    }
    function cancelPlace() {
      if (!placing) return;
      placing = false; msg = null;
      if (hooks.placeMode) hooks.placeMode(false);
      render();
    }
    let checking = 0;
    async function placePoint(xyz) {
      if (!placing || !Array.isArray(xyz) || xyz.length !== 3) return;
      const my = ++checking;
      msg = { text: "checking the point…", kind: "hint" }; render();
      let r = null, err = null;
      try {
        const res = await fetch("/api/mir/check_nozzle", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ xyz, aim: "auto" }) });
        if (!res.ok) { const j = await res.json().catch(() => null); throw new Error((j && j.detail) || "HTTP " + res.status); }
        r = await res.json();
      } catch (e) { err = e; }
      if (my !== checking || !placing) return;   // a newer click, or cancelled meanwhile
      if (err || !r) { msg = { text: "could not check the point: " + (err ? err.message : "no answer") + " · try again", kind: "warn" }; render(); return; }
      if (r.checked && !r.in_air) {               // not usable: stay in place mode for another click
        msg = { text: "not usable: " + (r.reason || "not in open cabin air") + " · pick another point", kind: "warn" }; render(); return;
      }
      const g = GA(), at = Array.isArray(r.xyz) ? r.xyz : xyz, d = SimState.get().devices;
      placing = false;
      if (hooks.placeMode) hooks.placeMode(false);
      if (!g || !g.applyPoint || !g.applyPoint(at, r.aim || "auto", { label: "", ext: d.ext || lastExt })) {
        msg = { text: "could not place the nozzle here", kind: "warn" }; render(); return;
      }
      const fl = r.flame && typeof r.flame.distance_m === "number" ? ` · ${(+r.flame.distance_m).toFixed(1)} m to the flame` : "";
      msg = { text: "placed · " + (r.status || (r.snapped_from ? "snapped to the nearest open cell" : "in open air")) + fl, kind: "ok" };
      render();
    }
    // "on" without a known point: the default point, through the same path as a placed one
    function turnOn() {
      const d = SimState.get().devices, k = onKey(d);
      if (k) { SimState.set({ devices: FACTOR.ext_position.set(d, k) }); return; }
      const g = GA();
      if (g && g.applyPoint) g.applyPoint(DEFAULT_POINT.xyz.slice(), DEFAULT_POINT.aim, { label: "", ext: lastExt });
    }

    el.addEventListener("click", (e) => {
      if (e.target.closest(".cfg-place")) { if (placing) cancelPlace(); else startPlace(); return; }
      const b = e.target.closest("button.cfg-chip");
      if (!b || b.disabled) return;
      const f = b.dataset.f, K = FACTOR[f], v = JSON.parse(b.dataset.v);
      if (f === "ext_position") {
        msg = null;
        if (v === null) { if (placing) cancelPlace(); SimState.set({ devices: K.set(SimState.get().devices, null) }); }
        else if (!SimState.get().devices.ext) turnOn();
        else render();
        return;
      }
      SimState.set({ devices: K.set(SimState.get().devices, v) });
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
    // hover / keyboard focus on a row (or a card's title) lights up its place in the 3D view
    const glowOf = (t) => { const r = t && t.closest ? t.closest("[data-glow]") : null; return r && el.contains(r) ? r : null; };
    el.addEventListener("mouseover", (e) => { const r = glowOf(e.target); glow(r ? r.dataset.glow : null, r ? r.dataset.row : null); });
    el.addEventListener("mouseleave", () => { if (!el.contains(document.activeElement)) glow(null); });
    el.addEventListener("focusin", (e) => { const r = glowOf(e.target); glow(r ? r.dataset.glow : null, r ? r.dataset.row : null); });
    el.addEventListener("focusout", (e) => { if (!e.relatedTarget || !el.contains(e.relatedTarget)) setTimeout(() => { if (!el.contains(document.activeElement) && !el.matches(":hover")) glow(null); }, 0); });
    document.addEventListener("keydown", (e) => { if (placing && e.key === "Escape") cancelPlace(); });
    new MutationObserver(() => { if (!isSetup()) { cancelPlace(); glow(null); } render(); }).observe(centre, { attributes: true, attributeFilter: ["data-view"] });
    SimState.on(render);
    SimLibrary.load().then(render, () => {});
    catalog.then((c) => { if (c) render(); });
    if (window.MirGoalA && window.MirGoalA.on) window.MirGoalA.on(render);
    render();

    return { el, runbar, render, placePoint, cancelPlace, placing: () => placing };
  }

  window.SimConfig = { mount, levels, DECLARED, DEFAULT_POINT };
})();
