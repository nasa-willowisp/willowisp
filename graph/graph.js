// Willowisp /graph: every test point of ACME CFI-G (PSI-159) in one linked view.
//   stage      the tests projected from n dimensions onto the screen by a 3-row orthonormal frame F (x, y, depth).
//              Named views are axis-aligned frames (real ticks and units); the tour and dragging rotate F smoothly,
//              so every picture is an honest linear projection of the same normalized data.
//   parallel   one vertical axis per dimension; brushing an axis filters the stage, the summary and the table.
//   panel      what the current selection did, and the full record (with NASA camera frames) of one test.
// Data: graph/data/psi-159.json, built by graph/build_data.py from data_preprocessed/psi-159_preprocess.csv.
(async function () {
  "use strict";
  const $ = (s, root = document) => root.querySelector(s);
  const h = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, t) => a + (b - a) * t;
  const smooth = (a, b, v) => { const t = clamp((v - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };
  const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

  const data = await fetch(document.body.dataset.src).then((r) => r.json());
  const TESTS = data.tests;
  const MODEL = await fetch(document.body.dataset.model).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  const COL = { ft: css("--ft"), se: css("--se"), none: css("--none"), cool: css("--cool"), bg: css("--bg"), ink: css("--ink"), ink2: css("--ink-2"), muted: css("--muted"), faint: css("--faint") };
  const OUT = {
    ft: { label: "Burned until the flow was cut", short: "Burned until flow cut" },
    se: { label: "Went out by itself", short: "Went out by itself" },
    none: { label: "No sustained flame", short: "No sustained flame" },
  };
  const ORDER = ["ft", "se", "none"];
  const FUELS = ["ethane", "propane", "butane"];
  const TYPES = { N: { label: "Normal flames", blurb: "fuel flows out of the burner into an oxygen atmosphere" },
                  I: { label: "Inverse flames", blurb: "oxygen flows out of the burner into a fuel atmosphere" } };

  // ---- dimensions ---------------------------------------------------------------------------------------------
  // Each dimension maps a value to [-1, 1] over a fixed, rounded domain. Normal and inverse flames swap what the
  // chamber and the burner hold, so those axes carry a different name and domain per flame type.
  const DIMS = [
    { key: "xa", role: "in", k: 100, unit: "%", dec: 1,
      N: { label: "Chamber O₂", domain: [16, 42] }, I: { label: "Chamber fuel", domain: [0, 45] } },
    { key: "p", role: "in", unit: "bar", dec: 2, scale: "log", label: "Pressure", domain: [0.4, 4.4], ticks: [0.5, 1, 2, 3], steps: true },
    { key: "xb", role: "in", k: 100, unit: "%", dec: 0, steps: true,
      N: { label: "Fuel in burner gas", domain: [0, 100] }, I: { label: "O₂ in burner gas", domain: [0, 90] } },
    { key: "m", role: "in", unit: "mg/s", dec: 2, steps: true,
      N: { label: "Fuel flow", domain: [0, 3.5] }, I: { label: "O₂ flow", domain: [0, 10] } },
    { key: "tad", role: "in", unit: "K", dec: 0, label: "Flame temperature", note: "adiabatic, computed", domain: [1300, 3000] },
    { key: "zst", role: "in", unit: "", dec: 2, label: "Mixture fraction Zst", note: "stoichiometric, computed", domain: [0, 0.8] },
    { key: "dur", role: "out", unit: "s", dec: 0, scale: "sqrt", label: "Flame duration", domain: [0, 320], ticks: [0, 10, 50, 100, 200, 300] },
    { key: "tPeak", role: "out", unit: "°C", dec: 0, label: "Peak burner temp.", domain: [0, 700] },
  ];
  const D = DIMS.length;
  const IN = DIMS.map((d, j) => (d.role === "in" ? j : -1)).filter((j) => j >= 0);
  const J = Object.fromEntries(DIMS.map((d, j) => [d.key, j]));
  const spec = (j, type) => ({ ...DIMS[j], ...(DIMS[j][type] || {}) });
  const SCALES = {};
  for (const type of ["N", "I"]) SCALES[type] = DIMS.map((d, j) => {
    const s = spec(j, type);
    return (s.scale === "log" ? d3.scaleLog() : s.scale === "sqrt" ? d3.scaleSqrt() : d3.scaleLinear()).domain(s.domain).range([-1, 1]);
  });
  const raw = (t, j) => {
    const d = DIMS[j];
    if (d.key === "dur") return t.out === "none" ? (t.dur ?? 0) : (t.dur ?? t.burnTable ?? null);
    const v = t[d.key];
    return v == null ? null : v * (d.k || 1);
  };
  const fmt = (j, v) => (v == null ? "—" : v.toFixed(DIMS[j].dec));
  const withUnit = (j, v) => (v == null ? "—" : fmt(j, v) + (DIMS[j].unit ? (DIMS[j].unit === "%" ? "%" : " " + DIMS[j].unit) : ""));

  for (const t of TESTS) {
    t.inSpace = t.xa != null;
    t.val = DIMS.map((_, j) => raw(t, j));
    t.nv = t.val.map((v, j) => (v == null ? 0 : SCALES[t.type][j](v)));
    t.a = 0; t.sx = t.sy = t.sw = 0;
    t.r0 = t.r = t.out === "none" ? 3.4 : 3 + 8 * Math.sqrt(Math.min(t.val[J.dur] ?? 0, 320) / 320);
  }
  const byId = new Map(TESTS.map((t) => [t.id, t]));

  // ---- state --------------------------------------------------------------------------------------------------
  const VIEWS = [
    { id: "atmosphere", label: "Atmosphere", axes: ["xa", "p", "m"],
      N: "The gas each flame burned in. The shaded corner is the atmosphere planned for a Moon base or rover.",
      I: "Inverse flames: here the chamber holds the fuel, and oxygen is what flows out of the burner." },
    { id: "flame", label: "Flame physics", axes: ["zst", "tad", "p"],
      N: "Two computed numbers scientists use to compare flames: how hot it could get, and where it sits between fuel and oxygen.",
      I: "Two computed numbers scientists use to compare flames: how hot it could get, and where it sits between fuel and oxygen." },
    { id: "supply", label: "Burner supply", axes: ["m", "xb", "xa"],
      N: "What the burner delivered: how much fuel per second, and how diluted with nitrogen.",
      I: "What the burner delivered: how much oxygen per second, and how diluted with nitrogen." },
    { id: "result", label: "What happened", axes: ["dur", "tPeak", "tad"],
      N: "The two measured results: how long the flame lasted, and how hot it made the burner.",
      I: "The two measured results: how long the flame lasted, and how hot it made the burner." },
  ];
  const TOUR_CAPTION = "A slow rotation through all six conditions at once. Each arrow shows which way one of them increases. Drag to steer.";
  const FREE_CAPTION = "A free rotation. Each arrow shows which way one condition increases. Pick a view to snap back to labelled axes.";
  const unit = (j) => { const v = new Float64Array(D); v[j] = 1; return v; };
  const frameOf = (view) => view.axes.map((k) => unit(J[k]));

  const S = { type: "N", view: "atmosphere", tour: false, hover: null, pin: null, fuels: new Set(FUELS), outs: new Set(ORDER), brushes: {},
              predict: true, F: frameOf(VIEWS[0]), V: [0, 1, 2].map(() => new Float64Array(D)), anim: null, dirty: true, drag: null, touched: false };

  function orthonormalize(F) {
    for (let r = 0; r < 3; r++) {
      for (let s = 0; s < r; s++) { let d = 0; for (let j = 0; j < D; j++) d += F[r][j] * F[s][j]; for (let j = 0; j < D; j++) F[r][j] -= d * F[s][j]; }
      let n = 0; for (let j = 0; j < D; j++) n += F[r][j] * F[r][j];
      n = Math.sqrt(n);
      if (n < 1e-9) { F[r][(r * 3 + 1) % D] = 1; n = 1; }
      for (let j = 0; j < D; j++) F[r][j] /= n;
    }
    return F;
  }
  function rotateRows(F, a, b, ang) {   // rotate the frame inside its own 3D subspace (dragging)
    const c = Math.cos(ang), s = Math.sin(ang);
    for (let j = 0; j < D; j++) { const u = F[a][j], w = F[b][j]; F[a][j] = u * c + w * s; F[b][j] = -u * s + w * c; }
  }
  function animateTo(target, ms) {
    S.anim = reduced ? null : { from: S.F.map((r) => Float64Array.from(r)), to: target, t0: performance.now(), ms };
    if (reduced) S.F = target.map((r) => Float64Array.from(r));
    S.dirty = true;
  }
  const gauss = () => { let u = 0, v = 0; while (!u) u = Math.random(); while (!v) v = Math.random(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v); };
  function tourStep(dt) {   // a damped random walk of the frame through the six condition dimensions
    const sigma = 0.2, damp = 0.5, decay = Math.exp(-damp * dt), fade = Math.exp(-2.2 * dt);
    for (let r = 0; r < 3; r++) for (let j = 0; j < D; j++) {
      if (DIMS[j].role !== "in") { S.F[r][j] *= fade; S.V[r][j] = 0; continue; }
      S.V[r][j] = S.V[r][j] * decay + gauss() * sigma * Math.sqrt(dt);
      S.F[r][j] += S.V[r][j] * dt;
    }
    orthonormalize(S.F);
  }

  // ---- prediction ---------------------------------------------------------------------------------------------
  // Two random forests per flame type (graph/build_model.py), evaluated here: did a flame hold, and if so did it go
  // out by itself. Inputs are the conditions set before ignition and the fuel; values in the units of the data file.
  function forest(trees, x) {
    let s = 0;
    for (const t of trees) { let n = 0; while (t.f[n] >= 0) n = x[t.f[n]] <= t.t[n] ? t.l[n] : t.r[n]; s += t.v[n]; }
    return s / trees.length;
  }
  function predict(type, xaPct, p, xbPct, m, base) {
    const M = MODEL && MODEL.types[type]; if (!M) return null;
    const x = [xaPct / 100, Math.log(p), xbPct / 100, m, MODEL.carbon[base] || 3], hold = forest(M.hold, x), self = forest(M.self, x);
    return { ft: hold * (1 - self), se: hold * self, none: 1 - hold };
  }
  const likeliest = (pr) => ORDER.reduce((a, o) => (pr[o] > pr[a] ? o : a), "ft");
  // How often the model was right at this level of confidence, on tests it had not seen.
  function trackRecord(type, conf) { const b = MODEL.types[type].accuracy.by_confidence.find((b) => conf >= b.from && conf < b.to + 1e-9); return b || null; }
  // What the shading holds fixed: the two conditions not on the axes, and the fuel. Taken from the reader's point,
  // else the pinned test, else a middle-of-the-road setting.
  function slice() {
    const src = S.user || (S.pin && S.pin.inSpace && S.pin.base ? S.pin : null), d = START[S.type];
    return src ? { val: src.val.slice(0, 4), base: src.base, from: src.custom ? "your point" : "test " + src.id } : { val: [d.xa, d.p, d.xb, d.m], base: "propane", from: null };
  }
  let field = null, fieldKey = "";
  function ensureField(ax, ay, pl, X, Y) {
    const sl = slice(), key = [S.type, ax.j, ay.j, Math.round(W), Math.round(H), sl.base, sl.val.map((v, j) => (j === ax.j || j === ay.j ? "" : v.toFixed(3))).join(",")].join("|");
    if (key === fieldKey) return field;
    fieldKey = key;
    const nx = 72, ny = 48, c = document.createElement("canvas"); c.width = nx; c.height = ny;
    const g = c.getContext("2d"), img = g.createImageData(nx, ny), sc = SCALES[S.type];
    const rgb = { ft: d3.rgb(COL.ft), se: d3.rgb(COL.se), none: d3.rgb(COL.none) };
    const pool = TESTS.filter(inType), nvU = [0, 1, 2, 3].map((j) => sc[j](sl.val[j]));
    for (let iy = 0; iy < ny; iy++) for (let ix = 0; ix < nx; ix++) {
      const nxv = ((pl.l + (ix + 0.5) / nx * (pl.r - pl.l)) - X(0)) / (X(1) - X(0)), nyv = ((pl.t + (iy + 0.5) / ny * (pl.b - pl.t)) - Y(0)) / (Y(1) - Y(0));
      const v = sl.val.slice(), i = (iy * nx + ix) * 4;
      if (Math.abs(nxv) > 1 || Math.abs(nyv) > 1) { img.data[i + 3] = 0; continue; }
      v[ax.j] = sc[ax.j].invert(nxv); v[ay.j] = sc[ay.j].invert(nyv);
      const pr = predict(S.type, v[0], v[1], v[2], v[3], sl.base), o = likeliest(pr);
      // fade the shading out where no test was run nearby on the two axes shown: the model has nothing to go on there
      let near = 9; for (const t of pool) { const d = Math.hypot(t.nv[ax.j] - nxv, t.nv[ay.j] - nyv); if (d < near) near = d; }
      const trust = 1 - smooth(0.18, 0.5, near);
      img.data[i] = rgb[o].r; img.data[i + 1] = rgb[o].g; img.data[i + 2] = rgb[o].b; img.data[i + 3] = 255 * trust * lerp(0.05, 0.34, smooth(0.4, 0.95, pr[o]));
    }
    g.putImageData(img, 0, 0);
    return (field = { canvas: c, sl });
  }

  // ---- filters ------------------------------------------------------------------------------------------------
  const inType = (t) => t.type === S.type && t.inSpace;
  function passes(t) {
    if (!inType(t)) return false;
    if (t.base && !S.fuels.has(t.base)) return false;
    if (!S.outs.has(t.out)) return false;
    for (const j in S.brushes) { const [lo, hi] = S.brushes[j]; if (t.val[j] == null || t.nv[j] < lo || t.nv[j] > hi) return false; }
    return true;
  }
  let filterVer = 0;
  const filtered = () => S.fuels.size < FUELS.length || S.outs.size < ORDER.length || Object.keys(S.brushes).length > 0;
  function clearFilters() { S.fuels = new Set(FUELS); S.outs = new Set(ORDER); S.brushes = {}; buildPC(); syncControls(); refilter(); }
  function refilter() {
    for (const t of TESTS) t.on = passes(t);
    filterVer++;
    S.dirty = true; drawPC(); renderSel(); renderTable();
  }

  // ---- small icons shared by the legend, tooltip, panel and table ----------------------------------------------
  function icon(kind) {
    const c = COL[kind] || COL.none;
    const body = kind === "none" ? `<circle cx="7" cy="7" r="4.2" fill="none" stroke="${c}" stroke-width="1.6"/>`
      : kind === "cool" ? `<circle cx="7" cy="7" r="5.6" fill="none" stroke="${c}" stroke-width="1.6"/><circle cx="7" cy="7" r="2.4" fill="${COL.se}"/>`
      : `<circle cx="7" cy="7" r="5" fill="${c}"/>`;
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("viewBox", "0 0 14 14"); s.setAttribute("aria-hidden", "true"); s.innerHTML = body;
    return s;
  }

  // ---- controls -----------------------------------------------------------------------------------------------
  function buildControls() {
    const typeBox = $("#type"); typeBox.replaceChildren();
    for (const [k, v] of Object.entries(TYPES)) {
      const b = h("button", "", v.label); b.type = "button"; b.setAttribute("role", "radio"); b.dataset.k = k; b.title = v.blurb;
      b.append(h("small", "", String(TESTS.filter((t) => t.type === k && t.inSpace).length)));
      b.onclick = () => setType(k);
      typeBox.append(b);
    }
    const views = $("#views"); views.replaceChildren();
    for (const v of VIEWS) {
      const b = h("button", "", v.label); b.type = "button"; b.setAttribute("role", "radio"); b.dataset.k = v.id;
      b.onclick = () => setView(v.id);
      views.append(b);
    }
    $("#tour").onclick = () => setTour(!S.tour);
    $("#addpoint").onclick = () => setUser(!S.user);
    $("#predict").hidden = !MODEL;
    $("#predict").onclick = () => { S.predict = !S.predict; $("#predict").setAttribute("aria-pressed", String(S.predict)); S.dirty = true; };
  }
  function syncControls() {
    for (const b of $("#type").children) b.setAttribute("aria-checked", String(b.dataset.k === S.type));
    for (const b of $("#views").children) b.setAttribute("aria-checked", String(b.dataset.k === S.view && !S.tour));
    $("#tour").setAttribute("aria-pressed", String(S.tour));
    $("#tour .lbl").textContent = S.tour ? "Pause tour" : "Tour all six";
    const view = VIEWS.find((v) => v.id === S.view);
    $("#caption").textContent = S.tour ? TOUR_CAPTION : view ? view[S.type] : FREE_CAPTION;

    const pool = TESTS.filter(inType);
    const fuels = $("#fuels"); fuels.replaceChildren();
    for (const f of FUELS) {
      const b = h("button", "chip", f[0].toUpperCase() + f.slice(1)); b.type = "button"; b.setAttribute("aria-pressed", String(S.fuels.has(f)));
      b.append(h("small", "", String(pool.filter((t) => t.base === f).length)));
      b.onclick = () => { toggle(S.fuels, f, FUELS); syncControls(); refilter(); };
      fuels.append(b);
    }
    const legend = $("#legend"); legend.replaceChildren();
    for (const o of ORDER) {
      const b = h("button", "chip"); b.type = "button"; b.setAttribute("aria-pressed", String(S.outs.has(o)));
      b.append(icon(o), document.createTextNode(OUT[o].short), h("small", "", String(pool.filter((t) => t.out === o).length)));
      b.onclick = () => { toggle(S.outs, o, ORDER); syncControls(); refilter(); };
      legend.append(b);
    }
    const nCool = pool.filter((t) => t.cool).length;
    if (nCool) { const c = h("span", "chip static"); c.append(icon("cool"), document.createTextNode("Cool flame seen"), h("small", "", String(nCool))); legend.append(c); }
  }
  function toggle(set, k, all) {   // click = show only this one; click it again = show all; other chips add or remove
    if (set.size === all.length) { set.clear(); set.add(k); }
    else if (set.has(k)) { set.delete(k); if (!set.size) all.forEach((x) => set.add(x)); }
    else set.add(k);
  }
  function setType(k) {
    if (k === S.type) return;
    S.type = k; S.brushes = {}; S.hover = null; if (S.user) setUser(false);
    if (S.pin && S.pin.type !== k) pin(null);
    buildPC(); syncControls(); refilter(); renderDetail();
  }
  function setView(id) {
    S.view = id; S.tour = false;
    animateTo(frameOf(VIEWS.find((v) => v.id === id)), 1300);
    syncControls();
  }
  function setTour(on) {
    S.tour = on; S.anim = null;
    if (on) { S.view = null; for (const v of S.V) v.fill(0); }
    syncControls(); S.dirty = true;
  }

  // ---- stage --------------------------------------------------------------------------------------------------
  const cv = $("#cv"), ctx = cv.getContext("2d");
  const M = { l: 62, r: 28, t: 44, b: 48 };
  let W = 0, H = 0, dpr = 1;
  const SANS = (px, w = 450) => `${w} ${px}px Inter, system-ui, sans-serif`;
  const MONO = (px) => `${px}px "JetBrains Mono", ui-monospace, monospace`;
  const sprites = {};
  for (const k of ["ft", "se"]) {
    const c = document.createElement("canvas"); c.width = c.height = 96;
    const g = c.getContext("2d"), grad = g.createRadialGradient(48, 48, 0, 48, 48, 48);
    const rgb = d3.rgb(COL[k]);
    grad.addColorStop(0, `rgba(${rgb.r},${rgb.g},${rgb.b},.5)`); grad.addColorStop(0.35, `rgba(${rgb.r},${rgb.g},${rgb.b},.16)`); grad.addColorStop(1, `rgba(${rgb.r},${rgb.g},${rgb.b},0)`);
    g.fillStyle = grad; g.fillRect(0, 0, 96, 96);
    sprites[k] = c;
  }
  function resize() {
    const r = cv.getBoundingClientRect();
    dpr = Math.min(2, window.devicePixelRatio || 1); W = r.width; H = r.height;
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    const k = clamp(Math.min((W - 90) / 800, (H - 92) / 460), 0.55, 1);   // a small chart gets proportionally smaller dots
    for (const t of TESTS) t.r = t.r0 * k;
    S.dirty = true;
  }
  // Which dimension a frame row is aligned with, and how completely (1 = exactly that axis).
  function aligned(row) { let j = 0; for (let k = 1; k < D; k++) if (Math.abs(row[k]) > Math.abs(row[j])) j = k; return { j, sign: Math.sign(row[j]) || 1, a: row[j] * row[j] }; }

  // In a labelled view many tests share the same setting (pressure, flow and burner gas were set in steps) and would
  // hide each other. Dots are nudged apart just enough to all be visible, mostly along the stepped axis; the exact
  // values stay on hover and in the table. Rotated views use the plain projection.
  let layoutKey = "", G = null;
  const mean = { N: new Float64Array(D), I: new Float64Array(D) };
  for (const type of ["N", "I"]) { const pool = TESTS.filter((t) => t.type === type && t.inSpace); for (let j = 0; j < D; j++) mean[type][j] = d3.mean(pool, (t) => t.nv[j]); }
  function ensureLayout(ax, ay, cx, cy, kx1, ky1) {
    const key = [S.type, ax.j, ax.sign, ay.j, ay.sign, Math.round(W), Math.round(H), filterVer].join("|");
    if (key === layoutKey) return;
    layoutKey = key;
    for (const t of TESTS) t.ox = t.oy = 0;
    const nodes = TESTS.filter((t) => inType(t) && t.on && t.val[ax.j] != null && t.val[ay.j] != null)
      .map((t) => { const x0 = cx + ax.sign * t.nv[ax.j] * kx1, y0 = cy - ay.sign * t.nv[ay.j] * ky1; return { t, x0, y0, x: x0, y: y0, r: t.r + 1.4 }; });
    const pull = (j) => (DIMS[j].steps ? 0.05 : 0.6);
    const sim = d3.forceSimulation(nodes).randomSource(d3.randomLcg(7))
      .force("x", d3.forceX((n) => n.x0).strength(pull(ax.j))).force("y", d3.forceY((n) => n.y0).strength(pull(ay.j)))
      .force("c", d3.forceCollide((n) => n.r).iterations(4)).stop();
    for (let i = 0; i < 260; i++) sim.tick();
    for (const n of nodes) { n.t.ox = n.x - n.x0; n.t.oy = n.y - n.y0; }
  }

  function draw(now, dt) {
    const F = S.F, ax = aligned(F[0]), ay = aligned(F[1]);
    const ox = smooth(0.97, 0.9995, ax.a), oy = smooth(0.97, 0.9995, ay.a), A = ox * oy, cue = 1 - A;
    const zoom = lerp(0.8, 1, A), mu = mean[S.type];
    const pl = { l: M.l, r: W - M.r, t: M.t, b: H - M.b }, cx = (pl.l + pl.r) / 2, cy = (pl.t + pl.b) / 2;
    const kx = (pl.r - pl.l) / 2 * 0.94 * zoom, ky = (pl.b - pl.t) / 2 * 0.92 * zoom;
    const X = (n) => cx + n * kx, Y = (n) => cy - n * ky;
    const sc = SCALES[S.type];
    if (A > 0.01) ensureLayout(ax, ay, cx, cy, (pl.r - pl.l) / 2 * 0.94, (pl.b - pl.t) / 2 * 0.92);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);

    // predicted outcome behind the dots, when both axes are conditions the model takes
    S.fieldOn = false;
    if (MODEL && S.predict && A > 0.9 && ax.j < 4 && ay.j < 4 && ax.sign > 0 && ay.sign > 0) {
      const f = ensureField(ax, ay, pl, X, Y);
      ctx.globalAlpha = A; ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = "high";
      ctx.drawImage(f.canvas, pl.l, pl.t, pl.r - pl.l, pl.b - pl.t);
      const held = [0, 1, 2, 3].filter((j) => j !== ax.j && j !== ay.j).map((j) => `${spec(j, S.type).label.replace(/^[A-Z](?=[a-z])/, (c) => c.toLowerCase())} ${withUnit(j, f.sl.val[j])}`).join(", ");
      ctx.font = SANS(11.5); ctx.fillStyle = COL.muted; ctx.textAlign = "left"; ctx.textBaseline = "middle";
      ctx.fillText(pl.r - pl.l > 860 ? `Shading: the model's predicted outcome for ${f.sl.base}, ${held}` + (f.sl.from ? ` (from ${f.sl.from})` : "") + ". Stronger color = more sure."
        : `Shading: the model's predicted outcome for ${f.sl.base}` + (f.sl.from ? ` at ${f.sl.from}'s burner settings` : ""), pl.l, pl.t - 5);
      S.fieldOn = true;
    }

    // axes with real units, only while the frame is aligned with a dimension
    const tickList = (j) => spec(j, S.type).ticks || sc[j].ticks(6);
    ctx.lineWidth = 1; ctx.textBaseline = "middle";
    if (ox > 0.01) {
      const s = spec(ax.j, S.type);
      ctx.globalAlpha = ox; ctx.font = MONO(11); ctx.textAlign = "center";
      for (const v of tickList(ax.j)) {
        const x = Math.round(X(ax.sign * sc[ax.j](v))) + 0.5;
        if (x < pl.l - 1 || x > pl.r + 1) continue;
        ctx.strokeStyle = "rgba(255,255,255,.055)"; ctx.beginPath(); ctx.moveTo(x, pl.t); ctx.lineTo(x, pl.b); ctx.stroke();
        ctx.fillStyle = COL.muted; ctx.fillText(String(v), x, pl.b + 14);
      }
      ctx.font = SANS(12.5, 500); ctx.fillStyle = COL.ink2; ctx.textAlign = "right";
      ctx.fillText(s.label + (s.unit ? `, ${s.unit}` : "") + (s.note ? `  (${s.note})` : "") + "  →", pl.r, pl.b + 34);
    }
    if (oy > 0.01) {
      const s = spec(ay.j, S.type);
      ctx.globalAlpha = oy; ctx.font = MONO(11); ctx.textAlign = "right";
      for (const v of tickList(ay.j)) {
        const y = Math.round(Y(ay.sign * sc[ay.j](v))) + 0.5;
        if (y < pl.t - 1 || y > pl.b + 1) continue;
        ctx.strokeStyle = "rgba(255,255,255,.055)"; ctx.beginPath(); ctx.moveTo(pl.l, y); ctx.lineTo(pl.r, y); ctx.stroke();
        ctx.fillStyle = COL.muted; ctx.fillText(String(v), pl.l - 10, y);
      }
      ctx.font = SANS(12.5, 500); ctx.fillStyle = COL.ink2; ctx.textAlign = "left";
      ctx.fillText("↑  " + s.label + (s.unit ? `, ${s.unit}` : "") + (s.note ? `  (${s.note})` : ""), pl.l - 44, pl.t - 22);
    }

    // reference lines and the exploration-atmosphere corner (normal flames, where the chamber gas is an atmosphere)
    const guides = S.type === "N" ? { xa: [[20.9, "Earth air"], [30, "Moon base: 30% or more"]], p: [[1.013, "1 atm"], [0.703, "10.2 psi"]] } : { p: [[1.013, "1 atm"]] };
    if (S.type === "N" && A > 0.01 && ax.j === J.xa && ay.j === J.p && ax.sign > 0 && ay.sign > 0) {
      const x0 = X(sc[J.xa](30)), y0 = Y(sc[J.p](0.703));
      ctx.globalAlpha = A; ctx.fillStyle = "rgba(255,255,255,.045)"; ctx.fillRect(x0, y0, pl.r - x0, pl.b - y0);
      ctx.font = SANS(12, 500); ctx.fillStyle = COL.ink2; ctx.textAlign = "left"; ctx.fillText("Moon base and rover atmosphere", x0 + 9, pl.b - 28);
      ctx.font = SANS(11.5); ctx.fillStyle = COL.muted; ctx.fillText("30% O₂ or more, at 10.2 psi or less", x0 + 9, pl.b - 12);
    }
    for (const [o, al, horiz] of [[ox, ax, false], [oy, ay, true]]) {
      const g = guides[DIMS[al.j].key];
      if (!g || o < 0.01 || al.sign < 0) continue;
      ctx.globalAlpha = o; ctx.font = SANS(11); ctx.fillStyle = COL.muted; ctx.strokeStyle = "rgba(255,255,255,.2)";
      for (const [v, label] of g) {
        if (horiz) { const y = Math.round(Y(sc[al.j](v))) + 0.5; ctx.beginPath(); ctx.moveTo(pl.l, y); ctx.lineTo(pl.r, y); ctx.stroke(); ctx.textAlign = "left"; ctx.fillText(label, pl.l + 8, y - 9); }
        else { const x = Math.round(X(sc[al.j](v))) + 0.5; ctx.beginPath(); ctx.moveTo(x, pl.t); ctx.lineTo(x, pl.b); ctx.stroke(); ctx.textAlign = "left"; ctx.fillText(label, x + 7, pl.t + 9); }
      }
    }

    // points, far to near
    const rate = dt ? 1 - Math.exp(-dt * 9) : 1;
    const pts = [];
    for (const t of TESTS) {
      const blank = A > 0.5 && (t.val[ax.j] == null || t.val[ay.j] == null);
      const target = !inType(t) || blank ? 0 : t.on ? 1 : 0.22;
      t.a = Math.abs(target - t.a) < 0.004 ? target : lerp(t.a, target, rate);
      if (t.a !== target) S.dirty = true;
      if (t.a < 0.01) continue;
      let x = 0, y = 0, w = 0;
      for (let j = 0; j < D; j++) { const n = t.nv[j] - cue * mu[j]; x += F[0][j] * n; y += F[1][j] * n; w += F[2][j] * n; }
      t.bx = X(x); t.by = Y(y); t.sx = t.bx + (t.ox || 0) * A; t.sy = t.by + (t.oy || 0) * A; t.sw = w; pts.push(t);
    }
    pts.sort((a, b) => a.sw - b.sw);
    ctx.globalCompositeOperation = "lighter";
    for (const t of pts) {
      if (t.out === "none" || t.a < 0.5) continue;
      const depth = 1 + 0.2 * clamp(t.sw, -1.4, 1.4) * cue, R = t.r * depth * 3.3;
      ctx.globalAlpha = t.a * 0.55 * (0.8 + 0.2 * depth);
      ctx.drawImage(sprites[t.out], t.sx - R, t.sy - R, R * 2, R * 2);
    }
    ctx.globalCompositeOperation = "source-over";
    for (const t of pts) {
      const depth = 1 + 0.2 * clamp(t.sw, -1.4, 1.4) * cue, r = t.r * depth, dim = t.a < 0.5;
      ctx.globalAlpha = t.a * lerp(1, clamp(0.72 + 0.28 * (t.sw + 1) / 2, 0.55, 1), cue);
      if (t.out === "none" || dim) {
        ctx.beginPath(); ctx.arc(t.sx, t.sy, dim ? 2.6 : r, 0, 6.2832);
        ctx.lineWidth = 1.5; ctx.strokeStyle = dim ? COL.faint : COL.none; ctx.stroke();
      } else {
        ctx.beginPath(); ctx.arc(t.sx, t.sy, r + 1.2, 0, 6.2832); ctx.fillStyle = COL.bg; ctx.fill();   // surface ring
        ctx.beginPath(); ctx.arc(t.sx, t.sy, r, 0, 6.2832); ctx.fillStyle = COL[t.out]; ctx.fill();
      }
      if (t.cool && !dim) { ctx.beginPath(); ctx.arc(t.sx, t.sy, r + 4.2, 0, 6.2832); ctx.lineWidth = 1.6; ctx.strokeStyle = COL.cool; ctx.stroke(); }
    }

    // arrows: which way each dimension increases, while the frame is not aligned. Labels sit on a ring outside the cloud.
    if (cue > 0.02) {
      const labels = [], Rx = (pl.r - pl.l) / 2 * 0.9, Ry = (pl.b - pl.t) / 2 * 0.93;
      for (let j = 0; j < D; j++) {
        const dx = F[0][j] * kx * 0.9, dy = -F[1][j] * ky * 0.9, len = Math.hypot(dx, dy);
        if (len < 30) continue;
        const o = cue * smooth(30, 90, len), ux = dx / len, uy = dy / len;
        ctx.globalAlpha = o * 0.42; ctx.strokeStyle = "#fff"; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(cx + dx, cy + dy); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(cx + dx, cy + dy); ctx.lineTo(cx + dx - ux * 8 - uy * 3.5, cy + dy - uy * 8 + ux * 3.5);
        ctx.moveTo(cx + dx, cy + dy); ctx.lineTo(cx + dx - ux * 8 + uy * 3.5, cy + dy - uy * 8 - ux * 3.5); ctx.stroke();
        const k = 1 / Math.hypot(ux / Rx, uy / Ry);   // where this direction meets the label ring
        labels.push({ j, o, ux, tx: cx + dx, ty: cy + dy, x: cx + ux * k, y: cy + uy * k });
      }
      labels.sort((a, b) => a.y - b.y);
      for (let i = 1; i < labels.length; i++) for (let q = 0; q < i; q++)
        if (Math.abs(labels[i].y - labels[q].y) < 16 && Math.abs(labels[i].x - labels[q].x) < 150) labels[i].y = labels[q].y + 16;
      ctx.font = SANS(11.5, 500);
      for (const l of labels) {
        ctx.globalAlpha = l.o * 0.28; ctx.beginPath(); ctx.moveTo(l.tx, l.ty); ctx.lineTo(l.x, l.y); ctx.stroke();
        ctx.globalAlpha = l.o; ctx.textAlign = l.ux > 0.3 ? "left" : l.ux < -0.3 ? "right" : "center";
        const tx = l.x + (l.ux > 0.3 ? 6 : l.ux < -0.3 ? -6 : 0);
        ctx.lineWidth = 4; ctx.strokeStyle = COL.bg; ctx.lineJoin = "round"; ctx.strokeText(spec(l.j, S.type).label, tx, l.y);
        ctx.fillStyle = COL.ink2; ctx.fillText(spec(l.j, S.type).label, tx, l.y);
      }
      ctx.lineWidth = 1;
    }

    // one direct label for the cool flames (they sit together), only in a labelled view
    const cool = pts.filter((t) => t.cool && t.on);
    if (cool.length > 1 && A > 0.5 && d3.max(cool, (t) => t.sx) - d3.min(cool, (t) => t.sx) < 150 && d3.max(cool, (t) => t.sy) - d3.min(cool, (t) => t.sy) < 110) {
      const mx = d3.mean(cool, (t) => t.sx), top = d3.min(cool, (t) => t.sy - t.r), lx = clamp(mx - 78, pl.l + 80, pl.r - 90), ly = Math.max(pl.t + 14, top - 44);
      ctx.globalAlpha = A; ctx.strokeStyle = COL.cool; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(mx - 4, top - 8); ctx.lineTo(lx + 8, ly + 10); ctx.stroke();
      ctx.font = SANS(12, 500); ctx.fillStyle = COL.ink; ctx.textAlign = "center";
      ctx.fillText(`${cool.length} tests with cool flames`, lx, ly);
    }

    if (A > 0.5 && pts.some((t) => Math.hypot(t.ox || 0, t.oy || 0) > 6)) {
      ctx.globalAlpha = A; ctx.font = SANS(11.5); ctx.fillStyle = COL.faint; ctx.textAlign = "left";
      ctx.fillText(pl.r - pl.l > 780 ? "Tests run at the same setting are spread apart so each one shows. Point at a dot for its exact values." : pl.r - pl.l > 420 ? "Same-setting tests are spread apart." : "", pl.l - 44, pl.b + 34);
    }

    G = { cx, cy, kx, ky, ax, ay, A, pl };
    const U = S.user;
    if (U) {   // the reader's own point: a diamond, tied to the real tests nearest to it
      let x = 0, y = 0;
      for (let j = 0; j < D; j++) { const n = U.nv[j] - cue * mu[j]; x += F[0][j] * n; y += F[1][j] * n; }
      U.bx = U.sx = X(x); U.by = U.sy = Y(y);
      ctx.lineWidth = 1;
      for (const t of U.near) {
        if (t.a < 0.01) continue;
        ctx.globalAlpha = 0.3; ctx.strokeStyle = "#fff"; ctx.beginPath(); ctx.moveTo(U.sx, U.sy); ctx.lineTo(t.sx, t.sy); ctx.stroke();
        ctx.globalAlpha = 0.9; ctx.beginPath(); ctx.arc(t.sx, t.sy, t.r + 3, 0, 6.2832); ctx.stroke();
      }
      ctx.globalAlpha = 1; ctx.save(); ctx.translate(U.sx, U.sy); ctx.rotate(Math.PI / 4);
      ctx.fillStyle = COL.bg; ctx.fillRect(-8.5, -8.5, 17, 17); ctx.fillStyle = "#fff"; ctx.fillRect(-6.5, -6.5, 13, 13); ctx.restore();
      if (A > 0.6 || cue > 0.6) { ctx.font = SANS(12, 600); ctx.textAlign = "left"; ctx.lineWidth = 4; ctx.strokeStyle = COL.bg; ctx.lineJoin = "round"; ctx.strokeText("Your point", U.sx + 14, U.sy - 12); ctx.fillStyle = COL.ink; ctx.fillText("Your point", U.sx + 14, U.sy - 12); }
    }

    // hovered and pinned tests (and the reader's point, when nothing else is picked)
    for (const [t, strong] of [[S.pin, true], [S.hover, false], [!S.pin && !S.hover ? U : null, false]]) {
      if (!t || !inType(t) || (t === S.pin && !strong)) continue;
      ctx.globalAlpha = 1;
      if (A > 0.6) {   // drop lines to both axes with the exact values
        ctx.strokeStyle = "rgba(255,255,255,.3)"; ctx.lineWidth = 1;
        const gx = Math.round(t.bx) + 0.5, gy = Math.round(t.by) + 0.5;   // the exact position, which the nudged dot may sit beside
        ctx.beginPath(); ctx.moveTo(gx, pl.b); ctx.lineTo(gx, gy); ctx.lineTo(pl.l, gy); ctx.stroke();
        if (Math.hypot(t.sx - t.bx, t.sy - t.by) > t.r + 5) { ctx.beginPath(); ctx.moveTo(gx, gy); ctx.lineTo(t.sx, t.sy); ctx.stroke(); }
        ctx.font = MONO(11);
        const est = (j) => (t.custom && j > 3 ? "~" : ""), bx = est(ax.j) + fmt(ax.j, t.val[ax.j]), by = est(ay.j) + fmt(ay.j, t.val[ay.j]), wx = ctx.measureText(bx).width + 10, wy = ctx.measureText(by).width + 10;
        ctx.fillStyle = COL.bg; ctx.fillRect(t.bx - wx / 2 - 8, pl.b + 4, wx + 16, 20); ctx.fillRect(pl.l - 14 - wy, t.by - 16, wy + 9, 32);
        ctx.fillStyle = COL.ink; ctx.fillRect(t.bx - wx / 2, pl.b + 5, wx, 18); ctx.fillRect(pl.l - 6 - wy, t.by - 9, wy, 18);
        ctx.fillStyle = COL.bg; ctx.textAlign = "center"; ctx.fillText(bx, t.bx, pl.b + 14.5); ctx.textAlign = "right"; ctx.fillText(by, pl.l - 11, t.by + 0.5);
      }
      if (!t.custom) { ctx.beginPath(); ctx.arc(t.sx, t.sy, t.r + (t.cool ? 7.5 : 4), 0, 6.2832); ctx.lineWidth = strong ? 2 : 1.5; ctx.strokeStyle = "#fff"; ctx.stroke(); }
    }
    ctx.globalAlpha = 1;
  }

  function nearest(mx, my) {
    let best = null, bd = 1e9;
    for (const t of TESTS) {
      if (!inType(t) || !t.on) continue;
      const d = Math.hypot(t.sx - mx, t.sy - my) - t.r;
      if (d < bd) { bd = d; best = t; }
    }
    return bd < 14 ? best : null;
  }
  function showTip(t) {
    const tip = $("#tip");
    if (!t) { tip.hidden = true; return; }
    tip.replaceChildren();
    const head = h("div"); head.append(h("b", "", t.id), document.createTextNode("  " + (t.fuel || "")));
    const o = h("div", "o"); o.append(icon(t.out), document.createTextNode(outcomeLine(t)));
    tip.append(head, o);
    if (t.cool) { const c = h("div", "o"); c.append(icon("cool"), document.createTextNode("Cool flame seen")); tip.append(c); }
    tip.append(h("div", "m", `${withUnit(J.xa, t.val[J.xa])} ${spec(J.xa, t.type).label.toLowerCase()} · ${withUnit(J.p, t.val[J.p])}`));
    tip.hidden = false;
    const w = tip.offsetWidth, hh = tip.offsetHeight;
    tip.style.left = clamp(t.sx + 16, 6, W - w - 6) + "px";
    tip.style.top = clamp(t.sy - hh - 12 < 6 ? t.sy + 18 : t.sy - hh - 12, 6, H - hh - 6) + "px";
  }
  const secs = (v) => (v == null ? "" : v >= 10 ? `${Math.round(v)} s` : `${v.toFixed(1)} s`);
  function outcomeLine(t) {
    const d = t.val[J.dur];
    if (t.out === "ft") return `Burned ${secs(d)}, until the flow was cut`;
    if (t.out === "se") return `Went out by itself after ${secs(d)}`;
    return t.dur ? `Only a brief flash (${secs(t.dur)})` : "No sustained flame";
  }

  cv.addEventListener("pointerdown", (e) => {
    cv.setPointerCapture(e.pointerId);
    const onUser = S.user && Math.hypot(S.user.sx - e.offsetX, S.user.sy - e.offsetY) < 16;
    S.drag = { x: e.offsetX, y: e.offsetY, moved: false, user: onUser };
  });
  cv.addEventListener("dblclick", (e) => { if (!nearest(e.offsetX, e.offsetY)) { if (!S.user) setUser(true); moveUserTo(e.offsetX, e.offsetY); } });
  cv.addEventListener("pointermove", (e) => {
    if (S.drag) {
      const dx = e.offsetX - S.drag.x, dy = e.offsetY - S.drag.y;
      if (!S.drag.moved && Math.hypot(dx, dy) < 4) return;
      if (S.drag.user) { S.drag.moved = true; moveUserTo(e.offsetX, e.offsetY); return; }   // dragging the reader's point moves it
      if (!S.drag.moved) { S.drag.moved = true; S.anim = null; S.view = null; cv.classList.add("dragging"); showTip(S.hover = null); syncControls(); touched(); }
      rotateRows(S.F, 0, 2, dx * 0.006); rotateRows(S.F, 1, 2, -dy * 0.006); orthonormalize(S.F);
      S.drag.x = e.offsetX; S.drag.y = e.offsetY; S.dirty = true;
      return;
    }
    const t = nearest(e.offsetX, e.offsetY);
    cv.classList.toggle("over", !!t || (!!S.user && Math.hypot(S.user.sx - e.offsetX, S.user.sy - e.offsetY) < 16));
    if (t !== S.hover) { S.hover = t; S.dirty = true; showTip(t); drawPC(); if (!S.pin) renderDetail(); }
  });
  cv.addEventListener("pointerup", (e) => {
    const d = S.drag; S.drag = null; cv.classList.remove("dragging");
    if (d && !d.moved) {
      const t = nearest(e.offsetX, e.offsetY);
      if (!t && S.user && !d.user && !S.pin) moveUserTo(e.offsetX, e.offsetY);   // with a point of your own on, a click on empty space puts it there
      else pin(t);
      touched();
    }
  });
  cv.addEventListener("pointerleave", () => { if (S.hover) { S.hover = null; S.dirty = true; showTip(null); drawPC(); if (!S.pin) renderDetail(); } });
  cv.addEventListener("keydown", (e) => {
    if (e.key === "Escape") pin(null);
    else if (e.key === "ArrowLeft" || e.key === "ArrowRight") { S.anim = null; S.view = null; rotateRows(S.F, 0, 2, e.key === "ArrowLeft" ? -0.12 : 0.12); S.dirty = true; syncControls(); e.preventDefault(); }
    else if (e.key === "ArrowUp" || e.key === "ArrowDown") { S.anim = null; S.view = null; rotateRows(S.F, 1, 2, e.key === "ArrowUp" ? 0.12 : -0.12); S.dirty = true; syncControls(); e.preventDefault(); }
    else if (e.key === " ") { setTour(!S.tour); e.preventDefault(); }
  });
  function touched() { if (!S.touched) { S.touched = true; $("#hint").style.opacity = 0; } }
  function pin(t) {
    S.pin = t || null; S.dirty = true; S.clicked = !!t;   // a test pinned by a click replays; one restored from the link on load stays still
    history.replaceState(null, "", t ? "#" + t.id : location.pathname + location.search);
    drawPC(); renderDetail(); markRow();
  }

  // ---- parallel axes ------------------------------------------------------------------------------------------
  const pcCv = $("#pc-cv"), pcCtx = pcCv.getContext("2d"), pcSvg = d3.select("#pc-svg");
  const PC = { top: 68, bottom: 26, x: [], w: 0, h: 0 };
  const pcY = (n) => PC.top + (1 - (n + 1) / 2) * (PC.h - PC.top - PC.bottom);
  function buildPC() {
    const box = pcCv.getBoundingClientRect();
    PC.w = box.width; PC.h = box.height;
    pcCv.width = Math.round(PC.w * dpr); pcCv.height = Math.round(PC.h * dpr);
    const left = 54, right = 58, gap = Math.min(46, PC.w * 0.04), step = (PC.w - left - right - gap) / (D - 1);
    PC.x = DIMS.map((d, j) => left + j * step + (d.role === "out" ? gap : 0));
    const narrow = step < 170;
    pcSvg.selectAll("*").remove();
    pcSvg.append("text").attr("class", "grp").attr("x", PC.x[0] - 8).attr("y", 14).text("Set before ignition");
    pcSvg.append("text").attr("class", "grp").attr("x", PC.x[IN.length] - 8).attr("y", 14).text("Measured");
    DIMS.forEach((d, j) => {
      const s = spec(j, S.type), x = PC.x[j], g = pcSvg.append("g");
      const words = s.label.split(" "), cut = narrow && words.length > 1 ? Math.ceil(words.length / 2) : words.length;
      const lines = [words.slice(0, cut).join(" "), words.slice(cut).join(" ")].filter(Boolean);
      lines.forEach((ln, i) => g.append("text").attr("class", "ax").attr("x", x).attr("y", 54 - (lines.length - 1 - i) * 14).attr("text-anchor", "middle").text(ln + (i === lines.length - 1 && s.unit ? `, ${s.unit}` : "")));
      g.append("line").attr("class", "rule").attr("x1", x).attr("x2", x).attr("y1", PC.top).attr("y2", PC.h - PC.bottom);
      const ticks = s.ticks || SCALES[S.type][j].ticks(4);
      for (const v of ticks) {
        const y = pcY(SCALES[S.type][j](v));
        g.append("line").attr("class", "rule").attr("x1", x - 3).attr("x2", x).attr("y1", y).attr("y2", y);
        g.append("text").attr("x", x - 7).attr("y", y + 3.5).attr("text-anchor", "end").text(v);
      }
      const brush = d3.brushY().extent([[x - 13, PC.top - 2], [x + 13, PC.h - PC.bottom + 2]]).on("brush end", (ev) => {
        if (!ev.sourceEvent) return;
        if (!ev.selection) delete S.brushes[j];
        else { const n = (y) => 1 - 2 * (y - PC.top) / (PC.h - PC.top - PC.bottom); S.brushes[j] = [n(ev.selection[1]), n(ev.selection[0])]; }
        touched(); refilter();
      });
      const bg = g.append("g").attr("class", "brush").call(brush);
      if (S.brushes[j]) bg.call(brush.move, [pcY(S.brushes[j][1]), pcY(S.brushes[j][0])]);   // keep a brush across a resize
    });
    drawPC();
  }
  function drawPC() {
    const c = pcCtx; c.setTransform(dpr, 0, 0, dpr, 0, 0); c.clearRect(0, 0, PC.w, PC.h);
    const pool = TESTS.filter(inType), naY = PC.h - PC.bottom + 12;
    const path = (t) => { c.beginPath(); t.val.forEach((v, j) => { const y = v == null ? naY : pcY(t.nv[j]); j ? c.lineTo(PC.x[j], y) : c.moveTo(PC.x[j], y); }); c.stroke(); };
    c.lineWidth = 1; c.globalAlpha = 0.16; c.strokeStyle = COL.faint;
    for (const t of pool) if (!t.on) path(t);
    for (const o of ["none", "se", "ft"]) {
      c.strokeStyle = COL[o]; c.globalAlpha = o === "none" ? 0.22 : 0.3;
      for (const t of pool) if (t.on && t.out === o) path(t);
    }
    for (const t of [S.pin, S.hover, S.user]) if (t && inType(t)) {
      c.globalAlpha = 1; c.lineWidth = 4; c.strokeStyle = COL.bg; path(t);
      c.lineWidth = 2; c.strokeStyle = "#fff"; path(t);
      c.font = MONO(10.5); c.textAlign = "left"; c.textBaseline = "middle";
      t.val.forEach((v, j) => {
        if (v == null) return;
        const y = pcY(t.nv[j]), label = (t.custom && j > 3 ? "~" : "") + fmt(j, v), w = c.measureText(label).width + 8;
        c.fillStyle = COL.ink; c.fillRect(PC.x[j] + 5, y - 8, w, 16); c.fillStyle = COL.bg; c.fillText(label, PC.x[j] + 9, y + 0.5);
      });
      break;
    }
    c.globalAlpha = 1;
  }

  // ---- panel: what the current selection did ------------------------------------------------------------------
  function renderSel() {
    const box = $("#sel"), pool = TESTS.filter(inType), on = pool.filter((t) => t.on);
    box.replaceChildren();
    const top = h("div", "sel-h"); top.append(h("div", "eyebrow", filtered() ? "Your selection" : "All " + TYPES[S.type].label.toLowerCase()));
    if (filtered()) { const b = h("button", "", "Clear filters"); b.type = "button"; b.id = "reset"; b.onclick = clearFilters; top.append(b); }
    box.append(top);
    const n = h("div", "n", String(on.length)); n.append(h("small", "", filtered() ? `of ${pool.length} tests` : "tests"));
    box.append(n);
    const stack = h("div", "stack"), rows = h("div", "rows");
    for (const o of ORDER) {
      const c = on.filter((t) => t.out === o).length;
      if (c) { const i = h("i"); i.style.flex = `${c} 0 0`; i.style.background = COL[o]; i.title = `${OUT[o].label}: ${c}`; stack.append(i); }
      rows.append(icon(o), h("span", "", OUT[o].label), h("span", "v", String(c)), h("span", "p", on.length ? Math.round(100 * c / on.length) + "%" : ""));
    }
    box.append(stack, rows);
    const flames = on.filter((t) => t.out !== "none" && t.val[J.dur] != null);
    if (flames.length) {
      const med = h("div", "med");
      med.append(document.createTextNode("Median flame "), h("b", "", secs(d3.median(flames, (t) => t.val[J.dur]))),
        document.createTextNode(" · longest "), h("b", "", secs(d3.max(flames, (t) => t.val[J.dur]))));
      box.append(med);
    }
    const out = TESTS.filter((t) => t.type === S.type && !t.inSpace).length;
    if (out) box.append(h("div", "med", `${out} more test${out > 1 ? "s have" : " has"} sensor data but no row in NASA's table, so no conditions to place ${out > 1 ? "them" : "it"} by.`));
  }

  // ---- panel: one test ----------------------------------------------------------------------------------------
  let clipToken = 0, clipTimer = null, playTimer = null, diagramOf = null;
  // what the diagram plays while no test is picked: an ordinary flame of each type that lit and went out by itself
  const EXAMPLE = { N: byId.get("21137A5"), I: TESTS.find((t) => t.type === "I" && t.out === "se" && t.dur > 25 && t.flow) };
  function renderDetail() {
    const box = $("#detail"), t = S.pin || S.hover;
    clearTimeout(clipTimer); clearInterval(playTimer); clipToken++;
    if (!t && S.user) { const key = "user" + S.user.rev; if (key !== diagramOf) { diagramOf = key; if (window.WWDiagram) WWDiagram.show(S.user, false, false, false); } renderUser(box); return; }
    if (window.WWDiagram) { const shown = t || EXAMPLE[S.type]; const pinned = !!S.pin && shown === S.pin, play = pinned && S.clicked, key = shown.id + pinned + play; if (key !== diagramOf) { diagramOf = key; WWDiagram.show(shown, !t, play, pinned); } }
    box.replaceChildren();
    if (!t) {
      box.append(h("div", "eyebrow", "One test"));
      const p = h("p", "empty"); p.style.marginTop = "10px";
      p.append(document.createTextNode("Point at a dot: the diagram above shows that test's setup and its record appears here. "), h("b", "", "Click it"), document.createTextNode(" to replay the test in the diagram and load NASA's camera frames of that flame."));
      box.append(p);
      return;
    }
    const head = h("div", "d-h"), left = h("div");
    left.append(h("h2", "", t.id), h("div", "when", `${new Date(t.date + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })} · ${TYPES[t.type].label.slice(0, -1).toLowerCase()}`));
    head.append(left);
    if (S.pin === t) { const x = h("button", "", "Unpin"); x.type = "button"; x.onclick = () => pin(null); head.append(x); }
    box.append(head);
    const badge = h("div", "badge"); badge.append(icon(t.out), document.createTextNode(OUT[t.out].label)); box.append(badge);
    box.append(h("div", "sub", outcomeLine(t) + (t.outFrom === "table" ? " (from NASA's table; no sensor file)" : "")));

    // camera frames: only for a pinned test, because fetching them makes the server read NASA's archive
    if (S.pin === t) {
      const clip = h("div", "clip"); box.append(clip);
      if (t.frames) loadClip(t, clip, clipToken);
      else { clip.classList.add("none"); clip.append(h("div", "wait", t.out === "none" && !t.dur ? "No flame was recorded, so there is nothing to show." : "NASA's archive has no camera frames for this test.")); }
    }

    if (t.cool) {
      const c = h("div", "coolbox"), b = h("b"); b.append(icon("cool"), document.createTextNode("Cool flame observed"));
      const n = t.coolN || 1, dur = (t.coolDur || []).map((v) => v + " s").join(", "), rh = t.rHot || [], rc = t.rCool || [];
      c.append(b, document.createTextNode(`After the hot flame went out, a faint flame near 500–1000 K kept burning ${n > 1 ? n + " times" : "once"}` + (dur ? ` (${dur})` : "") + "." +
        (rh.length && rc.length ? ` Hot flame radius ${d3.mean(rh).toFixed(1)} mm, cool flame ${d3.mean(rc).toFixed(1)} mm (Kim et al. 2023).` : "")));
      box.append(c);
    }

    // burner flow and flame on one time axis, aligned on the moment the flow was cut
    if (t.flow != null) {
      const span = t.span ?? t.dur, end = t.outVsFlow, has = span != null && end != null;
      const t0 = Math.min(-t.flow, has ? end - span : 0), t1 = Math.max(0, has ? end : 0), pct = (v) => (100 * (v - t0) / (t1 - t0)).toFixed(2) + "%";
      const tl = h("div", "tl");
      const row = (name, a, b, color, value) => { const r = h("div", "tr"), track = h("div", "track"), bar = h("i"); bar.style.left = pct(a); bar.style.width = `calc(${pct(b)} - ${pct(a)})`; bar.style.background = color; track.append(bar); r.append(h("span", "", name), track, h("span", "v", value)); return r; };
      tl.append(row("Burner flow", -t.flow, 0, COL.faint, secs(t.flow)));
      if (has) tl.append(row("Flame", end - span, end, COL[t.out === "none" ? "none" : t.out], secs(span)));
      box.append(h("h3", "k", "Timeline"), tl);
      if (t.endDetail) box.append(h("div", "sub", t.endDetail[0].toUpperCase() + t.endDetail.slice(1) + "."));
    }

    const kv = (title, pairs) => {
      const dl = h("dl", "kv");
      for (const [k, v, note] of pairs) { if (v == null || v === "—") continue; const dd = h("dd", "", v); if (note) dd.append(h("small", "", " " + note)); dl.append(h("dt", "", k), dd); }
      if (dl.childElementCount) box.append(h("h3", "k", title), dl);
    };
    const psi = t.p != null ? `${(t.p * 14.5038).toFixed(1)} psi` : null;
    kv("Set before ignition", [
      [t.type === "N" ? "Fuel from the burner" : "Fuel in the chamber", t.fuel],
      ...["xa", "p", "xb", "m", "tad", "zst"].map((k) => [spec(J[k], t.type).label, withUnit(J[k], t.val[J[k]]), k === "p" ? psi : DIMS[J[k]].note ? "computed" : ""]),
    ]);
    kv("Measured", [
      ["Flame duration", t.dur != null ? secs(t.dur) : null, "sensors"],
      ["Burn time", t.burnTable != null ? secs(t.burnTable) : null, "NASA table"],
      ["Peak burner temperature", t.tPeak != null ? `${Math.round(t.tPeak)} °C` : null],
      ["Burner temperature at flame-out", t.tOut != null ? `${Math.round(t.tOut)} °C` : null],
      [(t.type === "N" ? "Chamber O₂" : "Chamber fuel") + " after", t.xaAfter != null ? (t.xaAfter * 100).toFixed(1) + "%" : null],
      ["Flame color", t.color && t.color !== "limit" ? t.color : null],
    ]);
    for (const [txt, who] of [[t.comment, "Operator comment, NASA table"], [t.note, "Table and sensors disagree"], [t.rawNote, "About the raw files"]])
      if (txt) { const q = h("div", "quote", txt); q.append(h("span", "", who)); box.append(q); }
  }

  function loadClip(t, box, token) {
    const wait = (title, text, spin) => { const w = h("div", "wait"), i = h("div"); if (spin) i.append(h("div", "spin")); i.append(h("b", "", title), document.createTextNode(text)); w.append(i); box.replaceChildren(w); };
    wait("Loading camera frames", "", true);
    let tries = 0;
    const poll = async () => {
      let d = null;
      try { const r = await fetch(`/api/clips?investigation=PSI-159&tests=${encodeURIComponent(t.id)}`); d = r.ok ? await r.json() : null; } catch { d = null; }
      if (token !== clipToken) return;
      const c = d && d.clips && d.clips[0];
      if (!c) { box.classList.add("none"); wait("No camera frames", " could be loaded for this test.", false); return; }
      if (c.status === "ready") return play(c);
      if (c.status === "failed") { box.classList.add("none"); wait("These frames could not be prepared", "", false); return; }
      wait("Fetching 16 frames from NASA's archive", " About a minute the first time; instant afterwards.", true);
      if (tries++ < 60) clipTimer = setTimeout(poll, 4000);
    };
    const play = (c) => {
      const img = new Image(), label = h("span", "t"), cam = h("span", "cam", "NASA ACME data camera"), bar = h("input");
      bar.type = "range"; bar.min = 0; bar.max = c.frames.length - 1; bar.value = 0; bar.setAttribute("aria-label", "Frame");
      img.alt = `Flame in test ${t.id}`;
      for (const f of c.frames) new Image().src = f.url;
      let i = 0, playing = !reduced;
      const show = (k) => { i = k; img.src = c.frames[k].url; label.textContent = `${Math.max(0, c.frames[k].t).toFixed(0)} s after ignition`; bar.value = k; };
      playTimer = setInterval(() => { if (playing) show((i + 1) % c.frames.length); }, 420);
      img.onclick = () => { playing = !playing; };
      bar.oninput = () => { playing = false; show(+bar.value); };
      show(0); box.replaceChildren(img, label, cam, bar);
    };
    poll();
  }

  // ---- a point of the reader's own ---------------------------------------------------------------------------
  // The reader sets the four things the experimenters set (chamber gas, pressure, burner gas, flow) and the fuel.
  // Nothing is predicted by a model: the page finds the real tests nearest to that setting (distance over the four
  // settings, each scaled to its axis) and reports what those did. The other axes are distance-weighted averages of
  // the same neighbours and are marked "~" wherever they are shown.
  const SET = [0, 1, 2, 3], K = 8;
  const START = { N: { xa: 34, p: 0.7, xb: 30, m: 1 }, I: { xa: 10, p: 1.1, xb: 85, m: 5.5 } };   // normal flames start at the Moon-base atmosphere
  function setUser(on) {
    if (on) { const s = START[S.type]; S.user = { custom: true, id: "Your point", type: S.type, inSpace: true, on: true, base: "propane", out: "none", r: 7, rev: 0,
      val: [s.xa, s.p, s.xb, s.m, null, null, null, null], nv: new Array(D).fill(0), near: [] }; if (S.pin) pin(null); }
    else S.user = null;
    $("#addpoint").setAttribute("aria-pressed", String(!!S.user));
    $("#addpoint .lbl").textContent = S.user ? "Remove your point" : "Try your own point";
    buildUserBox(); if (S.user) updateUser(); else { S.dirty = true; drawPC(); renderDetail(); }
  }
  function updateUser() {
    const U = S.user, sc = SCALES[U.type];
    for (const j of SET) { const [lo, hi] = spec(j, U.type).domain; U.val[j] = clamp(U.val[j], lo, hi); U.nv[j] = sc[j](U.val[j]); }
    U.xa = U.val[0] / 100; U.p = U.val[1]; U.xb = U.val[2] / 100; U.m = U.val[3];
    const all = TESTS.filter((t) => t.type === U.type && t.inSpace), same = all.filter((t) => t.base === U.base);
    U.sameFuel = same.length >= K;
    const dist = (t) => Math.sqrt(d3.sum(SET, (j) => (t.nv[j] - U.nv[j]) ** 2));
    U.near = (U.sameFuel ? same : all).map((t) => [dist(t), t]).sort((a, b) => a[0] - b[0]).slice(0, K).map(([d, t]) => { t.du = d; return t; });
    for (let j = 4; j < D; j++) {   // the axes the reader does not set: weighted by closeness, from the same neighbours
      const have = U.near.filter((t) => t.val[j] != null), w = (t) => 1 / (t.du * t.du + 0.002);
      U.val[j] = have.length ? d3.sum(have, (t) => w(t) * t.val[j]) / d3.sum(have, w) : null;
      U.nv[j] = U.val[j] == null ? 0 : sc[j](U.val[j]);
    }
    U.pred = predict(U.type, U.val[0], U.val[1], U.val[2], U.val[3], U.base);
    const tally = ORDER.map((o) => [o, U.near.filter((t) => t.out === o).length]).filter(([, c]) => c).sort((a, b) => b[1] - a[1]);
    U.story = (U.pred ? `The model's call: ${OUT[likeliest(U.pred)].label.toLowerCase()} (${Math.round(100 * U.pred[likeliest(U.pred)])}%). ` : "") + `Of the ${K} nearest tests: ` + tally.map(([o, c]) => `${c} ${OUT[o].label.toLowerCase()}`).join(", ") + ".";
    U.rev++; S.dirty = true; drawPC(); syncUserBox(); renderDetail();
  }
  function moveUserTo(mx, my) {   // put the point where the pointer is; only works on axes the reader can set
    const U = S.user; if (!U || !G || G.A < 0.9) return;
    for (const [al, n] of [[G.ax, (mx - G.cx) / G.kx], [G.ay, (G.cy - my) / G.ky]])
      if (SET.includes(al.j)) U.val[al.j] = SCALES[U.type][al.j].invert(clamp(n * al.sign, -1, 1));
    updateUser();
  }
  function buildUserBox() {
    const box = $("#userbox"); box.hidden = !S.user; box.replaceChildren();
    if (!S.user) return;
    const U = S.user, N = U.type === "N";
    const fuel = h("label"), sel = h("select"); fuel.style.flex = "0 0 auto"; fuel.style.minWidth = "0";
    for (const f of FUELS) { const o = h("option", "", f[0].toUpperCase() + f.slice(1)); o.value = f; sel.append(o); }
    sel.value = U.base; sel.onchange = () => { U.base = sel.value; updateUser(); };
    fuel.append(document.createTextNode(N ? "Fuel" : "Fuel in the chamber"), sel); box.append(fuel);
    for (const j of SET) {
      const s = spec(j, U.type), lab = h("label"), val = h("b"), r = h("input");
      r.type = "range"; r.min = 0; r.max = 1000; r.dataset.j = j; val.dataset.j = j;
      r.oninput = () => { U.val[j] = SCALES[U.type][j].invert(r.value / 500 - 1); updateUser(); };
      lab.append(val, document.createTextNode(s.label), r); box.append(lab);
    }
    box.append(h("div", "why", "This is your own setting, not a test. Move the sliders, drag the white diamond, or click an empty spot on a labelled view. The page shows the real tests nearest to it and what they did."));
  }
  function syncUserBox() {
    const U = S.user; if (!U) return;
    for (const r of document.querySelectorAll("#userbox input")) { const j = +r.dataset.j; if (document.activeElement !== r) r.value = Math.round((U.nv[j] + 1) * 500); }
    for (const b of document.querySelectorAll("#userbox b")) b.textContent = withUnit(+b.dataset.j, U.val[+b.dataset.j]);
  }
  function renderUser(box) {
    const U = S.user, near = U.near, far = near[0].du;
    box.replaceChildren();
    const head = h("div", "d-h"), left = h("div"); left.append(h("h2", "", "Your point"), h("div", "when", "your own setting · not a test"));
    const x = h("button", "", "Remove"); x.type = "button"; x.onclick = () => setUser(false); head.append(left, x); box.append(head);
    const counts = ORDER.map((o) => [o, near.filter((t) => t.out === o).length]).filter(([, c]) => c).sort((a, b) => b[1] - a[1]);
    if (U.pred) {
      const top = likeliest(U.pred), rec = trackRecord(U.type, U.pred[top]);
      const badge = h("div", "badge"); badge.append(icon(top), document.createTextNode(`Predicted: ${OUT[top].label.toLowerCase()}`)); box.append(badge);
      const bars = h("div", "pbar");
      for (const o of ORDER) { const tr = h("div", "tr"), i = h("i"); i.style.width = (100 * U.pred[o]).toFixed(0) + "%"; i.style.background = COL[o]; tr.append(i); bars.append(icon(o), h("span", "", OUT[o].short), tr, h("span", "v", Math.round(100 * U.pred[o]) + "%")); }
      box.append(bars);
      if (rec) box.append(h("div", "fine", `A model's estimate, not a measurement. When it was this sure (${Math.round(rec.from * 100)}–${Math.round(rec.to * 100)}%) about tests it had not seen, it was right ${Math.round(rec.right * 100)}% of the time (${rec.n} tests).`));
    }
    box.append(h("h3", "k", "What the nearest tests did"));
    box.append(h("div", "sub", counts.map(([o, c]) => `${c} ${OUT[o].label.toLowerCase()}`).join(" · ")));
    if (far > 0.3) box.append(h("div", "warn", `No test was run close to this setting (the nearest differs by about ${Math.round(far * 50)}% of an axis). The prediction is least reliable here.`));
    if (!U.sameFuel) box.append(h("div", "warn", `Too few ${U.base} tests of this flame type; the nearest tests of any fuel are used.`));
    box.append(h("h3", "k", `The ${K} nearest tests` + (U.sameFuel ? ` with ${U.base}` : "")));
    const list = h("div", "near");
    for (const t of near) {
      const b = h("button", "", t.id); b.type = "button"; b.onclick = () => pin(t);
      list.append(icon(t.out), b, h("span", "m", `${withUnit(0, t.val[0])} · ${withUnit(1, t.val[1])} · ${withUnit(3, t.val[3])}`), h("span", "d", outcomeShort(t)));
    }
    box.append(list);
    const dl = h("dl", "kv");
    for (const j of SET) dl.append(h("dt", "", spec(j, U.type).label), h("dd", "", withUnit(j, U.val[j])));
    box.append(h("h3", "k", "Your setting"), dl);
    const dl2 = h("dl", "kv");
    for (let j = 4; j < D; j++) if (U.val[j] != null) dl2.append(h("dt", "", spec(j, U.type).label), h("dd", "", "~" + withUnit(j, U.val[j])));
    box.append(h("h3", "k", "Averaged from those tests, not measured"), dl2);
  }
  const outcomeShort = (t) => (t.out === "none" ? "no flame" : secs(t.val[J.dur]));

  // ---- table view (the same tests as text) ---------------------------------------------------------------------
  const tableBox = $("#tablebox");
  function renderTable() {
    const pool = TESTS.filter((t) => t.type === S.type), on = pool.filter((t) => t.on || !t.inSpace);
    $("#table-sum").textContent = `Table view · ${on.length} test${on.length === 1 ? "" : "s"}`;
    if (!tableBox.open) return;
    const table = $("#table"); table.replaceChildren();
    const head = h("tr");
    for (const [label, cls] of [["Test", ""], ["Fuel", "l"], ...DIMS.slice(0, 6).map((d, j) => [spec(j, S.type).label + (d.unit ? `, ${d.unit}` : ""), ""]), ["Outcome", "l"], ["Flame, s", ""], ["Peak burner, °C", ""]]) head.append(h("th", cls, label));
    const thead = h("thead"); thead.append(head);
    const body = h("tbody");
    for (const t of on) {
      const tr = h("tr"); tr.dataset.id = t.id;
      tr.append(h("td", "", t.id), h("td", "l", t.fuel || "—"));
      for (let j = 0; j < 6; j++) tr.append(h("td", "", fmt(j, t.val[j])));
      tr.append(h("td", "l", OUT[t.out].short + (t.cool ? " · cool flame" : "")), h("td", "", t.val[J.dur] == null ? "—" : t.val[J.dur].toFixed(1)), h("td", "", t.tPeak == null ? "—" : String(Math.round(t.tPeak))));
      tr.onclick = () => { pin(S.pin === t ? null : t); if (t.inSpace) cv.scrollIntoView({ behavior: "smooth", block: "center" }); };
      body.append(tr);
    }
    table.append(thead, body); markRow();
  }
  function markRow() { for (const tr of document.querySelectorAll("#table tbody tr")) tr.classList.toggle("on", !!S.pin && tr.dataset.id === S.pin.id); }
  tableBox.addEventListener("toggle", renderTable);

  // ---- size key -----------------------------------------------------------------------------------------------
  (function sizeKey() {
    const box = $("#sizekey"); box.append(document.createTextNode("Dot size: flame lasted"));
    for (const s of [5, 60, 300]) { const w = h("span"), i = h("i"), r = 3 + 8 * Math.sqrt(s / 320); i.style.width = i.style.height = r * 2 + "px"; w.append(i, document.createTextNode(`${s} s`)); box.append(w); }
  })();

  // ---- loop ---------------------------------------------------------------------------------------------------
  let last = performance.now();
  function frame(now) {
    const dt = Math.min(0.05, (now - last) / 1000); last = now;
    if (S.anim) {
      const k = clamp((now - S.anim.t0) / S.anim.ms, 0, 1), e = ease(k);
      for (let r = 0; r < 3; r++) for (let j = 0; j < D; j++) S.F[r][j] = lerp(S.anim.from[r][j], S.anim.to[r][j], e) + (k < 1 ? 1e-7 * (r + j) : 0);
      orthonormalize(S.F);
      if (k >= 1) { S.F = S.anim.to.map((r) => Float64Array.from(r)); S.anim = null; }
      S.dirty = true;
    } else if (S.tour && !S.drag) { tourStep(dt); S.dirty = true; if (S.hover) showTip(S.hover); }
    if (S.dirty) { S.dirty = false; draw(now, dt); }
    requestAnimationFrame(frame);
  }

  // ---- start --------------------------------------------------------------------------------------------------
  buildControls();
  const start = byId.get(decodeURIComponent(location.hash.slice(1)));
  if (start) { S.type = start.type; S.pin = start; }
  // ?type=N&fuel=propane&xa=34&p=0.7&xb=30&m=1 opens the page with that setting marked (the Ask page links here); embed=1 trims the chrome
  const Q = new URLSearchParams(location.search), qn = (k) => (Q.has(k) && isFinite(+Q.get(k)) ? +Q.get(k) : null);
  if (Q.get("embed")) document.body.classList.add("embed");
  const asked = qn("xa") != null && qn("p") != null ? { type: Q.get("type") === "I" ? "I" : "N", fuel: FUELS.includes(Q.get("fuel")) ? Q.get("fuel") : "propane" } : null;
  if (asked) { S.type = asked.type; S.pin = null; }
  resize(); buildPC(); syncControls(); refilter(); renderDetail();
  new ResizeObserver(() => { resize(); buildPC(); }).observe($("#stage"));
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { S.dirty = true; buildPC(); });
  if (asked) { setUser(true); const U = S.user; U.base = asked.fuel; U.val[0] = qn("xa"); U.val[1] = qn("p"); if (qn("xb") != null) U.val[2] = qn("xb"); if (qn("m") != null) U.val[3] = qn("m"); buildUserBox(); updateUser(); }
  window.WWGraph = { S, TESTS, setView, setTour, setType, pin, byId, setUser };
  requestAnimationFrame(frame);
})();
