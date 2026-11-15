// Shared simulation state (global SimState): the one settings object every Mir screen reads and
// changes, the knob list and fixed values, the factor query for the run library, and the helpers
// the Mir pages share. Classic script; load before sim_library.js, sim_runcard.js and the page script.
//
//   state = {question: string, devices: {fan_on: bool, ext: {position, agent, flow_l_s} | null}, run: id | null}
(function () {
  "use strict";

  const KNOBS = ["ext_position"];
  const FIXED = Object.freeze({ atmosphere: "cabin", fan_on: true, hrr_kw: 20, ext_agent: "CO2", ext_flow_l_s: 20, discharge_start_s: 60 });

  const clone = (o) => JSON.parse(JSON.stringify(o));
  const defaults = () => ({ question: "", devices: { fan_on: FIXED.fan_on, ext: null }, run: null });

  let state = defaults();
  const subs = [];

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
    if (d.ext && d.ext.position) out.ext = extAt(d.ext.position);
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

  // Outcome classes (metrics.outcome): label, sort rank, badge class (mir.css), colour token.
  const OUTCOME = {
    out: { label: "Put out", rank: 0, badge: "out", color: "--ok" },
    relit: { label: "Knocked down, re-lit", rank: 1, badge: "relit", color: "--fire" },
    reduced: { label: "Reduced", rank: 2, badge: "reduced", color: "--reduced" },
    none: { label: "No effect", rank: 3, badge: "none", color: "--muted" },
  };
  const COLOR_FALLBACK = { "--ok": "#4cd08a", "--fire": "#ff7a3d", "--reduced": "#ffc65c", "--muted": "#8a8fa0" };
  function outcomeColor(key) {
    const o = OUTCOME[key], tok = o ? o.color : "--muted";
    const v = getComputedStyle(document.documentElement).getPropertyValue(tok).trim();
    return v || COLOR_FALLBACK[tok];
  }

  window.SimState = {
    KNOBS, FIXED, get, set, on, extAt, toQuery, encode, decode, encodeFactors, decodeFactors,
    esc, FACTOR_NAME, levelText, OUTCOME, outcomeColor,
  };
})();
