// Shared simulation state (global SimState): the one settings object every Mir screen reads and
// changes, the knob list and fixed values, the factor query for the run library, the URL and the
// saved runs (EXP tabs), and the helpers the Mir pages share. Classic script; load before
// sim_library.js, sim_runcard.js and the page script.
//
//   state = {question: string, devices: {fan_on: bool, ext: {position, agent, flow_l_s} | null}, run: id | null}
//
//   get()                 a copy of the state (read from the URL when the script loads)
//   set(patch)            merge {question?, devices?, run?}; devices is replaced whole and ext is forced
//                         to the fixed agent/flow; writes ?s= to the URL; calls every subscriber
//                         fn(newState, oldState) on each call, even when nothing changed
//   on(fn)                subscribe; returns the unsubscribe function
//   url(path, state?)     path + "?s=..." carrying the state (default: the current one)
//   saved()               EXP tabs of this browser session: [{n, run: {id, label}, devices}]
//   remember(run, devices) add a saved run (or return the entry already saved for run.id)
//   sweeps()              SWEEPn entries of this browser session: [{n, f (encoded factors), runs}]
//   rememberSweep(factors, runs)  add a sweep (or return the entry already saved for those factors)
//   sweepUrl(f, state?)   /mir/doe?f=<encoded or object factors>&s=<state with run null>
//   KNOBS, FIXED          device knobs on Main and the values fixed for every run (SA-4)
//   extAt(position)       the ext object for a position with the fixed agent/flow; null for none
//   toQuery(state)        the run library factor query, every factor pinned
//   encode/decode         base64url JSON; encodeFactors/decodeFactors for the DoE "f" parameter
//   esc, FACTOR_NAME, levelText(factor, value, index), OUTCOME{label, rank, badge, color}, outcomeColor(key)
//
// URL: ?s=<base64url {question?, devices, run?}>; a plain ?q= is read as the question when s has none,
// then dropped from the URL (the question lives in s).
// An unreadable s gives the default state (no question, no extinguisher, no run).
(function () {
  "use strict";

  const KNOBS = ["ext_position"];
  const FIXED = Object.freeze({ atmosphere: "cabin", fan_on: true, hrr_kw: 20, ext_agent: "CO2", ext_flow_l_s: 20, discharge_start_s: 60 });

  const clone = (o) => JSON.parse(JSON.stringify(o));
  const defaults = () => ({ question: "", devices: { fan_on: FIXED.fan_on, ext: null }, run: null });

  const subs = [];
  const SAVED_KEY = "sim-exp";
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

  function normDevices(d) {
    d = d || {};
    const out = { fan_on: typeof d.fan_on === "boolean" ? d.fan_on : FIXED.fan_on, ext: null };
    if (d.ext && typeof d.ext.position === "string" && d.ext.position) out.ext = extAt(d.ext.position);
    return out;
  }

  // The extinguisher at a position with the fixed agent and flow; null/"none" = no extinguisher.
  function extAt(position) {
    if (position == null || String(position).toLowerCase() === "none") return null;
    return { position: String(position), agent: FIXED.ext_agent, flow_l_s: FIXED.ext_flow_l_s };
  }

  // The run library's factor query for a state: every factor pinned.
  function toQuery(s) {
    const d = (s && s.devices) || {}, ext = d.ext;
    const q = { atmosphere: FIXED.atmosphere, fan_on: typeof d.fan_on === "boolean" ? d.fan_on : FIXED.fan_on, hrr_kw: FIXED.hrr_kw };
    if (!ext) { q.ext_position = "none"; return q; }
    q.ext_position = ext.position;
    q.ext_agent = ext.agent || FIXED.ext_agent;
    q.ext_flow_l_s = ext.flow_l_s != null ? ext.flow_l_s : FIXED.ext_flow_l_s;
    q.discharge_start_s = FIXED.discharge_start_s;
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
    const d = decode(p.get("s"));
    if (d && typeof d === "object" && !Array.isArray(d)) {
      if (typeof d.question === "string") st.question = d.question;
      if (d.devices && typeof d.devices === "object") st.devices = normDevices(d.devices);
      if (typeof d.run === "string" && d.run) st.run = d.run;
    }
    if (!st.question && p.get("q")) st.question = p.get("q").trim();
    return st;
  }
  function writeUrl() {
    try {
      const u = new URL(location.href);
      u.searchParams.set("s", encode(packed(state)));
      u.searchParams.delete("q");   // read once on entry, then it lives in s.question
      history.replaceState(history.state, "", u.pathname + u.search + u.hash);
    } catch (e) { /* no history API: the state still works for this page */ }
  }
  function url(path, s) { return path + "?s=" + encode(packed(s || state)); }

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
  const SWEEP_KEY = "sim-sweeps";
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
    return "/mir/doe?f=" + f + "&s=" + encode(packed(Object.assign({}, s || state, { run: null })));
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
    atmosphere: "Atmosphere", fan_on: "Cabin fan", hrr_kw: "Fire size", ext_position: "Extinguisher position",
    ext_agent: "Agent", ext_flow_l_s: "Flow", discharge_start_s: "Burst starts",
  };
  const AGENT_TEXT = { CO2: "CO₂", N2: "N₂", He: "He" };

  // Display text of one factor level. index = the run library index (for position labels).
  function levelText(f, v, index) {
    switch (f) {
      case "fan_on": return v ? "On" : "Off";
      case "atmosphere": return v === "moon" ? "Moon base" : "Mir cabin";
      case "hrr_kw": return v + " kW";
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

  let state = fromUrl();
  try { if (new URLSearchParams(location.search).has("q")) writeUrl(); } catch (e) { /* URL left as it is */ }

  window.SimState = {
    KNOBS, FIXED, get, set, on, url, saved, remember, sweeps, rememberSweep, sweepUrl, extAt, toQuery, encode, decode, encodeFactors, decodeFactors,
    esc, FACTOR_NAME, levelText, OUTCOME, outcomeColor,
  };
})();
