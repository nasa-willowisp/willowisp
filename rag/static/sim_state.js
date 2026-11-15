// Shared simulation state (global SimState): the one settings object every Mir screen reads and
// changes, the knob list and fixed values, the factor query for the run library, the URL and the
// saved runs (EXP tabs), and the helpers the Mir pages share. Classic script; load before
// sim_library.js, sim_runcard.js and the page script.
//
//   state = {question: string, devices: Devices, run: id | null}
//   Devices = {fan_on: bool, hrr_kw: 20|40, burn_s: 90|300|840, dm_hatch: "open"|"closed",
//              ext: {position, agent, flow_l_s, start_s} | null, core_hatch?: "closed"}; every field defaults to the
//              cached family (FIXED). core_hatch is the core-module hatch (Goal A's door, not the Soyuz dm_hatch); it is
//              present only when closed, so an open-hatch setting reads exactly as before and still matches the library.
//
//   get()                 a copy of the state (read from the URL when the script loads)
//   set(patch)            merge {question?, devices?, run?}; devices is replaced whole (a missing field takes its
//                         default, an ext without agent/flow/start the default one); writes ?s= to the URL; calls every subscriber
//                         fn(newState, oldState) on each call, even when nothing changed
//   on(fn)                subscribe; returns the unsubscribe function
//   url(path, state?)     path + "?s=..." carrying the state (default: the current one)
//   linked                true when the page was opened with an ?s= state (a link), false for a bare URL
//   saved()               EXP tabs of this browser session: [{n, run: {id, label}, devices}]
//   remember(run, devices) add a saved run (or return the entry already saved for run.id)
//   sweeps()              SWEEPn entries of this browser session: [{n, f (encoded factors), runs}]
//   rememberSweep(factors, runs)  add a sweep (or return the entry already saved for those factors)
//   sweepUrl(f, state?)   /mir/doe?f=<encoded or object factors>&s=<state with run null>
//   KNOBS, FIXED          factors Main's bar can set, and the default (cached family) value of each
//   extAt(position)       the ext object for a position with the default agent/flow/start; null for none
//   devicesOf(params)     Devices of a run's params (index runs[].params)
//   toQuery(state)        the run library factor query, every factor pinned
//   encode/decode         base64url JSON; encodeFactors/decodeFactors for the DoE "f" parameter
//   esc, FACTOR_NAME, levelText(factor, value, index), OUTCOME{label, rank, badge, color}, outcomeColor(key)
//
// URL: a link may carry ?s=<base64url {question?, devices, run?}> and a plain ?q= (the question when s has none); both
// are read once on entry and dropped, so the address bar stays clean. set() keeps the devices in sessionStorage.
// An unreadable s gives the default state (no question, no extinguisher, no run).
(function () {
  "use strict";

  const KNOBS = ["ext_position", "fan_on", "hrr_kw", "burn_s", "dm_hatch", "ext_agent", "ext_flow_l_s", "discharge_start_s"];
  const FIXED = Object.freeze({ atmosphere: "cabin", fan_on: true, hrr_kw: 20, burn_s: 300, dm_hatch: "open", ext_agent: "CO2", ext_flow_l_s: 20, discharge_start_s: 60 });

  // the case (sim_case.js, ?case=moon): null for Mir, so every Moon branch below is skipped and Mir behaves as before
  const CASE = (typeof window !== "undefined" && window.SimCase && window.SimCase.isMoon) ? window.SimCase : null;
  const K = (k) => (CASE ? CASE.key(k) : k);          // storage keys: unchanged for Mir, namespaced for Moon
  const toUrl = (u) => (CASE ? CASE.url(u) : u);      // links keep case=moon
  const G_DEFAULT = CASE ? CASE.gravity.default : 1.62;
  const clone = (o) => JSON.parse(JSON.stringify(o));
  const defaults = () => ({ question: "", devices: normDevices(null), run: null });

  const subs = [];
  const SAVED_KEY = K("sim-exp");
  let savedMem = [];   // used when sessionStorage is unavailable

  // ---------------------------------------------------------------- state
  function get() { return clone(state); }

  // Merge a patch ({question?, devices?, run?}) into the state and notify subscribers with
  // (newState, oldState). devices is replaced as a whole.
  function set(patch) {
    const old = state, next = clone(state);
    patch = patch || {};
    if ("question" in patch) next.question = String(patch.question || "");
    if ("devices" in patch) next.devices = normDevices(patch.devices);
    if ("run" in patch) next.run = patch.run == null ? null : String(patch.run);
    state = next;
    writeUrl();
    subs.slice().forEach((fn) => { try { fn(get(), clone(old)); } catch (e) { console.error(e); } });
    return get();
  }

  // Subscribe to changes; returns the unsubscribe function.
  function on(fn) {
    subs.push(fn);
    return () => { const i = subs.indexOf(fn); if (i >= 0) subs.splice(i, 1); };
  }

  const NUM = (v, d) => (typeof v === "number" && isFinite(v) && v > 0 ? v : d);
  const GRAV = (v) => (typeof v === "number" && isFinite(v) && v >= 0 ? v : G_DEFAULT);
  function normDevices(d) {
    d = d || {};
    // Moon: one setting, gravity; the fire and the fan are fixed (no extinguisher, no hatches)
    if (CASE) return { gravity_m_s2: GRAV(d.gravity_m_s2), fan_on: true, hrr_kw: CASE.fixed.hrr_kw, burn_s: CASE.fixed.burn_s, ext: null };
    const out = {
      fan_on: typeof d.fan_on === "boolean" ? d.fan_on : FIXED.fan_on,
      hrr_kw: NUM(d.hrr_kw, FIXED.hrr_kw),
      burn_s: NUM(d.burn_s, FIXED.burn_s),
      dm_hatch: d.dm_hatch === "closed" ? "closed" : FIXED.dm_hatch,
      ext: null,
    };
    if (d.ext && typeof d.ext.position === "string" && d.ext.position) out.ext = extAt(d.ext.position, d.ext);
    if (d.core_hatch === "closed") out.core_hatch = "closed";
    return out;
  }

  // The extinguisher at a position (agent, flow and start from `more`, else the defaults); null/"none" = none.
  function extAt(position, more) {
    if (position == null || String(position).toLowerCase() === "none") return null;
    more = more || {};
    return {
      position: String(position),
      agent: typeof more.agent === "string" && more.agent ? more.agent : FIXED.ext_agent,
      flow_l_s: NUM(more.flow_l_s, FIXED.ext_flow_l_s),
      start_s: typeof more.start_s === "number" && isFinite(more.start_s) && more.start_s >= 0 ? more.start_s : FIXED.discharge_start_s,
    };
  }

  // Devices of a run's params (atmosphere, fan_on, hrr_kw, burn_s, dm_hatch, ext).
  function devicesOf(p) {
    p = p || {};
    if (CASE) return normDevices({ gravity_m_s2: p.gravity_m_s2 });
    return normDevices({ fan_on: p.fan_on, hrr_kw: p.hrr_kw, burn_s: p.burn_s, dm_hatch: p.dm_hatch, core_hatch: p.core_hatch,
      ext: p.ext && p.ext.position ? { position: p.ext.position, agent: p.ext.agent, flow_l_s: p.ext.flow_l_s, start_s: p.ext.start_s } : null });
  }

  // The run library's factor query for a state: every factor pinned.
  function toQuery(s) {
    const d = normDevices(s && s.devices), ext = d.ext;
    if (CASE) return { atmosphere: CASE.atmosphere, fan_on: true, hrr_kw: d.hrr_kw, gravity_m_s2: d.gravity_m_s2 };
    const q = { atmosphere: FIXED.atmosphere, fan_on: d.fan_on, hrr_kw: d.hrr_kw, burn_s: d.burn_s, dm_hatch: d.dm_hatch };
    if (!ext) { q.ext_position = "none"; return q; }
    q.ext_position = ext.position;
    q.ext_agent = ext.agent;
    q.ext_flow_l_s = ext.flow_l_s;
    q.discharge_start_s = ext.start_s;
    return q;
  }

  // ---------------------------------------------------------------- URL
  function packed(s) {
    const o = { devices: s.devices };
    if (s.question) o.question = s.question;
    if (s.run) o.run = s.run;
    return o;
  }
  function fromUrl() {
    const st = defaults();
    let p;
    try { p = new URLSearchParams(location.search); } catch (e) { return st; }
    const d = decode(p.get("s")) || (storedDevices() ? { devices: storedDevices() } : null);   // a link's setup, else this tab's last one
    if (d && typeof d === "object" && !Array.isArray(d)) {
      if (typeof d.question === "string") st.question = d.question;
      if (d.devices && typeof d.devices === "object") st.devices = normDevices(d.devices);
      if (typeof d.run === "string" && d.run) st.run = d.run;
    }
    if (!st.question && p.get("q")) st.question = p.get("q").trim();
    return st;
  }
  // The address bar stays clean (/mir/main): a link's ?s= and ?q= are read once on entry, then dropped. The setup is kept
  // in sessionStorage ("sim-state", devices only) so a reload in the same tab comes back to it.
  const STATE_KEY = K("sim-state");
  function writeUrl() {
    try { sessionStorage.setItem(STATE_KEY, JSON.stringify({ devices: state.devices })); } catch (e) { /* this page only */ }
    try {
      const u = new URL(location.href);
      if (!u.searchParams.has("s") && !u.searchParams.has("q")) return;
      u.searchParams.delete("s");
      u.searchParams.delete("q");
      history.replaceState(history.state, "", u.pathname + u.search + u.hash);
    } catch (e) { /* no history API: the state still works for this page */ }
  }
  function storedDevices() {
    try { const d = JSON.parse(sessionStorage.getItem(STATE_KEY) || "null"); return d && d.devices && typeof d.devices === "object" ? d.devices : null; } catch (e) { return null; }
  }
  function url(path, s) { return toUrl(path + "?s=" + encode(packed(s || state))); }

  // ---------------------------------------------------------------- saved runs (EXP tabs)
  function saved() {
    try {
      const v = JSON.parse(sessionStorage.getItem(SAVED_KEY) || "[]");
      if (Array.isArray(v)) return v;
    } catch (e) { /* storage blocked: fall back to this page's memory */ }
    return clone(savedMem);
  }
  function remember(run, devices) {
    const list = saved();
    const hit = list.find((e) => e && e.run && e.run.id === run.id);
    if (hit) return hit;
    const n = list.reduce((m, e) => Math.max(m, (e && e.n) || 0), 0) + 1;
    const entry = { n, run: { id: run.id, label: run.label || run.id }, devices: normDevices(devices) };
    list.push(entry);
    savedMem = list;
    try { sessionStorage.setItem(SAVED_KEY, JSON.stringify(list)); } catch (e) { /* memory only */ }
    return entry;
  }

  // ---------------------------------------------------------------- saved sweeps (SWEEPn entries)
  const SWEEP_KEY = K("sim-sweeps");
  let sweepMem = [];
  function sweeps() {
    try {
      const v = JSON.parse(sessionStorage.getItem(SWEEP_KEY) || "[]");
      if (Array.isArray(v)) return v;
    } catch (e) { /* storage blocked: this page's memory */ }
    return clone(sweepMem);
  }
  function rememberSweep(factors, runs) {
    const f = typeof factors === "string" ? factors : encodeFactors(factors);
    const list = sweeps();
    const hit = list.find((e) => e && e.f === f);
    if (hit) return hit;
    const n = list.reduce((m, e) => Math.max(m, (e && e.n) || 0), 0) + 1;
    const entry = { n, f, runs: Number(runs) || 0 };
    list.push(entry);
    sweepMem = list;
    try { sessionStorage.setItem(SWEEP_KEY, JSON.stringify(list)); } catch (e) { /* memory only */ }
    return entry;
  }
  function sweepUrl(factors, s) {
    const f = typeof factors === "string" ? factors : encodeFactors(factors);
    return toUrl("/mir/doe?f=" + f + "&s=" + encode(packed(Object.assign({}, s || state, { run: null }))));
  }

  // ---------------------------------------------------------------- base64url JSON
  function encode(obj) {
    return btoa(unescape(encodeURIComponent(JSON.stringify(obj)))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  function decode(str) {
    if (!str) return null;
    try {
      let b = String(str).replace(/-/g, "+").replace(/_/g, "/");
      while (b.length % 4) b += "=";
      return JSON.parse(decodeURIComponent(escape(atob(b))));
    } catch (e) { return null; }
  }
  // The DoE "f" parameter: {factor: [levels]}.
  function encodeFactors(f) { return encode(f); }
  function decodeFactors(str) {
    const f = decode(str);
    if (!f || typeof f !== "object" || Array.isArray(f)) return null;
    const keys = Object.keys(f);
    if (!keys.length) return null;
    for (const k of keys) if (!Array.isArray(f[k]) || !f[k].length) return null;
    return f;
  }

  // ---------------------------------------------------------------- shared helpers
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  const FACTOR_NAME = {
    atmosphere: "Atmosphere", fan_on: "Cabin fan", hrr_kw: "Fire size", burn_s: "Burn time", dm_hatch: "Soyuz hatch", core_hatch: "Core hatch", ext_position: "Extinguisher position",
    ext_agent: "Agent", ext_flow_l_s: "Flow", discharge_start_s: "Burst starts", gravity_m_s2: "Gravity",
  };
  const AGENT_TEXT = { CO2: "CO₂", N2: "N₂", He: "He", Ar: "Ar", SF6: "SF₆" };

  // Display text of one factor level. index = the run library index (for position labels).
  function levelText(f, v, index) {
    switch (f) {
      case "gravity_m_s2": {
        const l = CASE && CASE.gravity.levels.find((x) => x.v === v);
        return l ? l.text : v == null ? "None" : v + " m/s²";
      }
      case "fan_on": return v ? "On" : "Off";
      case "atmosphere": return v === "moon" ? "Moon base" : "Mir cabin";
      case "hrr_kw": return v + " kW";
      case "burn_s": return v === 90 ? "Short" : v === 840 ? "Long" : v === 300 ? "Normal" : v + " s";
      case "dm_hatch": case "core_hatch": return v === "closed" ? "Closed" : "Open";
      case "ext_flow_l_s": return v + " L/s";
      case "discharge_start_s": return v + " s";
      case "ext_agent": return v == null || v === "none" ? "None" : AGENT_TEXT[v] || String(v);
      case "ext_position": {
        if (v == null || v === "none") return "None";
        const p = index && index.positions && index.positions[v];
        return p && p.label ? v + " " + p.label : String(v);
      }
      default: return v == null ? "None" : String(v);
    }
  }

  // Outcome classes (metrics.outcome, desk decision D3: the CO2 agent at the flame): label, sort rank, badge class
  // (mir.css), colour token. "No discharge" (the control) is not a class: it has no outcome.
  const OUTCOME = {
    reached: { label: "Agent reached flame", rank: 0, badge: "reached", color: "--ok" },
    partial: { label: "Partial", rank: 1, badge: "partial", color: "--reduced" },
    missed: { label: "Missed", rank: 2, badge: "missed", color: "--fire" },
  };
  const COLOR_FALLBACK = { "--ok": "#4cd08a", "--fire": "#ff7a3d", "--reduced": "#ffc65c", "--muted": "#8a8fa0" };
  function outcomeColor(key) {
    const o = OUTCOME[key], tok = o ? o.color : "--muted";
    const v = getComputedStyle(document.documentElement).getPropertyValue(tok).trim();
    return v || COLOR_FALLBACK[tok];
  }

  let state = fromUrl(), linked = false;
  try { linked = new URLSearchParams(location.search).has("s"); } catch (e) { /* no URL: a bare page */ }
  try { const p0 = new URLSearchParams(location.search); if (p0.has("q") || p0.has("s")) writeUrl(); } catch (e) { /* URL left as it is */ }

  // The nozzle of a run's params.ext as "(x, y, z) m · aim": its own xyz, else the library position's xyz_m; "" when unknown.
  // Preset ids (P1-P7) are never shown: a run label that starts with one gets the point instead.
  function nozzleText(x) {
    if (!x) return "";
    const pos = (((window.SimLibrary && window.SimLibrary.index) || {}).positions || {})[x.position] || {};
    const xyz = Array.isArray(x.xyz) ? x.xyz : (pos.xyz_m || pos.xyz), aim = x.aim || pos.aim || pos.dir || "auto";
    return Array.isArray(xyz) ? "(" + xyz.map((v) => (+v).toFixed(2)).join(", ") + ") m \u00b7 " + aim : "";
  }
  function runLabel(run) {
    const l = String((run && (run.label || run.id)) || ""), t = run && run.params && nozzleText(run.params.ext);
    return t && /^P\d+\b/.test(l) ? t + l.replace(/^[^\u00b7]*/, "") : l;
  }

  window.SimState = {
    KNOBS, FIXED, nozzleText, runLabel, get, set, on, url, linked, saved, remember, sweeps, rememberSweep, sweepUrl, extAt, devicesOf, toQuery, encode, decode, encodeFactors, decodeFactors,
    esc, FACTOR_NAME, levelText, OUTCOME, outcomeColor,
  };
})();
