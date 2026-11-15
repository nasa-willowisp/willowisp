/* MirSweep: the "Recommended sweep" popup (plan 4b-1), a native <dialog> over a sim page.
   MirSweep.openRecommended(state?) -> Promise
     Asks /api/sim/recommend for a sweep around the setup (state = {question, devices}, default
     SimState.get()) and shows it as a table of runs, one row per nozzle level: tick, R1…, spot,
     in library. Run selected (N) remembers the sweep as SWEEPn (SimState.rememberSweep) and opens DoE.
     Closed by ×, Cancel, Esc and a click on the backdrop.
   MirSweep.doeUrl(factors, state) -> the DoE link.
   Opened by the Run button of the sim frame when "recommended" is picked (sim_shell.js).
   Styles are injected once; classes use the .msw- prefix. Needs ww.css + mir.css. */
(function () {
  "use strict";

  const ORDER = ["ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s", "fan_on", "hrr_kw", "atmosphere"];
  const FIXED = { atmosphere: "cabin", fan_on: true, hrr_kw: 20, ext_agent: "CO2", ext_flow_l_s: 20, discharge_start_s: 60 };

  const CSS = `
dialog.msw { width: min(760px, 94vw); max-height: 90vh; overflow: hidden; }
dialog.msw[open] { display: flex; flex-direction: column; }
.msw-h { display: flex; align-items: center; gap: 10px; padding: 12px 16px; border-bottom: 1px solid var(--line); font-weight: 600; font-size: 15px; }
.msw-h .x { margin-left: auto; background: none; border: 0; color: var(--muted); font-size: 20px; line-height: 1; cursor: pointer; padding: 0 4px; }
.msw-h .x:hover { color: var(--ink); }
.msw-src { font: 500 11px/1.5 var(--mono); padding: 2px 9px; border-radius: 999px; border: 1px solid var(--line-2); color: var(--muted); }
.msw-goal { margin: 12px 16px 0; padding: 10px 12px; border: 1px solid var(--accent-line); background: var(--accent-soft); border-radius: 8px; display: flex; flex-direction: column; gap: 8px; }
.msw-why { margin: 0; color: var(--ink); font-size: 13.5px; line-height: 1.5; }
.msw-meta { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.msw-ev { display: flex; gap: 6px; flex-wrap: wrap; }
.msw-ev a, .msw-ev span { font: 500 11.5px/1.5 var(--mono); padding: 1px 9px; border-radius: 999px; border: 1px solid var(--line-2); color: var(--ink-2); text-decoration: none; background: var(--sunk); }
.msw-ev a:hover { border-color: var(--accent-line); color: var(--accent); }
.msw-fixed { margin-left: auto; font: 500 11.5px/1.4 var(--mono); color: var(--muted); }
.msw-body { overflow-y: auto; min-height: 0; padding: 8px 16px 0; }
.msw-body .mir-table tbody tr { cursor: default; }
.msw-body .mir-table tr.off td { color: var(--faint); }
.msw-body .mir-table td.tick { width: 28px; }
.msw-skel td { color: transparent; } .msw-skel td span { display: inline-block; height: 10px; width: 60%; background: var(--sunk); border-radius: 4px; }
.msw-foot { display: flex; align-items: center; gap: 10px; padding: 12px 16px; border-top: 1px solid var(--line); margin-top: 8px; }
.msw-foot .n { margin-right: auto; font: 500 13px/1.4 var(--mono); color: var(--ink-2); }
.msw-err { color: var(--warn); font-size: 13px; padding: 4px 0; }
`;

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const isNone = (v) => v == null || (typeof v === "string" && v.toLowerCase() === "none");
  const keyOf = (v) => (isNone(v) ? "none" : String(v));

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

  // fan on · CO₂ 20 L/s · 20 kW · 60 s, from the response's pinned factors
  function fixedLine(fixed) {
    const v = Object.assign({}, FIXED, fixed || {});
    const agent = { CO2: "CO₂", N2: "N₂", He: "He" }[v.ext_agent] || v.ext_agent;
    return `fan ${v.fan_on ? "on" : "off"} · ${agent} ${v.ext_flow_l_s} L/s · ${v.hrr_kw} kW · ${v.discharge_start_s} s`;
  }

  // every factor for the sweep API: the knob levels given, the rest pinned
  function factorsFor(spec, levels) {
    const out = {};
    ORDER.forEach((f) => {
      if (f === "ext_position") out[f] = levels.map((v) => (isNone(v) ? "none" : v));
      else if (spec.factors && Array.isArray(spec.factors[f]) && spec.factors[f].length) out[f] = spec.factors[f];
      else out[f] = [spec.fixed && f in spec.fixed ? spec.fixed[f] : FIXED[f]];
    });
    return out;
  }

  async function openRecommended(st) {
    injectCss();
    st = st || (window.SimState ? window.SimState.get() : { question: "", devices: null });
    const dlg = document.createElement("dialog");
    dlg.className = "msw";
    dlg.setAttribute("aria-label", "Recommended sweep");
    dlg.innerHTML = `<div class="msw-h"><span>Recommended sweep</span><span class="msw-src" data-src hidden>default sweep</span>
      <button type="button" class="x" data-x aria-label="Close">&times;</button></div>
      <div class="msw-goal"><p class="msw-why" data-why>Thinking…</p>
        <div class="msw-meta"><span class="msw-ev" data-ev></span><span class="msw-fixed" data-fixed></span></div></div>
      <div class="msw-body"><table class="mir-table"><thead><tr><th></th><th>Run</th><th>Spot</th><th>In library</th></tr></thead>
        <tbody data-rows>${[1, 2, 3, 4].map(() => '<tr class="msw-skel"><td></td><td><span></span></td><td><span></span></td><td><span></span></td></tr>').join("")}</tbody></table>
        <div class="msw-err" data-err role="alert" hidden></div></div>
      <div class="msw-foot"><span class="n" data-n>0 selected</span>
        <button type="button" class="mir-btn" data-cancel>Cancel</button>
        <button type="button" class="mir-btn primary" data-run disabled>&#9654; Run selected (0)</button></div>`;
    document.body.appendChild(dlg);
    const q = (a) => dlg.querySelector("[" + a + "]");
    const close = () => { try { dlg.close(); } catch (e) { /* not open */ } dlg.remove(); };
    q("data-x").onclick = close; q("data-cancel").onclick = close;
    dlg.addEventListener("cancel", (e) => { e.preventDefault(); close(); });                  // Esc
    dlg.addEventListener("click", (e) => { if (e.target === dlg) close(); });                  // backdrop
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");

    try {
      const r = await fetch("/api/sim/recommend", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: st.question || "", settings: { devices: st.devices || null } }) });
      let spec = null;
      try { spec = await r.json(); } catch (_) { spec = null; }
      if (!r.ok) throw new Error((spec && typeof spec.detail === "string" && spec.detail) || "the server answered " + r.status);
      const lib = await loadLibrary();
      const levels = (spec.factors && spec.factors.ext_position) || [];
      const all = factorsFor(spec, levels);
      const sr = await fetch("/api/sim/sweep", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ factors: all }) });
      let sw = null;
      try { sw = await sr.json(); } catch (_) { sw = null; }
      if (!sr.ok) throw new Error((sw && typeof sw.detail === "string" && sw.detail) || "the server answered " + sr.status);
      if (!dlg.isConnected) return;

      const have = new Set((sw.rows || []).filter((x) => x.status === "done").map((x) => keyOf(((x.params || {}).ext || {}).position)));
      const rowsData = levels.map((v, i) => ({ v, name: "R" + (i + 1), ok: have.has(keyOf(v)) }));
      const on = new Set(rowsData.filter((x) => x.ok).map((x) => keyOf(x.v)));
      q("data-why").textContent = spec.rationale || "";
      if (spec.source !== "claude") q("data-src").hidden = false;
      q("data-ev").innerHTML = (Array.isArray(spec.evidence) ? spec.evidence : []).map((e) => {
        const href = evidenceHref(e), label = esc(e && e.psi), tip = esc(e && e.text);
        return href ? `<a href="${esc(href)}" title="${tip}">${label}</a>` : `<span title="${tip}">${label}</span>`;
      }).join("");
      q("data-fixed").textContent = fixedLine(spec.fixed);
      const label = (v) => (isNone(v) ? "none (control)" : window.SimState ? window.SimState.levelText("ext_position", v, lib) : String(v));
      q("data-rows").innerHTML = rowsData.map((x) =>
        `<tr class="${x.ok ? "" : "off"}"><td class="tick"><input type="checkbox" data-k="${esc(keyOf(x.v))}" aria-label="${esc(x.name)}" ${x.ok ? "checked" : "disabled"}></td>` +
        `<td>${x.name}</td><td>${esc(label(x.v))}</td><td>${x.ok ? '<span class="ok" style="color:var(--ok)">&#10003;</span>' : "not simulated yet"}</td></tr>`).join("");
      const sync = () => {
        const n = on.size;
        q("data-n").textContent = n + " selected";
        const run = q("data-run"); run.disabled = n === 0; run.innerHTML = `&#9654; Run selected (${n})`;
      };
      dlg.querySelectorAll("input[data-k]").forEach((cb) => {
        cb.onchange = () => { if (cb.checked) on.add(cb.dataset.k); else on.delete(cb.dataset.k); sync(); };
      });
      q("data-run").onclick = () => {
        const picked = rowsData.filter((x) => on.has(keyOf(x.v))).map((x) => x.v);
        if (!picked.length) return;
        const factors = factorsFor(spec, picked);
        if (window.SimState) window.SimState.rememberSweep(factors, picked.length);
        location.href = doeUrl(factors, st);
      };
      sync();
    } catch (e) {
      if (!dlg.isConnected) return;
      q("data-why").textContent = "";
      q("data-rows").innerHTML = "";
      const err = q("data-err"); err.hidden = false; err.textContent = "Could not get a recommendation: " + (e && e.message);
    }
  }

  window.MirSweep = { openRecommended, doeUrl };
})();
