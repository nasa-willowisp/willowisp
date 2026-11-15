/* MirSweep: the "Recommended sweep" popup (plan 4b-1), a native <dialog> over a sim page.
   MirSweep.openRecommended(state?, opts?) -> Promise
     Asks /api/sim/recommend for a sweep around the setup (state = {question, devices}, default SimState.get()) and
     shows it as a table: one row per run (R1, R2, …), one column per setting the runs vary, an "in library" mark and a
     tick to pick the row.
     The table is edited in place: Edit -> Save (or Discard). While editing, + Row adds a run (a copy of the last one),
     × drops one; + Column adds a setting, and a column's header picks which setting it is from the ones no other
     column uses; × drops the column. Each cell checks its value (a level the setting has, or a number in its range),
     and Save waits until every cell is valid. On / off settings (fan, the hatches) are buttons that flip on a click.
     A setting with no column keeps the page's current value.
     opts.onRun({name, rows: [{label, devices}]}): Run selected hands the picked rows to the page (Main adds them as
       runs under the sweep "<name>"); a row's label lists the settings that differ between the picked rows, with units
       ("N₂ · 35 L/s", "fan off"), R1 … when none do; opts.name is the sweep's name shown in the title. Without onRun the old flow stays:
       the picked nozzle positions are remembered as SWEEPn (SimState.rememberSweep) and DoE opens with them.
     opts.rows [{name, devices, hint?}] (with opts.rationale): the rows are given (the chat's candidates, mir_goal_a.js
       Run sweep) and /api/sim/recommend is not asked; a row's free nozzle point (hint {xyz, aim}) shows as coordinates,
       stays the run's nozzle unless its cell is changed, and goes to onRun as the row's hint.
     Closed by ×, Esc and a click on the backdrop.
   MirSweep.COLUMNS   the settings a column can be, in menu order
   MirSweep.check(col, text) -> {ok, value, error}   one cell's value
   MirSweep.doeUrl(factors, state) -> the DoE link.
   Opened by the Run button of the sim frame when "recommended" is picked (sim_shell.js).
   Styles are injected once; classes use the .msw- prefix. Needs ww.css + mir.css. */
(function () {
  "use strict";

  const ORDER = ["ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s", "fan_on", "hrr_kw", "atmosphere"];
  const FIXED = { atmosphere: "cabin", fan_on: true, hrr_kw: 20, ext_agent: "CO2", ext_flow_l_s: 20, discharge_start_s: 60 };
  const MAX_ROWS = 24;

  const CSS = `
dialog.msw { width: min(900px, 95vw); max-height: 90vh; overflow: hidden; padding: 0; color: var(--ink); background: var(--panel);
  border: 1px solid var(--edge, var(--line-2)); border-radius: var(--radius, 8px); }
dialog.msw::backdrop { background: rgba(0, 0, 0, .5); }
dialog.msw[open] { display: flex; flex-direction: column; }
.msw-h { display: flex; align-items: center; gap: 10px; padding: 12px 16px; border-bottom: 1px solid var(--line); font-weight: 600; font-size: 15px; }
.msw-h .nm { font: 500 12px/1.4 var(--mono); color: var(--muted); }
.msw-h .x { margin-left: auto; width: 28px; height: 26px; border: 1px solid var(--line-2); border-radius: 6px; background: none; color: var(--ink-2); font-size: 16px; line-height: 1; cursor: pointer; }
.msw-h .x:hover { color: var(--ink); border-color: var(--faint); }
.msw-src { font: 500 11px/1.5 var(--mono); padding: 2px 9px; border-radius: 999px; border: 1px solid var(--line-2); color: var(--muted); }
.msw-goal { margin: 12px 16px 0; padding: 10px 12px; border: 1px solid var(--accent-line); background: var(--accent-soft); border-radius: 8px; display: flex; flex-direction: column; gap: 8px; }
.msw-why { margin: 0; color: var(--ink); font-size: 13.5px; line-height: 1.5; }
.msw-meta { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.msw-ev { display: flex; gap: 6px; flex-wrap: wrap; }
.msw-ev a, .msw-ev span { font: 500 11.5px/1.5 var(--mono); padding: 1px 9px; border-radius: 999px; border: 1px solid var(--line-2); color: var(--ink-2); text-decoration: none; background: var(--sunk); }
.msw-ev a:hover { border-color: var(--accent-line); color: var(--accent); }
.msw-tools { display: flex; align-items: center; gap: 6px; padding: 10px 16px 0; flex-wrap: wrap; }
.msw-tools .lab { font: 500 11px/1.4 var(--mono); letter-spacing: .04em; text-transform: uppercase; color: var(--muted); margin-right: auto; }
.msw-tb { padding: 3px 10px; border: 1px solid var(--line-2); border-radius: 6px; background: var(--sunk); color: var(--ink-2); font: 500 12px/1.5 var(--mono); cursor: pointer; }
.msw-tb:hover:not([disabled]) { color: var(--ink); border-color: var(--faint); }
.msw-tb.on { background: var(--ink); color: var(--bg); border-color: var(--ink); }
.msw-tb[disabled] { opacity: .45; cursor: default; }
.msw-body { overflow: auto; min-height: 0; padding: 8px 16px 0; }
.msw-t { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.msw-t th, .msw-t td { padding: 5px 8px; border-bottom: 1px solid var(--line); text-align: left; white-space: nowrap; }
.msw-t th { font: 500 11px/1.4 var(--mono); letter-spacing: .03em; text-transform: uppercase; color: var(--muted); }
.msw-t td { font-family: var(--mono); color: var(--ink-2); }
.msw-t tr.off td { color: var(--faint); }
.msw-t td.tick, .msw-t th.tick { width: 26px; }
.msw-t td.rn { color: var(--ink); }
.msw-t td.lib .ok { color: var(--ok); } .msw-t td.lib .new { color: var(--warn); }
.msw-t select, .msw-t input.cell { font: 12px var(--mono); color: var(--ink); background: var(--sunk); border: 1px solid var(--line-2); border-radius: 4px; padding: 2px 5px; }
.msw-t input.cell { width: 78px; }
.msw-t input.cell:focus, .msw-t select:focus { outline: none; border-color: var(--muted); }
.msw-t input.cell.bad { border-color: var(--fire); box-shadow: 0 0 0 1px var(--fire); }
.msw-t .hd { display: inline-flex; align-items: center; gap: 4px; }
.msw-t .del { padding: 0 5px; border: 1px solid transparent; border-radius: 4px; background: none; color: var(--muted); font-size: 13px; line-height: 1.3; cursor: pointer; }
.msw-t .del:hover { color: var(--fire); border-color: var(--line-2); }
.msw-tog { min-width: 52px; padding: 2px 8px; border: 1px solid var(--line-2); border-radius: 5px; background: var(--sunk); color: var(--ink-2); font: 12px var(--mono); cursor: pointer; }
.msw-tog.yes { background: var(--ink); color: var(--bg); border-color: var(--ink); }
.msw-tog:focus-visible, .msw-tb:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.msw-skel td { color: transparent; } .msw-skel td span { display: inline-block; height: 10px; width: 60%; background: var(--sunk); border-radius: 4px; }
.msw-errs { margin: 8px 0 0; padding: 0; list-style: none; display: grid; gap: 2px; font: 12px/1.5 var(--mono); color: var(--fire); }
.msw-foot { display: flex; align-items: center; gap: 10px; padding: 12px 16px; border-top: 1px solid var(--line); margin-top: 10px; }
.msw-foot .n { margin-right: auto; font: 500 13px/1.4 var(--mono); color: var(--ink-2); }
.msw-err { color: var(--warn); font-size: 13px; padding: 4px 0; }
`;

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const isNone = (v) => v == null || (typeof v === "string" && v.toLowerCase() === "none");
  const keyOf = (v) => (isNone(v) ? "none" : String(v));
  const S = () => window.SimState;
  const fx = (k, d) => (S() && S().FIXED && S().FIXED[k] != null ? S().FIXED[k] : d);

  // ---------------------------------------------------------------- the settings a column can be
  // kind: "enum" (one of levels(), typed; aliases accepted), "number" (min..max), "toggle" (two values, a button).
  // get(devices) -> value; set(devices, value) -> devices; ext: only meaningful while the run has an extinguisher.
  const withExt = (d, p) => (d.ext ? Object.assign({}, d, { ext: Object.assign({}, d.ext, p) }) : d);
  const positions = () => (window.SimLibrary && SimLibrary.positions ? SimLibrary.positions().map((p) => p.id) : ["P1", "P2", "P3", "P4", "P5", "P6", "P7"]);
  const agents = () => (window.SimConfig && SimConfig.levels ? SimConfig.levels("ext_agent") : ["CO2", "N2", "He"]);
  const AGENT_TXT = { CO2: "CO₂", N2: "N₂", SF6: "SF₆" };
  const COLUMNS = [
    // the sweep's nozzle levels are still the library's positions, but a preset id (P1-P7) is never shown: its point is
    // (SimState.nozzleText, "(x, y, z) m · aim"); a typed id still matches
    { key: "ext_position", label: "Nozzle", kind: "enum", levels: () => ["none"].concat(positions()),
      text: (v) => (isNone(v) ? "none" : (S() && S().nozzleText && S().nozzleText({ position: v })) || v),
      get: (d) => (d.ext ? d.ext.position : "none"),
      set: (d, v) => Object.assign({}, d, { ext: isNone(v) ? null : S() ? S().extAt(v, d.ext) : { position: v } }) },
    { key: "ext_agent", label: "Agent", kind: "enum", ext: true, levels: agents, text: (v) => AGENT_TXT[v] || v,
      get: (d) => (d.ext ? d.ext.agent : fx("ext_agent", "CO2")), set: (d, v) => withExt(d, { agent: v }) },
    { key: "ext_flow_l_s", label: "Flow L/s", kind: "number", ext: true, min: 0.5, max: 100,
      get: (d) => (d.ext ? d.ext.flow_l_s : fx("ext_flow_l_s", 20)), set: (d, v) => withExt(d, { flow_l_s: v }) },
    { key: "discharge_start_s", label: "Start s", kind: "number", ext: true, min: 0, max: 240,
      get: (d) => (d.ext ? d.ext.start_s : fx("discharge_start_s", 60)), set: (d, v) => withExt(d, { start_s: v }) },
    { key: "fan_on", label: "Fan", kind: "toggle", values: [true, false], text: (v) => (v ? "On" : "Off"),
      get: (d) => d.fan_on !== false, set: (d, v) => Object.assign({}, d, { fan_on: !!v }) },
    { key: "core_hatch", label: "Core hatch", kind: "toggle", values: ["open", "closed"], text: (v) => (v === "closed" ? "Closed" : "Open"),
      get: (d) => (d.core_hatch === "closed" ? "closed" : "open"),
      set: (d, v) => { const o = Object.assign({}, d); if (v === "closed") o.core_hatch = "closed"; else delete o.core_hatch; return o; } },
    { key: "hrr_kw", label: "Fire kW", kind: "enum", levels: () => [20, 40], text: (v) => String(v),
      get: (d) => d.hrr_kw, set: (d, v) => Object.assign({}, d, { hrr_kw: v }) },
    { key: "burn_s", label: "Burn", kind: "enum", levels: () => [90, 300, 840], text: (v) => ({ 90: "Short", 300: "Normal", 840: "Long" }[v] || String(v)),
      get: (d) => d.burn_s, set: (d, v) => Object.assign({}, d, { burn_s: v }) },
    { key: "dm_hatch", label: "Soyuz hatch", kind: "toggle", values: ["open", "closed"], text: (v) => (v === "closed" ? "Closed" : "Open"),
      get: (d) => (d.dm_hatch === "closed" ? "closed" : "open"), set: (d, v) => Object.assign({}, d, { dm_hatch: v }) },
  ];
  const COL = Object.fromEntries(COLUMNS.map((c) => [c.key, c]));

  // one cell's text -> {ok, value, error}: a level of the setting (its id or its label, any case), or a number in range
  function check(key, text) {
    const c = COL[key];
    if (!c) return { ok: false, error: "unknown setting" };
    if (c.kind === "toggle") return { ok: true, value: text };
    const t = String(text == null ? "" : text).trim();
    if (!t) return { ok: false, error: "empty" };
    if (c.kind === "number") {
      const v = Number(t);
      if (!isFinite(v)) return { ok: false, error: `"${t}" is not a number` };
      if (v < c.min || v > c.max) return { ok: false, error: `${t} is outside ${c.min}–${c.max}` };
      return { ok: true, value: +v.toFixed(2) };
    }
    const lv = c.levels(), low = t.toLowerCase();
    const hit = lv.find((v) => String(v).toLowerCase() === low || String(c.text(v)).toLowerCase() === low);
    if (hit === undefined) return { ok: false, error: `"${t}" is not one of ${lv.map((v) => c.text(v)).join(", ")}` };
    return { ok: true, value: hit };
  }

  function evidenceHref(e) {
    if (e && typeof e.href === "string") return /^\/[^/]/.test(e.href) ? e.href : "";   // "" = the Lab has no page for this study
    const m = /^PSI-(\d{1,3})$/i.exec(e && e.psi ? String(e.psi).trim() : "");
    return m ? "/lab?d=psi-" + m[1] : "";
  }

  function injectCss() {
    if (document.getElementById("msw-style")) return;
    const st = document.createElement("style");
    st.id = "msw-style";
    st.textContent = CSS;
    document.head.appendChild(st);
  }

  function encodeFactors(f) {
    if (window.SimState) return window.SimState.encodeFactors(f);
    return btoa(unescape(encodeURIComponent(JSON.stringify(f)))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function doeUrl(factors, st) {
    if (window.SimState && typeof window.SimState.sweepUrl === "function") return window.SimState.sweepUrl(factors, st);
    return "/mir/doe?f=" + encodeFactors(factors);
  }

  function loadLibrary() {
    if (window.SimLibrary && typeof window.SimLibrary.load === "function") return Promise.resolve(window.SimLibrary.load());
    return fetch("/api/sim/library").then((r) => { if (!r.ok) throw new Error("the run library answered " + r.status); return r.json(); });
  }

  // every factor for the DoE sweep API (the old flow): the positions given, the rest pinned
  function factorsFor(spec, levels) {
    const out = {};
    ORDER.forEach((f) => {
      if (f === "ext_position") out[f] = levels.map((v) => (isNone(v) ? "none" : v));
      else if (spec.factors && Array.isArray(spec.factors[f]) && spec.factors[f].length) out[f] = spec.factors[f];
      else out[f] = [spec.fixed && f in spec.fixed ? spec.fixed[f] : FIXED[f]];
    });
    return out;
  }

  // the recommendation -> columns (every setting it varies, position first, plus agent and flow) and rows (their
  // combinations, at most MAX_ROWS), each row's other settings from the page's setup
  function tableOf(spec, base) {
    const varied = Object.keys(spec.factors || {}).filter((k) => COL[k] && Array.isArray(spec.factors[k]) && spec.factors[k].length);
    const cols = ["ext_position"].concat(varied.filter((k) => k !== "ext_position"));
    ["ext_agent", "ext_flow_l_s"].forEach((k) => { if (cols.indexOf(k) < 0) cols.push(k); });
    let combos = [{}];
    varied.forEach((k) => {
      const next = [];
      combos.forEach((c) => spec.factors[k].forEach((v) => next.push(Object.assign({}, c, { [k]: k === "ext_position" ? keyOf(v) : v }))));
      combos = next.slice(0, MAX_ROWS);
    });
    const rows = combos.map((c) => {
      const vals = {};
      COLUMNS.forEach((col) => { vals[col.key] = col.key in c ? c[col.key] : col.get(base); });
      return { vals, on: true };
    });
    return { cols, rows };
  }

  async function openRecommended(st, opts) {
    injectCss();
    opts = opts || {};
    st = st || (window.SimState ? window.SimState.get() : { question: "", devices: null });
    const base = st.devices || (window.SimState ? window.SimState.get().devices : {});
    const dlg = document.createElement("dialog");
    dlg.className = "msw";
    dlg.setAttribute("aria-label", "Recommended sweep");
    dlg.innerHTML = `<div class="msw-h"><span>${Array.isArray(opts.rows) && opts.rows.length ? "Candidate sweep" : "Recommended sweep"}</span>${opts.name ? `<span class="nm">${esc(opts.name)}</span>` : ""}<span class="msw-src" data-src hidden>default sweep</span>
      <button type="button" class="x" data-x aria-label="Close">&times;</button></div>
      <div class="msw-goal" data-goal><p class="msw-why">Thinking…</p></div>
      <div class="msw-tools" data-tools hidden><span class="lab">Runs</span>
        <button type="button" class="msw-tb" data-addrow hidden>+ Row</button><button type="button" class="msw-tb" data-addcol hidden>+ Column</button>
        <button type="button" class="msw-tb" data-discard hidden>Discard</button><button type="button" class="msw-tb" data-edit>&#9998; Edit</button></div>
      <div class="msw-body"><table class="msw-t"><thead data-head><tr><th></th><th>Run</th><th>Position</th><th>In library</th></tr></thead>
        <tbody data-rows>${[1, 2, 3, 4].map(() => '<tr class="msw-skel"><td></td><td><span></span></td><td><span></span></td><td><span></span></td></tr>').join("")}</tbody></table>
        <ul class="msw-errs" data-errs role="alert"></ul>
        <div class="msw-err" data-err role="alert" hidden></div></div>
      <div class="msw-foot"><span class="n" data-n>0 selected</span>
        <button type="button" class="mir-btn primary" data-run disabled>&#9654; Run selected (0)</button></div>`;
    document.body.appendChild(dlg);
    const q = (a) => dlg.querySelector("[" + a + "]");
    let editing = false, snapshot = null;
    const close = () => {
      if (editing && !confirm("Discard the changes to the table?")) return;
      try { dlg.close(); } catch (e) { /* not open */ } dlg.remove();
    };
    q("data-x").onclick = close;
    dlg.addEventListener("cancel", (e) => { e.preventDefault(); close(); });                  // Esc
    dlg.addEventListener("click", (e) => { if (e.target === dlg) close(); });                  // backdrop
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");

    // the built-in rule sweep (fast: no model call), shown after a short "Thinking…" (0.5 s); no rationale or evidence line
    let spec;
    const given = Array.isArray(opts.rows) && opts.rows.length ? opts.rows : null;   // the chat's candidates: no recommend call
    const shown = new Promise((res) => setTimeout(res, 500)), lib = loadLibrary();
    lib.catch(() => {});   // awaited below; no unhandled rejection while the recommendation is still loading
    try {
      if (given) {
        spec = { rationale: opts.rationale || "", evidence: [], source: "claude", factors: {} };
      } else {
        const r = await fetch("/api/sim/recommend", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question: st.question || "", settings: { devices: st.devices || null }, fast: true }) });
        try { spec = await r.json(); } catch (_) { spec = null; }
        if (!r.ok) throw new Error((spec && typeof spec.detail === "string" && spec.detail) || "the server answered " + r.status);
      }
      await lib;
      if (!given) await shown;
    } catch (e) {
      if (!dlg.isConnected) return;
      q("data-goal").remove();
      q("data-rows").innerHTML = "";
      const err = q("data-err"); err.hidden = false; err.textContent = "Could not get a recommendation: " + (e && e.message);
      return;
    }
    if (!dlg.isConnected) return;
    q("data-goal").remove();

    // given rows (opts.rows [{name, devices, hint}]): one table row each, on its own devices; a free nozzle point
    // (hint {xyz, aim}) is shown as its coordinates and kept as it is unless the cell is changed to another position
    let { cols, rows } = given ? {
      cols: ["ext_position", "ext_agent", "ext_flow_l_s"],
      rows: given.map((g) => ({ on: true, base: g.devices, hint: g.hint || null, name: g.name || "",
        vals: Object.fromEntries(COLUMNS.map((c) => [c.key, c.get(g.devices || base)])) })),
    } : tableOf(spec, base);
    let draft = null;   // while editing: {cols, rows: [{vals: {key: text|value}, on, base?, hint?}]}
    const extra = (r) => ({ base: r.base, hint: r.hint, name: r.name });
    // a given row's own nozzle: its point text, and whether the position cell still holds it
    const pointTxt = (r) => (r.hint && S() && S().nozzleText ? S().nozzleText({ xyz: r.hint.xyz, aim: r.hint.aim }) : "");
    const ownPos = (r) => !!(r.base && r.base.ext && (r.vals.ext_position === r.base.ext.position || (pointTxt(r) && r.vals.ext_position === pointTxt(r))));
    const posCell = (r) => (ownPos(r) && pointTxt(r) ? pointTxt(r) : cellText("ext_position", r.vals.ext_position));

    // a row's devices: the page's setup with the row's value of every column (a missing extinguisher ignores its detail)
    function devicesOf(row, cs) {
      let d = JSON.parse(JSON.stringify(row.base || base));
      cs.forEach((k) => { if (k === "ext_position" && !ownPos(row)) d = COL[k].set(d, row.vals[k]); });
      cs.forEach((k) => { if (k !== "ext_position") d = COL[k].set(d, row.vals[k]); });
      if (d.core_hatch === "closed") d.fan_on = false;   // the fan's duct runs through the core hatchway
      return d;
    }
    // a sweep run's name: the settings that differ between the picked rows, each with its unit or a word that says
    // which setting it is ("N₂ · 35 L/s", "fan off · core closed"); settings every row shares are left out
    const WORD = {
      ext_position: (v) => (isNone(v) ? "no nozzle" : COL.ext_position.text(v)), ext_agent: (v) => COL.ext_agent.text(v),
      ext_flow_l_s: (v) => v + " L/s", discharge_start_s: (v) => "start " + v + " s", fan_on: (v) => "fan " + (v ? "on" : "off"),
      core_hatch: (v) => "core " + v, hrr_kw: (v) => v + " kW", burn_s: (v) => COL.burn_s.text(v).toLowerCase() + " burn", dm_hatch: (v) => "Soyuz " + v,
    };
    function runLabel(r, all) {
      const has = (x) => !isNone(x.vals.ext_position);
      const own = (x, k) => k === "ext_position" && ownPos(x) && pointTxt(x);   // a given row's free point: its coordinates
      const val = (x, k) => (COL[k].ext && cols.indexOf("ext_position") >= 0 && !has(x) ? null : own(x, k) ? pointTxt(x) : x.vals[k]);
      const varied = cols.filter((k) => new Set(all.map((x) => JSON.stringify(val(x, k)))).size > 1);
      return varied.map((k) => (val(r, k) == null ? "" : own(r, k) ? pointTxt(r) : WORD[k](val(r, k)))).filter(Boolean).join(" · ");
    }
    // a given row with its own free point is matched by coordinates (MirGoalA.findRun), like its run will be
    const inLibrary = (d, r) => (r && ownPos(r) && r.hint && window.MirGoalA && MirGoalA.findRun ? !!MirGoalA.findRun(d, r.hint)
      : window.SimLibrary && SimLibrary.cached ? SimLibrary.cached(d) : null);
    const cellText = (k, v) => { const c = COL[k]; return c.kind === "number" ? String(v) : c.text(v); };

    // validation of the draft: per cell, plus the one rule across columns (a closed core hatch stops the fan)
    function problems() {
      const out = [];
      draft.rows.forEach((r, i) => {
        draft.cols.forEach((k) => {
          const c = COL[k];
          if (c.ext && draft.cols.indexOf("ext_position") >= 0 && isNone(r.vals.ext_position)) return;   // no extinguisher: not used
          if (c.kind === "toggle") return;
          if (k === "ext_position" && ownPos(r)) return;   // a given row's own nozzle point: always valid
          const ch = check(k, r.vals[k]);
          if (!ch.ok) out.push({ i, k, msg: `R${i + 1} · ${c.label}: ${ch.error}` });
        });
        if (draft.cols.indexOf("core_hatch") >= 0 && draft.cols.indexOf("fan_on") >= 0 && r.vals.core_hatch === "closed" && r.vals.fan_on === true)
          out.push({ i, k: "fan_on", msg: `R${i + 1} · Fan: the fan stops when the core hatch is closed (its duct runs through the hatchway)` });
      });
      return out;
    }

    function headHtml() {
      const used = editing ? draft.cols : cols;
      return `<tr><th class="tick"></th><th>Run</th>${used.map((k, ci) => {
        if (!editing) return `<th>${esc(COL[k].label)}</th>`;
        const opts2 = COLUMNS.filter((c) => c.key === k || used.indexOf(c.key) < 0)
          .map((c) => `<option value="${c.key}"${c.key === k ? " selected" : ""}>${esc(c.label)}</option>`).join("");
        return `<th><span class="hd"><select data-col="${ci}" aria-label="Column ${ci + 1} setting">${opts2}</select>${used.length > 1 ? `<button type="button" class="del" data-dropcol="${ci}" aria-label="Remove the ${esc(COL[k].label)} column">&times;</button>` : ""}</span></th>`;
      }).join("")}<th>In library</th>${editing ? "<th></th>" : ""}</tr>`;
    }
    function rowsHtml() {
      if (!editing) {
        return rows.map((r, i) => {
          const d = devicesOf(r, cols), lib = inLibrary(d, r);
          return `<tr class="${r.on ? "" : "off"}"><td class="tick"><input type="checkbox" data-pick="${i}" aria-label="R${i + 1}"${r.on ? " checked" : ""}></td><td class="rn">R${i + 1}</td>` +
            cols.map((k) => `<td>${COL[k].ext && !d.ext ? "—" : esc(k === "ext_position" ? posCell(r) : cellText(k, r.vals[k]))}</td>`).join("") +
            `<td class="lib">${lib ? '<span class="ok">&#10003;</span>' : lib === false ? '<span class="new">not simulated yet</span>' : ""}</td></tr>`;
        }).join("");
      }
      const bad = new Set(problems().map((p) => p.i + ":" + p.k));
      return draft.rows.map((r, i) => `<tr><td class="tick"></td><td class="rn">R${i + 1}</td>` + draft.cols.map((k) => {
        const c = COL[k], v = r.vals[k];
        if (c.kind === "toggle") return `<td><button type="button" class="msw-tog${v === c.values[0] ? " yes" : ""}" data-tog="${i}:${k}" aria-pressed="${v === c.values[0]}">${esc(c.text(v))}</button></td>`;
        const list = c.kind === "enum" ? ` list="msw-dl-${k}"` : "";
        return `<td><input class="cell${bad.has(i + ":" + k) ? " bad" : ""}" data-cell="${i}:${k}" value="${esc(typeof v === "string" ? v : cellText(k, v))}"${list} aria-label="R${i + 1} ${esc(c.label)}" spellcheck="false" autocomplete="off"></td>`;
      }).join("") + `<td></td><td>${draft.rows.length > 1 ? `<button type="button" class="del" data-droprow="${i}" aria-label="Remove R${i + 1}">&times;</button>` : ""}</td></tr>`).join("") +
        draft.cols.filter((k) => COL[k].kind === "enum").map((k) => `<datalist id="msw-dl-${k}">${COL[k].levels().map((v) => `<option value="${esc(COL[k].text(v))}">`).join("")}</datalist>`).join("");
    }
    function paintErrors() {
      const ps = editing ? problems() : [];
      q("data-errs").innerHTML = ps.map((p) => `<li>${esc(p.msg)}</li>`).join("");
      dlg.querySelectorAll("input.cell").forEach((inp) => { const [i, k] = inp.dataset.cell.split(":"); inp.classList.toggle("bad", ps.some((p) => p.i === +i && p.k === k)); });
      return ps;
    }
    function sync() {
      const n = editing ? 0 : rows.filter((r) => r.on).length;
      q("data-n").textContent = editing ? "editing · Save to run" : n + " selected";
      const run = q("data-run"); run.disabled = editing || n === 0; run.innerHTML = `&#9654; Run selected (${n})`;
      q("data-edit").innerHTML = editing ? "&#10003; Save" : "&#9998; Edit";
      q("data-edit").classList.toggle("on", editing);
      ["data-addrow", "data-addcol", "data-discard"].forEach((a) => { q(a).hidden = !editing; });
      q("data-addrow").disabled = editing && draft.rows.length >= MAX_ROWS;
      q("data-addcol").disabled = editing && draft.cols.length >= COLUMNS.length;
    }
    function paint() {
      q("data-head").innerHTML = headHtml();
      q("data-rows").innerHTML = rowsHtml();
      paintErrors(); sync();
    }

    // ---- editing
    q("data-tools").hidden = false;
    q("data-edit").onclick = () => {
      if (!editing) {
        snapshot = JSON.stringify({ cols, rows });
        // the cells show the same text as the table (CO₂, Short …); typing an id (CO2, 90) is accepted too
        draft = { cols: cols.slice(), rows: rows.map((r) => {
          const vals = Object.assign({}, r.vals);
          cols.forEach((k) => { if (COL[k].kind !== "toggle" && vals[k] != null) vals[k] = k === "ext_position" ? posCell(r) : cellText(k, vals[k]); });
          return Object.assign({ on: r.on, vals }, extra(r));
        }) };
        editing = true; paint();
        const first = dlg.querySelector("input.cell"); if (first) first.focus();
        return;
      }
      // Save: every cell must be valid; values become typed
      const ps = paintErrors();
      if (ps.length) { const b = dlg.querySelector("input.cell.bad"); if (b) b.focus(); return; }
      cols = draft.cols.slice();
      rows = draft.rows.map((r) => {
        const vals = Object.assign({}, r.vals);
        cols.forEach((k) => {
          const c = COL[k];
          if (k === "ext_position" && ownPos(r)) { vals[k] = r.base.ext.position; return; }   // still the row's own point
          if (c.kind !== "toggle") { const ch = check(k, vals[k]); if (ch.ok) vals[k] = ch.value; }
        });
        return Object.assign({ on: r.on, vals }, extra(r));
      });
      editing = false; draft = null; paint();
    };
    q("data-discard").onclick = () => { const s = JSON.parse(snapshot); cols = s.cols; rows = s.rows; editing = false; draft = null; paint(); };
    q("data-addrow").onclick = () => {
      const last = draft.rows[draft.rows.length - 1];
      draft.rows.push(Object.assign({ on: true, vals: Object.assign({}, last ? last.vals : {}) }, last ? extra(last) : {})); paint();
      const cells = dlg.querySelectorAll(`input[data-cell^="${draft.rows.length - 1}:"]`); if (cells[0]) cells[0].focus();
    };
    q("data-addcol").onclick = () => {
      const free = COLUMNS.find((c) => draft.cols.indexOf(c.key) < 0);
      if (!free) return;
      draft.cols.push(free.key); paint();
      const sel = dlg.querySelector(`select[data-col="${draft.cols.length - 1}"]`); if (sel) sel.focus();
    };
    dlg.addEventListener("input", (e) => {
      const inp = e.target.closest("input.cell");
      if (!inp || !editing) return;
      const [i, k] = inp.dataset.cell.split(":");
      draft.rows[+i].vals[k] = inp.value;
      paintErrors();
    });
    dlg.addEventListener("change", (e) => {
      const sel = e.target.closest("select[data-col]");
      if (sel && editing) { draft.cols[+sel.dataset.col] = sel.value; paint(); return; }
      const cb = e.target.closest("input[data-pick]");
      if (cb && !editing) { rows[+cb.dataset.pick].on = cb.checked; cb.closest("tr").classList.toggle("off", !cb.checked); sync(); }
    });
    dlg.addEventListener("click", (e) => {
      const tg = e.target.closest("[data-tog]");
      if (tg && editing) {
        const [i, k] = tg.dataset.tog.split(":"), c = COL[k], r = draft.rows[+i];
        r.vals[k] = r.vals[k] === c.values[0] ? c.values[1] : c.values[0];
        paint(); const again = dlg.querySelector(`[data-tog="${i}:${k}"]`); if (again) again.focus();
        return;
      }
      const dr = e.target.closest("[data-droprow]");
      if (dr && editing) { draft.rows.splice(+dr.dataset.droprow, 1); paint(); return; }
      const dc = e.target.closest("[data-dropcol]");
      if (dc && editing) { draft.cols.splice(+dc.dataset.dropcol, 1); paint(); }
    });

    // ---- Run selected
    q("data-run").onclick = () => {
      if (editing) return;
      const picked = rows.map((r, i) => ({ r, i })).filter((x) => x.r.on);
      if (!picked.length) return;
      if (typeof opts.onRun === "function") {
        const out = picked.map((x) => ({ label: runLabel(x.r, picked.map((p) => p.r)) || "R" + (x.i + 1), devices: devicesOf(x.r, cols),
          hint: ownPos(x.r) ? x.r.hint : null }));   // a given row's free nozzle point goes with its run
        const seen = {};
        out.forEach((o) => { seen[o.label] = (seen[o.label] || 0) + 1; if (seen[o.label] > 1) o.label += " #" + seen[o.label]; });
        try { dlg.close(); } catch (e) { /* not open */ } dlg.remove();
        opts.onRun({ name: opts.name || "", rows: out });
        return;
      }
      const levels = picked.map((x) => x.r.vals.ext_position);
      const factors = factorsFor(spec, levels);
      if (window.SimState) window.SimState.rememberSweep(factors, levels.length);
      location.href = doeUrl(factors, st);
    };
    paint();
  }

  window.MirSweep = { openRecommended, doeUrl, check, COLUMNS };
})();
