// Field map (global SimFields): one saved solver quantity on one cut of the module, with a time slider.
// Classic script; no dependency on other sim modules. Styles are .sf-* in mir.css.
//
//   const f = SimFields.mount(host, {run, time});   run.fields = {meta, data, series} (URLs); time in seconds
//   f.setTime(t)        snaps to the nearest saved time; does not call onTime
//   f.onTime(fn)        fn(t) when the user moves the slider or play steps; returns the unsubscribe function
//   f.time              the time on screen (s)
//   f.setRun(run)       another run, same host; f.destroy()
//
// Data: meta (times, planes with shape/solid/ext/ax, fields with key/label/unit/scale/lo/hi, order) and one uint8
// file per run: for each field, for each cut, for each time, w*h cells (0 = no value, 1..255 = lo..hi, sqrt scale when
// field.scale === "sqrt"). Format as in agent_notes/sim-app/design/fields-contract.md.
(function () {
  "use strict";
  const SEQ = [[13, 8, 135], [84, 2, 163], [139, 10, 165], [185, 50, 137], [219, 92, 104], [244, 136, 73], [254, 188, 43], [240, 249, 33]];
  const DIV = [[33, 102, 172], [103, 169, 207], [209, 229, 240], [247, 247, 247], [253, 219, 199], [239, 138, 98], [178, 24, 43]];
  const EXTC = [[60, 120, 200], [170, 170, 170], [230, 80, 60]];
  const STEP_MS = 450;

  function ramp(stops, s) {
    const x = Math.max(0, Math.min(1, s)) * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(x)), f = x - i;
    return stops[i].map((v, k) => Math.round(v + (stops[i + 1][k] - v) * f));
  }
  const LUT = {};
  function lut(kind) {
    if (LUT[kind]) return LUT[kind];
    const a = new Uint8Array(256 * 3);
    for (let b = 1; b < 256; b++) {
      const s = (b - 1) / 254;
      a.set(kind === "div" ? ramp(DIV, s) : kind === "ext" ? ramp(EXTC, s) : ramp(SEQ, s), b * 3);
    }
    return (LUT[kind] = a);
  }
  const kindOf = (f) => (f.scale === "div" ? "div" : f.key === "EXT" ? "ext" : "seq");
  const decode = (f, b) => { const s = (b - 1) / 254; return f.lo + (f.hi - f.lo) * (f.scale === "sqrt" ? s * s : s); };
  function fmt(v, unit) {
    if (unit === "mol/mol") return (v * 100).toFixed(Math.abs(v) < 0.01 ? 3 : 1) + " %";
    const a = Math.abs(v);
    return (a >= 100 ? v.toFixed(0) : a >= 10 ? v.toFixed(1) : a >= 1 ? v.toFixed(2) : v.toFixed(3)) + (unit && unit !== "-" ? " " + unit : "");
  }

  const metaCache = new Map();
  function getMeta(url) {
    if (!metaCache.has(url)) {
      metaCache.set(url, fetch(url).then((r) => { if (!r.ok) throw new Error(r.status + " " + url); return r.json(); }));
      metaCache.get(url).catch(() => metaCache.delete(url));
    }
    return metaCache.get(url);
  }
  async function getData(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(r.status + " " + url);
    if (/\.txt(\?|$)/.test(url)) {                          // base64 text
      const s = atob((await r.text()).replace(/\s+/g, "")), a = new Uint8Array(s.length);
      for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i);
      return a;
    }
    return new Uint8Array(await r.arrayBuffer());
  }
  function offsets(meta) {
    const nt = meta.times.length, o = {}; let p = 0;
    meta.fields.forEach((f) => meta.order.forEach((pl) => { const s = meta.planes[pl].shape; o[f.key + pl] = p; p += nt * s[0] * s[1]; }));
    return o;
  }
  function rgb(host, name, fallback) {
    const c = document.createElement("canvas").getContext("2d");
    c.fillStyle = fallback;
    const v = getComputedStyle(host).getPropertyValue(name).trim();
    if (v) c.fillStyle = v;
    const h = c.fillStyle;                                   // normalised to #rrggbb
    return [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  }
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  function mount(host, opts) {
    opts = opts || {};
    let run = opts.run, alive = true, meta = null, bin = null, off = null, token = 0;
    let key = null, plane = null, ti = 0, hover = null, timer = null, solidRGB = [32, 35, 44];
    const subs = [];

    const root = el("div", "sf");
    root.innerHTML =
      `<div class="sf-bar">
        <label>Quantity <select class="sf-q" aria-label="Quantity"></select></label>
        <label>Cut <select class="sf-p" aria-label="Cut"></select></label>
        <span class="sf-cell" aria-live="off"></span>
      </div>
      <div class="sf-body">
        <div class="sf-map"><canvas class="sf-cv" aria-label="Field map"></canvas></div>
        <dl class="sf-read"></dl>
      </div>
      <div class="sf-cbar"><span></span><canvas width="256" height="8"></canvas><span></span></div>
      <div class="sf-time">
        <button class="mir-btn sf-play" type="button">Play</button>
        <input class="sf-t" type="range" min="0" max="0" step="1" value="0" aria-label="Time">
        <span class="sf-clock"></span>
      </div>
      <div class="sf-msg"></div>`;
    host.replaceChildren(root);
    const $ = (c) => root.querySelector(c);
    const qSel = $(".sf-q"), pSel = $(".sf-p"), cv = $(".sf-cv"), mapBox = $(".sf-map"), read = $(".sf-read"),
      cbar = $(".sf-cbar"), play = $(".sf-play"), slider = $(".sf-t"), clock = $(".sf-clock"), msg = $(".sf-msg"), cell = $(".sf-cell");

    const field = () => meta.fields.find((f) => f.key === key);
    const time = () => (meta ? meta.times[ti] : 0);

    function fit() {
      if (!meta) return;
      const [w, h] = meta.planes[plane].shape, bw = mapBox.clientWidth, bh = mapBox.clientHeight;
      if (!bw || !bh) return;
      const s = Math.min(bw / w, bh / h);
      cv.style.width = Math.floor(w * s) + "px"; cv.style.height = Math.floor(h * s) + "px";
    }

    function draw() {
      if (!meta || !bin) return;
      const pl = meta.planes[plane], w = pl.shape[0], h = pl.shape[1], n = w * h, f = field();
      if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; fit(); }
      const ctx = cv.getContext("2d"), img = ctx.createImageData(w, h), L = lut(kindOf(f)), base = off[f.key + plane] + ti * n;
      for (let i = 0; i < n; i++) {
        const o = i * 4;
        if (pl.solid[i]) { img.data[o] = solidRGB[0]; img.data[o + 1] = solidRGB[1]; img.data[o + 2] = solidRGB[2]; }
        else { const b = bin[base + i]; img.data[o] = L[b * 3]; img.data[o + 1] = L[b * 3 + 1]; img.data[o + 2] = L[b * 3 + 2]; }
        img.data[o + 3] = 255;
      }
      ctx.putImageData(img, 0, 0);
      if (hover) { ctx.strokeStyle = "#ffffff"; ctx.lineWidth = 0.35; ctx.strokeRect(hover[0] + 0.1, hover[1] + 0.1, 0.8, 0.8); }
      drawReadout();
    }

    function drawBar() {
      const f = field(), L = lut(kindOf(f)), c = cbar.querySelector("canvas").getContext("2d");
      for (let i = 0; i < 256; i++) { const b = 1 + Math.round(i / 255 * 254); c.fillStyle = `rgb(${L[b * 3]},${L[b * 3 + 1]},${L[b * 3 + 2]})`; c.fillRect(i, 0, 1, 8); }
      const sp = cbar.querySelectorAll("span");
      sp[0].textContent = fmt(f.lo, f.unit); sp[1].textContent = fmt(f.hi, f.unit) + (f.scale === "sqrt" ? " · √ scale" : "");
    }

    function buildReadout() {
      read.replaceChildren();
      meta.fields.forEach((f) => {
        const row = el("div", "sf-row"); row.dataset.k = f.key;
        row.append(el("dt", null, f.label), el("dd", null, ""));
        row.onclick = () => { key = f.key; qSel.value = key; changed(); };
        read.appendChild(row);
      });
    }
    function drawReadout() {
      const pl = meta.planes[plane], w = pl.shape[0], n = w * pl.shape[1];
      [...read.children].forEach((row) => {
        const f = meta.fields.find((x) => x.key === row.dataset.k), dd = row.lastChild;
        row.classList.toggle("on", f.key === key);
        if (!hover) { dd.textContent = ""; return; }
        const i = hover[1] * w + hover[0];
        dd.textContent = pl.solid[i] ? "wall" : fmt(decode(f, bin[off[f.key + plane] + ti * n + i]), f.unit);
      });
      if (hover) {
        const e = pl.ext, u = e[0] + (hover[0] + 0.5) * 0.2, v = e[3] - (hover[1] + 0.5) * 0.2;
        cell.textContent = `${pl.ax[0]} ${u.toFixed(1)} m · ${pl.ax[1]} ${v.toFixed(1)} m`;
      } else cell.textContent = "";
    }

    function setIndex(i, emit) {
      ti = Math.max(0, Math.min(meta.times.length - 1, i)); slider.value = ti;
      clock.textContent = time() + " s";
      draw();
      if (emit) subs.slice().forEach((fn) => { try { fn(time()); } catch (e) { setTimeout(() => { throw e; }); } });
    }
    function changed() { hover = null; drawBar(); draw(); }

    function stop() { if (timer) { clearInterval(timer); timer = null; } play.textContent = "Play"; }

    cv.addEventListener("mousemove", (e) => {
      if (!meta) return;
      const r = cv.getBoundingClientRect(), s = meta.planes[plane].shape;
      hover = [Math.max(0, Math.min(s[0] - 1, Math.floor((e.clientX - r.left) / r.width * s[0]))), Math.max(0, Math.min(s[1] - 1, Math.floor((e.clientY - r.top) / r.height * s[1])))];
      draw();
    });
    cv.addEventListener("mouseleave", () => { hover = null; draw(); });
    qSel.onchange = () => { key = qSel.value; changed(); };
    pSel.onchange = () => { plane = pSel.value; changed(); };
    slider.oninput = () => setIndex(+slider.value, true);
    play.onclick = () => {
      if (timer) { stop(); return; }
      play.textContent = "Pause";
      timer = setInterval(() => setIndex((ti + 1) % meta.times.length, true), STEP_MS);
    };
    const ro = typeof ResizeObserver === "function" ? new ResizeObserver(fit) : null;
    if (ro) ro.observe(mapBox);

    async function load() {
      const my = ++token, f = run && run.fields;
      stop(); bin = null; msg.textContent = "";
      if (!f || !f.meta || !f.data) { msg.textContent = "No field data for this run."; return; }
      msg.textContent = "Loading…";
      try {
        const [m, b] = await Promise.all([getMeta(f.meta), getData(f.data)]);
        if (!alive || my !== token) return;
        const first = !meta || meta !== m;
        meta = m; bin = b; off = offsets(m);
        solidRGB = rgb(host, "--line-2", "#2c303b");
        if (first) {
          qSel.replaceChildren(...m.fields.map((x) => { const o = el("option", null, x.label + (x.unit && x.unit !== "-" ? " (" + (x.unit === "mol/mol" ? "%" : x.unit) + ")" : "")); o.value = x.key; return o; }));
          pSel.replaceChildren(...m.order.map((p) => { const o = el("option", null, m.planes[p].label); o.value = p; return o; }));
          slider.max = m.times.length - 1;
          buildReadout();
        }
        if (!m.fields.some((x) => x.key === key)) key = (m.fields.find((x) => x.key === "TEMP") || m.fields[0]).key;
        if (!m.order.includes(plane)) plane = m.order[0];
        qSel.value = key; pSel.value = plane;
        msg.textContent = ""; hover = null;
        cv.width = 0; fit();
        drawBar(); setIndex(ti, false);
      } catch (e) {
        if (alive && my === token) msg.textContent = "Could not load the field data.";
      }
    }

    function nearest(t) {
      let best = 0;
      meta.times.forEach((x, i) => { if (Math.abs(x - t) < Math.abs(meta.times[best] - t)) best = i; });
      return best;
    }
    let want = typeof opts.time === "number" ? opts.time : null;
    const api = {
      get time() { return time(); },
      setTime(t) { want = t; if (meta && typeof t === "number" && isFinite(t)) setIndex(nearest(t), false); },
      onTime(fn) { if (typeof fn !== "function") return () => {}; subs.push(fn); return () => { const i = subs.indexOf(fn); if (i >= 0) subs.splice(i, 1); }; },
      setRun(r) { run = r; return load().then(() => { if (want != null) api.setTime(want); }); },
      destroy() { alive = false; stop(); if (ro) ro.disconnect(); subs.length = 0; if (root.parentNode) root.parentNode.removeChild(root); },
    };
    load().then(() => { if (want != null) api.setTime(want); });
    return api;
  }

  window.SimFields = { mount };
})();
