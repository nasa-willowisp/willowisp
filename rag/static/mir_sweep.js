/* MirSweep: editable parameter table for the "recommended experiment" sweep.
   MirSweep.mount(el, {library, settings, spec, onRun(factors)}) -> {setSpec(spec), getFactors()}
   Styles are injected once, all classes use the .msw- prefix. Needs ww.css + mir.css. */
(function () {
  "use strict";

  const ORDER = ["atmosphere", "fan_on", "hrr_kw", "ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s"];
  const NAMES = {
    atmosphere: "Environment", fan_on: "Cabin fan", hrr_kw: "Fire size", ext_position: "Extinguisher position",
    ext_agent: "Agent", ext_flow_l_s: "Flow", discharge_start_s: "Discharge time",
  };
  const EXT_DEPENDENT = ["ext_agent", "ext_flow_l_s", "discharge_start_s"];
  const SUB = { ext_position: "none" };
  const PREVIEW_ROWS = 6;

  const CSS = `
.msw { display: flex; flex-direction: column; gap: 14px; }
.msw-head { display: flex; flex-direction: column; gap: 6px; }
.msw-title { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-weight: 600; font-size: 15px; }
.msw-src { font: 500 11px/1.5 var(--mono); padding: 2px 9px; border-radius: 999px; border: 1px solid var(--line-2); color: var(--muted); }
.msw-src.claude { color: var(--accent); border-color: var(--accent-line); background: var(--accent-soft); }
.msw-why { margin: 0; color: var(--ink-2); font-size: 13.5px; line-height: 1.5; }
.msw-ev { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 3px; font-size: 12.5px; color: var(--muted); }
.msw-ev a { font-family: var(--mono); color: var(--accent); text-decoration: none; }
.msw-ev a:hover { text-decoration: underline; }
.msw-grid { border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
.msw-row { display: grid; grid-template-columns: 170px minmax(0, 1fr); gap: 6px 12px; align-items: center; padding: 9px 12px; border-bottom: 1px solid var(--line); }
.msw-row:last-child { border-bottom: 0; }
.msw-row.fixed { background: var(--sunk); }
.msw-name { color: var(--ink-2); font-weight: 500; font-size: 13px; }
.msw-chips { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
.msw-fixed { color: var(--muted); font-size: 13px; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.msw-fixed b { color: var(--ink-2); font-weight: 500; }
.msw-link { background: none; border: 0; padding: 0; color: var(--accent); font: 500 12px var(--sans); cursor: pointer; text-decoration: underline; }
.msw-link:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.msw-count { font: 500 13px/1.4 var(--mono); color: var(--ink); }
.msw-count .dim { color: var(--muted); }
.msw-count .warn { color: #ffc65c; }
.msw-err { color: var(--warn); font-size: 13px; }
.msw-foot { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.msw-prev { border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
.msw-prev .mir-table td, .msw-prev .mir-table th { padding: 6px 10px; }
.msw-prev .mir-table tbody tr { cursor: default; }
.msw-more { padding: 6px 10px; border-top: 1px solid var(--line); }
@media (max-width: 560px) { .msw-row { grid-template-columns: 1fr; } }
`;

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const same = (a, b) => (a == null && b == null) || a === b;
  const keyOf = (v) => (v == null ? "null" : String(v));
  const num = (n) => (Math.round(n * 100) / 100).toString();

  function levelLabel(factor, v, lib) {
    switch (factor) {
      case "atmosphere": return v === "moon" ? "Moon Base" : "Mir cabin";
      case "fan_on": return v ? "On" : "Off";
      case "hrr_kw": return num(v) + " kW";
      case "ext_position": {
        if (v == null) return "None (no extinguisher)";
        const p = lib && lib.positions && lib.positions[v];
        return p && p.label ? v + " · " + p.label : v;
      }
      case "ext_agent": return { CO2: "CO₂", N2: "N₂", He: "He" }[v] || String(v);
      case "ext_flow_l_s": return num(v) + " L/s";
      case "discharge_start_s": return num(v) + " s";
    }
    return String(v);
  }

  function statusBadge(r) {
    const s = r.status;
    if (s === "done") {
      const o = r.metrics && r.metrics.outcome;
      const map = { out: ["out", "Put out"], relit: ["relit", "Knocked down, re-lit"], reduced: ["reduced", "Reduced"], none: ["none", "No effect"] };
      if (o && map[o]) return `<span class="mir-badge ${map[o][0]}">${map[o][1]}</span>`;
      return '<span class="mir-badge out">Computed</span>';
    }
    if (s === "running" || s === "failed") return '<span class="mir-badge pending">Running</span>';
    return '<span class="mir-badge pending">Not computed yet</span>';
  }

  function injectCss() {
    if (document.getElementById("msw-style")) return;
    const st = document.createElement("style");
    st.id = "msw-style";
    st.textContent = CSS;
    document.head.appendChild(st);
  }

  function mount(el, opts) {
    injectCss();
    opts = opts || {};
    const lib = opts.library || {};
    const libFactors = lib.factors || {};
    const settings = opts.settings || {};
    const onRun = typeof opts.onRun === "function" ? opts.onRun : function () {};

    // Value of each factor in the user's current settings.
    const ext = settings.ext || null;
    const current = {
      atmosphere: settings.env === "moon" ? "moon" : "cabin",
      fan_on: settings.fan_on !== false,
      hrr_kw: settings.hrr_kw != null ? settings.hrr_kw : 20,
      ext_position: ext ? ext.position : null,
      ext_agent: ext ? ext.agent : null,
      ext_flow_l_s: ext ? ext.flow_l_s : null,
      discharge_start_s: ext ? ext.start_s : null,
    };

    function levelsFor(f) {
      let lv = Array.isArray(libFactors[f]) ? libFactors[f].slice() : [];
      if (f === "atmosphere" && !lv.length) lv = ["cabin", "moon"];
      if (f === "fan_on" && !lv.length) lv = [true, false];
      if (f === "ext_position" && !lv.includes(null)) lv.unshift(null);
      if (current[f] != null || f === "ext_position") {
        if (!lv.some((x) => same(x, current[f]))) lv.push(current[f]);
      }
      return lv;
    }

    const state = {
      spec: null,
      editable: {},   // factor -> true when shown as chips
      selected: {},   // factor -> array of chosen levels
      rows: null, missing: 0, total: 0, err: null, loading: false, expanded: false, mock: false,
    };
    let timer = null, seq = 0;

    function applySpec(spec) {
      state.spec = spec || {};
      state.editable = {};
      state.selected = {};
      const listed = (spec && spec.factors) || {};
      ORDER.forEach((f) => {
        if (!(f in listed) || !Array.isArray(listed[f]) || !listed[f].length) return;
        const avail = levelsFor(f);
        const want = listed[f].map((v) => (f === "ext_position" && v === "none" ? null : v));
        // keep spec levels even when the library lacks them; the live count then reports them as not in the library
        const sel = want.filter((v, i) => want.findIndex((x) => same(x, v)) === i);
        sel.forEach((v) => { if (!avail.some((x) => same(x, v))) avail.push(v); });
        state.editable[f] = true;
        state.selected[f] = sel;
      });
    }

    function onlyNone() {
      const sel = state.selected.ext_position;
      const pos = state.editable.ext_position ? sel : [current.ext_position];
      return pos.length > 0 && pos.every((v) => v == null);
    }

    // Full factors: every factor present; ext_agent/flow/start omitted when no extinguisher at all.
    function getFactors() {
      const out = {};
      const noExt = onlyNone();
      ORDER.forEach((f) => {
        if (noExt && EXT_DEPENDENT.includes(f)) return;
        if (state.editable[f]) out[f] = state.selected[f].slice();
        else if (EXT_DEPENDENT.includes(f) && current[f] == null) {
          // settings has no extinguisher but the sweep adds positions: use library defaults as the single level
          const lv = levelsFor(f);
          const dflt = f === "ext_agent" ? "CO2" : f === "ext_flow_l_s" ? 20 : 60;
          out[f] = [lv.some((x) => same(x, dflt)) ? dflt : lv[0]];
        } else out[f] = [current[f]];
      });
      return out;
    }

    function pinnedLabel(f) {
      if (EXT_DEPENDENT.includes(f) && current[f] == null) {
        const d = getFactors()[f];
        return d ? levelLabel(f, d[0], lib) : "n/a";
      }
      return levelLabel(f, current[f], lib);
    }

    // ---------- rendering
    const root = document.createElement("div");
    root.className = "msw";
    el.innerHTML = "";
    el.appendChild(root);

    function render() {
      const spec = state.spec || {};
      const src = spec.source === "claude" ? ["claude", "Claude"] : ["", "Built-in rules"];
      const evid = Array.isArray(spec.evidence) ? spec.evidence : [];
      const noExt = onlyNone();
      let h = `<div class="msw-head"><div class="msw-title">Recommended experiment <span class="msw-src ${src[0]}">${src[1]}</span></div>`;
      if (spec.rationale) h += `<p class="msw-why">${esc(spec.rationale)}</p>`;
      if (evid.length) {
        h += '<ul class="msw-ev">' + evid.map((e) => {
          const id = e && e.psi ? String(e.psi) : "";
          const link = /^[A-Za-z0-9_-]+$/.test(id) ? `<a href="/tower/${esc(id)}">${esc(id)}</a>` : esc(id);
          return `<li>${link} · ${esc(e && e.text)}</li>`;
        }).join("") + "</ul>";
      }
      h += "</div>";

      if (noExt && EXT_DEPENDENT.some((f) => state.editable[f])) {
        h += '<div class="mir-note warn">Agent, flow and discharge time only count once an extinguisher position is selected.</div>';
      }
      h += '<div class="msw-grid">';
      ORDER.forEach((f) => {
        if (noExt && EXT_DEPENDENT.includes(f) && !state.editable[f]) {
          h += `<div class="msw-row fixed"><div class="msw-name">${NAMES[f]}</div><div class="msw-fixed">Not used when there is no extinguisher</div></div>`;
          return;
        }
        if (state.editable[f]) {
          const sel = state.selected[f];
          const lv = levelsFor(f);
          sel.forEach((v) => { if (!lv.some((x) => same(x, v))) lv.push(v); });
          h += `<div class="msw-row"><div class="msw-name" id="msw-n-${f}">${NAMES[f]}</div><div class="msw-chips" role="group" aria-labelledby="msw-n-${f}">`;
          lv.forEach((v) => {
            const on = sel.some((x) => same(x, v));
            const cls = "mir-chip" + (f === "ext_agent" ? " agent" : "");
            h += `<button type="button" class="${cls}" data-f="${f}" data-v="${esc(keyOf(v))}" aria-pressed="${on}">${esc(levelLabel(f, v, lib))}</button>`;
          });
          h += "</div></div>";
        } else {
          h += `<div class="msw-row fixed"><div class="msw-name">${NAMES[f]}</div><div class="msw-fixed"><span>fixed: <b>${esc(pinnedLabel(f))}</b></span>` +
            `<button type="button" class="msw-link" data-vary="${f}" aria-label="Vary ${NAMES[f]}">vary</button></div></div>`;
        }
      });
      h += "</div>";

      // live count
      const n = state.rows ? state.rows.length : 0;
      const computed = state.rows ? state.rows.filter((r) => r.status === "done").length : 0;
      let count;
      if (state.err) count = `<span class="msw-err" role="alert">${esc(state.err)}</span>`;
      else if (!state.rows) count = '<span class="dim">Counting runs…</span>';
      else {
        const pend = n - computed;
        const parts = [`${n} run${n === 1 ? "" : "s"}`];
        if (computed === n) parts.push(n === 1 ? "computed" : "all computed");
        else if (computed === 0) parts.push("not computed yet");
        else parts.push(`${computed} computed`, `${pend} not computed yet`);
        count = parts.join(" · ");
        if (state.missing > 0) count += ` <span class="warn">· ${state.missing} combination${state.missing === 1 ? " has" : "s have"} no precomputed run</span>`;
        if (state.loading) count += ' <span class="dim">· updating…</span>';
      }
      const empty = state.err || !state.rows || n === 0;
      h += `<div class="msw-foot"><div class="msw-count" aria-live="polite">${count}${state.mock ? ' <span class="mir-badge mock">synthetic data</span>' : ""}</div>` +
        `<button type="button" class="mir-btn primary" data-run ${empty ? "disabled" : ""}>Run sweep (${state.rows ? n : 0})</button></div>`;

      if (state.rows && n) {
        const shown = state.expanded ? state.rows : state.rows.slice(0, PREVIEW_ROWS);
        h += '<div class="msw-prev"><div class="mir-table-wrap"><table class="mir-table"><thead><tr><th>Run</th><th>Status</th></tr></thead><tbody>' +
          shown.map((r) => `<tr><td>${esc(r.label || r.id)}</td><td>${statusBadge(r)}</td></tr>`).join("") + "</tbody></table></div>";
        if (n > PREVIEW_ROWS) {
          h += `<div class="msw-more"><button type="button" class="msw-link" data-more>${state.expanded ? "Show fewer" : "Show all " + n + " runs"}</button></div>`;
        }
        h += "</div>";
      }
      // keep keyboard focus across re-renders
      const ae = document.activeElement;
      const focusKey = ae && root.contains(ae) ? (ae.dataset.f ? "f:" + ae.dataset.f + ":" + ae.dataset.v : ae.dataset.more !== undefined ? "more" : null) : null;
      root.innerHTML = h;
      if (focusKey) {
        const sel = focusKey === "more" ? "[data-more]" : `[data-f="${focusKey.split(":")[1]}"][data-v="${focusKey.split(":").slice(2).join(":")}"]`;
        const t = root.querySelector(sel);
        if (t) t.focus();
      }
    }

    root.addEventListener("click", (e) => {
      const t = e.target.closest("button");
      if (!t || !root.contains(t) || t.disabled) return;
      if (t.dataset.f) {
        const f = t.dataset.f;
        const lv = levelsFor(f).concat(state.selected[f]);
        const v = lv.find((x) => keyOf(x) === t.dataset.v);
        const sel = state.selected[f];
        const i = sel.findIndex((x) => same(x, v));
        if (i >= 0) { if (sel.length > 1) sel.splice(i, 1); }   // at least one level stays selected
        else sel.push(v);
        refresh();
      } else if (t.dataset.vary) {
        const f = t.dataset.vary;
        state.editable[f] = true;
        let start = current[f];
        if (start == null && f !== "ext_position") start = getFactors()[f] ? getFactors()[f][0] : levelsFor(f)[0];
        state.selected[f] = [start];
        refresh();
      } else if (t.hasAttribute("data-more")) {
        state.expanded = !state.expanded; render();
      } else if (t.hasAttribute("data-run")) {
        try { onRun(getFactors()); } catch (err) { console.error(err); }
      }
    });

    function refresh() {
      render();
      clearTimeout(timer);
      state.loading = true;
      timer = setTimeout(query, 300);
    }

    async function query() {
      const my = ++seq;
      const factors = getFactors();
      try {
        const r = await fetch("/api/sim/sweep", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ factors }) });
        if (!r.ok) {
          let msg = "";
          try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : j.error || ""; } catch (_) {}
          throw new Error(msg || "The server answered " + r.status);
        }
        const j = await r.json();
        if (my !== seq) return;
        state.mock = r.headers.get("X-Sim-Mock") === "1" || !!lib.mock;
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

    return {
      setSpec(spec) { applySpec(spec); state.expanded = false; refresh(); },
      getFactors,
    };
  }

  window.MirSweep = { mount };
})();
