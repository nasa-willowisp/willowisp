/* MirSweep: the "Recommended experiment" sweep table on Main.
   MirSweep.mountRecommended(host, opts) -> {ask(), el}
     Draws a "Recommended experiment" button and, on click, asks /api/sim/recommend for a sweep
     around the current setting, shows it as an editable table and opens DoE on "Run sweep".
     opts (all optional): getState() -> {question, devices} (default SimState.get()),
     library (index object or promise; default SimLibrary.load() or /api/sim/library),
     button: false (Main calls ask() from its own control instead).
   MirSweep.mount(el, {library, spec, onRun(factors)}) -> {setSpec(spec), getFactors()}
     The table alone: knob rows from spec.factors (levels from the index), every other factor
     pinned to spec.fixed, a live run and missing count from /api/sim/sweep.
   Styles are injected once; classes use the .msw- prefix. Needs ww.css + mir.css. */
(function () {
  "use strict";

  const ORDER = ["ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s", "fan_on", "hrr_kw", "atmosphere"];
  const NAMES = {
    atmosphere: "Atmosphere", fan_on: "Cabin fan", hrr_kw: "Fire size", ext_position: "Nozzle position",
    ext_agent: "Agent", ext_flow_l_s: "Flow", discharge_start_s: "Discharge start",
  };
  const FIXED = { atmosphere: "cabin", fan_on: true, hrr_kw: 20, ext_agent: "CO2", ext_flow_l_s: 20, discharge_start_s: 60 };

  const CSS = `
.msw-host { display: flex; flex-direction: column; gap: 12px; }
.msw { display: flex; flex-direction: column; gap: 12px; }
.msw-title { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-weight: 600; font-size: 15px; }
.msw-src { font: 500 11px/1.5 var(--mono); padding: 2px 9px; border-radius: 999px; border: 1px solid var(--line-2); color: var(--muted); }
.msw-src.claude { color: var(--accent); border-color: var(--accent-line); background: var(--accent-soft); }
.msw-why { margin: 0; color: var(--ink-2); font-size: 13.5px; line-height: 1.5; }
.msw-ev { display: flex; gap: 6px; flex-wrap: wrap; }
.msw-ev a, .msw-ev span { font: 500 11.5px/1.5 var(--mono); padding: 2px 9px; border-radius: 999px; border: 1px solid var(--line-2); color: var(--ink-2); text-decoration: none; background: var(--sunk); }
.msw-ev a:hover { border-color: var(--accent-line); color: var(--accent); }
.msw-grid { border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
.msw-row { display: grid; grid-template-columns: 150px minmax(0, 1fr); gap: 6px 12px; align-items: center; padding: 8px 12px; border-bottom: 1px solid var(--line); }
.msw-row:last-child { border-bottom: 0; }
.msw-row.fixed { background: var(--sunk); }
.msw-name { color: var(--ink-2); font-weight: 500; font-size: 13px; }
.msw-chips { display: flex; gap: 6px; flex-wrap: wrap; }
.msw-fixed { color: var(--muted); font-size: 13px; }
.msw-count { font: 500 13px/1.4 var(--mono); color: var(--ink); }
.msw-count .dim { color: var(--muted); }
.msw-count .warn { color: #ffc65c; }
.msw-err { color: var(--warn); font-size: 13px; }
.msw-foot { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.msw-wait { color: var(--muted); font-size: 13px; }
@media (max-width: 560px) { .msw-row { grid-template-columns: 1fr; } }
`;

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const isNone = (v) => v == null || (typeof v === "string" && v.toLowerCase() === "none");
  const canon = (f, v) => (f === "ext_position" && isNone(v) ? null : v);
  const same = (a, b) => a === b || (a == null && b == null);
  const keyOf = (v) => (v == null ? "none" : String(v));
  const num = (n) => (Math.round(n * 100) / 100).toString();

  function levelLabel(f, v, lib) {
    switch (f) {
      case "atmosphere": return v === "moon" ? "Moon Base" : "Mir cabin";
      case "fan_on": return v ? "On" : "Off";
      case "hrr_kw": return num(v) + " kW";
      case "ext_position": return v == null ? "None" : String(v);
      case "ext_agent": return { CO2: "CO₂", N2: "N₂", He: "He" }[v] || String(v);
      case "ext_flow_l_s": return num(v) + " L/s";
      case "discharge_start_s": return num(v) + " s";
    }
    return String(v);
  }
  function levelTitle(f, v, lib) {
    if (f !== "ext_position") return "";
    if (v == null) return "No extinguisher";
    const p = lib && lib.positions && lib.positions[v];
    return p && p.label ? p.label : "";
  }

  function encodeFactors(f) {
    if (window.SimState && typeof window.SimState.encodeFactors === "function") return window.SimState.encodeFactors(f);
    return btoa(unescape(encodeURIComponent(JSON.stringify(f)))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function evidenceHref(e) {
    if (e && typeof e.href === "string" && /^\/[^/]/.test(e.href)) return e.href;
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

  // ---------------------------------------------------------------- the table
  function mount(el, opts) {
    injectCss();
    opts = opts || {};
    const lib = opts.library || {};
    const onRun = typeof opts.onRun === "function" ? opts.onRun : function () {};
    const state = { spec: {}, knobs: [], selected: {}, fixed: {}, rows: null, missing: 0, err: null, loading: false, mock: !!lib.mock };
    let timer = null, seq = 0;

    function levelsFor(f) {
      let lv = (lib.factors && Array.isArray(lib.factors[f]) ? lib.factors[f] : []).filter((v) => v == null || typeof v !== "object");
      if (f === "ext_position") {
        if (!lv.length) lv = Object.keys(lib.positions || {}).sort();
        lv = [null].concat(lv.filter((v) => v != null));
      }
      return lv.map((v) => canon(f, v));
    }

    function applySpec(spec) {
      state.spec = spec || {};
      const listed = state.spec.factors || {};
      state.knobs = ORDER.filter((f) => Array.isArray(listed[f]) && listed[f].length);
      state.selected = {};
      state.knobs.forEach((f) => {
        const sel = [];
        listed[f].forEach((v) => { v = canon(f, v); if (!sel.some((x) => same(x, v))) sel.push(v); });
        state.selected[f] = sel;
      });
      state.fixed = {};
      ORDER.forEach((f) => {
        if (state.knobs.includes(f)) return;
        const given = state.spec.fixed && f in state.spec.fixed ? state.spec.fixed[f] : undefined;
        state.fixed[f] = given !== undefined ? given : FIXED[f];
      });
    }

    // every factor: the knobs' chosen levels, the rest pinned; the no-extinguisher level is "none"
    function getFactors() {
      const out = {};
      ORDER.forEach((f) => {
        const lv = state.knobs.includes(f) ? state.selected[f] : [state.fixed[f]];
        out[f] = lv.map((v) => (f === "ext_position" && v == null ? "none" : v));
      });
      return out;
    }

    const root = document.createElement("div");
    root.className = "msw";
    el.innerHTML = "";
    el.appendChild(root);

    function render() {
      const spec = state.spec;
      const src = spec.source === "claude" ? ["claude", "Claude"] : ["", "Built-in rules"];
      const evid = Array.isArray(spec.evidence) ? spec.evidence : [];
      let h = `<div class="msw-title">Recommended experiment <span class="msw-src ${src[0]}" title="${esc(spec.note || "")}">${src[1]}</span></div>`;
      if (spec.rationale) h += `<p class="msw-why">${esc(spec.rationale)}</p>`;
      if (evid.length) {
        h += '<div class="msw-ev">' + evid.map((e) => {
          const href = evidenceHref(e), label = esc(e && e.psi), tip = esc(e && e.text);
          return href ? `<a href="${esc(href)}" title="${tip}">${label}</a>` : `<span title="${tip}">${label}</span>`;
        }).join("") + "</div>";
      }
      h += '<div class="msw-grid">';
      state.knobs.forEach((f) => {
        const sel = state.selected[f];
        const lv = levelsFor(f);
        sel.forEach((v) => { if (!lv.some((x) => same(x, v))) lv.push(v); });
        h += `<div class="msw-row"><div class="msw-name" id="msw-n-${f}">${NAMES[f]}</div><div class="msw-chips" role="group" aria-labelledby="msw-n-${f}">`;
        lv.forEach((v) => {
          const on = sel.some((x) => same(x, v));
          h += `<button type="button" class="mir-chip" data-f="${f}" data-v="${esc(keyOf(v))}" aria-pressed="${on}" title="${esc(levelTitle(f, v, lib))}">${esc(levelLabel(f, v, lib))}</button>`;
        });
        h += "</div></div>";
      });
      ORDER.forEach((f) => {
        if (state.knobs.includes(f)) return;
        h += `<div class="msw-row fixed"><div class="msw-name">${NAMES[f]}</div><div class="msw-fixed">${esc(levelLabel(f, state.fixed[f], lib))}</div></div>`;
      });
      h += "</div>";

      let count;
      const n = state.rows ? state.rows.length : 0;
      if (state.err) count = `<span class="msw-err" role="alert">${esc(state.err)}</span>`;
      else if (!state.rows) count = '<span class="dim">…</span>';
      else {
        const pending = state.rows.filter((r) => r.status !== "done").length;
        count = `${n} run${n === 1 ? "" : "s"}`;
        if (pending) count += ` <span class="dim">· ${pending} not computed yet</span>`;
        count += ` <span class="${state.missing ? "warn" : "dim"}">· ${state.missing} missing</span>`;
        if (state.loading) count += ' <span class="dim">· …</span>';
      }
      const off = !!state.err || !state.rows || n === 0;
      h += `<div class="msw-foot"><div class="msw-count" aria-live="polite">${count}${state.mock ? ' <span class="mir-badge mock">synthetic data</span>' : ""}</div>` +
        `<button type="button" class="mir-btn primary" data-run ${off ? "disabled" : ""}>Run sweep</button></div>`;

      const ae = document.activeElement;
      const focus = ae && root.contains(ae) && ae.dataset.f ? `[data-f="${ae.dataset.f}"][data-v="${ae.dataset.v}"]` : null;
      root.innerHTML = h;
      if (focus) { const t = root.querySelector(focus); if (t) t.focus(); }
    }

    root.addEventListener("click", (e) => {
      const t = e.target.closest("button");
      if (!t || !root.contains(t) || t.disabled) return;
      if (t.dataset.f) {
        const f = t.dataset.f;
        const v = levelsFor(f).concat(state.selected[f]).find((x) => keyOf(x) === t.dataset.v);
        const sel = state.selected[f];
        const i = sel.findIndex((x) => same(x, v));
        if (i >= 0) { if (sel.length > 1) sel.splice(i, 1); }   // at least one level stays
        else {
          sel.push(v);
          const order = levelsFor(f);
          sel.sort((a, b) => order.findIndex((x) => same(x, a)) - order.findIndex((x) => same(x, b)));
        }
        refresh();
      } else if (t.hasAttribute("data-run")) {
        try { onRun(getFactors()); } catch (err) { console.error(err); }
      }
    });

    function refresh() {
      state.loading = true;
      render();
      clearTimeout(timer);
      timer = setTimeout(query, 250);
    }

    async function query() {
      const my = ++seq;
      try {
        const r = await fetch("/api/sim/sweep", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ factors: getFactors() }) });
        let j = null;
        try { j = await r.json(); } catch (_) { j = null; }
        if (!r.ok) throw new Error((j && typeof j.detail === "string" && j.detail) || "the server answered " + r.status);
        if (my !== seq) return;
        state.mock = state.mock || r.headers.get("X-Sim-Mock") === "1";
        state.rows = Array.isArray(j.rows) ? j.rows : [];
        state.missing = j.missing_count != null ? j.missing_count : Array.isArray(j.missing) ? j.missing.length : 0;
        state.err = null;
      } catch (err) {
        if (my !== seq) return;
        state.err = "Could not count runs: " + (err && err.message ? err.message : "network error");
        state.rows = null;
      }
      state.loading = false;
      render();
    }

    applySpec(opts.spec);
    refresh();
    return { setSpec(spec) { applySpec(spec); refresh(); }, getFactors };
  }

  // ---------------------------------------------------------------- the Main mount point
  function defaultState() {
    if (window.SimState && typeof window.SimState.get === "function") return window.SimState.get();
    const q = new URLSearchParams(location.search).get("q");
    return { question: q ? q.trim() : "", devices: { fan_on: true, ext: null } };
  }

  function loadLibrary(given) {
    if (given) return Promise.resolve(given);
    if (window.SimLibrary && typeof window.SimLibrary.load === "function") return Promise.resolve(window.SimLibrary.load());
    return fetch("/api/sim/library").then((r) => { if (!r.ok) throw new Error("the run library answered " + r.status); return r.json(); });
  }

  function doeUrl(factors, st) {
    let base = "/mir/doe";
    if (window.SimState && typeof window.SimState.url === "function") {
      try { base = window.SimState.url("/mir/doe", st) || base; } catch (_) { base = "/mir/doe"; }
    }
    const u = new URL(base, location.origin);
    u.searchParams.set("f", encodeFactors(factors));
    if (st && st.question) u.searchParams.set("q", st.question);
    return u.pathname + u.search;
  }

  function mountRecommended(host, opts) {
    injectCss();
    opts = opts || {};
    const getState = typeof opts.getState === "function" ? opts.getState : defaultState;
    host.classList.add("msw-host");
    host.innerHTML = (opts.button === false ? "" : '<div><button type="button" class="mir-btn" data-rec>Recommended experiment</button></div>') +
      '<div data-panel hidden></div>';
    const btn = host.querySelector("[data-rec]");
    const panel = host.querySelector("[data-panel]");
    let table = null, seq = 0;

    async function ask() {
      const my = ++seq;
      const st = getState() || {};
      panel.hidden = false;
      if (btn) btn.disabled = true;
      if (!table) panel.innerHTML = '<div class="msw-wait">…</div>';
      try {
        const r = await fetch("/api/sim/recommend", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question: st.question || "", settings: { devices: st.devices || null } }) });
        let spec = null;
        try { spec = await r.json(); } catch (_) { spec = null; }
        if (!r.ok) throw new Error((spec && typeof spec.detail === "string" && spec.detail) || "the server answered " + r.status);
        const lib = await loadLibrary(opts.library);
        if (my !== seq) return;
        const onRun = (factors) => { location.href = doeUrl(factors, getState() || st); };
        if (table) table.setSpec(spec);
        else table = mount(panel, { library: lib, spec, onRun });
      } catch (e) {
        if (my !== seq) return;
        table = null;
        panel.innerHTML = `<div class="mir-note warn">Could not get a recommendation: ${esc(e && e.message)}</div>`;
      } finally {
        if (btn && my === seq) btn.disabled = false;
      }
    }

    if (btn) btn.addEventListener("click", ask);
    return { ask, el: host };
  }

  window.MirSweep = { mount, mountRecommended, doeUrl };
})();
