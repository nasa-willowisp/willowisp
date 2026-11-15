// Goal A (suppression) on the sim Main page (/mir/main): the agent's proposed runs as cards in the chat, "Apply in 3D",
// and a dummy FDS job for a setting the run library does not hold. Classic script; load after sim_state.js and before
// sim_shell.js / mir_main.js. The server side is the same as on /mir: /api/ask with {goal}, cards from rag/goal_a.py.
//
//   MirGoalA.extraBody()            {goal: {goal: "A", setup, history}} for every chat question: setup = {nozzle: {xyz, aim},
//                                   agent, flow, start_s, fan, hatch, mode}, history = the last <= 12 chat turns
//   MirGoalA.renderCards(t, cards)  the cards of one answer, appended to the chat turn element t
//   MirGoalA.onApply(fn)            fn(card, devices, point) when a card is applied (mir_main.js sets the state and run name)
//   MirGoalA.onRun(fn) / onModify(fn)  a card's ▶ Run (applied, then run at once) / Modify run (applied; edit in Setup, then Run)
//   MirGoalA.onCards(fn)            fn([{id: "C1", u, v, w, aim, label}]) when an answer's cards are drawn: every accepted card's
//                                   nozzle, for the 3D view; MirGoalA.applyId(id) applies one (a marker clicked in 3D)
//   MirGoalA.point()                the applied card's nozzle point {xyz, uvw, aim, label, key}, null until a card is applied
//   MirGoalA.nozzle(devices, hint)  the nozzle {xyz, aim} of a setting (the card point, else the run library's point), or null
//   MirGoalA.findRun(devices, hint) the library run that matches a setting by coordinates (<= 0.35 m, same aim, every other
//                                   input equal), or null
//   MirGoalA.pointText(pt)          "(x, y, z) m · aim"      MirGoalA.paramText(devices, hint)  SimJobs.paramText with the point for the id
//   MirGoalA.applyPoint(xyz, aim, o)  a hand-placed nozzle point (the setup panel's "Place in 3D"), applied through the same
//                                   path as a card's "Apply in 3D"; o = {label, ext: {agent, flow_l_s, start_s} to keep}
//   MirGoalA.lastPoint()            the card point, also while the extinguisher is off (the setup bar offers it again)
//   MirGoalA.sync(ext)              forget the card point when ext names another nozzle
//   MirGoalA.clearPoint()           drop the card point
//   MirGoalA.on(fn)                 fn() after the point changes (a card applied, clearPoint, sync); returns the unsubscribe
//   MirGoalA.hatch()                the core-module hatch, "open" | "closed": SimState devices.core_hatch (the Setup
//                                   panel's Core hatch row sets it, and so does an applied card). Not dm_hatch, the Soyuz descent-module hatch.
//   MirGoalA.toViewer(xyz)          FDS metres -> the v4.1 viewer's {u, v, w} (metres from the candle face centre)
//   MirGoalA.renderDummy(host, job, f)  the dummy FDS job: progress while it "solves", a placeholder result when done
//
// There are no nozzle presets: the nozzle is a free point (xyz + aim) set by a card (card.nozzle_xyz / nozzle_aim). SimState's
// ext.position is only a hidden key: the library position id within 0.35 m of the point, else "pt". It is never shown.
(function () {
  "use strict";
  // Moon: no agent cards in this pass (sim_case.js hide.agentCards): MirGoalA stays undefined, so Main takes its plain paths
  if (window.SimCase && window.SimCase.isMoon && window.SimCase.hide.agentCards) return;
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
.ga-apply{justify-self:start;border:1px solid var(--accent-line);background:transparent;color:var(--accent);border-radius:6px;padding:4px 12px;font:600 12px var(--sans);cursor:pointer}
.ga-apply:hover:not(:disabled){border-color:var(--accent)}
.ga-apply:disabled{opacity:.4;cursor:default}
.ga-acts{display:flex;gap:6px;flex-wrap:wrap}
.ga-run,.gc-run{border:1px solid var(--accent);background:var(--accent);color:#0b0c10;border-radius:6px;padding:4px 12px;font:700 12px var(--sans);cursor:pointer}
.ga-run:hover:not(:disabled),.gc-run:hover:not(:disabled){background:color-mix(in srgb,var(--accent) 86%,#fff)}
.ga-run:disabled{opacity:.4;cursor:default}
.gc-acts{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.ga-dummy{padding:18px;display:grid;gap:10px;max-width:640px}
.ga-dummy h3{margin:0;font-size:15px}.ga-dummy p{margin:0;font-size:13px;color:var(--ink-2);line-height:1.5}
.ga-bar{height:6px;border-radius:3px;background:var(--line);overflow:hidden}.ga-bar i{display:block;height:100%;background:var(--accent)}
.ga-tag{font:11px var(--mono);color:var(--muted)}
.ga-dummy p.ga-warn{color:var(--warn)}
.gc-top{margin:2px 0 12px;display:grid;gap:8px}
.gc-h{display:flex;align-items:baseline;gap:8px;font:600 11px var(--mono);letter-spacing:.05em;text-transform:uppercase;color:var(--muted)}
.gc-h span{font-weight:500;text-transform:none;letter-spacing:0}
.gc-sw{margin:4px 0 2px;font-size:12px;color:var(--ink-2)}
.gc-sw b{color:var(--ink)}
.gc-sweep{margin-top:8px;width:100%;border:1px solid var(--accent-line);background:var(--accent-soft);color:var(--ink);border-radius:7px;padding:7px 10px;font:600 12.5px var(--sans);cursor:pointer}
.gc-sweep:hover{border-color:var(--accent)}
.gc-tag.ed{border-color:var(--warn);color:var(--warn)}
.gc-ed{color:var(--warn)}
.gc-tag{margin-left:auto;padding:0 6px;border:1px solid var(--line);border-radius:8px;font:500 10px var(--mono);color:var(--muted);white-space:nowrap}
.gc-wait{font:12px var(--mono);color:var(--muted);padding:6px 0}
.gc-row{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:8px}
.gc-c{position:relative;border:1px solid var(--line-2);border-radius:10px;padding:10px 11px 10px 14px;background:var(--panel);display:grid;gap:6px;overflow:hidden;transition:border-color .15s,box-shadow .15s}
.gc-c::before{content:"";position:absolute;left:0;top:0;bottom:0;width:4px;background:var(--gc)}
.gc-c:hover{border-color:var(--gc)}
.gc-c{cursor:pointer}.gc-c:focus-visible{outline:2px solid var(--gc);outline-offset:2px}
.gc-c.on{border-color:var(--gc);box-shadow:0 0 0 1px var(--gc)}
.gc-n{display:flex;gap:7px;align-items:center}
.gc-id{flex:none;min-width:24px;height:20px;padding:0 6px;border-radius:999px;background:var(--gc);color:var(--paper);font:700 11px/20px var(--mono);text-align:center}
.gc-n b{font-size:13px;line-height:1.3}
.gc-w{font-size:12px;line-height:1.45;color:var(--ink-2)}
.gc-f{display:flex;gap:4px;flex-wrap:wrap;font:11px var(--mono)}
.gc-f span{border:1px solid var(--line);border-radius:999px;padding:0 7px;line-height:18px;color:var(--ink-2)}
.gc-f .ok{border-color:var(--ok);color:var(--ok)}.gc-f .new{border-color:var(--accent-line);color:var(--accent)}.gc-f .mv{color:var(--muted)}
.gc-go{justify-self:stretch;border:1px solid var(--gc);background:transparent;color:var(--ink);border-radius:7px;padding:5px 10px;font:600 12px var(--sans);cursor:pointer}
.gc-go:hover,.gc-c.on .gc-go{background:color-mix(in srgb,var(--gc) 16%,transparent);color:var(--ink)}
.gc-note{font:11px var(--mono);color:var(--faint)}
.fx-box{border:1px solid var(--line-2);border-radius:10px;padding:10px 12px;background:var(--panel);min-width:0;overflow:hidden}
.fx-h{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap;margin-bottom:6px}.fx-h b{font-size:13px}.fx-h span{font:11px var(--mono);color:var(--muted)}
.fx-plot{min-height:200px}
.fx-dag .path{font-size:12.5px}
dialog.rp{width:min(760px,94vw);height:min(620px,90vh);padding:0;border:1px solid var(--line-2);border-radius:12px;background:var(--panel);color:var(--ink);flex-direction:column;overflow:hidden}
dialog.rp[open]{display:flex;animation:rp-in .18s ease-out}
dialog.rp::backdrop{background:rgba(0,0,0,.6)}
@keyframes rp-in{from{opacity:0;transform:translateY(8px) scale(.98)}to{opacity:1;transform:none}}
.rp-h{display:flex;align-items:baseline;gap:10px;padding:10px 14px;border-bottom:1px solid var(--line)}.rp-h b{font-size:14px}
.rp-sub{font:12px var(--mono);color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1}
.rp-x{background:none;border:0;color:var(--muted);font-size:20px;cursor:pointer;line-height:1}.rp-x:hover{color:var(--ink)}
.rp-body{flex:1;min-height:0;position:relative}.rp-f{width:100%;height:100%;border:0;display:block;background:var(--panel)}
.rp-miss{padding:40px;text-align:center;color:var(--muted)}
.rp-foot{display:flex;gap:10px;align-items:center;padding:8px 14px;border-top:1px solid var(--line);flex-wrap:wrap}
.rp-tests{display:flex;gap:4px;flex-wrap:wrap;align-items:center;flex:1;font:11px var(--mono);color:var(--muted)}
.rp-tests button{border:1px solid var(--line-2);background:transparent;color:var(--ink-2);border-radius:999px;padding:1px 8px;font:11px var(--mono);cursor:pointer}
.rp-tests button.on{border-color:var(--accent);color:var(--accent)}
.rp-lab{border:1px solid var(--accent-line);background:var(--accent-soft);color:var(--ink);border-radius:7px;padding:5px 11px;font:600 12px var(--sans);cursor:pointer}`;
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
  let point = null, applyFn = null, runFn = null, modifyFn = null, sweepFn = null, mode = null, cardsFn = null, clearFn = null, shown = [], activeId = null;
  const KEY = "pt";   // ext.position of a free point that no library position is near
  const subs = [];
  const changed = () => subs.slice().forEach((fn) => { try { fn(); } catch (e) { console.error(e); } });
  // the core-module hatch is the Setup panel's value (SimState devices.core_hatch); a card sets it there too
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
    if (devices.core_hatch === "closed") return null;   // the library runs have the core hatch open (Setup: core_hatch)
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
    try { saved = JSON.parse(sessionStorage.getItem(window.SimCase ? window.SimCase.key("mir-qa-thread") : "mir-qa-thread") || "[]"); } catch (e) { saved = []; }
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
    box.innerHTML = `<div class="ga-ch">proposed runs · ▶ Run starts one now · Modify run puts it in Setup to change first</div>`;
    const list = [];
    (cards || []).forEach((c, n) => {
      const d = document.createElement("div"), id = "C" + (n + 1);
      d.className = "ga-card" + (c.accepted ? "" : " refused");
      d.dataset.cand = id;
      const flags = !c.accepted ? `<span class="bad">✕ refused: ${esc(c.reason)}</span>`
        : `<span class="${c.card_library === "exists" ? "ok" : "new"}">${c.card_library === "exists" ? "✓ in the run library" : "new run · dummy FDS here"}</span>`
          + (c.agent_kg_per_min != null ? `<span>${fmt(c.agent_kg_per_min)} kg/min of agent</span>` : "")
          + (c.agent_info ? (c.agent_info.psi_backed ? `<span class="ok">PSI-backed agent</span>` : `<span class="bad">no PSI data for this agent</span>`)
            + (c.agent_info.crew_toxic ? `<span class="bad">crew-toxic</span>` : "") : "");
      d.innerHTML = `<div class="ga-cn"><b>${id} · ${esc(c.name)}</b><span>${esc(c.describe || "")}</span></div>
        <div class="ga-cw">${esc(c.why || "")}</div><div class="ga-cf">${flags}</div>${c.kpi ? `<div class="ga-cf">${kpiChips(c.kpi)}</div>` : ""}
        <div class="ga-acts"><button type="button" class="ga-run"${c.accepted ? "" : " disabled"}>&#9654; Run</button><button type="button" class="ga-apply"${c.accepted ? "" : " disabled"}>Modify run</button></div>`;
      d.querySelector(".ga-run").onclick = () => runId(id);
      d.querySelector(".ga-apply").onclick = () => modifyId(id);
      box.appendChild(d);
      if (c.accepted && Array.isArray(c.nozzle_xyz) && c.nozzle_xyz.length === 3) list.push({ id, card: c, el: d });
    });
    shown = list; activeId = null;   // the latest answer's candidates are the ones in the 3D view
    if (cardsFn) cardsFn(candidates());
  }
  // the candidates for the 3D view: [{id, u, v, w, aim, label}] (viewer coordinates, metres from the candle face)
  const candidates = () => shown.map((x) => Object.assign({ id: x.id, aim: x.card.nozzle_aim || "auto", label: x.card.name }, toViewer(x.card.nozzle_xyz)));
  // apply the candidate with this id (a card's button or a marker clicked in the 3D view)
  // a second press on the placed candidate takes it out again: no nozzle in the setup or the 3D view
  function applyId(id) {
    const x = shown.find((y) => y.id === id);
    if (!x) return;
    document.querySelectorAll(".ga-card.on, .gc-c.on").forEach((e) => e.classList.remove("on"));
    document.querySelectorAll(".gc-go").forEach((b) => { b.textContent = "Modify run"; });
    if (editId !== id) editId = null;   // another card goes into the setup: the one being modified lets go of it
    if (activeId === id) {
      activeId = null; point = null; editId = null; changed();
      const d = SimState.get().devices;
      SimState.set({ devices: Object.assign({}, d, { ext: null }) });
      if (clearFn) clearFn();
      return;
    }
    x.el.classList.add("on");
    const b = x.el.querySelector(".gc-go"); if (b) b.textContent = "In Setup ✓";
    x.el.scrollIntoView({ block: "nearest", behavior: "smooth" });
    activeId = id;
    apply(x.card);
  }

  // the card's two actions: ▶ Run (put it in the setup and start the run at once: mir_main.js onRun) and Modify run (put it in
  // the setup, then the user changes the Setup panel and presses its Run). Neither takes a placed card out again.
  // A card being modified (editId) whose Setup now differs: Modify run ("Save edits ↻") saves the Setup into the card,
  // and ▶ Run saves it and runs the edited setup; neither puts the agent's original values back.
  function keepEdits(id) {
    const x = shown.find((y) => y.id === id);
    if (!x || editId !== id || !setupDiffers(x)) return false;
    saveEdits(x);
    document.querySelectorAll(".ga-card.on, .gc-c.on").forEach((e) => e.classList.remove("on"));
    x.el.classList.add("on");
    activeId = id;
    paintCand(x);
    return true;
  }
  function modifyId(id) {
    if (keepEdits(id)) return;
    if (activeId !== id) applyId(id);
    if (activeId === id) {
      editId = id;
      const x = shown.find((y) => y.id === id); if (x) paintCand(x);
      if (modifyFn) modifyFn(id);
    }
  }
  function runId(id) {
    if (keepEdits(id)) { if (runFn) runFn(id); return; }
    if (activeId !== id) applyId(id);
    if (activeId === id && runFn) runFn(id);
  }

  // a card -> the page's devices (SimState) and its nozzle point (card.nozzle_xyz / nozzle_aim) for the viewer
  // a card -> {devices, pt}: the page's devices with the card's extinguisher, and its nozzle point (null: no nozzle)
  function setupOf(c) {
    const a = c.apply || {}, cur = SimState.get().devices;
    // a.hatch is the core-module hatch; the page's dm_hatch (Soyuz descent module) is left as it is
    const devices = { fan_on: a.fan !== false, hrr_kw: cur.hrr_kw, burn_s: cur.burn_s, dm_hatch: cur.dm_hatch, ext: null,
      core_hatch: a.hatch === "closed" ? "closed" : undefined };
    const nz = a.nozzle || {}, xyz = Array.isArray(c.nozzle_xyz) ? c.nozzle_xyz : nz.xyz;
    let pt = null;
    if (Array.isArray(xyz) && xyz.length === 3 && a.mode !== "none") {
      const aim = c.nozzle_aim || nz.aim || "auto", near = nearestPreset(xyz, aim);
      const key = near && near.d <= MATCH_M && near.sameAim ? near.id : KEY;
      devices.ext = { position: key, agent: a.agent || "CO2", flow_l_s: a.flow || 20, start_s: a.start_s != null ? a.start_s : SimState.FIXED.discharge_start_s };
      pt = { xyz, uvw: toViewer(xyz), aim, label: c.name, key };
    }
    return { devices, pt };
  }
  function apply(c) {
    mode = (c.apply || {}).mode || null;
    const { devices, pt } = setupOf(c);
    point = pt;
    if (applyFn) applyFn(c, devices, pt);
    changed();
  }

  // a point placed by hand in the 3D view (sim_config.js "Place in 3D", checked by POST /api/mir/check_nozzle): a card-like
  // object through apply(), so it becomes the point (lastPoint), the setup's ext, the 3D marker and what findRun matches.
  // The extinguisher's agent / flow / start are kept (o.ext); without one, CO2, 20 L/s, 30 s.
  function applyPoint(xyz, aim, o) {
    o = o || {};
    if (!Array.isArray(xyz) || xyz.length !== 3 || !xyz.every((v) => typeof v === "number" && isFinite(v))) return null;
    const d = SimState.get().devices, x = o.ext || d.ext || {};
    document.querySelectorAll(".ga-card.on, .gc-c.on").forEach((e) => e.classList.remove("on"));
    document.querySelectorAll(".gc-go").forEach((b) => { b.textContent = "Modify run"; });
    activeId = null;   // no agent card is the placed one any more
    apply({ name: o.label || "", manual: true, nozzle_xyz: xyz.map((v) => +v), nozzle_aim: aim || "auto", describe: "placed by hand in 3D", kpi: null,
      apply: { fan: d.fan_on !== false, hatch: hatch(), agent: x.agent || "CO2", flow: x.flow_l_s || 20,
        start_s: typeof x.start_s === "number" ? x.start_s : 30, nozzle: true } });
    return point;
  }

  // ---------------------------------------------------------------- the second pass: the answer's candidates as its first row
  // POST /api/sim/candidates (rag/sim_candidates.py) reads the finished answer: is it a candidate question, which candidates
  // (placed on the v4.1 grid), and the answer reformatted. The row goes right under the question; each card puts its
  // candidate in the geometry through the same apply as "Apply in 3D", so Run simulates it.
  const PAL = ["--o2", "--ok", "--fire", "--accent", "--agent", "--warn"];
  const SWEEP_LABEL = { agent: "agent", flow_l_s: "flow", position: "nozzle position" };
  const ARROW = { "+x": "→ aft", "-x": "← fwd", "+y": "↑ +y", "-y": "↓ −y", "+z": "⤒ up", "-z": "⤓ down" };
  const m1 = (v) => (Math.abs(v) < 0.05 ? "0" : (+v).toFixed(1)).replace("-", "−");
  function topBox(t) {
    let box = t.querySelector(".gc-top");
    if (!box) { style(); box = document.createElement("div"); box.className = "gc-top"; const q = t.querySelector(".mqa-q"); q.after(box); }
    return box;
  }
  function asCard(c) {   // a candidate in the shape apply() takes (a Goal A card)
    const d = SimState.get().devices;
    return { name: c.name, nozzle_xyz: c.xyz, nozzle_aim: c.aim, describe: "", kpi: null,
      apply: { fan: d.fan_on !== false, hatch: hatch(), agent: c.agent, flow: c.flow_l_s, start_s: SimState.FIXED.discharge_start_s, nozzle: true } };
  }
  function drawTop(t, data) { drawCands(topBox(t), data, t); }
  // one candidate card's content (drawn again when the Setup panel's edits are saved back into it)
  function paintCand(x) {
    const c = x.cand, on = activeId === x.id;
    x.el.innerHTML = `<div class="gc-n"><span class="gc-id">${esc(c.id)}</span><b>${esc(c.name)}</b>${c.edited ? '<span class="gc-tag ed">edited</span>' : ""}${x.tag ? `<span class="gc-tag">${esc(x.tag)}</span>` : ""}</div>
        <div class="gc-f"><span>${esc(AG[c.agent] || c.agent)} ${esc(String(c.flow_l_s))} L/s</span><span>${esc(ARROW[c.aim] || c.aim)}</span></div>
        <div class="gc-f"><span class="mv" title="metres from the candle face: u aft, v along the jet, w up">u ${m1(c.u)} · v ${m1(c.v)} · w ${m1(c.w)} m</span>${c.mount_label && !c.edited ? `<span class="mv">${esc(c.mount_label)}</span>` : ""}${c.moved_m && !c.edited ? `<span class="mv">moved ${c.moved_m} m onto a surface</span>` : ""}</div>
        ${c.why ? `<div class="gc-w">${esc(c.why)}</div>` : ""}${c.edited ? `<div class="gc-w gc-ed">${esc(c.edited)}</div>` : ""}
        <div class="gc-acts"><button type="button" class="gc-run">&#9654; Run</button><button type="button" class="gc-go">${editId === x.id && setupDiffers(x) ? "Save edits ↻" : on ? "In Setup ✓" : "Modify run"}</button></div>`;
    x.el.querySelector(".gc-run").onclick = () => runId(x.id);
    x.el.querySelector(".gc-go").onclick = () => modifyId(x.id);
  }
  // the Setup panel's current extinguisher as a candidate's values {agent, flow_l_s, xyz, aim}, or null (no nozzle)
  function setupNow() {
    const d = SimState.get().devices, e = d && d.ext;
    if (!e) return null;
    const nz = nozzleOf(e, null);
    return nz ? { agent: e.agent, flow_l_s: e.flow_l_s, xyz: nz.xyz.map((v) => +v), aim: nz.aim || "auto" } : null;
  }
  function setupDiffers(x) {
    const s = setupNow(), c = x.cand;
    if (!s) return false;
    return s.agent !== c.agent || +s.flow_l_s !== +c.flow_l_s || s.aim !== c.aim || dist(s.xyz, c.xyz) > 0.01;
  }
  // Save edits: the Setup panel's agent, flow and nozzle point become the candidate's (the card, its 3D marker, its runs)
  function saveEdits(x) {
    const s = setupNow(), c = x.cand;
    if (!s) return;
    const was = `${AG[c.agent] || c.agent} ${c.flow_l_s} L/s at (${m1(c.u)}, ${m1(c.v)}, ${m1(c.w)}) ${c.aim}`;
    // a sweep card's name ends with the value it varies ("… · N2", "… · 6 L/s"): follow the edit
    c.name = c.name.replace(new RegExp(` · ${c.agent}$`), ` · ${s.agent}`).replace(new RegExp(` · ${c.flow_l_s} L/s$`), ` · ${s.flow_l_s} L/s`);
    Object.assign(c, { agent: s.agent, flow_l_s: s.flow_l_s, xyz: s.xyz, aim: s.aim }, toViewer(s.xyz));
    if (!c.edited) c.edited = `Edited in Setup (the agent proposed ${was}).`;   // the first edit keeps what the agent proposed
    x.card = asCard(c);
    paintCand(x);
    if (cardsFn) cardsFn(candidates());
  }
  // while a card is the one being modified, its button says when the Setup panel differs from it
  let editId = null;
  if (window.SimState && SimState.on) SimState.on(() => { const x = editId && shown.find((y) => y.id === editId); if (x) paintCand(x); });
  function drawCands(box, data, t) {
    if (!data || !data.candidate_question || !(data.candidates || []).length) { box.remove(); return; }
    style();
    // a one-variable sweep (rag/sim_pipeline.py one_variable): C1 is the reference, every other candidate changes only `vary`
    const sw = data.sweep && SWEEP_LABEL[data.sweep.vary] ? data.sweep : null;
    const swTxt = sw ? `<div class="gc-sw"><b>Sweep of ${esc(SWEEP_LABEL[sw.vary])}</b> · only the ${esc(SWEEP_LABEL[sw.vary])} changes; everything else is as in ${esc(data.candidates[0].id)} (the reference)${sw.next ? ` · ${esc(sw.next)}` : ""}</div>` : "";
    box.innerHTML = `<div class="gc-h">Candidates <span>${data.candidates.length} · click a card to place it in the geometry · ▶ Run starts one now · Modify run puts it in Setup to change first</span></div>${swTxt}<div class="gc-row"></div>`;
    const row = box.querySelector(".gc-row"), list = [];
    data.candidates.forEach((c, n) => {
      const el = document.createElement("div");
      el.className = "gc-c"; el.dataset.cand = c.id; el.style.setProperty("--gc", `var(${PAL[n % PAL.length]})`);
      const x = { id: c.id, cand: c, card: asCard(c), el, tag: sw ? (n === 0 ? "reference" : SWEEP_LABEL[sw.vary]) : "" };
      paintCand(x);
      // a click anywhere else on the card places it in the geometry (a second click on the placed card takes it out)
      el.tabIndex = 0; el.setAttribute("role", "button"); el.title = "Click to place this candidate in the geometry";
      el.addEventListener("click", (e) => { if (!e.target.closest("button")) applyId(c.id); });
      el.addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && e.target === el) { e.preventDefault(); applyId(c.id); } });
      row.appendChild(el);
      list.push(x);
    });
    // ▶ Run sweep: every candidate as one run of a sweep, through the Setup panel's sweep popup (mir_main.js onSweep)
    if (list.length > 1) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "gc-sweep";
      b.innerHTML = `&#9654; Run sweep (${list.length} runs)`;
      b.title = "Open the sweep popup with these candidates as its runs; pick, edit, then Run selected";
      b.onclick = () => {
        if (!sweepFn) return;
        const label = sw ? "Sweep of " + SWEEP_LABEL[sw.vary] : "Candidates";
        sweepFn({ rationale: label + ": " + list.map((y) => `${y.id} ${y.cand.name}`).join(" · "),
          rows: list.map((y) => { const s = setupOf(y.card); return { name: y.id + " " + y.cand.name, devices: s.devices,
            hint: s.pt ? { xyz: s.pt.xyz, aim: s.pt.aim } : null }; }) });
      };
      box.appendChild(b);
    }
    if (data.note) box.insertAdjacentHTML("beforeend", `<div class="gc-note">${esc(data.note)}</div>`);
    const old = t && t.querySelector(".ga-cards"); if (old) old.hidden = true;   // the row replaces the answer's own card list
    shown = list; activeId = null;
    if (cardsFn) cardsFn(candidates());
  }
  // the final response of the assistant (rag/sim_pipeline.py), its middle part: candidates, graph, DAG
  function drawFinal(host, f) {
    style();
    if (f.candidates && f.candidates.length) {
      const c = document.createElement("div"); c.className = "gc-top"; host.appendChild(c);
      drawCands(c, { candidate_question: true, candidates: f.candidates, sweep: f.sweep }, null);
    }
    if (f.graph) drawGraph(host, f.graph, f.candidates || []);
    if (f.path) drawDag(host, f.path);
  }

  const plotly = () => (window.Plotly ? Promise.resolve(window.Plotly) : Promise.reject(new Error("chart library did not load")));
  function figure(host, title, meta) {
    const box = document.createElement("div"); box.className = "fx-box";
    box.innerHTML = `<div class="fx-h"><b></b><span></span></div><div class="fx-plot"></div>`;
    box.querySelector("b").textContent = title; box.querySelector("span").textContent = meta || "";
    host.appendChild(box);
    return box.querySelector(".fx-plot");
  }
  // ---------------------------------------------------------------- the chat's charts
  // One renderer for every chart the assistant draws: tests at the same spot with the same outcome become one bubble
  // (sized by how many), a few clear colours, candidates as stars, and a click opens the test's Lab replay (/play).
  const tok = (n, d) => getComputedStyle(document.documentElement).getPropertyValue(n).trim() || d;
  const FLAM = { burning: ["kept burning", "--fire"], quenched_below: ["went out (lower flow)", "--o2"], extinguished: ["went out", "--o2"],
    blowoff: ["blown out", "--warn"], no_sustained_flame: ["no flame", "--muted"] };
  const OUTC = { burned: ["kept burning", "--fire"], out: ["went out", "--o2"], none: ["no flame", "--muted"], other: ["ending not recorded", "--faint"] };
  const PALETTE = ["--o2", "--fire", "--ok", "--warn", "--accent", "--muted"];
  // a chart spec -> {x, y titles, ylog, points [{x, y, cls, name, tip, lab}], classes [[cls, label, token]]}
  function unify(g) {
    if (g.type === "flammability_map") return { x: "Air speed past the flame, cm/s", y: "O₂, %",
      pts: (g.points || []).map((p) => ({ x: p.air_speed_cm_s, y: p.o2_pct, cls: p.state, name: `BASS-II ${p.test}`, tip: p.sample_label || "", lab: p.lab })),
      classes: Object.keys(FLAM).map((k) => [k, FLAM[k][0], FLAM[k][1]]) };
    if (g.type === "evidence_map") return { x: "O₂ around the flame, %", y: "Pressure, kPa", ylog: true,
      pts: (g.points || []).filter((p) => p.p > 0).map((p) => ({ x: p.o2, y: p.p, cls: p.out, name: `${p.acronym} ${p.test}`, tip: [p.fuel, p.outcome].filter(Boolean).join(" · "), lab: p.lab })),
      classes: Object.keys(OUTC).map((k) => [k, OUTC[k][0], OUTC[k][1]]) };
    if (g.type === "conditions_map") {
      const ph = [...new Set((g.tests || []).map((t) => t.fuel_phase || "unknown"))];
      return { x: "O₂, %", y: "Pressure, kPa", ylog: true,
        pts: (g.tests || []).filter((t) => t.o2_pct != null && t.pressure_kpa > 0).map((t) => ({ x: t.o2_pct, y: t.pressure_kpa, cls: t.fuel_phase || "unknown", name: `${t.acronym} ${t.test_id}`, tip: [t.fuel, t.outcome].filter(Boolean).join(" · "), lab: t.lab })),
        classes: ph.map((k, i) => [k, k + " fuel", PALETTE[i % PALETTE.length]]) };
    }
    if (g.type === "conditions_3d" && g.axes && !g.axes.z) {
      const cs = [...new Set((g.points || []).map((p) => (p.c == null ? "—" : String(p.c))))].slice(0, 6);
      const ax = (a) => g.axes[a].title + (g.axes[a].unit ? ", " + g.axes[a].unit : "");
      return { x: ax("x"), y: ax("y"),
        pts: (g.points || []).map((p) => ({ x: p.x, y: p.y, cls: p.c == null ? "—" : String(p.c), name: `${g.acronym} ${p.id}`, tip: p.tip || "", lab: p.lab })),
        classes: cs.map((k, i) => [k, k, PALETTE[i % PALETTE.length]]) };
    }
    return null;
  }
  function bubbles(pts) {   // tests at the same rounded spot and outcome -> one bubble
    const m = new Map();
    for (const p of pts) {
      if (!isFinite(p.x) || !isFinite(p.y)) continue;
      const k = `${p.cls}|${+(+p.x).toPrecision(3)}|${+(+p.y).toPrecision(3)}`;
      if (!m.has(k)) m.set(k, { x: +p.x, y: +p.y, cls: p.cls, tests: [] });
      m.get(k).tests.push(p);
    }
    return [...m.values()];
  }
  function drawChart(el, g, cands, height) {
    const u = unify(g);
    if (!u || !window.Plotly) return false;
    const ink = tok("--ink-2", "#ccc"), grid = tok("--grid", "#222"), panel = tok("--panel", "#111");
    const bs = bubbles(u.pts), traces = [];
    for (const [cls, label, t] of u.classes) {
      const b = bs.filter((x) => x.cls === cls);
      if (!b.length) continue;
      const c = tok(t, "#888"), n = b.reduce((a, x) => a + x.tests.length, 0);
      traces.push({ type: "scatter", mode: "markers", name: `${label} (${n})`, x: b.map((x) => x.x), y: b.map((x) => x.y),
        marker: { size: b.map((x) => Math.min(24, 6 + 3.2 * Math.sqrt(x.tests.length))), color: c, opacity: 0.78, line: { width: 1, color: panel } },
        customdata: b.map((x) => x.tests), text: b.map((x) => x.tests.length > 1 ? `${x.tests.length} tests` : x.tests[0].name + (x.tests[0].tip ? "<br>" + esc(x.tests[0].tip) : "")),
        hovertemplate: `%{text}<br>${esc(label)}<br><i>click to replay</i><extra></extra>` });
    }
    const st = (cands || []).filter((c) => c.graph && isFinite(c.graph.x) && isFinite(c.graph.y));
    if (st.length) {
      const fire = tok("--fire", "#f60");
      traces.push({ type: "scatter", mode: "markers+text", name: "candidates", x: st.map((c) => c.graph.x), y: st.map((c) => c.graph.y),
        text: st.map((c) => c.id), textposition: "top center", textfont: { size: 11, color: fire },
        marker: { symbol: "star", size: 14, color: fire, line: { width: 1, color: panel } }, customdata: st.map(() => null),
        hovertext: st.map((c) => `<b>${esc(c.id)} · ${esc(c.name)}</b><br>${esc(c.graph.basis || "")}`), hoverinfo: "text" });
    }
    const axis = { gridcolor: grid, zerolinecolor: grid, linecolor: grid, tickfont: { size: 10.5, color: ink }, titlefont: { size: 11.5, color: ink }, automargin: true };
    const lay = { height: height || 300, margin: { l: 46, r: 8, t: 6, b: 40 }, paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
      font: { family: "IBM Plex Sans, system-ui, sans-serif", color: ink, size: 11.5 }, hovermode: "closest",
      hoverlabel: { bgcolor: panel, bordercolor: grid, font: { color: tok("--ink", "#fff"), size: 12 } },
      legend: { orientation: "h", x: 0, y: -0.24, yanchor: "top", font: { size: 10.5, color: ink } },
      xaxis: Object.assign({ title: { text: u.x } }, axis), yaxis: Object.assign({ title: { text: u.y }, type: u.ylog ? "log" : "linear" }, axis) };
    lay.height += 30;
    Plotly.react(el, traces, lay, { displayModeBar: false, responsive: true });
    el.on("plotly_click", (ev) => { const pt = ev.points && ev.points[0]; if (pt && Array.isArray(pt.customdata)) replay(pt.customdata); });
    return true;
  }
  // the replay popup: the Lab's animation of one test (/play), with the other tests of the bubble beside it
  function replay(tests) {
    style();
    const list = tests.filter((x) => x.lab).concat(tests.filter((x) => !x.lab));
    const dlg = document.createElement("dialog"); dlg.className = "rp";
    dlg.innerHTML = `<div class="rp-h"><b></b><span class="rp-sub"></span><button type="button" class="rp-x" aria-label="Close">×</button></div>
      <div class="rp-body"><iframe class="rp-f" title="Test replay"></iframe><div class="rp-miss" hidden>The Lab has no replay for this test.</div></div>
      <div class="rp-foot"><div class="rp-tests"></div><button type="button" class="rp-lab">Open its dataset in the Lab ↗</button></div>`;
    document.body.appendChild(dlg);
    const $ = (c) => dlg.querySelector(c);
    const show = (t) => {
      $(".rp-h b").textContent = t.name; $(".rp-sub").textContent = t.tip || "";
      const ok = !!t.lab;
      $(".rp-f").hidden = !ok; $(".rp-miss").hidden = ok; $(".rp-lab").hidden = !ok;
      if (ok) $(".rp-f").src = `/play?d=${encodeURIComponent(t.lab.d)}&t=${encodeURIComponent(t.lab.t)}`;
      $(".rp-lab").onclick = () => { dlg.close(); if (window.SimLabTabs) SimLabTabs.open(t.lab.d, t.name); else window.open("/lab?d=" + encodeURIComponent(t.lab.d), "_blank", "noopener"); };
      dlg.querySelectorAll(".rp-tests button").forEach((b) => b.classList.toggle("on", b.dataset.k === t.name));
    };
    if (list.length > 1) $(".rp-tests").innerHTML = `<span>${list.length} tests here:</span>` + list.slice(0, 24).map((t) => `<button type="button" data-k="${esc(t.name)}">${esc(t.name.split(" ").pop())}</button>`).join("");
    dlg.querySelectorAll(".rp-tests button").forEach((b) => { b.onclick = () => show(list.find((t) => t.name === b.dataset.k)); });
    const close = () => { dlg.close(); dlg.remove(); };
    $(".rp-x").onclick = close; dlg.addEventListener("close", () => dlg.remove());
    dlg.addEventListener("click", (e) => { if (e.target === dlg) close(); });
    show(list[0]);
    dlg.showModal();
  }
  function drawGraph(host, g, cands) {
    if (!window.WW && !unify(g)) return;
    const n = (g.points || g.tests || g.rows || []).length, marked = (cands || []).filter((c) => c.graph).length;
    const el = figure(host, g.title || "PSI test data", `${g.acronym ? g.acronym + " · " : ""}${n} tests · click a bubble to replay` + (marked ? ` · ★ candidates` : ""));
    plotly().then(() => {
      if (drawChart(el, g, cands, 300)) return;
      if (g.type === "conditions_3d") return WW.experimentChart(el, g, { height: 280 });
      if (g.type === "o2_limits") return WW.o2Limits(el, g.rows, { highlight_o2: g.highlight_o2 });
      el.textContent = "This chart type cannot be drawn here.";
    }).catch((e) => { el.textContent = e.message; });
  }
  // a PSI study clicked in the diagram: its Lab dataset in a tab beside Main (mir_main.js: SimLabTabs), else its page
  function openStudy(u) {
    const sets = window.WW_DATASETS || {}, key = Object.keys(sets).find((k) => sets[k] && sets[k].id === u.id);
    if (key && window.SimLabTabs) { window.SimLabTabs.open(key, u.acr || u.id); return; }
    const href = key ? "/lab?d=" + encodeURIComponent(key) : u.teardown || u.url;
    if (href) window.open(href, "_blank", "noopener");
  }
  function drawDag(host, p) {
    if (!window.WWPath) return;
    const box = document.createElement("div"); box.className = "fx-box fx-dag";
    box.innerHTML = `<div class="fx-h"><b>How the answer was built</b><span>question → PSI studies → result · click a study to open its Lab</span></div><div></div>`;
    host.appendChild(box);
    try { WWPath.answerPath(box.lastElementChild, p, { vertical: true, onCite: () => {}, onStudy: openStudy }); } catch (e) { box.remove(); return; }
    const ev = p.evidence;
    if (ev && ev.points && ev.points.length && window.WW) {
      const el = figure(host, "The tests behind it", `${ev.points.length} tests from ${ev.groups.length} experiment${ev.groups.length > 1 ? "s" : ""} · click a bubble to replay`);
      plotly().then(() => { if (!drawChart(el, Object.assign({ type: "evidence_map" }, ev), [], 280)) WW.evidenceMap(el, ev, { height: 300, compact: true }); }).catch(() => {});
    }
  }

  // after an answer: ask for its candidates and the formatted text; -> {text, extra} for the chat to keep
  async function formatTurn(t, a) {
    const box = topBox(t);
    box.innerHTML = `<div class="gc-wait">Picking out the candidates…</div>`;
    try {
      const r = await fetch("/api/sim/candidates", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: a.question, answer: a.text, cards: a.cards || [], setup: goalSetup() }) });
      if (!r.ok) throw new Error("HTTP " + r.status);
      const data = await r.json();
      drawTop(t, data);
      return { text: data.formatted || "", extra: data };
    } catch (e) {
      box.remove();
      return null;
    }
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
      ${job.fdsBlocked ? `<p class="ga-warn">No real FDS run: ${esc(job.fdsBlocked)}</p>` : ""}
      <h3>${esc(job.name)}</h3>
      <p>${where}${g.describe ? " · " + esc(g.describe) : ""}${hatchTxt}</p>
      <div class="ga-bar"><i style="width:${pct}%"></i></div>
      <p>${done ? "Done (placeholder). This setting is not in the run library and no FDS run could be started for it, so there are no fields or charts to show."
        : job.status === "queued" ? "Queued" : "Solving " + pct + "% (simulated progress)"}</p>
      ${done && g.kpi ? `<div class="ga-cf">${kpiChips(g.kpi)}</div><p class="ga-tag">values from the card the agent proposed (its nearest library run), not from this run</p>` : ""}
    </div>`;
  }

  window.MirGoalA = {
    extraBody, renderCards, renderDummy, toViewer, nearestPreset, nozzle: nozzleOf, findRun, pointText, paramText,
    lastPoint: () => point, applyPoint,
    sync: (ext) => { if (ext && point && ext.position !== point.key) { point = null; changed(); } },
    onApply: (fn) => { applyFn = fn; },
    onRun: (fn) => { runFn = fn; },          // a card's ▶ Run, after it is applied: fn(id)
    onModify: (fn) => { modifyFn = fn; },    // a card's Modify run, after it is applied: fn(id)
    onSweep: (fn) => { sweepFn = fn; },      // ▶ Run sweep under the candidates: fn({rationale, rows: [{name, devices, hint}]})
    onCards: (fn) => { cardsFn = fn; },   // fn([{id, u, v, w, aim, label}]) whenever an answer's cards are drawn
    onClear: (fn) => { clearFn = fn; },   // fn() when the placed candidate is taken out again (a second press)
    candidates, applyId, activeId: () => activeId,
    formatTurn, drawTop, drawFinal,   // the second pass: the answer's candidates as its first row (mir_qa.js afterAnswer / redrawExtra)
    point: () => point,
    hatch,
    clearPoint: () => { if (point) { point = null; changed(); } },
    on: (fn) => { subs.push(fn); return () => { const i = subs.indexOf(fn); if (i >= 0) subs.splice(i, 1); }; },
  };
})();
