// Run library client (global SimLibrary): the index, its positions and levels, and the /api/sim
// lookups. Classic script; load after sim_state.js. Errors reject with the server's detail.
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

  // One run with its series: from the loaded index when it carries series, else the run route.
  function run(id) {
    if (!runs[id]) {
      runs[id] = load().then((idx) => {
        const r = (idx.runs || []).find((x) => x.id === id);
        return r && r.series ? r : api("/api/sim/run/" + encodeURIComponent(id));
      }).catch((e) => { delete runs[id]; throw e; });
    }
    return runs[id];
  }

  // The no-discharge control run (with series) of an atmosphere, else ext_control; null if none.
  async function control(atmosphere) {
    const idx = await load();
    const list = idx.runs || [];
    const c = list.find((r) => r.group === "control" && r.params && r.params.atmosphere === atmosphere)
      || list.find((r) => r.id === "ext_control");
    return c ? run(c.id) : null;
  }

  window.SimLibrary = {
    load, levels, positions, positionLabel, lookup, nearest, sweep, run, control,
    get index() { return index; },
    get mock() { return mockSeen || !!(index && index.mock); },
  };
})();
