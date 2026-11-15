// Goal A (suppression) on the sim Main page (/mir/main): the agent's proposed runs as cards in the chat, "Apply in 3D",
// and a dummy FDS job for a setting the run library does not hold. Classic script; load after sim_state.js and before
// sim_shell.js / mir_main.js. The server side is the same as on /mir: /api/ask with {goal}, cards from rag/goal_a.py.
//
//   MirGoalA.extraBody()            {goal: {goal: "A", setup, history}} for every chat question: setup = {nozzle: {xyz, aim},
//                                   agent, flow, start_s, fan, hatch, mode}, history = the last <= 12 chat turns
//   MirGoalA.renderCards(t, cards)  the cards of one answer, appended to the chat turn element t
//   MirGoalA.onApply(fn)            fn(card, devices, point) when a card is applied (mir_main.js sets the state and run name)
//   MirGoalA.point()                the applied card's nozzle point {xyz, uvw, aim, label, key}, null until a card is applied
//   MirGoalA.nozzle(devices, hint)  the nozzle {xyz, aim} of a setting (the card point, else the run library's point), or null
//   MirGoalA.findRun(devices, hint) the library run that matches a setting by coordinates (<= 0.35 m, same aim, every other
//                                   input equal), or null
//   MirGoalA.pointText(pt)          "(x, y, z) m · aim"      MirGoalA.paramText(devices, hint)  SimJobs.paramText with the point for the id
//   MirGoalA.lastPoint()            the card point, also while the extinguisher is off (the setup bar offers it again)
//   MirGoalA.sync(ext)              forget the card point when ext names another nozzle
//   MirGoalA.clearPoint()           drop the card point
//   MirGoalA.on(fn)                 fn() after the point changes (a card applied, clearPoint, sync); returns the unsubscribe
//   MirGoalA.hatch()                the core-module hatch, "open" | "closed": SimState devices.core_hatch (the Devices
//                                   panel's Core hatch row sets it, and so does an applied card). Not dm_hatch, the Soyuz descent-module hatch.
//   MirGoalA.toViewer(xyz)          FDS metres -> the v4.1 viewer's {u, v, w} (metres from the candle face centre)
//   MirGoalA.renderDummy(host, job, f)  the dummy FDS job: progress while it "solves", a placeholder result when done
//
// There are no nozzle presets: the nozzle is a free point (xyz + aim) set by a card (card.nozzle_xyz / nozzle_aim). SimState's
// ext.position is only a hidden key: the library position id within 0.35 m of the point, else "pt". It is never shown.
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
  let point = null, applyFn = null, mode = null;
  const KEY = "pt";   // ext.position of a free point that no library position is near
  const subs = [];
  const changed = () => subs.slice().forEach((fn) => { try { fn(); } catch (e) { console.error(e); } });
  // the core-module hatch is the Devices panel's value (SimState devices.core_hatch); a card sets it there too
  const hatch = () => (SimState.get().devices.core_hatch === "closed" ? "closed" : "open");

  const r2 = (v) => (+v).toFixed(2);
  const pointText = (pt) => (pt && Array.isArray(pt.xyz) ? `(${pt.xyz.map(r2).join(", ")}) m · ${pt.aim || "auto"}` : "nozzle point");
  // the nozzle of a setting: a hint (a job's saved point), the applied card's point, else the library position the hidden key names
  function nozzleOf(ext, hint) {
    if (!ext) return null;
    if (hint && Array.isArray(hint.xyz)) return { xyz: hint.xyz, aim: hint.aim || "auto" };
    if (point && point.key === ext.position) return { xyz: point.xyz, aim: point.aim };
    const p = simPresets().find((q) => q.id === ext.position);
    return p ? { xyz: p.xyz, aim: p.aim || "auto" } : null;
  }
  // SimJobs.paramText starts with the hidden key; show the point instead
  function paramText(d, hint) {
    return window.SimJobs ? SimJobs.paramText(d, hint) : "";
  }

  // ---- library matching by coordinates
  const runNozzle = (r) => {
    const e = (r.params || {}).ext;
    if (!e) return null;
    const p = (((window.SimLibrary && SimLibrary.index) || {}).positions || {})[e.position] || {};
    const xyz = Array.isArray(e.xyz) ? e.xyz : (p.xyz_m || p.xyz), aim = e.aim || p.aim || p.dir || "auto";
    return Array.isArray(xyz) ? { xyz, aim } : null;
  };
  function findRun(devices, hint) {
    const idx = window.SimLibrary && SimLibrary.index;
    if (!idx || !devices) return null;
    if (devices.core_hatch === "closed") return null;   // the library runs have the core hatch open (Devices: core_hatch)
    const F = SimState.FIXED, want = SimState.devicesOf(Object.assign({}, devices, { ext: null }));
    const x = devices.ext, nz = x ? nozzleOf(x, hint) : null;
    if (x && !nz) return null;
    const wx = x ? SimState.extAt("x", x) : null;
    return (idx.runs || []).find((r) => {
      const p = r.params || {};
      if (r.status !== "done" || p.atmosphere !== F.atmosphere) return false;
      if (JSON.stringify(SimState.devicesOf(Object.assign({}, p, { ext: null }))) !== JSON.stringify(want)) return false;
      if (!x) return !p.ext;
      const rn = p.ext && runNozzle(r);
      if (!rn || dist(rn.xyz, nz.xyz) > MATCH_M || (rn.aim || "auto") !== (nz.aim || "auto")) return false;
      const re = SimState.extAt("x", p.ext);
      return re.agent === wx.agent && re.flow_l_s === wx.flow_l_s && re.start_s === wx.start_s;
    }) || null;
  }

  // the last chat turns, kept by MirQA in sessionStorage ([{q, text}]); the question being asked is not among them yet
  function history() {
    let saved = [];
    try { saved = JSON.parse(sessionStorage.getItem("mir-qa-thread") || "[]"); } catch (e) { saved = []; }
    const out = [];
    (Array.isArray(saved) ? saved : []).forEach((t) => {
      if (!t) return;
      if (t.q) out.push({ role: "user", text: String(t.q) });
      if (t.text) out.push({ role: "assistant", text: String(t.text) });
    });
    return out.slice(-12);
  }
  // the page's devices as the Goal A page setup the server reads (rag/goal_a.run_setup): the nozzle as a point
  function goalSetup() {
    const d = SimState.get().devices, x = d.ext, nz = nozzleOf(x);
    return { nozzle: nz ? { xyz: nz.xyz, aim: nz.aim || "auto" } : null, agent: x ? x.agent : null, flow: x ? x.flow_l_s : null,
      start_s: x ? x.start_s : null, fan: d.fan_on !== false, hatch: hatch(),
      mode: x && nz ? (mode && mode !== "none" ? mode : "discharge") : "none" };
  }
  const extraBody = () => ({ goal: { goal: "A", setup: goalSetup(), history: history() } });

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
        : `<span class="${c.card_library === "exists" ? "ok" : "new"}">${c.card_library === "exists" ? "✓ in the run library" : "new run · dummy FDS here"}</span>`
          + (c.agent_kg_per_min != null ? `<span>${fmt(c.agent_kg_per_min)} kg/min of agent</span>` : "")
          + (c.agent_info ? (c.agent_info.psi_backed ? `<span class="ok">PSI-backed agent</span>` : `<span class="bad">no PSI data for this agent</span>`)
            + (c.agent_info.crew_toxic ? `<span class="bad">crew-toxic</span>` : "") : "");
      d.innerHTML = `<div class="ga-cn"><b>${esc(c.name)}</b><span>${esc(c.describe || "")}</span></div>
        <div class="ga-cw">${esc(c.why || "")}</div><div class="ga-cf">${flags}</div>${c.kpi ? `<div class="ga-cf">${kpiChips(c.kpi)}</div>` : ""}
        <button type="button" class="ga-apply"${c.accepted ? "" : " disabled"}>Apply in 3D</button>`;
      d.querySelector(".ga-apply").onclick = () => { apply(c); document.querySelectorAll(".ga-card.on").forEach((x) => x.classList.remove("on")); d.classList.add("on"); };
      box.appendChild(d);
    });
  }

  // a card -> the page's devices (SimState) and its nozzle point (card.nozzle_xyz / nozzle_aim) for the viewer
  function apply(c) {
    const a = c.apply || {}, cur = SimState.get().devices;
    // a.hatch is the core-module hatch; the page's dm_hatch (Soyuz descent module) is left as it is
    const devices = { fan_on: a.fan !== false, hrr_kw: cur.hrr_kw, burn_s: cur.burn_s, dm_hatch: cur.dm_hatch, ext: null,
      core_hatch: a.hatch === "closed" ? "closed" : undefined };
    mode = a.mode || null;
    const nz = a.nozzle || {}, xyz = Array.isArray(c.nozzle_xyz) ? c.nozzle_xyz : nz.xyz;
    let pt = null;
    if (Array.isArray(xyz) && xyz.length === 3 && a.mode !== "none") {
      const aim = c.nozzle_aim || nz.aim || "auto", near = nearestPreset(xyz, aim);
      const key = near && near.d <= MATCH_M && near.sameAim ? near.id : KEY;
      devices.ext = { position: key, agent: a.agent || "CO2", flow_l_s: a.flow || 20, start_s: a.start_s != null ? a.start_s : SimState.FIXED.discharge_start_s };
      pt = { xyz, uvw: toViewer(xyz), aim, label: c.name, key };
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
    const where = g.point ? "nozzle at " + esc(pointText(g.point)) : job.devices && job.devices.ext ? "nozzle point not recorded" : "no extinguisher";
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
    extraBody, renderCards, renderDummy, toViewer, nearestPreset, nozzle: nozzleOf, findRun, pointText, paramText,
    lastPoint: () => point,
    sync: (ext) => { if (ext && point && ext.position !== point.key) { point = null; changed(); } },
    onApply: (fn) => { applyFn = fn; },
    point: () => point,
    hatch,
    clearPoint: () => { if (point) { point = null; changed(); } },
    on: (fn) => { subs.push(fn); return () => { const i = subs.indexOf(fn); if (i >= 0) subs.splice(i, 1); }; },
  };
})();
