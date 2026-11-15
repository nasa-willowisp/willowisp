// Helper AI of the Mir sim (global SimHelper): ask a question, the LLM answers it in words cited to the PSI evidence and
// names ONE nozzle coordinate; the coordinate is placed in the geometry (the 3D view, then the setup) so it can be run.
// Classic script; load after sim_state.js, sim_library.js and sim_viewer.js. Styles: sim_helper.css. Route:
// POST /api/sim/helper/ask (rag/sim_helper.py).
//
//   const h = SimHelper.mount(centre, {onClose, onRun});   appends the view's host (<section class="sh-host">) to the centre
//     onClose()   the user left the helper (back to Main's setup);  onRun()  "Place and run": Main's own Run
//   h.open(state)   show the view for state = {question, devices}; asks at once when the question is new
//   h.render()      redraw;  h.result  the last answer (or null)
// sessionStorage "sim-helper" keeps the last question and answer while moving between pages; a reload clears it.
(function () {
  "use strict";
  const esc = SimState.esc, KEY = "sim-helper";
  const AG = { CO2: "CO₂", N2: "N₂", He: "He" };
  const num = (v) => typeof v === "number" && isFinite(v);
  const m = (v) => (num(v) ? (Math.abs(v) < 0.05 ? "0" : v.toFixed(1)).replace("-", "−") + " m" : "–");
  const el = (tag, cls) => { const e = document.createElement(tag); if (cls) e.className = cls; return e; };

  // [n] -> a link to the cited document (the FLEX summary sheet or the PSI table), with the Lab as the fallback
  function cites(text, byN) {
    return esc(text).replace(/\[(\d+)\]/g, (x, n) => {
      const e = byN[n];
      if (!e) return "";
      return `<a class="sh-cite" href="${esc(e.doc || e.lab)}" target="_blank" rel="noopener" title="${esc(e.study + ": " + e.label)}">${n}</a>`;
    });
  }
  function evidenceHtml(items) {
    if (!items.length) return "";
    return `<details class="sh-ev" open><summary>Evidence (${items.length})</summary><ol>` + items.map((e) =>
      `<li value="${e.n}">${esc(e.label)} <a href="${esc(e.lab)}" target="_blank" rel="noopener">Lab ▸</a>` +
      (e.doc ? `<a class="doc" href="${esc(e.doc)}" target="_blank" rel="noopener">${esc(e.doc_name || "source")}</a>` : "") + `</li>`).join("") + "</ol></details>";
  }
  const isPoint = (p) => typeof p === "string" && p.charAt(0) === "{";

  function mount(centre, opts) {
    opts = opts || {};
    const host = el("section", "sh-host");
    host.setAttribute("aria-label", "Helper");
    centre.appendChild(host);
    let result = null, question = "", loading = false, error = "", viewer = null, seq = 0, placed = false;

    if (SimState.reloaded) { try { sessionStorage.removeItem(KEY); } catch (e) { /* nothing stored */ } }   // a reload starts empty
    try { const d = JSON.parse(sessionStorage.getItem(KEY) || "null"); if (d && d.result) { result = d.result; question = d.question || ""; } } catch (e) { /* none stored */ }
    const store = () => { try { sessionStorage.setItem(KEY, JSON.stringify({ question, result })); } catch (e) { /* this page only */ } };

    function open(state) {
      state = state || SimState.get();
      const q = String(state.question || "").trim();
      if (q && q !== question) ask(q, state.devices); else render();
    }

    async function ask(q, devices) {
      q = String(q || "").trim();
      const my = ++seq;
      question = q; loading = true; error = ""; placed = false; render();
      try {
        const r = await fetch("/api/sim/helper/ask", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question: q, settings: { devices: devices || SimState.get().devices } }) });
        let j = null;
        try { j = await r.json(); } catch (e) { j = null; }
        if (!r.ok) throw new Error((j && typeof j.detail === "string" && j.detail) || "the server answered " + r.status);
        if (my !== seq) return;
        result = j; question = j.question || q; store();
      } catch (e) {
        if (my !== seq) return;
        error = e.message || "the helper could not answer";
      }
      loading = false; render();
    }

    // the coordinate into the setup: the preset when the point is one, else the point itself (a JSON string position)
    function place() {
      if (!result) return;
      const d = SimState.get().devices;
      SimState.set({ devices: Object.assign({}, d, { ext: { position: result.position, agent: result.agent, flow_l_s: result.flow_l_s, start_s: result.fixed.discharge_start_s } }) });
      placed = true;
      const st = host.querySelector("[data-placed]");
      if (st) st.textContent = "placed in the setup ✓";
    }

    function placeHtml() {
      const p = result.place, same = p.preset, near = p.nearest;
      const where = same ? `the same cell as preset <b>${esc(same)}</b> (${esc(near.label)})` : near ? `${near.distance_m} m from preset ${esc(near.id)}` : "";
      return `<section class="panel sh-place">
        <div class="sh-sech"><h4>${esc(p.label || "Proposed spot")}</h4><span class="sh-src${result.source === "claude" ? " claude" : ""}">${result.source === "claude" ? "Claude" : "rules"}</span>
          ${result.mock ? '<span class="mir-badge mock">Synthetic data</span>' : ""}</div>
        <div class="sh-grid">
          <div class="mir-kv sh-kv">
            <div><div class="k">u · aft</div><div class="v">${m(p.u)}</div></div>
            <div><div class="k">v · along the jet</div><div class="v">${m(p.v)}</div></div>
            <div><div class="k">w · up</div><div class="v">${m(p.w)}</div></div>
            <div><div class="k">blows</div><div class="v">${esc(p.aim)}${p.aim_asked !== p.aim ? ` <small>(${esc(p.aim_asked)})</small>` : ""}</div></div>
            <div><div class="k">agent · flow</div><div class="v">${esc(AG[result.agent] || result.agent)} ${esc(String(result.flow_l_s))} <small>L/s</small></div></div>
          </div>
          <div class="sh-meta">metres from the candle face centre · FDS cell centre (${p.xyz.map((v) => (+v).toFixed(1)).join(", ")}) · ${where}</div>
          <p class="sh-text sh-why">${esc(p.why || "")}</p>
          <div class="sh-acts">
            <button type="button" class="mir-btn primary" data-place>Place in setup</button>
            <button type="button" class="mir-btn fire" data-run ${result.cached ? "" : 'title="not simulated yet: the run will say so"'}>&#9654; Place and run</button>
            <span class="sh-cached">${result.cached ? `in the library: ${esc(result.cached)} ✓` : "not simulated yet"}</span>
            <span class="sh-cached" data-placed>${placed ? "placed in the setup ✓" : ""}</span>
          </div>
        </div>
        <div class="sh-3d" aria-label="The nozzle in the geometry"></div>
      </section>`;
    }

    function render() {
      if (viewer) { viewer.destroy(); viewer = null; }
      const byN = {}; ((result && result.evidence) || []).forEach((e) => { byN[e.n] = e; });
      host.innerHTML = `<div class="sh">
        <div class="panel sh-head"><h3>Helper</h3><span class="sh-q">Ask where the extinguisher should go; the answer names one spot and places it in the geometry.</span>
          <button type="button" class="mir-btn sh-x" data-x>Back to Main</button></div>
        <form class="panel sh-ask"><textarea rows="2" maxlength="2000" aria-label="Question" placeholder="Where should the extinguisher go, and which gas?">${esc(question)}</textarea>
          <button type="submit" class="mir-btn primary" ${loading ? "disabled" : ""}>Ask</button></form>
        ${loading ? '<div class="panel sh-status">Reading the PSI evidence and placing the nozzle…</div>' : ""}
        ${error ? `<div class="panel sh-status warn">${esc(error)}</div>` : ""}
        ${result && !loading ? `<section class="panel sh-answer"><div class="sh-sech"><h4>Answer</h4></div><p class="sh-text">${cites(result.answer, byN)}</p>${evidenceHtml(result.evidence || [])}
            ${result.note ? `<div class="sh-note" style="padding:0">${esc(result.note)}</div>` : ""}</section>${placeHtml()}` : ""}
      </div>`;
      const x = host.querySelector("[data-x]"); if (x) x.onclick = () => { if (typeof opts.onClose === "function") opts.onClose(); };
      const form = host.querySelector("form.sh-ask"), ta = form.querySelector("textarea");
      form.onsubmit = (e) => { e.preventDefault(); const q = ta.value.trim(); if (q) { SimState.set({ question: q }); ask(q); } };
      ta.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.onsubmit(e); } };
      const pb = host.querySelector("[data-place]"); if (pb) pb.onclick = place;
      const rb = host.querySelector("[data-run]"); if (rb) rb.onclick = () => { place(); if (typeof opts.onRun === "function") opts.onRun(); };
      const v3 = host.querySelector(".sh-3d");
      if (v3 && result) {   // the coordinate filled into the geometry
        viewer = SimViewer.mount(v3, { q: "both" });
        const p = result.place;
        if (isPoint(result.position)) viewer.setPosition({ u: p.u, v: p.v, w: p.w, aim: p.aim_asked || "auto" }); else viewer.highlight(result.position);
      }
    }

    render();
    return { open, render, ask, get result() { return result; }, get host() { return host; } };
  }

  window.SimHelper = { mount, isPoint };
})();
