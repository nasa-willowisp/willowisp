// Viewer bridge: mounts the Kvant-1 3D viewer (/mir/viewer/?embed=1) in an element and wraps its
// postMessage API. No dependency on other sim modules. Contract: simulation/mir/library/README.md §5.
//
//   const v = SimViewer.mount(host, {scenario, q});   // host sets the size
//   v.highlight(positionId | null); v.setPosition({u, v, w, aim}); v.setScenario(id | null); v.setQuantity("temp"|"smoke"|"both");
//   v.setCandidates([{id, u, v, w, aim, label}] | null, activeId);   // the agent's proposed nozzles in the 3D view; on("pickCandidate", fn(id))
//   v.setJet({agent, flow} | null);   // the jet arrow at the nozzle: length by flow, colour by agent (null: the default arrow)
//   v.setCoreHatch("open" | "closed" | null);   // the core-module hatch: outline, filled disc, or not drawn
//   v.setAnnot({fan, start_s, soyuz});   // the agent view's labels: fan on/off, discharge start (s), Soyuz descent hatch "open"|"closed"
//   v.setTime(t);   // seconds; the 3D view shows the nearest snapshot, kept for the next run; does not call on("time")
//   v.glow("fire" | "burn" | "fan" | "ext" | "agent" | "core_hatch" | "soyuz_hatch" | null);   // a pulsing halo on that thing
//                   // in 3D and its label emphasised ("burn" = fire; "ext"/"agent" = the nozzle when one is shown); null clears
//   v.placeMode(on);   // nozzle placement: while on, a click in the 3D view gives on("placePoint", fn({xyz: [x, y, z]})),
//                      // world metres (x along the module from the core hatch, z up), the clicked surface backed off 0.25 m
//                      // into the cabin air, not validated; Esc in the view turns it off and gives on("placeCancel")
//   v.has3d(id); v.status;   // "checking" | "missing" | "loading" | "ready"
//   const off = v.on("ready" | "loaded" | "pick" | "missing" | "time" | "pickCandidate" | "placePoint" | "placeCancel", fn); v.destroy();
//   Wire: parent -> viewer mir:glow {what}, mir:placeMode {on}; viewer -> parent mir:placePoint {xyz}, mir:placeCancel {}
(function () {
  "use strict";
  const ID_RE = /^[A-Za-z0-9_.+-]{1,128}$/;   // the wanted scenario is sent on ready, not put in the URL
  const EVENTS = ["ready", "loaded", "pick", "missing", "time", "pickCandidate", "placePoint", "placeCancel"];
  const IN = { "mir:ready": "ready", "mir:loaded": "loaded", "mir:pick": "pick", "mir:time": "time", "mir:pickCandidate": "pickCandidate",
    "mir:placePoint": "placePoint", "mir:placeCancel": "placeCancel" };
  const GLOW = ["fire", "burn", "fan", "ext", "agent", "core_hatch", "soyuz_hatch"];

  function el(tag, css, text) {
    const e = document.createElement(tag);
    if (css) e.style.cssText = css;
    if (text) e.textContent = text;
    return e;
  }

  function mount(host, opts) {
    opts = opts || {};
    const subs = {}; EVENTS.forEach(k => { subs[k] = []; });
    const want = { scenario: undefined, ext: undefined, q: undefined, time: undefined, jet: undefined, hatch: undefined, cands: undefined, annot: undefined, glow: undefined, place: undefined };
    let ready = null, frame = null, alive = true, status = "checking";
    if (opts.scenario !== undefined && opts.scenario !== null) want.scenario = String(opts.scenario);
    if (opts.q) want.q = opts.q;
    const defaultQ = opts.q || null;

    const box = el("div", "position:relative;width:100%;height:100%;min-height:inherit;background:var(--bg,#0b0c10);overflow:hidden");
    // top right: the viewer's own controls sit at the top left
    const note = el("div", "position:absolute;right:12px;top:12px;z-index:2;font:500 12px/1.4 var(--mono,ui-monospace,monospace);" +
      "color:var(--muted,#868a96);background:color-mix(in srgb,var(--bg,#0b0c10) 85%,transparent);padding:4px 8px;border-radius:4px;pointer-events:none");
    note.hidden = true;
    box.appendChild(note);
    host.replaceChildren(box);

    function emit(kind, data) {
      subs[kind].slice().forEach(fn => { try { fn(data); } catch (e) { setTimeout(() => { throw e; }); } });
    }
    function send(msg) {
      if (!frame || !frame.contentWindow) return;
      try { frame.contentWindow.postMessage(msg, location.origin); } catch (e) { /* frame gone */ }
    }
    function setNote(text) { note.textContent = text || ""; note.hidden = !text; }
    function sendScenario() {
      if (want.scenario === undefined || !ready) return;
      const id = want.scenario;
      if (id !== null && ready.scenarios.indexOf(id) < 0) { send({ type: "mir:setScenario", id: null }); setNote("No 3D result"); return; }
      setNote("");
      send({ type: "mir:setScenario", id });
    }
    function sendExt() {
      if (want.ext === undefined || !ready) return;
      if (want.ext && typeof want.ext === "object") send(Object.assign({ type: "mir:setPosition" }, want.ext));
      else send({ type: "mir:highlight", position: want.ext });
    }
    function sendJet() {
      if (want.jet === undefined || !ready) return;
      send(want.jet ? { type: "mir:setJet", agent: want.jet.agent, flow: want.jet.flow } : { type: "mir:setJet", agent: null });
    }
    function sendAnnot() { if (want.annot && ready) send(Object.assign({ type: "mir:setAnnot" }, want.annot)); }
    function sendHatch() { if (want.hatch !== undefined && ready) send({ type: "mir:setCoreHatch", state: want.hatch }); }
    function sendCands() { if (want.cands !== undefined && ready) send({ type: "mir:setCandidates", list: want.cands ? want.cands.list : null, active: want.cands ? want.cands.active : null }); }
    function sendTime() { if (typeof want.time === "number" && ready) send({ type: "mir:setTime", t: want.time }); }
    function sendQ() { if (want.q && ready) send({ type: "mir:setQuantity", q: want.q }); }
    function sendGlow() { if (want.glow !== undefined && ready) send({ type: "mir:glow", what: want.glow }); }
    function sendPlace() { if (want.place !== undefined && ready) send({ type: "mir:placeMode", on: want.place }); }

    function onMessage(e) {
      if (!frame || e.source !== frame.contentWindow || e.origin !== location.origin) return;
      const d = e.data;
      if (!d || typeof d !== "object" || !Object.prototype.hasOwnProperty.call(IN, d.type)) return;
      if (d.type === "mir:ready") {
        ready = {
          scenarios: Array.isArray(d.scenarios) ? d.scenarios.filter(s => typeof s === "string") : [],
          positions: Array.isArray(d.positions) ? d.positions.filter(s => typeof s === "string") : [],
        };
        status = "ready";
        sendExt(); sendJet(); sendHatch(); sendAnnot(); sendQ(); sendScenario(); sendTime(); sendCands(); sendGlow(); sendPlace();
        emit("ready", { scenarios: ready.scenarios.slice(), positions: ready.positions.slice() });
      } else if (d.type === "mir:time") {
        if (typeof d.t === "number" && isFinite(d.t)) { want.time = d.t; emit("time", d.t); }
      } else if (d.type === "mir:loaded") {
        sendTime();   // the viewer restarts a different run at 0; the time on screen elsewhere wins
        if (d.error) setNote("No 3D result");
        emit("loaded", { id: d.id, frames: d.frames, error: d.error });
      } else if (d.type === "mir:pickCandidate") {
        if (typeof d.id === "string") { if (want.cands) want.cands.active = d.id; emit("pickCandidate", d.id); }
      } else if (d.type === "mir:placePoint") {
        const p = d.xyz;
        if (Array.isArray(p) && p.length === 3 && p.every(x => typeof x === "number" && isFinite(x))) emit("placePoint", { xyz: p.slice() });
      } else if (d.type === "mir:placeCancel") {
        want.place = false; emit("placeCancel");   // the viewer has left place mode itself
      } else if (d.type === "mir:pick") {
        if (d.position !== undefined) { want.ext = d.position; emit("pick", d.position); }
      }
    }

    function showMissing() {
      if (!alive) return;
      status = "missing";
      box.appendChild(el("div", "position:absolute;inset:0;display:flex;align-items:center;justify-content:center;" +
        "color:var(--muted,#868a96);font:500 13px/1.4 var(--sans,system-ui,sans-serif)", "3D view not available"));
      emit("missing");
    }
    function viewerBg() {   // the host's --viewer-bg as "rrggbb", or ""
      const bg = getComputedStyle(host).getPropertyValue("--viewer-bg").trim();
      return /^#[0-9a-f]{6}$/i.test(bg) ? bg.slice(1) : "";
    }
    // the sim screens' theme toggle (sim_shell.js fires "sim-theme"): the scene takes the new background without a reload
    function onTheme() { const bg = viewerBg(); if (bg) send({ type: "mir:setBg", bg }); }
    function showViewer() {
      if (!alive) return;
      status = "loading";
      const p = new URLSearchParams({ embed: "1" });
      if (want.q) p.set("q", want.q);
      // the host page's --viewer-bg (black space, or the light theme's grey) becomes the scene background; without it the viewer keeps its dark
      const bg = viewerBg();
      if (bg) p.set("bg", bg);
      frame = el("iframe", "position:absolute;inset:0;width:100%;height:100%;border:0;display:block;background:var(--bg,#0b0c10)");
      const sc = window.SimCase;
      frame.title = sc && sc.viewerTitle ? sc.viewerTitle : "Kvant-1 3D view";
      frame.src = (sc ? sc.url : (u) => u)("/mir/viewer/?" + p.toString());
      box.insertBefore(frame, note);
    }

    window.addEventListener("message", onMessage);
    window.addEventListener("sim-theme", onTheme);
    fetch("/api/sim/viewer", { headers: { Accept: "application/json" } })
      .then(r => (r.ok ? r.json() : null))
      .then(j => { if (j && j.built) showViewer(); else showMissing(); })
      .catch(showMissing);

    return {
      get status() { return status; },
      setScenario(id) {
        if (id !== null && (typeof id !== "string" || !ID_RE.test(id))) id = null;
        // a different run starts from the default quantity (the viewer itself restarts the time at 0)
        const changed = id !== want.scenario;
        want.scenario = id;
        if (changed && defaultQ) { want.q = defaultQ; sendQ(); }
        sendScenario();
        if (id === null) setNote("");
      },
      highlight(position) { want.ext = typeof position === "string" ? position : null; sendExt(); },
      setPosition(p) {
        if (!p || ![p.u, p.v, p.w].every(x => typeof x === "number" && isFinite(x))) return;
        want.ext = { u: p.u, v: p.v, w: p.w, aim: p.aim || "auto" }; sendExt();
      },
      // the agent's proposed nozzles: [{id, u, v, w, aim, label}] (u, v, w in metres from the candle face); null clears them
      setCandidates(list, active) { want.cands = Array.isArray(list) ? { list: list.slice(0, 8), active: active || null } : null; sendCands(); },
      setJet(j) {
        want.jet = j && typeof j.agent === "string" && typeof j.flow === "number" && isFinite(j.flow) ? { agent: j.agent, flow: j.flow } : null;
        sendJet();
      },
      setAnnot(o) {
        if (!o || typeof o !== "object") return;
        const a = {};
        if (typeof o.fan === "boolean") a.fan = o.fan;
        if (o.start_s === null || (typeof o.start_s === "number" && isFinite(o.start_s))) a.start_s = o.start_s;
        if (o.soyuz === "open" || o.soyuz === "closed") a.soyuz = o.soyuz;
        want.annot = a; sendAnnot();
      },
      setCoreHatch(state) { want.hatch = state === "open" || state === "closed" ? state : null; sendHatch(); },
      setQuantity(q) { if (q === "temp" || q === "smoke" || q === "both") { want.q = q; sendQ(); } },
      setTime(t) { if (typeof t !== "number" || !isFinite(t)) return; want.time = t; sendTime(); },
      glow(what) { want.glow = typeof what === "string" && GLOW.indexOf(what) >= 0 ? what : null; sendGlow(); },
      placeMode(on) { want.place = !!on; sendPlace(); },
      has3d(id) { return !!ready && ready.scenarios.indexOf(id) >= 0; },
      on(kind, fn) {
        if (!subs[kind] || typeof fn !== "function") return () => {};
        subs[kind].push(fn);
        return () => { subs[kind] = subs[kind].filter(f => f !== fn); };
      },
      destroy() {
        alive = false;
        window.removeEventListener("message", onMessage);
        window.removeEventListener("sim-theme", onTheme);
        EVENTS.forEach(k => { subs[k] = []; });
        if (box.parentNode) box.parentNode.removeChild(box);
        frame = null;
      },
    };
  }

  window.SimViewer = { mount };
})();
