// Field board (global SimFields): one saved solver quantity on the cuts of the module, with a time slider and the
// CAE overlays (temperature bands, flame outline, in-plane flow, CO2 contour lines, boundary conditions, probes, mesh).
// Classic script; no dependency on other sim modules. Styles are .sf-* in mir.css; the multi-view layout and the
// colours drawn on the map (--sf-* tokens) are in sim_workbench.css.
//
//   const f = SimFields.mount(host, {run, time, multi});   run.fields = {meta, data, vel, series} (URLs); time in seconds
//     multi: false   one cut, picked from the Cut dropdown
//     multi: true    all cuts at once as an ortho view (plan over side, section beside side), one quantity, one colour
//                    bar and one clock; hovering a cell draws its crosshair in the other views, each view shows the
//                    other cuts as dashed lines, and the button in a view's title shows that view alone (and back)
//   f.setTime(t)        snaps to the nearest saved time; does not call onTime
//   f.onTime(fn)        fn(t) when the user moves the slider or play steps; returns the unsubscribe function
//   f.time              the time on screen (s)
//   f.setRun(run)       another run, same host; f.destroy()
//   f.pin([col, row] | null, plane?)   pins the cell the inspector shows (null unpins; plane defaults to the first view)
//   f.cell = {plane,col,row,u,v,axes,pinned,wall,time} on screen
//   f.onCell(fn)        fn(cell) whenever the inspected cell or its time changes; returns the unsubscribe function
// The inspector (.sf-read) lists all values at the pinned cell, else the hovered one, else the flame base (or the
// first cut's middle when the flame is on no cut); click a cell to pin, click it again or "Unpin" to release.
//
//   SimFields.viewTitle(meta, plane)        "Plan · z −0.7 m"
//   SimFields.ortho(meta, {W, H, solo})     {lay: "below"|"side"|"corner", s: px per cell, size: {plane: [w, h]}} for a W x H body
//   SimFields.links(meta, src, plane)       what view `plane` draws for the cursor src = {pl, at: [col, row]} | null:
//                                           {cross: [u, v] | null (world m on its axes), planes: [{p, axis: 0|1, at}]}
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
  // boundary-condition colours: tokens in sim_workbench.css, then the theme's own
  const BC_TOK = { CANDLE: ["--sf-bc-candle", "--fire"], FAN_SUPPLY: ["--sf-bc-supply", "--o2"], OPEN: ["--sf-bc-open", "--ok"], EXTINGUISHER: ["--sf-bc-nozzle", "--agent"],
    BURNER: ["--sf-bc-candle", "--fire"], HVAC_SUPPLY: ["--sf-bc-supply", "--o2"], HVAC_RETURN: ["--sf-bc-open", "--ok"] };
  const MOON = typeof window !== "undefined" && window.SimCase && window.SimCase.isMoon ? window.SimCase : null;   // Moon: other boundary names, no agent
  const BC_NAME = MOON ? MOON.bcNames : { CANDLE: "Candle", FAN_SUPPLY: "Supply", OPEN: "Open", EXTINGUISHER: "Nozzle" };
  // Overlay options, grouped: the physics overlays as chips in the tool row; the reference and display aids in the
  // "Show" menu; Bands beside the colour bar (it changes the colour scale, it adds nothing to the map).
  const TOGGLES = [["bands", "Bands"], ["flame", "Flame"], ["flow", "Flow"], ["co2", "CO₂ lines"], ["bcs", "Boundary conditions"], ["probes", "Probes"],
    ["labels", "Labels"], ["axes", "Axes"], ["mesh", "Mesh grid"]];
  const CHIPS = ["flame", "flow", "co2"], MENU = ["bcs", "probes", "labels", "axes", "mesh"];
  // labels: the text chips on the map (BC names, probe names, the other cuts' letters); the markers stay
  // axes: the other cuts drawn as dashed lines with their letter (multi view); the hover crosshair stays
  const TOG = { bands: true, flame: true, flow: true, co2: false, bcs: true, probes: false, mesh: false, labels: true, axes: true };   // kept across mounts
  const AXI = { x: 0, y: 1, z: 2 };
  const VIEW = { z: "Plan", y: "Side", x: "Section" };
  const GAP = 8, READ_MIN = 84, READ_W = 176, READ_C = 172, LABEL_H = 17;   // multi layout (px): gaps, inspector below / beside / in the corner, view titles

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
  const metre = (v) => (Math.abs(v) < 0.05 ? 0 : v).toFixed(1).replace("-", "−");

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
  const tokOf = (node, ...names) => {                       // first token set on node (theme colours, read at draw time)
    const cs = getComputedStyle(node);
    for (const n of names) { const v = cs.getPropertyValue(n).trim(); if (v) return v; }
    return "";
  };
  function rgbOf(node, ...names) {                          // a token as [r, g, b] (the wall colour of the image)
    const v = tokOf(node, ...names);
    if (!v) return [128, 128, 128];
    const c = document.createElement("canvas").getContext("2d");
    c.fillStyle = v;
    const h = c.fillStyle;                                   // normalised to #rrggbb
    return /^#[0-9a-f]{6}$/i.test(h) ? [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)) : [128, 128, 128];
  }
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const inLayer = (c0, c1, L) => (c0 === c1 ? c0 >= L[0] - 1e-6 && c0 <= L[1] + 1e-6 : c1 > L[0] + 1e-6 && c0 < L[1] - 1e-6);

  // ---- geometry shared by the views (pure; exported for the tests)
  const axesOf = (meta, p) => { const a = meta.planes[p].ax.map((s) => AXI[s]); return [a[0], a[1], 3 - a[0] - a[1]]; };
  const depthOf = (meta, p) => (meta.layers && meta.layers[p] ? (meta.layers[p][0] + meta.layers[p][1]) / 2 : null);
  function viewTitle(meta, p) {
    const d = depthOf(meta, p), name = VIEW[p];
    if (!name || d == null) return meta.planes[p].label || p;
    return `${name} · ${p} ${metre(d)} m`;
  }
  // World position of a cell's centre: [x, y, z] (the depth is the middle of the cut's cell layer).
  function worldOf(meta, src) {
    const pl = meta.planes[src.pl], e = pl.ext, cm = meta.cell_m || 0.2, [a, b, c] = axesOf(meta, src.pl), w = [0, 0, 0];
    w[a] = e[0] + (src.at[0] + 0.5) * cm; w[b] = e[3] - (src.at[1] + 0.5) * cm; w[c] = depthOf(meta, src.pl);
    return w;
  }
  function links(meta, src, p) {
    const [a, b] = axesOf(meta, p), planes = [];
    meta.order.forEach((q) => {
      const d = depthOf(meta, q), c = axesOf(meta, q)[2];
      if (q === p || d == null) return;
      if (c === a) planes.push({ p: q, axis: 0, at: d }); else if (c === b) planes.push({ p: q, axis: 1, at: d });
    });
    let cross = null;
    if (src && src.pl !== p && meta.planes[src.pl] && depthOf(meta, src.pl) != null) { const w = worldOf(meta, src); cross = [w[a], w[b]]; }
    return { cross, planes };
  }
  // Ortho layout of the views in a W x H body: plan (z) over side (y), section (x) beside side; the inspector below
  // the views, beside them, or in the corner beside the plan, whichever gives the larger scale. solo: one view alone.
  function ortho(meta, o) {
    const sh = (p) => meta.planes[p].shape, has = (p) => meta.order.includes(p) && meta.planes[p];
    const W = o.W, H = o.H, size = {};
    let cols, rows, labels, gx;
    if (o.solo || !(has("z") && has("y") && has("x"))) {
      const p = o.solo || meta.order[0];
      [cols, rows] = sh(p); labels = 1; gx = 0;
    } else {
      cols = Math.max(sh("z")[0], sh("y")[0]) + sh("x")[0]; rows = sh("z")[1] + Math.max(sh("y")[1], sh("x")[1]); labels = 2; gx = GAP;
    }
    const gy = (labels - 1) * GAP + labels * LABEL_H;
    const fit = { side: Math.min((W - gx - READ_W - GAP) / cols, (H - gy) / rows), below: Math.min((W - gx) / cols, (H - gy - READ_MIN - GAP) / rows) };
    if (labels === 2) {                                      // corner: the inspector in the free corner beside the plan
      const c1 = cols - sh("x")[0], wx = sh("x")[0], sw = (W - GAP - READ_C) / c1 * wx <= READ_C ? (W - GAP - READ_C) / c1 : (W - GAP) / cols;
      fit.corner = Math.min(sw, (H - gy) / rows);
    }
    const lay = Object.keys(fit).reduce((a, b) => (fit[b] > fit[a] ? b : a)), s = Math.max(1, fit[lay]);   // ties: side, below, corner
    (o.solo ? [o.solo] : labels === 1 ? [meta.order[0]] : ["z", "y", "x"]).forEach((p) => { size[p] = [Math.round(sh(p)[0] * s), Math.round(sh(p)[1] * s)]; });
    return { lay, s, size };
  }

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
    const multi = !!opts.multi;
    let run = opts.run, alive = true, meta = null, bin = null, velBin = null, off = null, token = 0;
    let key = null, ti = 0, hover = null, pin = null, timer = null, solidRGB = [128, 128, 128], solo = null;
    let raf = 0, queued = 0, atFlame = false, lastT = 0;
    const subs = [], cellSubs = [];
    const mq = typeof matchMedia === "function" ? matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };

    const root = el("div", "sf" + (multi ? " sf-multi" : ""));
    root.innerHTML =
      `<div class="sf-bar">
        ${multi ? `<select class="sf-q" aria-label="Quantity"></select>` : `<label>Quantity <select class="sf-q" aria-label="Quantity"></select></label>`}
        ${multi ? "" : `<label>Cut <select class="sf-p" aria-label="Cut"></select></label>`}
      </div>
      <div class="sf-tog" role="group" aria-label="Overlays"></div>
      <div class="sf-body">
        <div class="sf-read"><div class="sf-rh"><span class="sf-cell"></span><button class="sf-unpin" type="button" hidden>Unpin</button></div><dl class="sf-rl"></dl></div>
      </div>
      <div class="sf-cbar"><span></span><div class="sf-cmid"><canvas width="256" height="8"></canvas><div class="sf-ticks"></div></div><span></span></div>
      <div class="sf-time">
        <button class="mir-btn sf-play" type="button" aria-label="Play" title="Play">▶</button>
        <input class="sf-t" type="range" min="0" max="0" step="1" value="0" aria-label="Time">
        <span class="sf-clock"></span>
      </div>
      <div class="sf-msg"></div>`;
    host.replaceChildren(root);
    const $ = (c) => root.querySelector(c);
    const qSel = $(".sf-q"), pSel = $(".sf-p"), body = $(".sf-body"), readBox = $(".sf-read"),
      read = $(".sf-rl"), unpin = $(".sf-unpin"), cbar = $(".sf-cbar"), ticks = $(".sf-ticks"), play = $(".sf-play"), slider = $(".sf-t"), clock = $(".sf-clock"),
      msg = $(".sf-msg"), cell = $(".sf-cell"), tog = $(".sf-tog");
    if (multi) { root.querySelector(".sf-bar").appendChild(tog); }   // one tool row: quantity, then the overlays

    const field = () => meta.fields.find((f) => f.key === key);
    const time = () => (meta ? meta.times[ti] : 0);
    const dpr = () => Math.min(2, window.devicePixelRatio || 1);
    const geo = () => (meta && meta.geo && run && (meta.geo[run.id] || meta.geo[String(run.id).replace(/^ext360_/, "")])) || null;
    const meta_has = (k) => !!(meta && Array.isArray(meta.fields) && meta.fields.some((x) => x.key === k));
    const hasVel = () => !!(velBin && meta && meta.vmax && meta.layout && meta.layout.vel_plane_offsets);
    const hasLayers = () => !!(meta && meta.layers);
    const flowMode = () => (TOG.flow && hasVel() ? (mq.matches ? "arrows" : "particles") : null);
    const cm = () => (meta && meta.cell_m) || 0.2;
    const tok = (...n) => tokOf(root, ...n);

    // ---- the views: one canvas pair per cut (one view in single mode, its cut picked from the dropdown)
    const views = [];
    function makeView(plane) {
      const V = { plane, cssW: 0, cssH: 0, base: null, uvAt: "", UV: null, PT: { list: [], gas: [] } };
      const map = el("div", "sf-map");
      map.innerHTML = `<div class="sf-stage"><canvas class="sf-cv" aria-label="Field map"></canvas><canvas class="sf-parts" aria-hidden="true"></canvas></div>`;
      Object.assign(V, { map, stage: map.firstChild, cv: map.querySelector(".sf-cv"), parts: map.querySelector(".sf-parts") });
      if (multi) {
        V.box = el("div", "sf-view"); V.box.dataset.plane = plane;
        const h = el("div", "sf-vh");
        V.title = el("span", "sf-vt"); V.max = el("button", "sf-max"); V.max.type = "button";
        V.max.onclick = () => { solo = solo ? null : V.plane; hover = null; relayout(); };
        h.append(V.title, V.max); V.box.append(h, map);
        V.cv.setAttribute("aria-label", "Field map, " + (VIEW[plane] || plane));
      } else V.box = map;
      body.insertBefore(V.box, readBox);
      const cellAt = (e) => {
        const r = V.cv.getBoundingClientRect(), s = meta.planes[V.plane].shape;
        return [Math.max(0, Math.min(s[0] - 1, Math.floor((e.clientX - r.left) / r.width * s[0]))), Math.max(0, Math.min(s[1] - 1, Math.floor((e.clientY - r.top) / r.height * s[1])))];
      };
      V.cv.addEventListener("mousemove", (e) => { if (meta) { hover = { pl: V.plane, at: cellAt(e) }; queue(); } });
      V.cv.addEventListener("mouseleave", () => { hover = null; if (meta) queue(); });
      V.cv.addEventListener("click", (e) => {
        if (!meta) return;
        const c = cellAt(e);
        pin = pin && pin.pl === V.plane && pin.at[0] === c[0] && pin.at[1] === c[1] ? null : { pl: V.plane, at: c };
        drawAll();
      });
      views.push(V);
      return V;
    }
    const shown = () => views.filter((V) => !multi || !solo || V.plane === solo);
    const same = (p, q) => p && q && p.pl === q.pl && p.at[0] === q.at[0] && p.at[1] === q.at[1];

    // ---- toggles: chips (Flame, Flow, CO₂ lines), the Show menu (checkboxes), Bands at the colour bar
    const togBtn = {}, togBox = {}, LABEL = Object.fromEntries(TOGGLES);
    function flip(k) {
      TOG[k] = !TOG[k]; syncTog();
      if (k === "flow") syncFlow();
      if (k === "bands") views.forEach((V) => { V.base = null; });
      drawAll();
      if (k === "bands" && meta) drawBar();
    }
    const chipBtn = (k) => { const b = el("button", "mir-chip sf-tg", LABEL[k]); b.type = "button"; b.dataset.k = k; b.onclick = () => flip(k); togBtn[k] = b; return b; };
    CHIPS.forEach((k) => tog.appendChild(chipBtn(k)));
    const showWrap = el("div", "sf-show"), showBtn = el("button", "mir-chip sf-showbtn", "Show ▾"), menu = el("div", "sf-menu");
    showBtn.type = "button"; showBtn.setAttribute("aria-haspopup", "true"); showBtn.setAttribute("aria-expanded", "false");
    menu.hidden = true; menu.setAttribute("role", "group"); menu.setAttribute("aria-label", "Show on the map");
    MENU.forEach((k) => {
      const lab = el("label", "sf-mi"), box = document.createElement("input");
      box.type = "checkbox"; box.dataset.k = k; box.onchange = () => flip(k);
      lab.append(box, document.createTextNode(LABEL[k])); menu.appendChild(lab); togBox[k] = box;
    });
    showWrap.append(showBtn, menu); tog.appendChild(showWrap);
    const openMenu = (on) => { menu.hidden = !on; showBtn.setAttribute("aria-expanded", String(on)); };
    showBtn.onclick = (e) => { e.stopPropagation(); openMenu(menu.hidden); };
    const offMenu = (e) => { if (!menu.hidden && !showWrap.contains(e.target)) openMenu(false); };
    const escMenu = (e) => { if (e.key === "Escape" && !menu.hidden) { openMenu(false); showBtn.focus(); } };
    document.addEventListener("click", offMenu, true);
    document.addEventListener("keydown", escMenu);
    cbar.appendChild(chipBtn("bands"));
    togBtn.bands.title = "Banded colours (fixed temperature bands) or a smooth scale";
    function syncTog() {
      if (togBtn.co2) togBtn.co2.style.display = MOON && !meta_has("AGENT") ? "none" : "";   // Moon: no extinguisher agent, no CO₂ lines
      const dead = { flow: !hasVel(), bcs: !geo() || !hasLayers(), probes: !geo() || !hasLayers(), axes: !multi };
      Object.entries(togBtn).forEach(([k, b]) => { b.disabled = !!dead[k]; b.setAttribute("aria-pressed", String(TOG[k] && !dead[k])); });
      Object.entries(togBox).forEach(([k, b]) => { b.disabled = !!dead[k]; b.checked = !!(TOG[k] && !dead[k]); b.parentNode.classList.toggle("off", !!dead[k]); });
    }

    // ---- geometry of the canvases
    function relayout() {                                    // multi: size every view from the body, then fit them
      if (!meta || !multi) return;
      const W = body.clientWidth, H = body.clientHeight;
      if (!W || !H) return;
      const L = ortho(meta, { W, H, solo });
      root.dataset.lay = L.lay;
      if (solo) root.dataset.solo = solo; else delete root.dataset.solo;
      views.forEach((V) => {
        const sz = L.size[V.plane], on = !!sz;
        V.box.hidden = !on;
        V.box.style.gridArea = solo ? "v" : V.plane;
        V.title.textContent = viewTitle(meta, V.plane);
        V.max.textContent = solo ? "⤡" : "⤢";
        V.max.setAttribute("aria-label", solo ? "Show all views" : "Expand");
        V.max.title = V.max.getAttribute("aria-label");
        if (on) { V.box.style.width = V.map.style.width = sz[0] + "px"; V.map.style.height = sz[1] + "px"; }
      });
      views.forEach((V) => { if (!V.box.hidden) fit(V, true); });
      drawAll(); syncFlow();
    }
    function fit(V, quiet) {
      if (!meta) return;
      if (!multi) root.dataset.plane = V.plane;              // the page may lay the inspector out per cut
      const [w, h] = meta.planes[V.plane].shape, bw = V.map.clientWidth, bh = V.map.clientHeight;
      if (!bw || !bh) return;
      const s = Math.min(bw / w, bh / h), W = Math.floor(w * s), H = Math.floor(h * s), d = dpr();
      if (W === V.cssW && H === V.cssH && V.cv.width === Math.round(W * d)) return;
      V.cssW = W; V.cssH = H;
      V.stage.style.width = W + "px"; V.stage.style.height = H + "px";
      for (const c of [V.cv, V.parts]) { c.width = Math.round(W * d); c.height = Math.round(H * d); }
      if (!quiet) { drawAll(); syncFlow(); }
    }
    const pxOf = (V) => { const e = meta.planes[V.plane].ext; return (u) => (u - e[0]) / (e[1] - e[0]) * V.cssW; };
    const pyOf = (V) => { const e = meta.planes[V.plane].ext; return (v) => (e[3] - v) / (e[3] - e[2]) * V.cssH; };

    // ---- smooth walls from the CAD (meta.planes[p].outline, simulation/mir/library/field_outlines.py): the gas domain's
    // section as closed loops in metres. Walls = outside the outline, plus the voxel walls whose centre is inside it (real
    // obstacles the CAD gas domain does not cut out, e.g. the TGK unit). A voxel wall cell whose centre is outside the
    // outline but which the outline partly covers (the staircase) shows the nearest gas value, clipped to the outline.
    // Display only: FDS solved on the voxels.
    const hasOutline = (pl) => Array.isArray(pl.outline) && pl.outline.length > 0;
    function inLoops(loops, u, v) {
      let c = false;
      for (const L of loops) for (let i = 0, n = L.length, j = n - 1; i < n; j = i++) {
        const [x1, y1] = L[j], [x2, y2] = L[i];
        if ((y1 > v) !== (y2 > v) && u < x1 + (v - y1) * (x2 - x1) / (y2 - y1)) c = !c;
      }
      return c;
    }
    function obstacles(pl) {                                 // 1 = a voxel wall cell whose centre is inside the CAD gas outline
      if (pl._obst) return pl._obst;
      const [w, h] = pl.shape, e = pl.ext, cu = (e[1] - e[0]) / w, cv = (e[3] - e[2]) / h, o = new Uint8Array(w * h);
      for (let r = 0; r < h; r++) for (let i = 0; i < w; i++) {
        const k = r * w + i;
        if (pl.solid[k] && inLoops(pl.outline, e[0] + (i + 0.5) * cu, e[3] - (r + 0.5) * cv)) o[k] = 1;
      }
      return (pl._obst = o);
    }
    function outlinePaths(V, pl) {                           // Path2Ds in CSS px: gas (the loops) and wall (outside + obstacles), even-odd
      const id = V.cssW + "x" + V.cssH;
      if (V.outl && V.outl.id === id && V.outl.pl === pl) return V.outl;
      const px = pxOf(V), py = pyOf(V), [w, h] = pl.shape, sx = V.cssW / w, sy = V.cssH / h, ob = obstacles(pl);
      const gas = new Path2D(), wall = new Path2D();
      wall.rect(-1, -1, V.cssW + 2, V.cssH + 2);
      pl.outline.forEach((L) => {
        [gas, wall].forEach((P) => { L.forEach(([u, v], i) => (i ? P.lineTo(px(u), py(v)) : P.moveTo(px(u), py(v)))); P.closePath(); });
      });
      for (let r = 0; r < h; r++) for (let i = 0; i < w; i++) if (ob[r * w + i]) wall.rect(i * sx, r * sy, sx, sy);
      V.outl = { id, pl, gas, wall };
      return V.outl;
    }

    // ---- the colour image of a cut: bilinear over gas cells, 8 px per cell
    function baseImage(V, f, pl, w, h) {
      const smooth = hasOutline(pl);
      const sig = [run && run.id, key, V.plane, ti, TOG.bands, smooth].join("|");
      if (V.base && V.base.sig === sig) return V.base.canvas;
      const U = 8, W = w * U, H = h * U, c = document.createElement("canvas"); c.width = W; c.height = H;
      const x = c.getContext("2d"), img = x.createImageData(W, H), d = img.data, L = lut(f, TOG.bands), o0 = off[f.key + V.plane] + ti * w * h, solid = pl.solid;
      const ob = smooth ? obstacles(pl) : null;
      const nearGas = (ci, cr) => {                          // the closest gas cell's value, within 3 cells
        for (let rad = 1; rad <= 3; rad++) {
          let best = -1, bd = Infinity;
          for (let dr = -rad; dr <= rad; dr++) for (let di = -rad; di <= rad; di++) {
            const i = ci + di, r = cr + dr;
            if (i < 0 || r < 0 || i >= w || r >= h || solid[r * w + i]) continue;
            const dd = di * di + dr * dr; if (dd < bd) { bd = dd; best = r * w + i; }
          }
          if (best >= 0) return bin[o0 + best];
        }
        return 0;
      };
      for (let y = 0; y < H; y++) for (let X = 0; X < W; X++) {
        const ci = Math.floor(X / U), cr = Math.floor(y / U), o = (y * W + X) * 4, wallCell = solid[cr * w + ci];
        if (wallCell && (!smooth || ob[cr * w + ci])) { d[o] = solidRGB[0]; d[o + 1] = solidRGB[1]; d[o + 2] = solidRGB[2]; d[o + 3] = 255; continue; }
        const fx = (X + 0.5) / U - 0.5, fy = (y + 0.5) / U - 0.5, i0 = Math.floor(fx), r0 = Math.floor(fy), ax = fx - i0, ay = fy - r0;
        let sw = 0, sv = 0;
        for (const [di, dr, wt] of [[0, 0, (1 - ax) * (1 - ay)], [1, 0, ax * (1 - ay)], [0, 1, (1 - ax) * ay], [1, 1, ax * ay]]) {
          const i = Math.min(w - 1, Math.max(0, i0 + di)), r = Math.min(h - 1, Math.max(0, r0 + dr)), k = r * w + i;
          if (!solid[k] && wt > 0) { sw += wt; sv += wt * bin[o0 + k]; }
        }
        const raw = sw > 0 ? sv / sw : wallCell ? nearGas(ci, cr) : bin[o0 + cr * w + ci];
        if (wallCell && !raw) { d[o] = solidRGB[0]; d[o + 1] = solidRGB[1]; d[o + 2] = solidRGB[2]; d[o + 3] = 255; continue; }
        const b = Math.max(1, Math.min(255, Math.round(raw)));
        d[o] = L[b * 3]; d[o + 1] = L[b * 3 + 1]; d[o + 2] = L[b * 3 + 2]; d[o + 3] = 255;
      }
      x.putImageData(img, 0, 0);
      V.base = { sig, canvas: c };
      return c;
    }
    const frame = (k, plane) => {                            // decoded values of one field on a cut at the current time
      const f = meta.fields.find((x) => x.key === k), [w, h] = meta.planes[plane].shape, n = w * h, o = off[k + plane] + ti * n, out = new Float32Array(n);
      for (let i = 0; i < n; i++) out[i] = decode(f, bin[o + i]);
      return out;
    };
    function velFrame(V) {                                   // in-plane velocity [u, v] in m/s, cached per time and cut
      const id = run.id + V.plane + ti;
      if (V.uvAt === id) return V.UV;
      const [w, h] = meta.planes[V.plane].shape, n = w * h, o = meta.layout.vel_plane_offsets[V.plane] + ti * 2 * n, k = meta.vmax / 127;
      const U = new Float32Array(n), Vv = new Float32Array(n);
      for (let i = 0; i < n; i++) { U[i] = ((velBin[o + i] << 24) >> 24) * k; Vv[i] = ((velBin[o + n + i] << 24) >> 24) * k; }
      V.uvAt = id; V.UV = [U, Vv];
      return V.UV;
    }

    // ---- drawing (colours: palette() reads the tokens once per frame)
    function palette() {
      const bc = {};
      Object.keys(BC_TOK).forEach((k) => { bc[k] = tok(...BC_TOK[k], "--accent"); });
      return {
        onMap: tok("--sf-on-map", "--panel"), shade: tok("--sf-map-shade", "--ink"), flame: tok("--sf-flame", "--panel"),
        ink: tok("--ink"), panel: tok("--panel", "--bg"), muted: tok("--muted", "--ink"), accent: tok("--accent", "--ink"), bc,
      };
    }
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
    // a label chip on the map: page-coloured box, ink text, optional colour swatch
    function chip(ctx, P, text, x, y, swatch) {
      const tw = ctx.measureText(text).width, sw = swatch ? 7 : 0;
      if (!TOG.labels) return tw + sw;                       // Labels off: keep the layout, draw no text
      ctx.globalAlpha = 0.88; ctx.fillStyle = P.panel; ctx.fillRect(x - 3 - sw, y - 13, tw + 6 + sw, 15); ctx.globalAlpha = 1;
      if (swatch) { ctx.fillStyle = swatch; ctx.fillRect(x - sw - 1, y - 10, 4, 9); }
      ctx.fillStyle = P.ink; ctx.fillText(text, x, y);
      return tw + sw;
    }
    function drawBCs(V, ctx, P) {
      const g = geo(), [a, b, c] = axesOf(meta, V.plane), L = meta.layers[V.plane], e = meta.planes[V.plane].ext, px = pxOf(V), py = pyOf(V);
      const items = (g.vents || []).filter((v) => BC_NAME[v.surf]).map((v) => {
        let dir = v.surf === "CANDLE" ? [0, -1, 0] : v.surf === "FAN_SUPPLY" ? [1, 0, 0] : v.surf === "BURNER" ? [0, 0, 1] : null, block = null;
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
        const xb = v.xb, col = P.bc[v.surf];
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
        const name = BC_NAME[v.surf], tw = ctx.measureText(name).width + 7, lx = Math.max(10, Math.min(px(u1) + 12, V.cssW - tw - 4));
        let ly = Math.max(py(v1) - 4, 14);
        while (placed.some((q) => lx < q[0] + q[2] + 4 && q[0] < lx + tw + 4 && Math.abs(ly - q[1]) < 15) && ly < V.cssH - 2) ly += 15;   // stack overlapping labels
        placed.push([lx, ly, tw]);
        chip(ctx, P, name, lx, ly, col);
      });
      ctx.lineCap = "butt";
    }
    function drawProbes(V, ctx, P) {
      const g = geo(), [a, b, c] = axesOf(meta, V.plane), L = meta.layers[V.plane], px = pxOf(V), py = pyOf(V);
      ctx.font = "10.5px system-ui, sans-serif"; ctx.textBaseline = "middle"; ctx.textAlign = "left";
      Object.entries(g.probes || {}).forEach(([id, p]) => {
        if (p[c] < L[0] - 0.12 || p[c] > L[1] + 0.12) return;
        const x = px(p[a]), y = py(p[b]);
        ctx.fillStyle = P.panel; ctx.strokeStyle = P.ink; ctx.lineWidth = 1.2;
        ctx.beginPath(); ctx.moveTo(x, y - 5); ctx.lineTo(x + 5, y); ctx.lineTo(x, y + 5); ctx.lineTo(x - 5, y); ctx.closePath(); ctx.fill(); ctx.stroke();
        const label = id.replace(/_/g, " "), tw = ctx.measureText(label).width, lx = Math.min(x + 8, V.cssW - tw - 3);
        ctx.textBaseline = "bottom"; chip(ctx, P, label, lx, y + (id === "flame_base" ? -8 : 0) + 7); ctx.textBaseline = "middle";
      });
    }
    function drawArrows(V, ctx, P, pl, w, h) {
      const [U, Vv] = velFrame(V), step = w < 40 ? 1 : 2, sx = V.cssW / w, sy = V.cssH / h;
      ctx.strokeStyle = P.onMap; ctx.fillStyle = P.onMap; ctx.lineWidth = 1; ctx.globalAlpha = 0.85;
      for (let r = 0; r < h; r += step) for (let i = 0; i < w; i += step) {
        const k = r * w + i; if (pl.solid[k]) continue;
        const sp = Math.hypot(U[k], Vv[k]); if (sp < 0.01) continue;
        const x = (i + 0.5) * sx, y = (r + 0.5) * sy, len = Math.min(1, sp / 0.3) * sx * step * 0.9, ux = U[k] / sp, uy = -Vv[k] / sp;
        ctx.beginPath(); ctx.moveTo(x - ux * len / 2, y - uy * len / 2); ctx.lineTo(x + ux * len / 2, y + uy * len / 2); ctx.stroke();
        ctx.beginPath(); ctx.arc(x + ux * len / 2, y + uy * len / 2, 1.3, 0, 7); ctx.fill();
      }
      ctx.globalAlpha = 1;
    }
    // a line that reads on any part of the colour map: a soft dark shade under a light line
    function mapLine(ctx, P, x0, y0, x1, y1, dash) {
      ctx.setLineDash(dash || []);
      ctx.globalAlpha = 0.45; ctx.strokeStyle = P.shade; ctx.lineWidth = 3; ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
      ctx.globalAlpha = 0.95; ctx.strokeStyle = P.onMap; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
      ctx.globalAlpha = 1; ctx.setLineDash([]);
    }
    // the other cuts as dashed lines, and the linked cursor's crosshair (multi mode)
    function drawLinks(V, ctx, P) {
      const e = meta.planes[V.plane].ext, px = pxOf(V), py = pyOf(V), W = V.cssW, H = V.cssH;
      const inU = (u) => u >= e[0] && u <= e[1], inV = (v) => v >= e[2] && v <= e[3];
      const src = hover || pin, L = links(meta, src, V.plane);
      ctx.font = "500 10px ui-monospace, monospace"; ctx.textBaseline = "bottom"; ctx.textAlign = "left";
      if (TOG.axes) L.planes.forEach(({ p, axis, at }) => {     // dashed, with the cut's axis letter at its start (Axes)
        if (axis === 0 ? !inU(at) : !inV(at)) return;
        const x = axis === 0 ? px(at) : 0, y = axis === 1 ? py(at) : 0;
        if (axis === 0) mapLine(ctx, P, x, 0, x, H, [4, 3]); else mapLine(ctx, P, 0, y, W, y, [4, 3]);
        chip(ctx, P, p, axis === 0 ? Math.min(x + 4, W - 9) : 4, axis === 1 ? Math.min(y + 14, H - 1) : 14);
      });
      if (L.cross) {
        const [u, v] = L.cross;
        if (inU(u)) mapLine(ctx, P, px(u), 0, px(u), H);
        if (inV(v)) mapLine(ctx, P, 0, py(v), W, py(v));
      }
    }

    function draw(V, P) {
      if (!meta || !bin || !V.cssW) return;
      const pl = meta.planes[V.plane], [w, h] = pl.shape, f = field(), ctx = V.cv.getContext("2d"), d = dpr(), cssW = V.cssW, cssH = V.cssH, sx = cssW / w, sy = cssH / h, solid = pl.solid;
      ctx.setTransform(d, 0, 0, d, 0, 0); ctx.clearRect(0, 0, cssW, cssH);
      ctx.imageSmoothingEnabled = true;
      const hatch = () => { ctx.strokeStyle = P.ink; ctx.globalAlpha = 0.1; ctx.lineWidth = 1; ctx.beginPath();
        for (let k = -cssH; k < cssW; k += 6) { ctx.moveTo(k, cssH); ctx.lineTo(k + cssH, 0); } ctx.stroke(); ctx.globalAlpha = 1; };
      if (hasOutline(pl)) {
        // smooth walls: the image inside the CAD outline, the walls (outside it, and the obstacle cells) filled and hatched
        const O = outlinePaths(V, pl), ob = obstacles(pl);
        ctx.save(); ctx.clip(O.gas, "evenodd"); ctx.drawImage(baseImage(V, f, pl, w, h), 0, 0, cssW, cssH); ctx.restore();
        ctx.save(); ctx.fillStyle = `rgb(${solidRGB.join(",")})`; ctx.fill(O.wall, "evenodd"); ctx.clip(O.wall, "evenodd"); hatch(); ctx.restore();
        ctx.strokeStyle = P.muted; ctx.lineWidth = 1; ctx.stroke(O.gas);
        ctx.beginPath();
        for (let r = 0; r < h; r++) for (let i = 0; i < w; i++) {
          const s0 = ob[r * w + i];
          if (i < w - 1 && s0 !== ob[r * w + i + 1]) { ctx.moveTo((i + 1) * sx, r * sy); ctx.lineTo((i + 1) * sx, (r + 1) * sy); }
          if (r < h - 1 && s0 !== ob[(r + 1) * w + i]) { ctx.moveTo(i * sx, (r + 1) * sy); ctx.lineTo((i + 1) * sx, (r + 1) * sy); }
        }
        ctx.stroke();
      } else {
        ctx.drawImage(baseImage(V, f, pl, w, h), 0, 0, cssW, cssH);
        // walls: hatch, then traced edges
        ctx.save(); ctx.beginPath();
        for (let r = 0; r < h; r++) for (let i = 0; i < w; i++) if (solid[r * w + i]) ctx.rect(i * sx, r * sy, sx + 0.4, sy + 0.4);
        ctx.clip(); hatch(); ctx.restore();
        ctx.strokeStyle = P.muted; ctx.lineWidth = 1; ctx.beginPath();
        for (let r = 0; r < h; r++) for (let i = 0; i < w; i++) {
          const s0 = solid[r * w + i];
          if (i < w - 1 && s0 !== solid[r * w + i + 1]) { ctx.moveTo((i + 1) * sx, r * sy); ctx.lineTo((i + 1) * sx, (r + 1) * sy); }
          if (r < h - 1 && s0 !== solid[(r + 1) * w + i]) { ctx.moveTo(i * sx, (r + 1) * sy); ctx.lineTo((i + 1) * sx, (r + 1) * sy); }
        }
        ctx.stroke();
      }
      if (TOG.mesh) {
        ctx.strokeStyle = P.onMap; ctx.globalAlpha = 0.14; ctx.lineWidth = 0.6; ctx.beginPath();
        for (let i = 0; i <= w; i++) { ctx.moveTo(i * sx, 0); ctx.lineTo(i * sx, cssH); }
        for (let r = 0; r <= h; r++) { ctx.moveTo(0, r * sy); ctx.lineTo(cssW, r * sy); }
        ctx.stroke(); ctx.globalAlpha = 1;
      }
      if (TOG.co2 && meta.fields.some((x) => x.key === "AGENT")) {
        const ag = frame("AGENT", V.plane);
        [[AGENT_LINES[0], [4, 3], 1.2], [AGENT_LINES[1], [], 2]].forEach(([thr, dash, lw]) => {
          ctx.strokeStyle = P.bc.EXTINGUISHER; ctx.setLineDash(dash); ctx.lineWidth = lw; strokeSegs(ctx, contour(ag, solid, w, h, thr), sx, sy);
        });
        ctx.setLineDash([]);
      }
      if (TOG.flame && meta.fields.some((x) => x.key === "HRRPUV")) {
        ctx.save(); ctx.shadowColor = P.flame; ctx.shadowBlur = 8; ctx.strokeStyle = P.flame; ctx.lineWidth = 2;
        strokeSegs(ctx, contour(frame("HRRPUV", V.plane), solid, w, h, BURN), sx, sy); ctx.restore();
      }
      if (TOG.bcs && geo() && hasLayers()) drawBCs(V, ctx, P);
      if (TOG.probes && geo() && hasLayers()) drawProbes(V, ctx, P);
      if (flowMode() === "arrows") drawArrows(V, ctx, P, pl, w, h);
      if (multi) drawLinks(V, ctx, P);
      const box = (at, color, dash) => {
        const r = [at[0] * sx + 0.75, at[1] * sy + 0.75, sx - 1.5, sy - 1.5];
        ctx.setLineDash(dash); ctx.globalAlpha = 0.5; ctx.strokeStyle = P.shade; ctx.lineWidth = 3.5; ctx.strokeRect(...r);
        ctx.globalAlpha = 1; ctx.strokeStyle = color; ctx.lineWidth = 1.5; ctx.strokeRect(...r); ctx.setLineDash([]);
      };
      if (pin && pin.pl === V.plane) box(pin.at, P.accent, []);
      if (hover && hover.pl === V.plane && !same(hover, pin)) box(hover.at, P.onMap, pin ? [3, 2] : []);
    }
    function drawAll() {
      if (queued) { cancelAnimationFrame(queued); queued = 0; }
      if (!meta || !bin) return;
      const P = palette();
      shown().forEach((V) => draw(V, P));
      drawReadout();
    }
    function queue() { if (!queued) queued = requestAnimationFrame(() => { queued = 0; drawAll(); }); }

    // ---- flow particles (moving 3x real time; arrows instead under reduced motion)
    function resetParticles(V) {
      const d = dpr(), ctx = V.parts.getContext("2d");
      ctx.setTransform(d, 0, 0, d, 0, 0); ctx.clearRect(0, 0, V.cssW, V.cssH);
      V.PT.list = [];
      if (flowMode() !== "particles" || !meta) return;
      const pl = meta.planes[V.plane];
      V.PT.gas = []; pl.solid.forEach((s, k) => { if (!s) V.PT.gas.push(k); });
      V.PT.list = V.PT.gas.length ? Array.from({ length: V.plane === "x" ? 260 : 900 }, () => spawn(V, false)) : [];
    }
    function spawn(V, fresh) {                               // fresh: age 0; the first batch starts at random ages
      const w = meta.planes[V.plane].shape[0], k = V.PT.gas[Math.floor(Math.random() * V.PT.gas.length)];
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
      const live = shown().filter((V) => V.PT.list.length && V.cssW);
      if (!alive || !meta || !bin || flowMode() !== "particles" || !live.length) return;
      raf = requestAnimationFrame(stepParticles);
      const dt = Math.min(0.05, (ts - (lastT || ts)) / 1000); lastT = ts;
      const k = 3 / cm() * dt, onMap = tok("--sf-on-map", "--panel");   // cells per second at 3x real time
      live.forEach((V) => {
        const pl = meta.planes[V.plane], [w, h] = pl.shape, [U, Vv] = velFrame(V), s = pl.solid, d = dpr(), ctx = V.parts.getContext("2d"), sx = V.cssW / w, sy = V.cssH / h;
        ctx.setTransform(d, 0, 0, d, 0, 0);
        ctx.save(); ctx.globalCompositeOperation = "destination-out"; ctx.globalAlpha = 0.08; ctx.fillRect(0, 0, V.cssW, V.cssH); ctx.restore();
        ctx.strokeStyle = onMap; ctx.globalAlpha = 0.75; ctx.lineWidth = 1.1; ctx.beginPath();
        V.PT.list.forEach((p, n) => {
          const u = sample(U, p.x, p.y, w, h, s), v = sample(Vv, p.x, p.y, w, h, s), nx = p.x + u * k, ny = p.y - v * k, ci = Math.floor(nx), cr = Math.floor(ny);
          p.age += 1;
          if (ci < 0 || cr < 0 || ci >= w || cr >= h || s[cr * w + ci] || p.age > 160 || Math.abs(u) + Math.abs(v) < 0.002) { V.PT.list[n] = spawn(V, true); return; }
          ctx.moveTo(p.x * sx, p.y * sy); ctx.lineTo(nx * sx, ny * sy); p.x = nx; p.y = ny;
        });
        ctx.stroke(); ctx.globalAlpha = 1;
      });
    }
    function syncFlow() {
      if (raf) { cancelAnimationFrame(raf); raf = 0; }
      views.forEach(resetParticles);
      if (flowMode() === "particles" && alive) { lastT = 0; raf = requestAnimationFrame(stepParticles); }
    }
    const onMotion = () => { syncFlow(); drawAll(); };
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
    // The cell the inspector shows: pinned, else hovered, else the flame base on a cut on screen, else the middle of the first.
    function defaultCell() {
      const g = geo(), p = g && g.probes && (g.probes.flame_base || (MOON && g.probes.above_fire)), on = shown().map((V) => V.plane);
      atFlame = false;
      if (p && hasLayers()) {
        for (const q of on) {
          const pl = meta.planes[q], [a, b, c] = axesOf(meta, q), L = meta.layers[q], e = pl.ext, [w, h] = pl.shape;
          if (p[c] >= L[0] - 0.12 && p[c] <= L[1] + 0.12) {
            atFlame = true;
            return { pl: q, at: [Math.max(0, Math.min(w - 1, Math.floor((p[a] - e[0]) / cm()))), Math.max(0, Math.min(h - 1, Math.floor((e[3] - p[b]) / cm())))] };
          }
        }
      }
      const q = on[0] || views[0].plane, [w, h] = meta.planes[q].shape;
      return { pl: q, at: [Math.floor(w / 2), Math.floor(h / 2)] };
    }
    const inspected = () => pin || hover || defaultCell();
    function cellInfo() {
      if (!meta) return null;
      const src = inspected(), pl = meta.planes[src.pl], w = pl.shape[0], at = src.at, e = pl.ext;
      return { plane: src.pl, col: at[0], row: at[1], u: e[0] + (at[0] + 0.5) * cm(), v: e[3] - (at[1] + 0.5) * cm(), axes: pl.ax.slice(), pinned: !!pin && src === pin, wall: !!pl.solid[at[1] * w + at[0]], time: time() };
    }
    function drawReadout() {
      const src = inspected(), pl = meta.planes[src.pl], w = pl.shape[0], n = w * pl.shape[1], at = src.at, info = cellInfo();
      [...read.children].forEach((row) => {
        const f = meta.fields.find((x) => x.key === row.dataset.k), dd = row.lastChild;
        row.classList.toggle("on", f.key === key);
        const i = at[1] * w + at[0];
        dd.textContent = pl.solid[i] ? "wall" : fmt(decode(f, bin[off[f.key + src.pl] + ti * n + i]), f.unit);
      });
      const pos = multi ? `${VIEW[src.pl] || src.pl} ${pl.ax[0]} ${info.u.toFixed(1)} ${pl.ax[1]} ${info.v.toFixed(1)} m`   // short: the corner is narrow
        : `${pl.ax[0]} ${info.u.toFixed(1)} m · ${pl.ax[1]} ${info.v.toFixed(1)} m`;
      cell.textContent = pos + (info.pinned ? " · pinned" : !hover && atFlame ? " · flame base" : "");
      unpin.hidden = !pin;
      cellSubs.slice().forEach((fn) => { try { fn(info); } catch (e) { setTimeout(() => { throw e; }); } });
    }

    function setIndex(i, emit) {
      ti = Math.max(0, Math.min(meta.times.length - 1, i)); slider.value = ti;
      clock.textContent = time() + " s";
      drawAll();
      if (emit) subs.slice().forEach((fn) => { try { fn(time()); } catch (e) { setTimeout(() => { throw e; }); } });
    }
    function changed() { hover = null; views.forEach((V) => { V.base = null; }); drawBar(); drawAll(); }
    // play / pause as symbols; the label stays for screen readers
    function playIcon(on) { play.textContent = on ? "❚❚" : "▶"; play.setAttribute("aria-label", on ? "Pause" : "Play"); play.title = on ? "Pause" : "Play"; }
    function stop() { if (timer) { clearInterval(timer); timer = null; } playIcon(false); }

    unpin.onclick = () => { pin = null; if (meta) drawAll(); };
    qSel.onchange = () => { key = qSel.value; changed(); };
    if (pSel) pSel.onchange = () => { const V = views[0]; V.plane = pSel.value; pin = null; V.cssW = 0; V.uvAt = ""; V.base = null; changed(); fit(V); syncFlow(); };
    slider.oninput = () => setIndex(+slider.value, true);
    play.onclick = () => {
      if (timer) { stop(); return; }
      playIcon(true);
      timer = setInterval(() => setIndex((ti + 1) % meta.times.length, true), STEP_MS);
    };
    // the sim screens' theme toggle (sim_shell.js): the wall colour and the labels follow the new tokens
    function onTheme() { if (!meta) return; solidRGB = rgbOf(root, "--line-2", "--line"); views.forEach((V) => { V.base = null; }); drawBar(); queue(); }
    window.addEventListener("sim-theme", onTheme);
    const ro = typeof ResizeObserver === "function" ? new ResizeObserver(() => { if (multi) relayout(); else if (views[0]) fit(views[0]); }) : null;

    async function load() {
      const my = ++token, f = run && run.fields;
      stop(); bin = null; velBin = null; msg.textContent = "";
      if (!f || !f.meta || !f.data) { msg.textContent = "No field data for this run."; return; }
      msg.textContent = "Loading…";
      try {
        const [m, b, v] = await Promise.all([getMeta(f.meta), getData(f.data), f.vel ? getData(f.vel).catch(() => null) : null]);
        if (!alive || my !== token) return;
        const first = !meta || meta !== m;
        meta = m; bin = b; velBin = v; off = offsets(m); pin = null; hover = null;
        solidRGB = rgbOf(root, "--line-2", "--line");
        if (first) {
          qSel.replaceChildren(...m.fields.map((x) => { const o = el("option", null, x.label + (x.unit && x.unit !== "-" ? " (" + (x.unit === "mol/mol" ? "%" : x.unit) + ")" : "")); o.value = x.key; return o; }));
          if (pSel) pSel.replaceChildren(...m.order.map((p) => { const o = el("option", null, m.planes[p].label); o.value = p; return o; }));
          slider.max = m.times.length - 1;
          buildReadout();
          views.splice(0).forEach((V) => V.box.remove());
          if (multi) m.order.forEach(makeView); else makeView(m.order[0]);
          if (ro) { ro.disconnect(); ro.observe(multi ? body : views[0].map); }
        }
        views.forEach((V) => { V.base = null; V.uvAt = ""; V.cssW = 0; });
        if (!m.fields.some((x) => x.key === key)) key = (m.fields.find((x) => x.key === "T") || m.fields[0]).key;
        if (!multi && !m.order.includes(views[0].plane)) views[0].plane = m.order[0];
        qSel.value = key; if (pSel) pSel.value = views[0].plane;
        msg.textContent = "";
        syncTog(); drawBar();
        if (multi) relayout(); else fit(views[0], true);
        setIndex(ti, false); syncFlow();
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
      get time() { return meta ? time() : typeof want === "number" && isFinite(want) ? want : 0; },   // before the data loads: the time it will show
      get cell() { return cellInfo(); },
      pin(at, plane) {
        pin = Array.isArray(at) && views.length ? { pl: plane && views.some((V) => V.plane === plane) ? plane : views[0].plane, at: [at[0] | 0, at[1] | 0] } : null;
        if (meta) drawAll();
      },
      onCell(fn) { if (typeof fn !== "function") return () => {}; cellSubs.push(fn); return () => { const i = cellSubs.indexOf(fn); if (i >= 0) cellSubs.splice(i, 1); }; },
      setTime(t) { want = t; if (meta && typeof t === "number" && isFinite(t)) setIndex(nearest(t), false); },
      onTime(fn) { if (typeof fn !== "function") return () => {}; subs.push(fn); return () => { const i = subs.indexOf(fn); if (i >= 0) subs.splice(i, 1); }; },
      setRun(r) { run = r; return load().then(() => { if (want != null) api.setTime(want); }); },
      destroy() {
        alive = false; stop(); window.removeEventListener("sim-theme", onTheme); if (raf) cancelAnimationFrame(raf); raf = 0; if (queued) cancelAnimationFrame(queued); queued = 0;
        if (ro) ro.disconnect(); if (mq.removeEventListener) mq.removeEventListener("change", onMotion);
        subs.length = 0; cellSubs.length = 0; if (root.parentNode) root.parentNode.removeChild(root);
        document.removeEventListener("click", offMenu, true); document.removeEventListener("keydown", escMenu);
      },
    };
    syncTog();
    load().then(() => { if (want != null) api.setTime(want); });
    return api;
  }

  window.SimFields = { mount, viewTitle, ortho, links };
})();
