// Goal A (suppression) on the sim Main page (/mir/main): the agent's proposed runs as cards in the chat, "Apply in 3D",
// and a dummy FDS job for a setting the run library does not hold. Classic script; load after sim_state.js and before
// sim_shell.js / mir_main.js. The server side is the same as on /mir: /api/ask with {goal}, cards from rag/goal_a.py.
//
//   MirGoalA.extraBody()            {goal: {goal: "A", setup}} for every chat question (setup = the page's devices)
//   MirGoalA.renderCards(t, cards)  the cards of one answer, appended to the chat turn element t
//   MirGoalA.onApply(fn)            fn(card, devices, point) when a card is applied (mir_main.js sets the state and run name)
//   MirGoalA.point()                the applied card's nozzle point {xyz, uvw, aim, label} when no sim preset matches, else null
//   MirGoalA.clearPoint()           drop it (the user picked a preset by hand)
//   MirGoalA.on(fn)                 fn() after the point changes (a card applied, usePoint, clearPoint); returns the unsubscribe
//   MirGoalA.place(question?)       Promise of {candidates, note, source}: the LLM's nozzle coordinates for the page's setup
//                                   (POST /api/mir/place, as /mir's "✦ Ask the LLM for a coordinate"); each candidate is checked
//                                   against the voxel grid there (in_air, snapped_from, wall_adjacent, nearest_spot)
//   MirGoalA.usePoint(c)            a candidate {xyz, aim, label} becomes the nozzle: the nearest sim preset on the bar, the
//                                   point in the 3D view (as an applied card's point)
//   MirGoalA.hatch()                the core-module hatch, "open" | "closed": SimState devices.core_hatch (the setup bar's
//                                   Cabin card sets it, and so does a card). Not dm_hatch, the Soyuz descent-module hatch.
//   MirGoalA.toViewer(xyz)          FDS metres -> the v4.1 viewer's {u, v, w} (metres from the candle face centre)
//   MirGoalA.renderDummy(host, job, f)  the dummy FDS job: progress while it "solves", a placeholder result when done
//
// The two run libraries number their presets differently (ours: P3 floor, P6 fan duct; the simulation team's: P3 above
// the unit, P6 core-hatch vent), so a card is placed by its coordinates (card.nozzle_xyz), never by its preset id.
(function () {
  "use strict";
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const MATCH_M = 0.35;   // a card point this close to a sim preset (same aim) is that preset
  const AG = { CO2: "CO₂", N2: "N₂", He: "He", Ar: "Ar", SF6: "SF₆" };
  const fmt = (v) => (v == null ? "—" : Math.abs(v) >= 10 ? (+v).toFixed(0) : (+v).toFixed(1));

  const CSS = `
.ga-cards{margin:8px 0 4px;display:grid;gap:8px}
.ga-ch{font:11px var(--mono);color:var(--muted);text-transform:uppercase;letter-spacing:.04em}
.ga-card{border:1px solid var(--line-2);border-radius:8px;padding:9px 11px;background:var(--panel);display:grid;gap:5px}
.ga-card.on{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}
.ga-card.refused{opacity:.6}
.ga-cn{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}.ga-cn b{font-size:13.5px}.ga-cn span{font:11.5px var(--mono);color:var(--muted)}
.ga-cw{font-size:12.5px;color:var(--ink-2);line-height:1.45}
.ga-cf{display:flex;gap:6px;flex-wrap:wrap;font:11px var(--mono)}
.ga-cf span{border:1px solid var(--line);border-radius:999px;padding:1px 8px;color:var(--ink-2)}
.ga-cf .ok{border-color:var(--ok);color:var(--ok)}.ga-cf .new{border-color:var(--accent-line);color:var(--accent)}
.ga-cf .bad{border-color:var(--fire-line);color:var(--fire)}
.ga-apply{justify-self:start;border:1px solid var(--accent);background:var(--accent);color:var(--paper);border-radius:6px;padding:4px 12px;font:600 12px var(--sans);cursor:pointer}
.ga-apply:disabled{opacity:.4;cursor:default}
.ga-dummy{padding:18px;display:grid;gap:10px;max-width:640px}
.ga-dummy h3{margin:0;font-size:15px}.ga-dummy p{margin:0;font-size:13px;color:var(--ink-2);line-height:1.5}
.ga-bar{height:6px;border-radius:3px;background:var(--line);overflow:hidden}.ga-bar i{display:block;height:100%;background:var(--accent)}
.ga-tag{font:11px var(--mono);color:var(--muted)}`;
  function style() {
    if (document.getElementById("ga-style")) return;
    const st = document.createElement("style"); st.id = "ga-style"; st.textContent = CSS; document.head.appendChild(st);
  }

  // ---------------------------------------------------------------- coordinates
  // u = x - 2.8, v = 1.1 - y, w = z + 0.7: the offset that maps every v4.1 preset's xyz to its uvw (simulation/mir/library/export.py)
  const toViewer = (xyz) => ({ u: +(xyz[0] - 2.8).toFixed(3), v: +(1.1 - xyz[1]).toFixed(3), w: +(xyz[2] + 0.7).toFixed(3) });
  const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
  function simPresets() {
    const idx = window.SimLibrary && SimLibrary.index, all = (idx && idx.positions) || {};
    return Object.keys(all).map((id) => ({ id, xyz: all[id].xyz_m || all[id].xyz, aim: all[id].aim || all[id].dir })).filter((p) => Array.isArray(p.xyz));
  }
  // the sim preset nearest to a point: {id, d, sameAim}
  function nearestPreset(xyz, aim) {
    let best = null;
    for (const p of simPresets()) { const d = dist(xyz, p.xyz); if (!best || d < best.d) best = { id: p.id, d, sameAim: p.aim === aim, xyz: p.xyz, aim: p.aim }; }
    return best;
  }

  // ---------------------------------------------------------------- state
  let point = null, applyFn = null;
  const subs = [];
  const changed = () => subs.slice().forEach((fn) => { try { fn(); } catch (e) { console.error(e); } });
  const hatch = () => (SimState.get().devices.core_hatch === "closed" ? "closed" : "open");

  // the page's devices as the Goal A page setup the server reads (rag/goal_a.run_setup): the nozzle as a point
  function goalSetup() {
    const d = SimState.get().devices, x = d.ext;
    const base = { fan: d.fan_on !== false, hatch: hatch(), fire: d.hrr_kw || 20, discharge: "continuous" };
    if (!x) return Object.assign(base, { spot: null, nozzle: null, agent: null, flow: null });
    let xyz = null, aim = null;
    if (point) { xyz = point.xyz; aim = point.aim; }
    else { const p = simPresets().find((q) => q.id === x.position); if (p) { xyz = p.xyz; aim = p.aim; } }
    return Object.assign(base, { spot: null, agent: x.agent, flow: x.flow_l_s, start_s: x.start_s,
      nozzle: xyz ? { xyz, aim: aim || "auto", label: x.position + " (sim preset)" } : null });
  }
  const extraBody = () => ({ goal: { goal: "A", setup: goalSetup() } });

  // ---------------------------------------------------------------- coordinates from the LLM (/mir's placeCandidates)
  function place(question) {
    const s = goalSetup();
    if (s.nozzle) s.nozzle = { xyz: s.nozzle.xyz, aim: /^[+-][xyz]$/.test(s.nozzle.aim) ? s.nozzle.aim : "auto", label: String(s.nozzle.label || "").slice(0, 80) };
    const body = { setup: Object.assign(s, { agent: s.agent || "CO2", flow: s.flow || 20, discharge: "continuous" }), question: question ? String(question).slice(0, 600) : null };
    return fetch("/api/mir/place", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then((r) => (r.ok ? r.json() : r.status === 404 ? Promise.reject(new Error("coordinates need the full app (/api/mir/place)")) : r.json().then((j) => Promise.reject(new Error(j.detail || "HTTP " + r.status)), () => Promise.reject(new Error("HTTP " + r.status)))));
  }
  function usePoint(c) {
    const xyz = c.xyz.map((v) => +(+v).toFixed(2)), aim = c.aim || "auto", near = nearestPreset(xyz, aim), cur = SimState.get().devices;
    const ext = Object.assign({ agent: SimState.FIXED.ext_agent, flow_l_s: SimState.FIXED.ext_flow_l_s, start_s: SimState.FIXED.discharge_start_s }, cur.ext || {}, { position: near ? near.id : "P1" });
    SimState.set({ devices: Object.assign({}, cur, { ext }) });   // the page drops any earlier point when ext changes ...
    point = { xyz, uvw: toViewer(xyz), aim, label: c.label || "", nearest: near ? near.id : null, source: "LLM candidate " + (c.id || "") };
    changed();                                                    // ... so the new point is set after it
  }

  // ---------------------------------------------------------------- cards
  function kpiChips(k) {
    if (!k) return "";
    const one = (o, label) => {
      if (!o || o.value_pct == null) return "";
      const judged = o.target != null && o.pass != null;
      return `<span class="${judged ? (o.pass ? "ok" : "bad") : ""}">${esc(label)} ${fmt(o.value_pct)}%${judged ? (o.pass ? " ✓" : " ✕") : ""}</span>`;
    };
    return one(k.hrr_vs_baseline, "HRR vs baseline") + one(k.crew_co2, "crew CO₂") + one(k.crew_min_o2, "crew O₂ min");
  }
  function renderCards(t, cards) {
    style();
    let box = t.querySelector(".ga-cards");
    if (!box) { box = document.createElement("div"); box.className = "ga-cards"; t.insertBefore(box, t.querySelector(".mqa-src")); }
    box.innerHTML = `<div class="ga-ch">proposed runs · apply one, then press Run</div>`;
    (cards || []).forEach((c) => {
      const d = document.createElement("div");
      d.className = "ga-card" + (c.accepted ? "" : " refused");
      const flags = !c.accepted ? `<span class="bad">✕ refused: ${esc(c.reason)}</span>`
        : `<span class="${c.card_library === "exists" ? "ok" : "new"}">${c.card_library === "exists" ? "✓ in the Goal A library · " + esc(c.library && c.library.run) : "new run · dummy FDS here"}</span>`
          + (c.agent_kg_per_min != null ? `<span>${fmt(c.agent_kg_per_min)} kg/min of agent</span>` : "");
      d.innerHTML = `<div class="ga-cn"><b>${esc(c.name)}</b><span>${esc(c.describe || "")}</span></div>
        <div class="ga-cw">${esc(c.why || "")}</div><div class="ga-cf">${flags}</div>${c.kpi ? `<div class="ga-cf">${kpiChips(c.kpi)}</div>` : ""}
        <button type="button" class="ga-apply"${c.accepted ? "" : " disabled"}>Apply in 3D</button>`;
      d.querySelector(".ga-apply").onclick = () => { apply(c); document.querySelectorAll(".ga-card.on").forEach((x) => x.classList.remove("on")); d.classList.add("on"); };
      box.appendChild(d);
    });
  }

  // a card -> the page's devices (SimState) and, when no sim preset is at its point, a free nozzle point for the viewer
  function apply(c) {
    const a = c.apply || {}, cur = SimState.get().devices;
    // a.hatch is the core-module hatch; the page's dm_hatch (Soyuz descent module) is left as it is
    const devices = { fan_on: a.fan !== false, hrr_kw: cur.hrr_kw, burn_s: cur.burn_s, dm_hatch: cur.dm_hatch, ext: null,
      core_hatch: a.hatch === "closed" ? "closed" : undefined };
    let pt = null;
    if (c.nozzle_xyz && (a.spot || a.nozzle)) {
      const xyz = c.nozzle_xyz, aim = c.nozzle_aim || "auto", near = nearestPreset(xyz, aim);
      const same = near && near.d <= MATCH_M && near.sameAim;
      devices.ext = { position: near ? near.id : "P1", agent: a.agent || "CO2", flow_l_s: a.flow || 20, start_s: a.start_s != null ? a.start_s : SimState.FIXED.discharge_start_s };
      if (!same) pt = { xyz, uvw: toViewer(xyz), aim, label: c.name, nearest: near ? near.id : null };
    }
    point = pt;
    if (applyFn) applyFn(c, devices, pt);
    changed();
  }

  // ---------------------------------------------------------------- the dummy FDS job
  function renderDummy(host, job, f) {
    style();
    const done = job.status === "done", pct = Math.round((done ? 1 : f || 0) * 100);
    const g = job.goalA || {};
    const hatchTxt = g.hatch === "closed" ? " · core hatch closed" : "";
    const where = g.point ? `nozzle at (${g.point.xyz.map((v) => (+v).toFixed(2)).join(", ")}) m, aim ${esc(g.point.aim)}` : esc(job.devices && job.devices.ext ? job.devices.ext.position : "no extinguisher");
    host.innerHTML = `<div class="ga-dummy">
      <span class="ga-tag">dummy FDS run · no solver was started</span>
      <h3>${esc(job.name)}</h3>
      <p>${where}${g.describe ? " · " + esc(g.describe) : ""}${hatchTxt}</p>
      <div class="ga-bar"><i style="width:${pct}%"></i></div>
      <p>${done ? "Done (placeholder). This setting is not in the run library, and real FDS runs are switched off on this page for now, so there are no fields or charts to show."
        : job.status === "queued" ? "Queued" : "Solving " + pct + "% (simulated progress)"}</p>
      ${done && g.kpi ? `<div class="ga-cf">${kpiChips(g.kpi)}</div><p class="ga-tag">values from the card the agent proposed (its nearest library run), not from this run</p>` : ""}
    </div>`;
  }

  window.MirGoalA = {
    extraBody, renderCards, renderDummy, toViewer, nearestPreset, place, usePoint,
    onApply: (fn) => { applyFn = fn; },
    point: () => point,
    hatch,
    clearPoint: () => { if (point) { point = null; changed(); } },
    on: (fn) => { subs.push(fn); return () => { const i = subs.indexOf(fn); if (i >= 0) subs.splice(i, 1); }; },
  };
})();
