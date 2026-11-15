// Run library client (global SimLibrary): the index, its positions and levels, and the /api/sim
// lookups. Classic script; load after sim_state.js. Every async call rejects with an Error whose
// message is the server's detail.
//
//   load()               -> Promise<index>; fetched once, the same promise for every caller
//   index                the loaded index (null before load() resolves)
//   mock                 true once the index says mock or any response had X-Sim-Mock: 1
//   levels(factor)       index.factors[factor] copy (null = none level), null before load
//   positions()          [{id, label, about}] in ext_position level order; [] before load
//   positionLabel(id)    the position's label, "" if unknown
//   cachedRun(devices)   the done index run with exactly these Devices (every factor, SimState), null when none;
//                        undefined before load() resolves
//   cached(devices)      true | false, null before load (the same match as the server's exact lookup)
//   lookup(state)        POST /api/sim/run -> {status: "done"|"not_simulated", match: "exact"|null, run|null, mock}
//   nearest(state)       GET /api/sim/nearest (not used by Run, SA-3 D2)
//   sweep(factors)       POST /api/sim/sweep with {factor: [levels]} (factors, not a state)
//   run(id)              Promise<run with series>; fresh from the server unless the loaded copy is done
//   control(atmosphere)  Promise<done control run with series | null>
(function () {
  "use strict";

  let indexP = null, index = null, mockSeen = false;
  const runs = {};

  async function api(url, opts) {
    const r = await fetch(url, opts);
    if (r.headers.get("X-Sim-Mock") === "1") mockSeen = true;
    if (!r.ok) {
      let msg = r.status + " " + r.statusText;
      try { const j = await r.json(); if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch (e) {}
      throw new Error(msg);
    }
    return r.json();
  }
  const post = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

  // The run library index, fetched once; every caller gets the same promise.
  function load() {
    if (!indexP) {
      indexP = api("/api/sim/library").then((d) => { index = d; return d; }, (e) => { indexP = null; throw e; });
    }
    return indexP;
  }

  // index.factors[factor] (null = none), or null before load / for an unknown factor.
  function levels(factor) {
    const f = index && index.factors && index.factors[factor];
    return Array.isArray(f) ? f.slice() : null;
  }

  // [{id, label, about}] in the index's ext_position level order (positions missing there follow).
  function positions() {
    const all = (index && index.positions) || {};
    const order = (levels("ext_position") || []).filter((p) => p != null && all[p]);
    Object.keys(all).forEach((p) => { if (order.indexOf(p) < 0) order.push(p); });
    return order.map((id) => ({ id, label: all[id].label || "", about: all[id].about || "" }));
  }
  function positionLabel(id) {
    const p = index && index.positions && index.positions[id];
    return p ? p.label || "" : "";
  }

  // Exact cached run for a state: {status: "done"|"not_simulated", match, run, mock}.
  const lookup = (state) => post("/api/sim/run", SimState.toQuery(state));
  const nearest = (state) => api("/api/sim/nearest?" + new URLSearchParams(SimState.toQuery(state)));
  const sweep = (factors) => post("/api/sim/sweep", { factors });

  // The done run of the index whose setting equals devices on every factor (a run without burn_s / dm_hatch
  // has the cached family's 300 s / open, as on the server).
  function cachedRun(devices) {
    if (!index) return undefined;
    const want = JSON.stringify(SimState.devicesOf(devices));
    const moon = typeof window !== "undefined" && window.SimCase && window.SimCase.isMoon ? window.SimCase : null;   // Moon: atmosphere "moon", gravity is the one setting
    return (index.runs || []).find((r) => {
      const p = r.params || {};
      return r.status === "done" && p.atmosphere === (moon ? moon.atmosphere : SimState.FIXED.atmosphere) && JSON.stringify(SimState.devicesOf(p)) === want;
    }) || null;
  }
  const cached = (devices) => { const r = cachedRun(devices); return r === undefined ? null : !!r; };

  // A run is usable for a card only when it is done and has a heat-release series.
  const isDone = (r) => !!(r && r.status === "done" && r.series && Array.isArray(r.series.hrr) && r.series.hrr.length);

  // One run with its series: the index copy loaded with the page when that copy is done, else a fresh
  // GET /api/sim/run/{id} (so a run that finished after page load is not drawn from a stale copy).
  // Only done runs are cached.
  function run(id) {
    if (!runs[id]) {
      runs[id] = load().then((idx) => {
        const r = (idx.runs || []).find((x) => x.id === id);
        return isDone(r) ? r : api("/api/sim/run/" + encodeURIComponent(id));
      }).then((r) => { if (!isDone(r)) delete runs[id]; return r; }, (e) => { delete runs[id]; throw e; });
    }
    return runs[id];
  }

  // The done no-discharge control run (with series) of an atmosphere, else ext_control; null if none.
  async function control(atmosphere) {
    const idx = await load();
    const list = idx.runs || [];
    const c = list.find((r) => r.group === "control" && r.params && r.params.atmosphere === atmosphere)
      || list.find((r) => r.id === "ext_control");
    if (!c) return null;
    const full = await run(c.id);
    return isDone(full) ? full : null;
  }

  window.SimLibrary = {
    load, levels, positions, positionLabel, cachedRun, cached, lookup, nearest, sweep, run, control,
    get index() { return index; },
    get mock() { return mockSeen || !!(index && index.mock); },
  };
})();
