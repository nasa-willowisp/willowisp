// Goal A (suppression) on the sim Main page (/mir/main): the agent's proposed runs as cards in the chat, "Apply in 3D",
// and a dummy FDS job for a setting the run library does not hold. Classic script; load after sim_state.js and before
// sim_shell.js / mir_main.js. The server side is the same as on /mir: /api/ask with {goal}, cards from rag/goal_a.py.
//
//   MirGoalA.extraBody()            {goal: {goal: "A", setup}} for every chat question (setup = the page's devices)
//   MirGoalA.renderCards(t, cards)  the cards of one answer, appended to the chat turn element t
//   MirGoalA.onApply(fn)            fn(card, devices, point) when a card is applied (mir_main.js sets the state and run name)
//   MirGoalA.onCards(fn)            fn([{id: "C1", u, v, w, aim, label}]) when an answer's cards are drawn: every accepted card's
//                                   nozzle, for the 3D view; MirGoalA.applyId(id) applies one (a marker clicked in 3D)
//   MirGoalA.point()                the applied card's nozzle point {xyz, uvw, aim, label} when no sim preset matches, else null
//   MirGoalA.clearPoint()           drop it (the user picked a preset by hand)
//   MirGoalA.hatch()                the core-module hatch a card set ("open" | "closed"), null until a card is applied.
//                                   Not the page's dm_hatch: that is the Soyuz descent-module hatch, a different door.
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
.ga-tag{font:11px var(--mono);color:var(--muted)}
.gc-top{margin:2px 0 12px;display:grid;gap:8px}
.gc-h{display:flex;align-items:baseline;gap:8px;font:600 11px var(--mono);letter-spacing:.05em;text-transform:uppercase;color:var(--muted)}
.gc-h span{font-weight:500;text-transform:none;letter-spacing:0}
.gc-wait{font:12px var(--mono);color:var(--muted);padding:6px 0}
.gc-row{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:8px}
.gc-c{position:relative;border:1px solid var(--line-2);border-radius:10px;padding:10px 11px 10px 14px;background:var(--panel);display:grid;gap:6px;overflow:hidden;transition:border-color .15s,box-shadow .15s}
.gc-c::before{content:"";position:absolute;left:0;top:0;bottom:0;width:4px;background:var(--gc)}
.gc-c:hover{border-color:var(--gc)}
.gc-c.on{border-color:var(--gc);box-shadow:0 0 0 1px var(--gc)}
.gc-n{display:flex;gap:7px;align-items:center}
.gc-id{flex:none;min-width:24px;height:20px;padding:0 6px;border-radius:999px;background:var(--gc);color:var(--paper);font:700 11px/20px var(--mono);text-align:center}
.gc-n b{font-size:13px;line-height:1.3}
.gc-w{font-size:12px;line-height:1.45;color:var(--ink-2)}
.gc-f{display:flex;gap:4px;flex-wrap:wrap;font:11px var(--mono)}
.gc-f span{border:1px solid var(--line);border-radius:999px;padding:0 7px;line-height:18px;color:var(--ink-2)}
.gc-f .ok{border-color:var(--ok);color:var(--ok)}.gc-f .new{border-color:var(--accent-line);color:var(--accent)}.gc-f .mv{color:var(--muted)}
.gc-go{justify-self:stretch;border:1px solid var(--gc);background:transparent;color:var(--ink);border-radius:7px;padding:5px 10px;font:600 12px var(--sans);cursor:pointer}
.gc-go:hover,.gc-c.on .gc-go{background:var(--gc);color:var(--paper)}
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
  let point = null, applyFn = null, hatch = null, cardsFn = null, clearFn = null, shown = [], activeId = null;

  // the page's devices as the Goal A page setup the server reads (rag/goal_a.run_setup): the nozzle as a point
  function goalSetup() {
    const d = SimState.get().devices, x = d.ext;
    const base = { fan: d.fan_on !== false, hatch: hatch === "closed" ? "closed" : "open", fire: d.hrr_kw || 20, discharge: "continuous" };
    if (!x) return Object.assign(base, { spot: null, nozzle: null, agent: null, flow: null });
    let xyz = null, aim = null;
    if (point) { xyz = point.xyz; aim = point.aim; }
    else { const p = simPresets().find((q) => q.id === x.position); if (p) { xyz = p.xyz; aim = p.aim; } }
    return Object.assign(base, { spot: null, agent: x.agent, flow: x.flow_l_s, start_s: x.start_s,
      nozzle: xyz ? { xyz, aim: aim || "auto", label: x.position + " (sim preset)" } : null });
  }
  const extraBody = () => ({ goal: { goal: "A", setup: goalSetup() } });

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
    box.innerHTML = `<div class="ga-ch">proposed runs · shown in the 3D view · apply one, then press Run</div>`;
    const list = [];
    (cards || []).forEach((c, n) => {
      const d = document.createElement("div"), id = "C" + (n + 1);
      d.className = "ga-card" + (c.accepted ? "" : " refused");
      d.dataset.cand = id;
      const flags = !c.accepted ? `<span class="bad">✕ refused: ${esc(c.reason)}</span>`
        : `<span class="${c.card_library === "exists" ? "ok" : "new"}">${c.card_library === "exists" ? "✓ in the Goal A library · " + esc(c.library && c.library.run) : "new run · dummy FDS here"}</span>`
          + (c.agent_kg_per_min != null ? `<span>${fmt(c.agent_kg_per_min)} kg/min of agent</span>` : "");
      d.innerHTML = `<div class="ga-cn"><b>${id} · ${esc(c.name)}</b><span>${esc(c.describe || "")}</span></div>
        <div class="ga-cw">${esc(c.why || "")}</div><div class="ga-cf">${flags}</div>${c.kpi ? `<div class="ga-cf">${kpiChips(c.kpi)}</div>` : ""}
        <button type="button" class="ga-apply"${c.accepted ? "" : " disabled"}>Apply in 3D</button>`;
      d.querySelector(".ga-apply").onclick = () => applyId(id);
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
    document.querySelectorAll(".gc-go").forEach((b) => { b.textContent = "Put in geometry"; });
    if (activeId === id) {
      activeId = null; point = null;
      const d = SimState.get().devices;
      SimState.set({ devices: Object.assign({}, d, { ext: null }) });
      if (clearFn) clearFn();
      return;
    }
    x.el.classList.add("on");
    const b = x.el.querySelector(".gc-go"); if (b) b.textContent = "Remove from geometry";
    x.el.scrollIntoView({ block: "nearest", behavior: "smooth" });
    activeId = id;
    apply(x.card);
  }

  // a card -> the page's devices (SimState) and, when no sim preset is at its point, a free nozzle point for the viewer
  function apply(c) {
    const a = c.apply || {}, cur = SimState.get().devices;
    // a.hatch is the core-module hatch; the page's dm_hatch (Soyuz descent module) is left as it is
    const devices = { fan_on: a.fan !== false, hrr_kw: cur.hrr_kw, burn_s: cur.burn_s, dm_hatch: cur.dm_hatch, ext: null };
    hatch = a.hatch === "closed" ? "closed" : "open";
    let pt = null;
    if (c.nozzle_xyz && (a.spot || a.nozzle)) {
      const xyz = c.nozzle_xyz, aim = c.nozzle_aim || "auto", near = nearestPreset(xyz, aim);
      const same = near && near.d <= MATCH_M && near.sameAim;
      devices.ext = { position: near ? near.id : "P1", agent: a.agent || "CO2", flow_l_s: a.flow || 20, start_s: a.start_s != null ? a.start_s : SimState.FIXED.discharge_start_s };
      if (!same) pt = { xyz, uvw: toViewer(xyz), aim, label: c.name, nearest: near ? near.id : null };
    }
    point = pt;
    if (applyFn) applyFn(c, devices, pt);
  }

  // ---------------------------------------------------------------- the second pass: the answer's candidates as its first row
  // POST /api/sim/candidates (rag/sim_candidates.py) reads the finished answer: is it a candidate question, which candidates
  // (placed on the v4.1 grid), and the answer reformatted. The row goes right under the question; each card puts its
  // candidate in the geometry through the same apply as "Apply in 3D", so Run simulates it.
  const PAL = ["--o2", "--ok", "--fire", "--accent", "--agent", "--warn"];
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
      apply: { fan: d.fan_on !== false, hatch: hatch === "closed" ? "closed" : "open", agent: c.agent, flow: c.flow_l_s, start_s: SimState.FIXED.discharge_start_s, nozzle: true } };
  }
  function drawTop(t, data) { drawCands(topBox(t), data, t); }
  function drawCands(box, data, t) {
    if (!data || !data.candidate_question || !(data.candidates || []).length) { box.remove(); return; }
    style();
    box.innerHTML = `<div class="gc-h">Candidates <span>${data.candidates.length} · press one to put it in the geometry, then Run</span></div><div class="gc-row"></div>`;
    const row = box.querySelector(".gc-row"), list = [];
    data.candidates.forEach((c, n) => {
      const el = document.createElement("div");
      el.className = "gc-c"; el.dataset.cand = c.id; el.style.setProperty("--gc", `var(${PAL[n % PAL.length]})`);
      el.innerHTML = `<div class="gc-n"><span class="gc-id">${esc(c.id)}</span><b>${esc(c.name)}</b></div>
        <div class="gc-f"><span>${esc(AG[c.agent] || c.agent)} ${esc(String(c.flow_l_s))} L/s</span><span>${esc(ARROW[c.aim] || c.aim)}</span></div>
        <div class="gc-f"><span class="mv" title="metres from the candle face: u aft, v along the jet, w up">u ${m1(c.u)} · v ${m1(c.v)} · w ${m1(c.w)} m</span>${c.moved_m ? `<span class="mv">moved ${c.moved_m} m to open air</span>` : ""}</div>
        ${c.why ? `<div class="gc-w">${esc(c.why)}</div>` : ""}
        <button type="button" class="gc-go">Put in geometry</button>`;
      el.querySelector(".gc-go").onclick = () => applyId(c.id);
      row.appendChild(el);
      list.push({ id: c.id, card: asCard(c), el });
    });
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
      drawCands(c, { candidate_question: true, candidates: f.candidates }, null);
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
    extraBody, renderCards, renderDummy, toViewer, nearestPreset,
    onApply: (fn) => { applyFn = fn; },
    onCards: (fn) => { cardsFn = fn; },
    onClear: (fn) => { clearFn = fn; },   // fn() when the placed candidate is taken out again (a second press)   // fn([{id, u, v, w, aim, label}]) whenever an answer's cards are drawn
    candidates, applyId, activeId: () => activeId,
    formatTurn, drawTop, drawFinal,   // the second pass: the answer's candidates as its first row (mir_qa.js afterAnswer / redrawExtra)
    point: () => point,
    hatch: () => hatch,
    clearPoint: () => { point = null; },
  };
})();
