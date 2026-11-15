// Case selection of the sim lab (global SimCase). Classic script; load FIRST on every lab page (before sim_state.js).
//
// The page URL picks the case: ?case=moon (alias ?env=moon) is the Moon base; anything else, or nothing, is the Mir case
// (Kvant-1), which behaves exactly as before: for it SimCase is a set of no-ops (url() and key() return their argument,
// every hide.* is false, every config field is null) and window.fetch is not touched.
//
//   SimCase.id            "mir" | "moon"          SimCase.isMoon   boolean
//   SimCase.url(u)        u (a path or an absolute same-origin URL) with case=moon added when the page is the moon case and u
//                         is one of the lab's own: /api/sim/, /api/mir/, /mir/viewer, /mir/fields/, /mir/solve/ and the lab
//                         pages /mir/main, /mir/result, /mir/report, /mir/doe, /mir/dashboard, /lab. Use it for every iframe
//                         src, EventSource, link href and location change; fetch() is wrapped and does it itself.
//   SimCase.page(u)       the same as url()
//   SimCase.key(k)        the storage key k for this case: k for Mir (the keys stay as they are), k + ":moon" for Moon
//   SimCase.hide          {chat, agentCards, sweep, dashboard, resultPage, report}: parts of the page the case does not offer
//                         (Moon: all true in this pass; flip one to false to switch it on)
//   moon only (null for Mir): title (top bar chip), docTitle, viewerTitle, creditFoot, credits (HTML), welcome, examples,
//     gravity {factor, default, levels: [{v, text, title}]}, setup {sections: [{id, title, rows: [{factor, label, glow}]}]},
//     fixed {fan_on, hrr_kw, burn_s}, atmosphere, probes [{id, label, crew}], bcNames {surface: label}, historyLabel
(function () {
  "use strict";
  var w = window;
  var id = "mir", fromAlias = false;
  try {
    var p = new URLSearchParams(w.location.search);
    var c = (p.get("case") || "").toLowerCase(), e = (p.get("env") || "").toLowerCase();
    if (c === "moon") id = "moon";
    else if (!c && e === "moon") { id = "moon"; fromAlias = true; }
  } catch (err) { /* no URL: the Mir case */ }
  var moon = id === "moon";

  // ---- the URLs the case owns
  var PREFIXES = ["/api/sim", "/api/mir", "/mir/viewer", "/mir/fields", "/mir/solve", "/mir/main", "/mir/result", "/mir/report", "/mir/doe", "/mir/dashboard", "/lab"];
  function owned(path) {
    for (var i = 0; i < PREFIXES.length; i++) if (path === PREFIXES[i] || path.indexOf(PREFIXES[i] + "/") === 0) return true;
    return false;
  }
  function url(u) {
    if (!moon || typeof u !== "string" || !u) return u;
    try {
      var abs = new URL(u, w.location.href);
      if (abs.origin !== w.location.origin || !owned(abs.pathname) || abs.searchParams.has("case")) return u;
      abs.searchParams.set("case", "moon");
      return /^[a-z][a-z0-9+.-]*:/i.test(u) || u.indexOf("//") === 0 ? abs.href : abs.pathname + abs.search + abs.hash;
    } catch (err) { return u; }
  }

  // ---- Mir: no-ops
  if (!moon) {
    w.SimCase = {
      id: "mir", isMoon: false, url: url, page: url, key: function (k) { return k; },
      hide: { chat: false, agentCards: false, sweep: false, dashboard: false, resultPage: false, report: false },
      title: null, docTitle: null, viewerTitle: null, creditFoot: null, credits: null, welcome: null, examples: null,
      gravity: null, setup: null, fixed: null, atmosphere: null, probes: null, bcNames: null, historyLabel: null,
    };
    return;
  }

  // ---- Moon: requests carry case=moon
  if (typeof w.fetch === "function") {
    var raw = w.fetch;
    w.fetch = function (input, init) {
      try {
        if (typeof input === "string") input = url(input);
        else if (typeof URL !== "undefined" && input instanceof URL) input = new URL(url(input.href));
        else if (typeof Request !== "undefined" && input instanceof Request) { var u2 = url(input.url); if (u2 !== input.url) input = new Request(u2, input); }
      } catch (err) { /* the request goes out as it is */ }
      return raw.call(this, input, init);
    };
  }
  // the page URL itself keeps case=moon (an ?env=moon entry is rewritten once), so a reload or a copied link stays Moon
  if (fromAlias) {
    try {
      var cur = new URL(w.location.href);
      cur.searchParams.delete("env"); cur.searchParams.set("case", "moon");
      w.history.replaceState(w.history.state, "", cur.pathname + cur.search + cur.hash);
    } catch (err) { /* the alias still selects the case on reload */ }
  }

  var LEVELS = [
    { v: 1.62, text: "Moon 1.62 m/s²", title: "Lunar surface gravity, 1.62 m/s²" },
    { v: 0, text: "Orbit 0", title: "Free fall (orbital station), 0 m/s²" },
    { v: 9.81, text: "Earth 9.81", title: "Earth gravity, 9.81 m/s²" },
  ];
  var cfg = {
    id: "moon", isMoon: true, url: url, page: url, key: function (k) { return k + ":moon"; },
    hide: { chat: false, agentCards: true, sweep: true, dashboard: true, resultPage: true, report: true },
    title: "Moon base · lunar habitat",
    docTitle: "Willowisp · Moon base fire lab",
    viewerTitle: "Moon base 3D view",
    historyLabel: "Moon",
    creditFoot: "Habitat exterior: NASA Habitat Demonstration Unit model",
    credits: "<p>Habitat exterior: NASA Habitat Demonstration Unit 3D model (NASA 3D Resources), display only. Interior model and lunar surface: Willowisp.</p><p>Flight-test data: NASA PSI. Simulations: Willowisp (FDS 6).</p>",
    welcome: "Ask anything about fire safety in this lunar habitat. Change gravity in Setup, then press Run.",
    examples: ["How does lower gravity change the way smoke rises in the habitat?", "Does smoke reach the airlock hatch sooner on the Moon than on Earth?"],
    atmosphere: "moon",
    fixed: { fan_on: true, hrr_kw: 20, burn_s: 300 },
    gravity: { factor: "gravity_m_s2", default: 1.62, levels: LEVELS },
    setup: { sections: [{ id: "experiment", title: "Experiment", rows: [{ factor: "gravity_m_s2", label: "Gravity", glow: "gravity" }] }] },
    probes: [
      { id: "above_fire", label: "Above the fire" }, { id: "stair_top", label: "Stairwell top" }, { id: "upper_ceiling", label: "Upper ceiling" },
      { id: "upper_crew", label: "Upper level, head height", crew: true }, { id: "airlock_hatch", label: "Airlock hatch", crew: true },
      { id: "lower_center", label: "Lower level centre" },
    ],
    bcNames: { BURNER: "Fire", HVAC_SUPPLY: "Supply", HVAC_RETURN: "Return", OPEN: "Relief" },
  };
  w.SimCase = cfg;
  try { if (cfg.docTitle) document.title = cfg.docTitle; } catch (err) { /* title stays */ }
})();
