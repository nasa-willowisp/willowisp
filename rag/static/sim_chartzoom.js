// Enlarged chart popup for the run workbench (global SimChartZoom). Classic script; load after sim_runcard.js.
// Styles: sim_layout.css.
//
//   const z = SimChartZoom.open({items, index, time, onSeek, key, onClose});
//     items    [{title, unit, series, band, zero, legend, section}]: the workbench's charts in grid order; each series
//              may carry a name (shown in the hover readout and the legend; unnamed lines are only drawn)
//     index    the chart to show first; ‹ › and the arrow keys step through the others
//     time     the shared clock (s): the chart's cursor starts there
//     onSeek   called with t on a click in the chart (the workbench moves its one clock, as a small chart did)
//     key      HTML of the line key (this run / no discharge / discharge), shown under the chart
//     vars     CSS custom properties the series colours use ({"--sw-s1": "#7a8b99", ...}), set on the popup
//   z.setCursor(t)   the clock moved elsewhere          z.close()   also Esc, ×, or a click outside the panel
(function () {
  "use strict";
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fin = (v) => typeof v === "number" && isFinite(v);
  const fmt = (v) => { const a = Math.abs(v); return !fin(v) ? "–" : a >= 1000 ? v.toFixed(0) : a >= 100 ? v.toFixed(1) : a >= 1 ? v.toFixed(2) : a === 0 ? "0" : v.toPrecision(3); };

  // value of a [[t, y]] line at t: linear between points, null outside it
  function at(pts, t) {
    if (!pts || pts.length < 2 || t < pts[0][0] || t > pts[pts.length - 1][0]) return null;
    let lo = 0, hi = pts.length - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (pts[m][0] <= t) lo = m; else hi = m; }
    const a = pts[lo], b = pts[hi], f = b[0] === a[0] ? 0 : (t - a[0]) / (b[0] - a[0]);
    return fin(a[1]) && fin(b[1]) ? a[1] + f * (b[1] - a[1]) : null;
  }

  let current = null;   // one popup at a time

  function open(o) {
    if (current) current.close();
    const items = o.items || [];
    let i = Math.max(0, Math.min(items.length - 1, o.index | 0)), clock = fin(o.time) ? o.time : 0, fig = null, hoverT = null;
    const back = document.createElement("div");
    back.className = "cz-back";
    Object.entries(o.vars || {}).forEach(([k, v]) => { if (v) back.style.setProperty(k, v); });   // e.g. the workbench's --sw-s1..8
    back.innerHTML = `<div class="cz" role="dialog" aria-modal="true" aria-labelledby="czTitle">
        <header class="cz-h">
          <button type="button" class="cz-nav" data-d="-1" aria-label="Previous chart" title="Previous chart (←)">&lsaquo;</button>
          <div class="cz-tt"><h3 id="czTitle"></h3></div>
          <span class="cz-n"></span>
          <button type="button" class="cz-nav" data-d="1" aria-label="Next chart" title="Next chart (→)">&rsaquo;</button>
          <button type="button" class="cz-x" aria-label="Close" title="Close (Esc)">&times;</button>
        </header>
        <div class="cz-body"></div>
        <div class="cz-read" aria-live="polite"></div>
        <div class="cz-legend"></div>
        <div class="cz-foot">${o.key || ""}</div>
      </div>`;
    const $ = (s) => back.querySelector(s), body = $(".cz-body"), read = $(".cz-read"), legend = $(".cz-legend");
    const opener = document.activeElement;

    function readout(t) {
      const it = items[i], named = (it.series || []).filter((s) => s.name);
      if (!named.length) { read.innerHTML = `<b>t = ${fmt(t)} s</b>`; return; }
      read.innerHTML = `<b>t = ${fmt(t)} s</b>` + named.map((s) => {
        const v = at(s.pts, t);
        return `<span><i style="background:${esc(s.color || "var(--accent)")}"></i>${esc(s.name)} <b>${v == null ? "–" : fmt(v)}</b>${it.unit ? " " + esc(it.unit) : ""}</span>`;
      }).join("");
    }
    function draw() {
      const it = items[i];
      $("#czTitle").textContent = it.title;
      $(".cz-n").textContent = items.length > 1 ? `${i + 1} / ${items.length}` : "";
      back.querySelectorAll(".cz-nav").forEach((b) => { b.disabled = items.length < 2; });
      fig = SimRunCard.miniChart(Object.assign({}, it, { big: true, cursor: clock, ylabel: it.title + (it.unit ? ` (${it.unit})` : ""), onSeek: (t) => { clock = t; fig.setCursor(t); readout(t); if (o.onSeek) o.onSeek(t); } }));
      fig.querySelector("figcaption").remove();             // the header carries the title
      const svg = fig.querySelector("svg");
      svg.addEventListener("mousemove", (e) => { hoverT = fig.timeAt(e.clientX); fig.setHover(hoverT); readout(hoverT); });
      svg.addEventListener("mouseleave", () => { hoverT = null; fig.setHover(null); readout(clock); });
      body.replaceChildren(fig);
      const named = (it.series || []).filter((s) => s.name);
      legend.innerHTML = named.length > 1 ? named.map((s) => `<span><i style="background:${esc(s.color || "var(--accent)")}"></i>${esc(s.name)}</span>`).join("") : "";
      readout(clock);
    }
    function step(d) { if (items.length > 1) { i = (i + d + items.length) % items.length; draw(); } }
    function onKey(e) {
      if (e.key === "Escape") { e.preventDefault(); api.close(); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
      else if (e.key === "ArrowRight") { e.preventDefault(); step(1); }
      else if (e.key === "Tab") {                            // keep the focus inside the popup
        const f = [...back.querySelectorAll("button:not([disabled])")];
        if (!f.length) return;
        const k = f.indexOf(document.activeElement);
        if (e.shiftKey && k <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
        else if (!e.shiftKey && k === f.length - 1) { e.preventDefault(); f[0].focus(); }
      }
    }
    back.addEventListener("click", (e) => {
      if (e.target === back) { api.close(); return; }
      const nav = e.target.closest(".cz-nav");
      if (nav) step(+nav.dataset.d);
      else if (e.target.closest(".cz-x")) api.close();
    });
    document.addEventListener("keydown", onKey, true);
    document.body.appendChild(back);
    draw();
    $(".cz-x").focus();

    const api = {
      setCursor(t) { if (!fin(t)) return; clock = t; if (fig) fig.setCursor(t); if (hoverT == null) readout(t); },
      close() {
        if (current !== api) return;
        current = null;
        document.removeEventListener("keydown", onKey, true);
        back.remove();
        if (opener && opener.focus && document.contains(opener)) opener.focus();
        if (typeof o.onClose === "function") o.onClose();
      },
    };
    current = api;
    return api;
  }

  window.SimChartZoom = { open, at };
})();
