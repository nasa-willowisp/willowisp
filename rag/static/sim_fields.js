// Field board (global SimFields): one saved solver quantity on one cut of the module, with a time slider and the
// CAE overlays (temperature bands, flame outline, in-plane flow, CO2 contour lines, boundary conditions, probes, mesh).
// Classic script; no dependency on other sim modules. Styles are .sf-* in mir.css.
//
//   const f = SimFields.mount(host, {run, time});   run.fields = {meta, data, vel, series} (URLs); time in seconds
//   f.setTime(t)        snaps to the nearest saved time; does not call onTime
//   f.onTime(fn)        fn(t) when the user moves the slider or play steps; returns the unsubscribe function
//   f.time              the time on screen (s)
//   f.setRun(run)       another run, same host; f.destroy()
//   f.pin([col, row] | null)   pins the cell the inspector shows (null unpins); f.cell = {col,row,u,v,pinned,wall} on screen
//   f.onCell(fn)        fn(cell) whenever the inspected cell or its time changes; returns the unsubscribe function
// The inspector (beside the map; .sf-read) lists all values at the pinned cell, else the hovered one, else the flame
// base (or the cut's middle when the flame is not on the cut); click a cell to pin, click it again or "Unpin" to release.
//
// Data format: agent_notes/sim-app/design/fields-contract.md (meta.json + one uint8 .bin per run; cell index
// = field.offset + layout.plane_offsets[cut] + (t * rows + r) * cols + c; 0 = no value, 1..255 = lo..hi; the optional
// <run>.v.bin holds the in-plane velocity as int8, and meta.geo the vents, nozzle and probes per run).
(function () {
  "use strict";
  const SEQ = [[13, 8, 135], [84, 2, 163], [139, 10, 165], [185, 50, 137], [219, 92, 104], [244, 136, 73], [254, 188, 43], [240, 249, 33]];
  const DIV = [[33, 102, 172], [103, 169, 207], [209, 229, 240], [247, 247, 247], [253, 219, 199], [239, 138, 98], [178, 24, 43]];
  const EXTC = [[60, 120, 200], [170, 170, 170], [230, 80, 60]];
  // Temperature bands (deg C) and their fire palette: 25-40 and 40-100 resolve the gas, 400-1200 the flame.
  const TB = [25, 40, 60, 100, 200, 400, 800, 1200];
  const TC = [[34, 62, 92], [54, 74, 138], [112, 64, 160], [184, 52, 112], [232, 88, 48], [250, 160, 52], [255, 238, 150]];
  const NB = 8;                                              // bands of every other quantity
  const STEP_MS = 450;
  const BURN = 10, AGENT_LINES = [0.05, 0.2];                // kW/m3 flame outline; CO2 agent mole fractions
  const BC_COL = { CANDLE: "#ff7a3d", FAN_SUPPLY: "#47a3ff", OPEN: "#a6e36b", EXTINGUISHER: "#2fd6d0" };
  const BC_NAME = { CANDLE: "Candle", FAN_SUPPLY: "Supply", OPEN: "Open", EXTINGUISHER: "Nozzle" };
  const TOGGLES = [["bands", "Bands"], ["flame", "Flame"], ["flow", "Flow"], ["co2", "CO₂ lines"], ["bcs", "BCs"], ["probes", "Probes"], ["mesh", "Mesh"]];
  const TOG = { bands: true, flame: true, flow: true, co2: false, bcs: true, probes: false, mesh: false };   // kept across mounts
  const AXI = { x: 0, y: 1, z: 2 };

  function ramp(stops, s) {
    const x = Math.max(0, Math.min(1, s)) * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(x)), f = x - i;
    return stops[i].map((v, k) => Math.round(v + (stops[i + 1][k] - v) * f));
  }
  const kindOf = (f) => (f.scale === "div" ? DIV : f.key === "EXT" ? EXTC : SEQ);
  const decode = (f, b) => { const s = (b - 1) / 254; return f.lo + (f.hi - f.lo) * (f.scale === "sqrt" ? s * s : s); };
  const isTemp = (f) => f.key === "T" && f.unit === "°C";
  const LUT = {};
  // 256 colours for a field: smooth ramp, or the bands (fixed temperature bands for T, NB equal steps otherwise)
  function lut(f, banded) {
    const id = f.key + f.lo + f.hi + (banded ? "b" : "c");
    if (LUT[id]) return LUT[id];
    const a = new Uint8Array(256 * 3), stops = kindOf(f);
    for (let b = 1; b < 256; b++) {
      const s = (b - 1) / 254;
      let c;
      if (!banded) c = ramp(stops, s);
      else if (isTemp(f)) { const v = decode(f, b); let i = TB.length - 2; while (i > 0 && v < TB[i]) i--; c = TC[i]; }
      else c = ramp(stops, (Math.min(NB - 1, Math.floor(s * NB)) + 0.5) / NB);
      a.set(c, b * 3);
    }
    return (LUT[id] = a);
  }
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
    const o = {}, po = (meta.layout && meta.layout.plane_offsets) || {};
    meta.fields.forEach((f) => meta.order.forEach((pl) => { o[f.key + pl] = f.offset + (po[pl] || 0); }));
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
  const inLayer = (c0, c1, L) => (c0 === c1 ? c0 >= L[0] - 1e-6 && c0 <= L[1] + 1e-6 : c1 > L[0] + 1e-6 && c0 < L[1] - 1e-6);

  // Marching squares on cell centres; segments in cell-centre coordinates (x = column, y = row).
  function contour(vals, solid, w, h, thr) {
    const segs = [], val = (k) => (solid[k] ? -1e9 : vals[k]);
    for (let r = 0; r < h - 1; r++) for (let i = 0; i < w - 1; i++) {
      const a = val(r * w + i), b = val(r * w + i + 1), c = val((r + 1) * w + i + 1), d = val((r + 1) * w + i);
      const idx = (a >= thr ? 8 : 0) | (b >= thr ? 4 : 0) | (c >= thr ? 2 : 0) | (d >= thr ? 1 : 0);
      if (idx === 0 || idx === 15) continue;
      const lerp = (p, q) => (thr - p) / (q - p || 1e-9);
      const T = [i + lerp(a, b), r], R = [i + 1, r + lerp(b, c)], B = [i + lerp(d, c), r + 1], L = [i, r + lerp(a, d)];
      const map = { 1: [[L, B]], 2: [[B, R]], 3: [[L, R]], 4: [[T, R]], 5: [[L, T], [B, R]], 6: [[T, B]], 7: [[L, T]], 8: [[L, T]], 9: [[T, B]], 10: [[T, R], [L, B]], 11: [[T, R]], 12: [[L, R]], 13: [[B, R]], 14: [[L, B]] };
      map[idx].forEach((s) => segs.push(s));
    }
    return segs;
  }

  function mount(host, opts) {
    opts = opts || {};
    let run = opts.run, alive = true, meta = null, bin = null, velBin = null, off = null, token = 0;
    let key = null, plane = null, ti = 0, hover = null, pin = null, timer = null, solidRGB = [32, 35, 44];
    let cssW = 0, cssH = 0, raf = 0, base = null, uvAt = "", UV = null;
    let atFlame = false;
    const subs = [], cellSubs = [], PT = { list: [], gas: [], last: 0 };
    const mq = typeof matchMedia === "function" ? matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };

    const root = el("div", "sf");
    root.innerHTML =
      `<div class="sf-bar">
        <label>Quantity <select class="sf-q" aria-label="Quantity"></select></label>
        <label>Cut <select class="sf-p" aria-label="Cut"></select></label>
      </div>
      <div class="sf-tog" role="group" aria-label="Overlays"></div>
      <div class="sf-body">
        <div class="sf-map"><div class="sf-stage"><canvas class="sf-cv" aria-label="Field map"></canvas><canvas class="sf-parts" aria-hidden="true"></canvas></div></div>
        <div class="sf-read"><div class="sf-rh"><span class="sf-cell"></span><button class="sf-unpin" type="button" hidden>Unpin</button></div><dl class="sf-rl"></dl></div>
      </div>
      <div class="sf-cbar"><span></span><div class="sf-cmid"><canvas width="256" height="8"></canvas><div class="sf-ticks"></div></div><span></span></div>
      <div class="sf-time">
        <button class="mir-btn sf-play" type="button">Play</button>
        <input class="sf-t" type="range" min="0" max="0" step="1" value="0" aria-label="Time">
        <span class="sf-clock"></span>
      </div>
      <div class="sf-msg"></div>`;
    host.replaceChildren(root);
    const $ = (c) => root.querySelector(c);
    const qSel = $(".sf-q"), pSel = $(".sf-p"), cv = $(".sf-cv"), parts = $(".sf-parts"), stage = $(".sf-stage"), mapBox = $(".sf-map"),
      read = $(".sf-rl"), unpin = $(".sf-unpin"), cbar = $(".sf-cbar"), ticks = $(".sf-ticks"), play = $(".sf-play"), slider = $(".sf-t"), clock = $(".sf-clock"),
      msg = $(".sf-msg"), cell = $(".sf-cell"), tog = $(".sf-tog");

    const field = () => meta.fields.find((f) => f.key === key);
    const time = () => (meta ? meta.times[ti] : 0);
    const dpr = () => Math.min(2, window.devicePixelRatio || 1);
    const geo = () => (meta && meta.geo && run && (meta.geo[run.id] || meta.geo[String(run.id).replace(/^ext360_/, "")])) || null;
    const hasVel = () => !!(velBin && meta && meta.vmax && meta.layout && meta.layout.vel_plane_offsets);
    const hasLayers = () => !!(meta && meta.layers);
    const flowMode = () => (TOG.flow && hasVel() ? (mq.matches ? "arrows" : "particles") : null);
    const axes = () => { const a = meta.planes[plane].ax.map((s) => AXI[s]); return [a[0], a[1], 3 - a[0] - a[1]]; };

    // ---- toggles
    const togBtn = {};
    TOGGLES.forEach(([k, label]) => {
      const b = el("button", "mir-chip sf-tg", label); b.type = "button"; b.dataset.k = k;
      b.onclick = () => { TOG[k] = !TOG[k]; syncTog(); if (k === "flow") syncFlow(); if (k === "bands") base = null; draw(); if (k === "bands" && meta) drawBar(); };
      togBtn[k] = b; tog.appendChild(b);
    });
    function syncTog() {
      const dead = { flow: !hasVel(), bcs: !geo() || !hasLayers(), probes: !geo() || !hasLayers() };
      TOGGLES.forEach(([k]) => { togBtn[k].disabled = !!dead[k]; togBtn[k].setAttribute("aria-pressed", String(TOG[k] && !dead[k])); });
    }

    // ---- geometry of the canvas
    function fit() {
      if (!meta) return;
      root.dataset.plane = plane;                            // the page may lay the inspector out per cut
      const [w, h] = meta.planes[plane].shape, bw = mapBox.clientWidth, bh = mapBox.clientHeight;
      if (!bw || !bh) return;
      const s = Math.min(bw / w, bh / h), W = Math.floor(w * s), H = Math.floor(h * s), d = dpr();
      if (W === cssW && H === cssH && cv.width === Math.round(W * d)) return;
      cssW = W; cssH = H;
      stage.style.width = W + "px"; stage.style.height = H + "px";
      for (const c of [cv, parts]) { c.width = Math.round(W * d); c.height = Math.round(H * d); }
      draw(); resetParticles();
    }
    const px = (u) => (u - meta.planes[plane].ext[0]) / (meta.planes[plane].ext[1] - meta.planes[plane].ext[0]) * cssW;
    const py = (v) => (meta.planes[plane].ext[3] - v) / (meta.planes[plane].ext[3] - meta.planes[plane].ext[2]) * cssH;

    // ---- the colour image of the cut: bilinear over gas cells, 8 px per cell
    function baseImage(f, pl, w, h) {
      const sig = [run && run.id, key, plane, ti, TOG.bands].join("|");
      if (base && base.sig === sig) return base.canvas;
      const U = 8, W = w * U, H = h * U, c = document.createElement("canvas"); c.width = W; c.height = H;
      const x = c.getContext("2d"), img = x.createImageData(W, H), d = img.data, L = lut(f, TOG.bands), o0 = off[f.key + plane] + ti * w * h, solid = pl.solid;
      for (let y = 0; y < H; y++) for (let X = 0; X < W; X++) {
        const ci = Math.floor(X / U), cr = Math.floor(y / U), o = (y * W + X) * 4;
        if (solid[cr * w + ci]) { d[o] = solidRGB[0]; d[o + 1] = solidRGB[1]; d[o + 2] = solidRGB[2]; d[o + 3] = 255; continue; }
        const fx = (X + 0.5) / U - 0.5, fy = (y + 0.5) / U - 0.5, i0 = Math.floor(fx), r0 = Math.floor(fy), ax = fx - i0, ay = fy - r0;
        let sw = 0, sv = 0;
        for (const [di, dr, wt] of [[0, 0, (1 - ax) * (1 - ay)], [1, 0, ax * (1 - ay)], [0, 1, (1 - ax) * ay], [1, 1, ax * ay]]) {
          const i = Math.min(w - 1, Math.max(0, i0 + di)), r = Math.min(h - 1, Math.max(0, r0 + dr)), k = r * w + i;
          if (!solid[k] && wt > 0) { sw += wt; sv += wt * bin[o0 + k]; }
        }
        const b = Math.max(1, Math.min(255, Math.round(sw > 0 ? sv / sw : bin[o0 + cr * w + ci])));
        d[o] = L[b * 3]; d[o + 1] = L[b * 3 + 1]; d[o + 2] = L[b * 3 + 2]; d[o + 3] = 255;
      }
      x.putImageData(img, 0, 0);
      base = { sig, canvas: c };
      return c;
    }
    const frame = (k) => {                                   // decoded values of one field on the cut at the current time
      const f = meta.fields.find((x) => x.key === k), [w, h] = meta.planes[plane].shape, n = w * h, o = off[k + plane] + ti * n, out = new Float32Array(n);
      for (let i = 0; i < n; i++) out[i] = decode(f, bin[o + i]);
      return out;
    };
    function velFrame() {                                    // in-plane velocity [u, v] in m/s, cached per time and cut
      const id = run.id + plane + ti;
      if (uvAt === id) return UV;
      const [w, h] = meta.planes[plane].shape, n = w * h, o = meta.layout.vel_plane_offsets[plane] + ti * 2 * n, k = meta.vmax / 127;
      const U = new Float32Array(n), V = new Float32Array(n);
      for (let i = 0; i < n; i++) { U[i] = ((velBin[o + i] << 24) >> 24) * k; V[i] = ((velBin[o + n + i] << 24) >> 24) * k; }
      uvAt = id; UV = [U, V];
      return UV;
    }

    // ---- drawing
    function strokeSegs(ctx, segs, sx, sy) {
      ctx.beginPath();
      segs.forEach(([p, q]) => { ctx.moveTo((p[0] + 0.5) * sx, (p[1] + 0.5) * sy); ctx.lineTo((q[0] + 0.5) * sx, (q[1] + 0.5) * sy); });
      ctx.stroke();
    }
    function arrowHead(ctx, x, y, ang, len) {
      ctx.beginPath(); ctx.moveTo(x, y);
      ctx.lineTo(x - len * Math.cos(ang - 0.45), y - len * Math.sin(ang - 0.45)); ctx.lineTo(x - len * Math.cos(ang + 0.45), y - len * Math.sin(ang + 0.45));
      ctx.closePath(); ctx.fill();
    }
    function drawBCs(ctx) {
      const g = geo(), [a, b, c] = axes(), L = meta.layers[plane], e = meta.planes[plane].ext;
      const items = (g.vents || []).filter((v) => BC_NAME[v.surf]).map((v) => {
        let dir = v.surf === "CANDLE" ? [0, -1, 0] : v.surf === "FAN_SUPPLY" ? [1, 0, 0] : null, block = null;
        if (v.surf === "EXTINGUISHER") {
          const m = g.nozzle && g.nozzle.note && g.nozzle.note.match(/aim ([+-])([xyz])/);
          dir = [0, 0, 0]; if (m) dir["xyz".indexOf(m[2])] = m[1] === "+" ? 1 : -1;
          block = g.nozzle && g.nozzle.xb;
        }
        return { v, dir, block };
      });
      ctx.font = "500 11px system-ui, sans-serif"; ctx.textBaseline = "bottom"; ctx.textAlign = "left"; ctx.lineCap = "round";
      const placed = [];
      items.forEach(({ v, dir, block }) => {
        const xb = v.xb, col = BC_COL[v.surf];
        ctx.strokeStyle = col; ctx.fillStyle = col;
        if (block && inLayer(block[2 * c], block[2 * c + 1], L)) {
          ctx.globalAlpha = 0.55; ctx.fillRect(px(block[2 * a]), py(block[2 * b + 1]), px(block[2 * a + 1]) - px(block[2 * a]), py(block[2 * b]) - py(block[2 * b + 1])); ctx.globalAlpha = 1;
        }
        if (!inLayer(xb[2 * c], xb[2 * c + 1], L)) return;
        const u0 = Math.max(e[0], xb[2 * a]), u1 = Math.min(e[1], xb[2 * a + 1]), v0 = Math.max(e[2], xb[2 * b]), v1 = Math.min(e[3], xb[2 * b + 1]);
        if (u0 === u1 || v0 === v1) { ctx.lineWidth = 4; ctx.beginPath(); ctx.moveTo(px(u0), py(v0)); ctx.lineTo(px(u1), py(v1)); ctx.stroke(); }
        else { ctx.globalAlpha = 0.35; ctx.fillRect(px(u0), py(v1), px(u1) - px(u0), py(v0) - py(v1)); ctx.globalAlpha = 1; ctx.lineWidth = 1.5; ctx.strokeRect(px(u0), py(v1), px(u1) - px(u0), py(v0) - py(v1)); }
        const mx = px((u0 + u1) / 2), my = py((v0 + v1) / 2);
        if (dir && (dir[a] || dir[b])) {
          const ex = mx + dir[a] * 26, ey = my - dir[b] * 26;
          ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(mx, my); ctx.lineTo(ex, ey); ctx.stroke(); arrowHead(ctx, ex, ey, Math.atan2(ey - my, ex - mx), 8);
        }
        const name = BC_NAME[v.surf], tw = ctx.measureText(name).width, lx = Math.max(3, Math.min(px(u1) + 6, cssW - tw - 6));
        let ly = Math.max(py(v1) - 4, 14);
        while (placed.some((q) => lx < q[0] + q[2] + 4 && q[0] < lx + tw + 4 && Math.abs(ly - q[1]) < 15) && ly < cssH - 2) ly += 15;   // stack overlapping labels
        placed.push([lx, ly, tw]);
        ctx.fillStyle = "rgba(10,14,18,0.72)"; ctx.fillRect(lx - 3, ly - 14, tw + 6, 15);
        ctx.fillStyle = col; ctx.fillText(name, lx, ly);
      });
      ctx.lineCap = "butt";
    }
    function drawProbes(ctx) {
      const g = geo(), [a, b, c] = axes(), L = meta.layers[plane];
      ctx.font = "10.5px system-ui, sans-serif"; ctx.textBaseline = "middle"; ctx.textAlign = "left";
      Object.entries(g.probes || {}).forEach(([id, p]) => {
        if (p[c] < L[0] - 0.12 || p[c] > L[1] + 0.12) return;
        const x = px(p[a]), y = py(p[b]);
        ctx.fillStyle = "#f2f5f7"; ctx.strokeStyle = "#0b0f13"; ctx.lineWidth = 1.2;
        ctx.beginPath(); ctx.moveTo(x, y - 5); ctx.lineTo(x + 5, y); ctx.lineTo(x, y + 5); ctx.lineTo(x - 5, y); ctx.closePath(); ctx.fill(); ctx.stroke();
        const label = id.replace(/_/g, " "), tw = ctx.measureText(label).width, lx = Math.min(x + 8, cssW - tw - 3);
        ctx.fillStyle = "rgba(10,14,18,0.6)"; ctx.fillRect(lx - 2, y + (id === "flame_base" ? -8 : 0) - 7, tw + 4, 14);
        ctx.fillStyle = "#c9d3dc"; ctx.fillText(label, lx, y + (id === "flame_base" ? -8 : 0));
      });
    }
    function drawArrows(ctx, pl, w, h) {
      const [U, V] = velFrame(), step = w < 40 ? 1 : 2, sx = cssW / w, sy = cssH / h;
      ctx.strokeStyle = "rgba(235,242,248,0.85)"; ctx.fillStyle = ctx.strokeStyle; ctx.lineWidth = 1;
      for (let r = 0; r < h; r += step) for (let i = 0; i < w; i += step) {
        const k = r * w + i; if (pl.solid[k]) continue;
        const sp = Math.hypot(U[k], V[k]); if (sp < 0.01) continue;
        const x = (i + 0.5) * sx, y = (r + 0.5) * sy, len = Math.min(1, sp / 0.3) * sx * step * 0.9, ux = U[k] / sp, uy = -V[k] / sp;
        ctx.beginPath(); ctx.moveTo(x - ux * len / 2, y - uy * len / 2); ctx.lineTo(x + ux * len / 2, y + uy * len / 2); ctx.stroke();
        ctx.beginPath(); ctx.arc(x + ux * len / 2, y + uy * len / 2, 1.3, 0, 7); ctx.fill();
      }
    }

    function draw() {
      if (!meta || !bin || !cssW) return;
      const pl = meta.planes[plane], [w, h] = pl.shape, f = field(), ctx = cv.getContext("2d"), d = dpr(), sx = cssW / w, sy = cssH / h, solid = pl.solid;
      ctx.setTransform(d, 0, 0, d, 0, 0); ctx.clearRect(0, 0, cssW, cssH);
      ctx.imageSmoothingEnabled = true; ctx.drawImage(baseImage(f, pl, w, h), 0, 0, cssW, cssH);
      // walls: hatch, then traced edges
      ctx.save(); ctx.beginPath();
      for (let r = 0; r < h; r++) for (let i = 0; i < w; i++) if (solid[r * w + i]) ctx.rect(i * sx, r * sy, sx + 0.4, sy + 0.4);
      ctx.clip(); ctx.strokeStyle = "rgba(255,255,255,0.07)"; ctx.lineWidth = 1; ctx.beginPath();
      for (let k = -cssH; k < cssW; k += 6) { ctx.moveTo(k, cssH); ctx.lineTo(k + cssH, 0); }
      ctx.stroke(); ctx.restore();
      ctx.strokeStyle = "rgba(139,152,165,0.9)"; ctx.lineWidth = 1; ctx.beginPath();
      for (let r = 0; r < h; r++) for (let i = 0; i < w; i++) {
        const s0 = solid[r * w + i];
        if (i < w - 1 && s0 !== solid[r * w + i + 1]) { ctx.moveTo((i + 1) * sx, r * sy); ctx.lineTo((i + 1) * sx, (r + 1) * sy); }
        if (r < h - 1 && s0 !== solid[(r + 1) * w + i]) { ctx.moveTo(i * sx, (r + 1) * sy); ctx.lineTo((i + 1) * sx, (r + 1) * sy); }
      }
      ctx.stroke();
      if (TOG.mesh) {
        ctx.strokeStyle = "rgba(255,255,255,0.12)"; ctx.lineWidth = 0.6; ctx.beginPath();
        for (let i = 0; i <= w; i++) { ctx.moveTo(i * sx, 0); ctx.lineTo(i * sx, cssH); }
        for (let r = 0; r <= h; r++) { ctx.moveTo(0, r * sy); ctx.lineTo(cssW, r * sy); }
        ctx.stroke();
      }
      if (TOG.co2 && meta.fields.some((x) => x.key === "AGENT")) {
        const ag = frame("AGENT");
        [[AGENT_LINES[0], [4, 3], 1.2], [AGENT_LINES[1], [], 2]].forEach(([thr, dash, lw]) => {
          ctx.strokeStyle = BC_COL.EXTINGUISHER; ctx.setLineDash(dash); ctx.lineWidth = lw; strokeSegs(ctx, contour(ag, solid, w, h, thr), sx, sy);
        });
        ctx.setLineDash([]);
      }
      if (TOG.flame && meta.fields.some((x) => x.key === "HRRPUV")) {
        ctx.save(); ctx.shadowColor = "rgba(255,220,120,0.9)"; ctx.shadowBlur = 8; ctx.strokeStyle = "#fff4c2"; ctx.lineWidth = 2;
        strokeSegs(ctx, contour(frame("HRRPUV"), solid, w, h, BURN), sx, sy); ctx.restore();
      }
      if (TOG.bcs && geo() && hasLayers()) drawBCs(ctx);
      if (TOG.probes && geo() && hasLayers()) drawProbes(ctx);
      if (flowMode() === "arrows") drawArrows(ctx, pl, w, h);
      const box = (at, color, dash) => { ctx.strokeStyle = color; ctx.lineWidth = 1.5; ctx.setLineDash(dash); ctx.strokeRect(at[0] * sx + 0.75, at[1] * sy + 0.75, sx - 1.5, sy - 1.5); ctx.setLineDash([]); };
      const tok = (n) => getComputedStyle(root).getPropertyValue(n).trim();   // theme colours, read at draw time
      if (pin) box(pin, tok("--agent") || tok("--accent"), []);
      if (hover && !(pin && hover[0] === pin[0] && hover[1] === pin[1])) box(hover, tok("--ink"), pin ? [3, 2] : []);
      drawReadout();
    }

    // ---- flow particles (moving 3x real time; arrows instead under reduced motion)
    function resetParticles() {
      const d = dpr(), ctx = parts.getContext("2d");
      ctx.setTransform(d, 0, 0, d, 0, 0); ctx.clearRect(0, 0, cssW, cssH);
      if (flowMode() !== "particles" || !meta) return;
      const pl = meta.planes[plane];
      PT.gas = []; pl.solid.forEach((s, k) => { if (!s) PT.gas.push(k); });
      PT.list = PT.gas.length ? Array.from({ length: plane === "x" ? 260 : 900 }, () => spawn(false)) : [];
    }
    function spawn(fresh) {                                  // fresh: age 0; the first batch starts at random ages
      const w = meta.planes[plane].shape[0], k = PT.gas[Math.floor(Math.random() * PT.gas.length)];
      return { x: (k % w) + Math.random(), y: Math.floor(k / w) + Math.random(), age: fresh ? 0 : Math.random() * 120 };
    }
    function sample(A, x, y, w, h, solid) {
      const fx = x - 0.5, fy = y - 0.5, i0 = Math.floor(fx), r0 = Math.floor(fy), ax = fx - i0, ay = fy - r0;
      let sw = 0, sv = 0;
      for (const [di, dr, wt] of [[0, 0, (1 - ax) * (1 - ay)], [1, 0, ax * (1 - ay)], [0, 1, (1 - ax) * ay], [1, 1, ax * ay]]) {
        const i = i0 + di, r = r0 + dr; if (i < 0 || r < 0 || i >= w || r >= h) continue;
        const k = r * w + i; if (solid[k]) continue; sw += wt; sv += wt * A[k];
      }
      return sw > 0 ? sv / sw : 0;
    }
    function stepParticles(ts) {
      raf = 0;
      if (!alive || !meta || !bin || flowMode() !== "particles" || !PT.list.length) return;
      raf = requestAnimationFrame(stepParticles);
      const dt = Math.min(0.05, (ts - (PT.last || ts)) / 1000); PT.last = ts;
      const pl = meta.planes[plane], [w, h] = pl.shape, [U, V] = velFrame(), s = pl.solid, d = dpr(), ctx = parts.getContext("2d"), sx = cssW / w, sy = cssH / h;
      ctx.setTransform(d, 0, 0, d, 0, 0);
      ctx.save(); ctx.globalCompositeOperation = "destination-out"; ctx.fillStyle = "rgba(0,0,0,0.08)"; ctx.fillRect(0, 0, cssW, cssH); ctx.restore();
      ctx.strokeStyle = "rgba(240,246,250,0.75)"; ctx.lineWidth = 1.1; ctx.beginPath();
      const k = 3 / 0.2 * dt;                                 // cells per second at 3x real time
      PT.list.forEach((p, n) => {
        const u = sample(U, p.x, p.y, w, h, s), v = sample(V, p.x, p.y, w, h, s), nx = p.x + u * k, ny = p.y - v * k, ci = Math.floor(nx), cr = Math.floor(ny);
        p.age += 1;
        if (ci < 0 || cr < 0 || ci >= w || cr >= h || s[cr * w + ci] || p.age > 160 || Math.abs(u) + Math.abs(v) < 0.002) { PT.list[n] = spawn(true); return; }
        ctx.moveTo(p.x * sx, p.y * sy); ctx.lineTo(nx * sx, ny * sy); p.x = nx; p.y = ny;
      });
      ctx.stroke();
    }
    function syncFlow() {
      if (raf) { cancelAnimationFrame(raf); raf = 0; }
      resetParticles();
      if (flowMode() === "particles" && alive) { PT.last = 0; raf = requestAnimationFrame(stepParticles); }
    }
    const onMotion = () => { syncFlow(); draw(); };
    if (mq.addEventListener) mq.addEventListener("change", onMotion);

    // ---- colour bar, readout
    function drawBar() {
      const f = field(), L = lut(f, TOG.bands), c = cbar.querySelector("canvas").getContext("2d");
      for (let i = 0; i < 256; i++) { const b = 1 + Math.round(i / 255 * 254); c.fillStyle = `rgb(${L[b * 3]},${L[b * 3 + 1]},${L[b * 3 + 2]})`; c.fillRect(i, 0, 1, 8); }
      const sp = cbar.querySelectorAll(":scope > span");
      sp[0].textContent = fmt(f.lo, f.unit); sp[1].textContent = fmt(f.hi, f.unit) + (f.scale === "sqrt" ? " · √ scale" : "");
      ticks.replaceChildren();
      if (TOG.bands && isTemp(f)) {
        TB.slice(1, -1).forEach((v) => {
          if (v <= f.lo || v >= f.hi) return;
          const t = el("span", null, String(v)), s = (v - f.lo) / (f.hi - f.lo);
          t.style.left = (Math.sqrt(s) * 100).toFixed(2) + "%"; ticks.appendChild(t);
        });
      }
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
    // The cell the inspector shows: pinned, else hovered, else the flame base on this cut, else the middle of the gas.
    function defaultCell() {
      const pl = meta.planes[plane], [w, h] = pl.shape, g = geo(), p = g && g.probes && g.probes.flame_base;
      let at = null; atFlame = false;
      if (p && hasLayers()) {
        const [a, b, c] = axes(), L = meta.layers[plane], e = pl.ext;
        if (p[c] >= L[0] - 0.12 && p[c] <= L[1] + 0.12) { at = [Math.floor((p[a] - e[0]) / 0.2), Math.floor((e[3] - p[b]) / 0.2)]; atFlame = true; }
      }
      if (!at) at = [Math.floor(w / 2), Math.floor(h / 2)];
      return [Math.max(0, Math.min(w - 1, at[0])), Math.max(0, Math.min(h - 1, at[1]))];
    }
    const inspected = () => pin || hover || defaultCell();
    function cellInfo() {
      if (!meta) return null;
      const pl = meta.planes[plane], w = pl.shape[0], at = inspected(), e = pl.ext;
      return { col: at[0], row: at[1], u: e[0] + (at[0] + 0.5) * 0.2, v: e[3] - (at[1] + 0.5) * 0.2, axes: pl.ax.slice(), pinned: !!pin && at === pin, wall: !!pl.solid[at[1] * w + at[0]], time: time() };
    }
    function drawReadout() {
      const pl = meta.planes[plane], w = pl.shape[0], n = w * pl.shape[1], at = inspected(), info = cellInfo();
      [...read.children].forEach((row) => {
        const f = meta.fields.find((x) => x.key === row.dataset.k), dd = row.lastChild;
        row.classList.toggle("on", f.key === key);
        const i = at[1] * w + at[0];
        dd.textContent = pl.solid[i] ? "wall" : fmt(decode(f, bin[off[f.key + plane] + ti * n + i]), f.unit);
      });
      cell.textContent = `${pl.ax[0]} ${info.u.toFixed(1)} m · ${pl.ax[1]} ${info.v.toFixed(1)} m${info.pinned ? " · pinned" : !hover && atFlame ? " · flame base" : ""}`;
      unpin.hidden = !pin;
      cellSubs.slice().forEach((fn) => { try { fn(info); } catch (e) { setTimeout(() => { throw e; }); } });
    }

    function setIndex(i, emit) {
      ti = Math.max(0, Math.min(meta.times.length - 1, i)); slider.value = ti;
      clock.textContent = time() + " s";
      draw();
      if (emit) subs.slice().forEach((fn) => { try { fn(time()); } catch (e) { setTimeout(() => { throw e; }); } });
    }
    function changed() { hover = null; base = null; drawBar(); draw(); }
    function stop() { if (timer) { clearInterval(timer); timer = null; } play.textContent = "Play"; }

    const cellAt = (e) => {
      const r = cv.getBoundingClientRect(), s = meta.planes[plane].shape;
      return [Math.max(0, Math.min(s[0] - 1, Math.floor((e.clientX - r.left) / r.width * s[0]))), Math.max(0, Math.min(s[1] - 1, Math.floor((e.clientY - r.top) / r.height * s[1])))];
    };
    cv.addEventListener("mousemove", (e) => { if (meta) { hover = cellAt(e); draw(); } });
    cv.addEventListener("mouseleave", () => { hover = null; if (meta) draw(); });
    unpin.onclick = () => { pin = null; if (meta) draw(); };
    cv.addEventListener("click", (e) => {
      if (!meta) return;
      const c = cellAt(e); pin = pin && pin[0] === c[0] && pin[1] === c[1] ? null : c; draw();
    });
    qSel.onchange = () => { key = qSel.value; changed(); };
    pSel.onchange = () => { plane = pSel.value; pin = null; cssW = 0; uvAt = ""; changed(); fit(); syncFlow(); };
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
      stop(); bin = null; velBin = null; msg.textContent = "";
      if (!f || !f.meta || !f.data) { msg.textContent = "No field data for this run."; return; }
      msg.textContent = "Loading…";
      try {
        const [m, b, v] = await Promise.all([getMeta(f.meta), getData(f.data), f.vel ? getData(f.vel).catch(() => null) : null]);
        if (!alive || my !== token) return;
        const first = !meta || meta !== m;
        meta = m; bin = b; velBin = v; off = offsets(m); base = null; uvAt = ""; pin = null;
        solidRGB = rgb(host, "--line-2", "#2c303b");
        if (first) {
          qSel.replaceChildren(...m.fields.map((x) => { const o = el("option", null, x.label + (x.unit && x.unit !== "-" ? " (" + (x.unit === "mol/mol" ? "%" : x.unit) + ")" : "")); o.value = x.key; return o; }));
          pSel.replaceChildren(...m.order.map((p) => { const o = el("option", null, m.planes[p].label); o.value = p; return o; }));
          slider.max = m.times.length - 1;
          buildReadout();
        }
        if (!m.fields.some((x) => x.key === key)) key = (m.fields.find((x) => x.key === "T") || m.fields[0]).key;
        if (!m.order.includes(plane)) plane = m.order[0];
        qSel.value = key; pSel.value = plane;
        msg.textContent = ""; hover = null; cssW = 0;
        syncTog(); drawBar(); fit(); setIndex(ti, false); syncFlow();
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
      get cell() { return cellInfo(); },
      pin(at) { pin = Array.isArray(at) ? [at[0] | 0, at[1] | 0] : null; if (meta) draw(); },
      onCell(fn) { if (typeof fn !== "function") return () => {}; cellSubs.push(fn); return () => { const i = cellSubs.indexOf(fn); if (i >= 0) cellSubs.splice(i, 1); }; },
      setTime(t) { want = t; if (meta && typeof t === "number" && isFinite(t)) setIndex(nearest(t), false); },
      onTime(fn) { if (typeof fn !== "function") return () => {}; subs.push(fn); return () => { const i = subs.indexOf(fn); if (i >= 0) subs.splice(i, 1); }; },
      setRun(r) { run = r; return load().then(() => { if (want != null) api.setTime(want); }); },
      destroy() {
        alive = false; stop(); if (raf) cancelAnimationFrame(raf); raf = 0;
        if (ro) ro.disconnect(); if (mq.removeEventListener) mq.removeEventListener("change", onMotion);
        subs.length = 0; cellSubs.length = 0; if (root.parentNode) root.parentNode.removeChild(root);
      },
    };
    syncTog();
    load().then(() => { if (want != null) api.setTime(want); });
    return api;
  }

  window.SimFields = { mount };
})();
