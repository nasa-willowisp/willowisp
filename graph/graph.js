// Willowisp /graph: every test point of one investigation in one linked view. Which investigation, and everything
// particular to it, comes from graph/datasets.js (?d=psi-159, psi-10, psi-25, ...).
//   stage      the tests projected from n dimensions onto the screen by a 3-row orthonormal frame F (x, y, depth).
//              Named views are axis-aligned frames (real ticks and units); the tour and dragging rotate F smoothly,
//              so every picture is an honest linear projection of the same normalized data.
//   parallel   one vertical axis per dimension; brushing an axis filters the stage, the summary and the table.
//   panel      what the current selection did, and the full record (with NASA camera frames) of one test.
// Data: graph/data/<dataset>.json, built by graph/build_data.py from data_preprocessed/.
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

  const DKEY = new URLSearchParams(location.search).get("d"), DS = window.WW_DATASETS[DKEY] || window.WW_DATASETS["psi-159"];
  const data = await fetch(DS.src).then((r) => r.json());
  const TESTS = data.tests;
  const MODEL = DS.model ? await fetch(DS.model).then((r) => (r.ok ? r.json() : null)).catch(() => null) : null;
  const COL = { ft: css("--ft"), se: css("--se"), none: css("--none"), cool: css("--cool"), bg: css("--bg"), ink: css("--ink"), ink2: css("--ink-2"), muted: css("--muted"), faint: css("--faint") };
  const ORDER = DS.order || ["ft", "se", "none"], HOLLOW = new Set(DS.hollow || ["none"]);   // the categories dots are coloured by; hollow ones are drawn as rings
  Object.assign(COL, DS.colors || {});
  const NOUN = DS.noun || "test", NOUNS = NOUN + "s";
  const OUT = Object.fromEntries(ORDER.map((o) => [o, { label: DS.out[o][0], short: DS.out[o][1] }]));
  const FUELS = DS.groups, TYPES = DS.types, TYPE_KEYS = Object.keys(TYPES);
  const cap = (w) => w[0].toUpperCase() + w.slice(1);

  // ---- dimensions ---------------------------------------------------------------------------------------------
  // Each dimension maps a value to [-1, 1] over a fixed, rounded domain; a dimension can carry a different name and
  // domain per test type (ACME normal and inverse flames swap what the chamber and the burner hold).
  const DIMS = DS.dims;
  const D = DIMS.length;
  const IN = DIMS.map((d, j) => (d.role === "in" ? j : -1)).filter((j) => j >= 0);
  const SET = DIMS.map((d, j) => (d.set ? j : -1)).filter((j) => j >= 0);   // what the experimenters set: sliders, model inputs, nearness
  const J = Object.fromEntries(DIMS.map((d, j) => [d.key, j]));
  const spec = (j, type) => ({ ...DIMS[j], ...(DIMS[j][type] || {}) });
  const SCALES = {};
  for (const type of TYPE_KEYS) SCALES[type] = DIMS.map((d, j) => {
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
  const radius = (v) => (J[DS.size] == null ? 5.5 : 3 + 8 * Math.sqrt(Math.min(v ?? 0, DS.sizeMax) / DS.sizeMax));   // dot size = flame duration, where there is one

  for (const t of TESTS) {
    t.inSpace = !!TYPES[t.type] && !!OUT[t.out] && SET.every((j) => t[DIMS[j].key] != null);   // placeable: every set condition and an outcome on record
    t.val = DIMS.map((_, j) => raw(t, j));
    t.nv = t.val.map((v, j) => (v == null || !SCALES[t.type] ? 0 : SCALES[t.type][j](v)));
    t.a = 0; t.sx = t.sy = t.sw = 0;
    t.r0 = t.r = HOLLOW.has(t.out) ? (J[DS.size] == null ? 4.4 : 3.4) : radius(t.val[J[DS.size]]);
  }
  const byId = new Map(TESTS.map((t) => [t.id, t]));

  // ---- state --------------------------------------------------------------------------------------------------
  const VIEWS = DS.views;
  const TOUR_CAPTION = `A slow rotation through all ${IN.length} conditions at once. Each arrow shows which way one of them increases. Drag to steer.`;
  const FREE_CAPTION = "A free rotation. Each arrow shows which way one condition increases. Pick a view to snap back to labelled axes.";
  const unit = (j) => { const v = new Float64Array(D); v[j] = 1; return v; };
  const frameOf = (view) => view.axes.map((k) => unit(J[k]));

  const S = { type: TYPE_KEYS[0], view: VIEWS[0].id, tour: false, hover: null, pin: null, fuels: new Set(FUELS), outs: new Set(ORDER), brushes: {},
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
  function predict(type, val, base) {   // val: display values indexed like DIMS; the model takes the set conditions in order, then the group code
    const M = MODEL && MODEL.types[type]; if (!M) return null;
    const x = SET.map((j) => val[j]).concat([MODEL.base[base] ?? 0]), hold = M.hold ? forest(M.hold, x) : M.hold_const, self = forest(M.self, x);
    return { ft: hold * (1 - self), se: hold * self, none: 1 - hold };
  }
  const likeliest = (pr) => ORDER.reduce((a, o) => (pr[o] > pr[a] ? o : a), "ft");
  // How often the model was right at this level of confidence, on tests it had not seen.
  function trackRecord(type, conf) { const b = MODEL.types[type].accuracy.by_confidence.find((b) => conf >= b.from && conf < b.to + 1e-9); return b || null; }
  // What the shading holds fixed: the two conditions not on the axes, and the fuel. Taken from the reader's point,
  // else the pinned test, else a middle-of-the-road setting.
  function slice() {
    const src = S.user || (S.pin && S.pin.inSpace && S.pin.base ? S.pin : null), d = DS.start[S.type];
    return src ? { val: src.val.slice(), base: src.base, from: src.custom ? "your point" : "test " + src.id } : { val: DIMS.map((x) => d[x.key] ?? null), base: d.base, from: null };
  }
  let field = null, fieldKey = "";
  function ensureField(ax, ay, pl, X, Y) {
    const sl = slice(), key = [S.type, ax.j, ay.j, Math.round(W), Math.round(H), sl.base, SET.map((j) => (j === ax.j || j === ay.j ? "" : sl.val[j].toFixed(3))).join(",")].join("|");
    if (key === fieldKey) return field;
    fieldKey = key;
    const nx = 72, ny = 48, c = document.createElement("canvas"); c.width = nx; c.height = ny;
    const g = c.getContext("2d"), img = g.createImageData(nx, ny), sc = SCALES[S.type];
    const rgb = { ft: d3.rgb(COL.ft), se: d3.rgb(COL.se), none: d3.rgb(COL.none) };
    const pool = TESTS.filter(inType);
    for (let iy = 0; iy < ny; iy++) for (let ix = 0; ix < nx; ix++) {
      const nxv = ((pl.l + (ix + 0.5) / nx * (pl.r - pl.l)) - X(0)) / (X(1) - X(0)), nyv = ((pl.t + (iy + 0.5) / ny * (pl.b - pl.t)) - Y(0)) / (Y(1) - Y(0));
      const v = sl.val.slice(), i = (iy * nx + ix) * 4;
      if (Math.abs(nxv) > 1 || Math.abs(nyv) > 1) { img.data[i + 3] = 0; continue; }
      v[ax.j] = sc[ax.j].invert(nxv); v[ay.j] = sc[ay.j].invert(nyv);
      const pr = predict(S.type, v, sl.base), o = likeliest(pr);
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
    const body = HOLLOW.has(kind) ? `<circle cx="7" cy="7" r="4.2" fill="none" stroke="${c}" stroke-width="1.6"/>`
      : kind === "cool" ? `<circle cx="7" cy="7" r="5.6" fill="none" stroke="${c}" stroke-width="1.6"/><circle cx="7" cy="7" r="2.4" fill="${COL.se}"/>`
      : `<circle cx="7" cy="7" r="5" fill="${c}"/>`;
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("viewBox", "0 0 14 14"); s.setAttribute("aria-hidden", "true"); s.innerHTML = body;
    return s;
  }

  // ---- controls -----------------------------------------------------------------------------------------------
  function buildControls() {
    // page chrome that depends on the dataset, and the switch between datasets (a plain link: each dataset is its own page load)
    document.title = `Willowisp · Lab · ${DS.name}`;
    $("#ds-title").textContent = DS.title; $("#lede").textContent = DS.lede; $(".src").textContent = DS.where; $(".foot").textContent = DS.foot + (DS.clips ? " Camera frames: NASA's archive, fetched on request." : "") + (MODEL ? " Predictions: random forests fitted to these tests (graph/build_model.py), scored on tests they had not seen." : "");
    $("#type-l").textContent = DS.typeLabel; $("#group-l").textContent = DS.groupLabel || "";
    $("#type").closest(".ctl").hidden = TYPE_KEYS.length < 2; $("#fuels").closest(".ctl").hidden = !FUELS.length; $("#addpoint").hidden = !!DS.noUser;
    $("#legend").previousElementSibling.textContent = DS.outLabel || "Outcome"; $("#tour .lbl").textContent = `Tour all ${IN.length}`;
    const pick = $("#dataset"); pick.replaceChildren();
    const num = (d) => +d.id.replace(/\D+/, "").split(/\D/)[0];
    for (const [k, d] of Object.entries(window.WW_DATASETS).sort((a, b) => num(a[1]) - num(b[1]))) { const o = h("option", "", `${d.id} · ${d.name} · ${d.pick}`); o.value = k; o.selected = d === DS; pick.append(o); }
    pick.onchange = () => { location.href = location.pathname + "?d=" + pick.value; };
    $("#predict").hidden = !MODEL;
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
    $("#tour .lbl").textContent = S.tour ? "Pause tour" : `Tour all ${IN.length}`;
    $("#predict").hidden = !(MODEL && MODEL.types[S.type]);   // a model may cover only some of a dataset's types
    const view = VIEWS.find((v) => v.id === S.view);
    $("#caption").textContent = S.tour ? TOUR_CAPTION : view ? view[S.type] || view.all : FREE_CAPTION;

    const pool = TESTS.filter(inType);
    const fuels = $("#fuels"); fuels.replaceChildren();
    for (const f of FUELS) {
      if (!pool.some((t) => t.base === f)) continue;
      const b = h("button", "chip", cap(f)); b.type = "button"; b.setAttribute("aria-pressed", String(S.fuels.has(f)));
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
    if (nCool) { const c = h("span", "chip static"); c.append(icon("cool"), document.createTextNode(DS.coolLabel || "Cool flame seen"), h("small", "", String(nCool))); legend.append(c); }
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
  const M = { l: 80, r: 28, t: 44, b: 62 };
  let W = 0, H = 0, dpr = 1;
  const SANS = (px, w = 450) => `${w} ${px}px Inter, system-ui, sans-serif`;
  const MONO = (px) => `${px}px "JetBrains Mono", ui-monospace, monospace`;
  const sprites = {};
  for (const k of ORDER.filter((o) => !HOLLOW.has(o))) {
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
  const mean = Object.fromEntries(TYPE_KEYS.map((k) => [k, new Float64Array(D)]));
  for (const type of TYPE_KEYS) { const pool = TESTS.filter((t) => t.type === type && t.inSpace); for (let j = 0; j < D; j++) mean[type][j] = d3.mean(pool, (t) => t.nv[j]) || 0; }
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

  // An axis title centred on its axis: the quantity in bold, its unit and any caveat quieter, an arrow for the
  // direction values grow. The y title runs up the left edge, read bottom to top.
  function axisTitle(s, x, y, vertical, sign) {
    const parts = [[s.label, SANS(14.5, 600), COL.ink]];
    if (s.unit) parts.push([` (${s.unit})`, SANS(13.5, 450), COL.ink2]);
    if (s.note) parts.push([`  · ${s.note}`, SANS(12, 450), COL.muted]);
    if (sign < 0) parts.unshift(["←  ", SANS(13.5, 500), COL.muted]); else parts.push(["  →", SANS(13.5, 500), COL.muted]);
    ctx.save(); ctx.translate(x, y); if (vertical) ctx.rotate(-Math.PI / 2);
    ctx.textBaseline = "middle"; ctx.textAlign = "left";
    const ws = parts.map(([t, f]) => { ctx.font = f; return ctx.measureText(t).width; });
    let at = -ws.reduce((a, b) => a + b, 0) / 2;
    parts.forEach(([t, f, c], i) => { ctx.font = f; ctx.fillStyle = c; ctx.fillText(t, at, 0); at += ws[i]; });
    ctx.restore();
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
    if (MODEL && S.predict && A > 0.9 && MODEL.types[S.type] && SET.includes(ax.j) && SET.includes(ay.j) && ax.sign > 0 && ay.sign > 0) {
      const f = ensureField(ax, ay, pl, X, Y);
      ctx.globalAlpha = A; ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = "high";
      ctx.drawImage(f.canvas, pl.l, pl.t, pl.r - pl.l, pl.b - pl.t);
      const held = SET.filter((j) => j !== ax.j && j !== ay.j).map((j) => `${spec(j, S.type).label.replace(/^[A-Z](?=[a-z])/, (c) => c.toLowerCase())} ${withUnit(j, f.sl.val[j])}`).join(", ");
      S.shadeNote = `Blue-to-orange shading is the model's predicted outcome for ${f.sl.base}, with ${held}` + (f.sl.from ? ` (from ${f.sl.from})` : "") + ". Stronger color means the model is more sure.";
      S.fieldOn = true;
    }

    // axes with real units, only while the frame is aligned with a dimension
    const tickList = (j) => spec(j, S.type).ticks || sc[j].ticks(6);
    ctx.lineWidth = 1; ctx.textBaseline = "middle";
    if (ox > 0.01) {
      const s = spec(ax.j, S.type);
      ctx.globalAlpha = ox; ctx.font = MONO(11.5); ctx.textAlign = "center";
      for (const v of tickList(ax.j)) {
        const x = Math.round(X(ax.sign * sc[ax.j](v))) + 0.5;
        if (x < pl.l - 1 || x > pl.r + 1) continue;
        ctx.strokeStyle = "rgba(255,255,255,.055)"; ctx.beginPath(); ctx.moveTo(x, pl.t); ctx.lineTo(x, pl.b); ctx.stroke();
        ctx.fillStyle = COL.muted; ctx.fillText(String(v), x, pl.b + 14);
      }
      axisTitle(s, (pl.l + pl.r) / 2, pl.b + 42, false, ax.sign);
    }
    if (oy > 0.01) {
      const s = spec(ay.j, S.type);
      ctx.globalAlpha = oy; ctx.font = MONO(11.5); ctx.textAlign = "right";
      for (const v of tickList(ay.j)) {
        const y = Math.round(Y(ay.sign * sc[ay.j](v))) + 0.5;
        if (y < pl.t - 1 || y > pl.b + 1) continue;
        ctx.strokeStyle = "rgba(255,255,255,.055)"; ctx.beginPath(); ctx.moveTo(pl.l, y); ctx.lineTo(pl.r, y); ctx.stroke();
        ctx.fillStyle = COL.muted; ctx.fillText(String(v), pl.l - 10, y);
      }
      axisTitle(s, pl.l - 60, (pl.t + pl.b) / 2, true, ay.sign);
    }

    // reference lines and the exploration-atmosphere corner (normal flames, where the chamber gas is an atmosphere)
    const guides = (DS.guides || {})[S.type] || {}, reg = (DS.region || {})[S.type];
    if (reg && A > 0.01 && ax.j === J[reg.x] && ay.j === J[reg.y] && ax.sign > 0 && ay.sign > 0) {
      const x0 = X(sc[ax.j](reg.from)), y0 = Y(sc[ay.j](reg.to));
      ctx.globalAlpha = A; ctx.fillStyle = "rgba(255,255,255,.045)"; ctx.fillRect(x0, y0, pl.r - x0, pl.b - y0);
      ctx.font = SANS(12, 500); ctx.fillStyle = COL.ink2; ctx.textAlign = "left"; ctx.fillText(reg.title, x0 + 9, pl.b - 28);
      ctx.font = SANS(11.5); ctx.fillStyle = COL.muted; ctx.fillText(reg.sub, x0 + 9, pl.b - 12);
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
      if (HOLLOW.has(t.out) || t.a < 0.5) continue;
      const depth = 1 + 0.2 * clamp(t.sw, -1.4, 1.4) * cue, R = t.r * depth * 3.3;
      ctx.globalAlpha = t.a * 0.55 * (0.8 + 0.2 * depth);
      ctx.drawImage(sprites[t.out], t.sx - R, t.sy - R, R * 2, R * 2);
    }
    ctx.globalCompositeOperation = "source-over";
    for (const t of pts) {
      const depth = 1 + 0.2 * clamp(t.sw, -1.4, 1.4) * cue, r = t.r * depth, dim = t.a < 0.5;
      ctx.globalAlpha = t.a * lerp(1, clamp(0.72 + 0.28 * (t.sw + 1) / 2, 0.55, 1), cue);
      if (HOLLOW.has(t.out) || dim) {
        ctx.beginPath(); ctx.arc(t.sx, t.sy, dim ? 2.6 : r, 0, 6.2832);
        ctx.lineWidth = 1.5; ctx.strokeStyle = dim ? COL.faint : COL[t.out] || COL.none; ctx.stroke();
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
      ctx.fillText(`${cool.length} ${NOUNS} with cool flames`, lx, ly);
    }

    if (A > 0.5 && pts.some((t) => Math.hypot(t.ox || 0, t.oy || 0) > 6)) {
      ctx.globalAlpha = A; ctx.font = SANS(11.5); ctx.fillStyle = COL.faint; ctx.textAlign = "left";
      S.spread = true;   // said in Help, not on the chart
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
        const est = (j) => (t.custom && !SET.includes(j) ? "~" : ""), bx = est(ax.j) + fmt(ax.j, t.val[ax.j]), by = est(ay.j) + fmt(ay.j, t.val[ay.j]), wx = ctx.measureText(bx).width + 10, wy = ctx.measureText(by).width + 10;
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
    if (t.cool) { const c = h("div", "o"); c.append(icon("cool"), document.createTextNode(DS.coolLabel || "Cool flame seen")); tip.append(c); }
    tip.append(h("div", "m", SET.slice(0, 2).map((j) => `${spec(j, t.type).label.toLowerCase()} ${withUnit(j, t.val[j])}`).join(" · ")));
    tip.hidden = false;
    const w = tip.offsetWidth, hh = tip.offsetHeight;
    tip.style.left = clamp(t.sx + 16, 6, W - w - 6) + "px";
    tip.style.top = clamp(t.sy - hh - 12 < 6 ? t.sy + 18 : t.sy - hh - 12, 6, H - hh - 6) + "px";
  }
  const secs = (v) => (v == null ? "" : v >= 10 ? `${Math.round(v)} s` : `${v.toFixed(1)} s`);
  function outcomeLine(t) {
    if (DS.line) return DS.line(t, OUT[t.out].label);
    if (J.dur == null) return t.out === "none" ? (t.ign === "brief" ? "Only a brief flame" : "Did not ignite") : OUT[t.out].label + (t.endMode ? `: ${t.endMode}` : "");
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
    pcSvg.append("text").attr("class", "grp").attr("x", PC.x[0] - 8).attr("y", 14).text(DS.inTitle || "Set before ignition");
    pcSvg.append("text").attr("class", "grp").attr("x", PC.x[IN.length] - 8).attr("y", 14).text(DS.outTitle || "Measured");
    DIMS.forEach((d, j) => {
      const s = spec(j, S.type), x = PC.x[j], g = pcSvg.append("g");
      const words = s.label.split(" "), cut = (narrow || s.label.length > 20) && words.length > 1 ? Math.ceil(words.length / 2) : words.length;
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
    for (const o of [...ORDER].reverse()) {
      c.strokeStyle = COL[o]; c.globalAlpha = HOLLOW.has(o) ? 0.22 : 0.3;
      for (const t of pool) if (t.on && t.out === o) path(t);
    }
    for (const t of [S.pin, S.hover, S.user]) if (t && inType(t)) {
      c.globalAlpha = 1; c.lineWidth = 4; c.strokeStyle = COL.bg; path(t);
      c.lineWidth = 2; c.strokeStyle = "#fff"; path(t);
      c.font = MONO(10.5); c.textAlign = "left"; c.textBaseline = "middle";
      t.val.forEach((v, j) => {
        if (v == null) return;
        const y = pcY(t.nv[j]), label = (t.custom && !SET.includes(j) ? "~" : "") + fmt(j, v), w = c.measureText(label).width + 8;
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
    const top = h("div", "sel-h"); top.append(h("div", "eyebrow", filtered() ? "Your selection" : "All " + TYPES[S.type].label.toLowerCase() + TSUF));
    if (filtered()) { const b = h("button", "", "Clear filters"); b.type = "button"; b.id = "reset"; b.onclick = clearFilters; top.append(b); }
    box.append(top);
    const n = h("div", "n", String(on.length)); n.append(h("small", "", filtered() ? `of ${pool.length} ${NOUNS}` : NOUNS));
    box.append(n);
    const stack = h("div", "stack"), rows = h("div", "rows");
    for (const o of ORDER) {
      const c = on.filter((t) => t.out === o).length;
      if (c) { const i = h("i"); i.style.flex = `${c} 0 0`; i.style.background = COL[o]; i.title = `${OUT[o].label}: ${c}`; stack.append(i); }
      rows.append(icon(o), h("span", "", OUT[o].label), h("span", "v", String(c)), h("span", "p", on.length ? Math.round(100 * c / on.length) + "%" : ""));
    }
    box.append(stack, rows);
    const flames = J.dur == null ? [] : on.filter((t) => t.out !== "none" && t.val[J.dur] != null);
    if (flames.length) {
      const med = h("div", "med");
      med.append(document.createTextNode("Median flame "), h("b", "", secs(d3.median(flames, (t) => t.val[J.dur]))),
        document.createTextNode(" · longest "), h("b", "", secs(d3.max(flames, (t) => t.val[J.dur]))));
      box.append(med);
    }
    const out = TESTS.filter((t) => t.type === S.type && !t.inSpace).length;
    if (out) box.append(h("div", "med", DS.unplaced ? `${out} more ${out > 1 ? NOUNS : NOUN} ${DS.unplaced}` : `${out} more test${out > 1 ? "s have" : " has"} sensor data but no row in NASA's table, so no conditions to place ${out > 1 ? "them" : "it"} by.`));
  }

  // ---- panel: one test ----------------------------------------------------------------------------------------
  let clipToken = 0, clipTimer = null, playTimer = null, diagramOf = null;
  const TSUF = DS.typeSuffix ?? (DS.diagram === "duct" ? " flow" : "");
  // a dataset may restate a record in the terms its diagram draws from (graph/datasets.js: as)
  const forDiagram = (t) => (DS.as && t ? Object.assign(Object.create(t), DS.as(t)) : t);
  // what the diagram plays while no test is picked: an ordinary flame of each type that lit and went out by itself
  const EXAMPLE = Object.fromEntries(TYPE_KEYS.map((k) => [k, byId.get((DS.example || {})[k]) || TESTS.find((t) => t.type === k && t.inSpace && t.out === "se" && (J.dur == null || (t.dur > 25 && t.flow))) || TESTS.find((t) => t.type === k && t.inSpace)]));
  const Diagram = (window.WWDiagrams || {})[DS.diagram];
  function renderDetail() {
    const box = $("#detail"), t = S.pin || S.hover;
    clearTimeout(clipTimer); clearInterval(playTimer); clipToken++;
    if (!t && S.user) { const key = "user" + S.user.rev; if (key !== diagramOf) { diagramOf = key; if (Diagram) Diagram.show(forDiagram(S.user), false, false, false); } renderUser(box); return; }
    if (Diagram && (t || EXAMPLE[S.type])) { const shown = t || EXAMPLE[S.type]; const pinned = !!S.pin && shown === S.pin, play = pinned && S.clicked, key = shown.id + pinned + play; if (key !== diagramOf) { diagramOf = key; Diagram.show(forDiagram(shown), !t, play, pinned); } }
    box.replaceChildren();
    if (!t) {
      box.append(h("div", "eyebrow", "One " + NOUN));
      const p = h("p", "empty"); p.style.marginTop = "10px";
      p.append(document.createTextNode(`Point at a dot: the diagram above shows that ${NOUN}'s setup and its record appears here. `), h("b", "", "Click it"), document.createTextNode(` to pin it and replay it in the diagram` + (DS.clips ? ", and to load NASA's camera frames of that flame." : ".")));
      box.append(p);
      return;
    }
    const head = h("div", "d-h"), left = h("div");
    const when = t.date ? new Date(t.date + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : t.mission || DS.undated || "";
    left.append(h("h2", "", t.id), h("div", "when", [when, TYPES[t.type] ? (TYPE_KEYS.length > 1 ? TYPES[t.type].label.toLowerCase() + TSUF : "") : DS.diagram === "duct" ? "flow direction not recorded" : "not placed on the chart"].filter(Boolean).join(" · ")));
    head.append(left);
    if (S.pin === t) { const x = h("button", "", "Unpin"); x.type = "button"; x.onclick = () => pin(null); head.append(x); }
    box.append(head);
    if (OUT[t.out]) { const badge = h("div", "badge"); badge.append(icon(t.out), document.createTextNode(OUT[t.out].label)); box.append(badge);
      box.append(h("div", "sub", outcomeLine(t) + (t.outFrom === "table" ? " (from NASA's table; no sensor file)" : ""))); }
    else box.append(h("div", "sub", DS.noOut || "No outcome on record."));

    // camera frames: only for a pinned test, because fetching them makes the server read NASA's archive
    if (S.pin === t && DS.clips) {
      const clip = h("div", "clip"); box.append(clip);
      if (t.frames) loadClip(t, clip, clipToken);
      else { clip.classList.add("none"); clip.append(h("div", "wait", t.out === "none" && !t.dur ? "No flame was recorded, so there is nothing to show." : "NASA's archive has no camera frames for this test.")); }
    }

    if (t.cool && DS.coolText) { const c = h("div", "coolbox"), b = h("b"); b.append(icon("cool"), document.createTextNode(DS.coolLabel || "Cool flame seen")); c.append(b, document.createTextNode(DS.coolText(t))); box.append(c); }
    else if (t.cool) {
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
      for (const [k, v, note] of pairs) { if (v == null || v === "—") continue; const dd = h("dd", String(v).length > 22 ? "long" : "", v); if (note) dd.append(h("small", "", " " + note)); dl.append(h("dt", "", k), dd); }
      if (dl.childElementCount) box.append(h("h3", "k", title), dl);
    };
    const burner = DS.diagram === "burner", psi = t.p != null ? `${(t.p * 14.5038).toFixed(1)} psi` : null;
    if (DS.detail) {   // the newer datasets list their own extra fields; every dimension of the chart is listed first
      const X = DS.detail(t), dimRow = (j) => [spec(j, t.type).label, withUnit(j, t.val[j]), DIMS[j].note ? "computed" : ""];
      kv(DS.inTitle || "Set before ignition", [[DS.fuelLabel || "Fuel", t.fuel], ...IN.map(dimRow), ...(X.set || [])]);
      kv(DS.outTitle || "Measured", [...DIMS.map((d, j) => (d.role === "out" ? dimRow(j) : null)).filter(Boolean), ...(X.out || [])]);
      for (const [txt, who] of X.quotes || []) if (txt) { const q = h("div", "quote", txt); q.append(h("span", "", who)); box.append(q); }
      return;
    }
    kv("Set before ignition", [
      [burner ? (t.type === "N" ? "Fuel from the burner" : "Fuel in the chamber") : "Sample", t.fuel],
      ...IN.map((j) => [spec(j, t.type).label, withUnit(j, t.val[j]), DIMS[j].key === "p" ? psi : DIMS[j].note ? "computed" : DIMS[j].key === "size" ? t.sizeIs : t.rampFilled && (DIMS[j].key === "m" || DIMS[j].key === "xb") ? "measured at flame start" : ""]),
      ["Air speeds visited", t.airSeq && t.airSeq.length > 1 ? t.airSeq.join(", ") + " cm/s" : null],
      ["Sample width", t.width != null ? t.width + " cm" : null],
    ]);
    kv("Measured", [
      ["Flame duration", t.dur != null ? secs(t.dur) : null, "sensors"],
      ["Burn time", t.burnTable != null ? secs(t.burnTable) : null, "NASA table"],
      ["Peak burner temperature", t.tPeak != null ? `${Math.round(t.tPeak)} °C` : null],
      ["Burner temperature at flame-out", t.tOut != null ? `${Math.round(t.tOut)} °C` : null],
      [(t.type === "N" ? "Chamber O₂" : "Chamber fuel") + " after", t.xaAfter != null ? (t.xaAfter * 100).toFixed(1) + "%" : null],
      ["Flow just before flame-out", t.mOut != null ? t.mOut.toFixed(2) + " mg/s" : null],
      ["Flame color", t.color && t.color !== "limit" ? t.color : null],
      ["How it ended", t.endMode], ["Blow-off attempt", t.blowoff],
      ["Oxygen after", t.o2After != null ? t.o2After.toFixed(1) + "%" : null, t.dO2 != null ? `used ${t.dO2.toFixed(2)} pts` : ""],
      ["CO₂ produced", t.dCO2 != null ? t.dCO2.toFixed(2) + " % pts" : null], ["CO change", t.dCO != null ? Math.round(t.dCO) + " ppm" : null],
      ["Spread rate", t.spread && t.spread.length ? t.spread.join(", ") + " mm/s" : null, "report"], ["Burn time", t.burnMin != null ? t.burnMin + " min" : null, "report"],
    ]);
    for (const [txt, who] of [[t.comment, burner ? "Operator comment, NASA table" : "Crew observations, Summary Report Appendix A"], [t.note, "Table and sensors disagree"], [t.rawNote, "About the raw files"]])
      if (txt) { const q = h("div", "quote", txt); q.append(h("span", "", who)); box.append(q); }
  }

  function loadClip(t, box, token) {
    const wait = (title, text, spin) => { const w = h("div", "wait"), i = h("div"); if (spin) i.append(h("div", "spin")); i.append(h("b", "", title), document.createTextNode(text)); w.append(i); box.replaceChildren(w); };
    wait("Loading camera frames", "", true);
    let tries = 0;
    const poll = async () => {
      let d = null;
      try { const r = await fetch(`/api/clips?investigation=${DS.id}&tests=${encodeURIComponent(t.id)}`); d = r.ok ? await r.json() : null; } catch { d = null; }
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
  const K = 8;
  function setUser(on) {
    if (on) { const s = DS.start[S.type]; S.user = { custom: true, id: "Your point", type: S.type, inSpace: true, on: true, base: s.base, out: "none", r: 7, rev: 0,
      val: DIMS.map((d) => s[d.key] ?? null), nv: new Array(D).fill(0), near: [] }; if (S.pin) pin(null); }
    else S.user = null;
    $("#addpoint").setAttribute("aria-pressed", String(!!S.user));
    $("#addpoint .lbl").textContent = S.user ? "Remove your point" : "Try your own point";
    buildUserBox(); if (S.user) updateUser(); else { S.dirty = true; drawPC(); renderDetail(); }
  }
  function updateUser() {
    const U = S.user, sc = SCALES[U.type];
    for (const j of SET) { const [lo, hi] = spec(j, U.type).domain; U.val[j] = clamp(U.val[j], lo, hi); U.nv[j] = sc[j](U.val[j]); }
    for (const j of SET) U[DIMS[j].key] = U.val[j] / (DIMS[j].k || 1);   // the same fields a test record has, for the diagram
    const all = TESTS.filter((t) => t.type === U.type && t.inSpace), same = all.filter((t) => t.base === U.base);
    U.sameFuel = same.length >= K;
    const dist = (t) => Math.sqrt(d3.sum(SET, (j) => (t.nv[j] - U.nv[j]) ** 2));
    U.near = (U.sameFuel ? same : all).map((t) => [dist(t), t]).sort((a, b) => a[0] - b[0]).slice(0, K).map(([d, t]) => { t.du = d; return t; });
    for (let j = 0; j < D; j++) {   // the axes the reader does not set: weighted by closeness, from the same neighbours
      if (SET.includes(j)) continue;
      const have = U.near.filter((t) => t.val[j] != null), w = (t) => 1 / (t.du * t.du + 0.002);
      U.val[j] = have.length ? d3.sum(have, (t) => w(t) * t.val[j]) / d3.sum(have, w) : null;
      U.nv[j] = U.val[j] == null ? 0 : sc[j](U.val[j]);
    }
    U.pred = predict(U.type, U.val, U.base);
    const tally = ORDER.map((o) => [o, U.near.filter((t) => t.out === o).length]).filter(([, c]) => c).sort((a, b) => b[1] - a[1]);
    U.story = (U.pred ? `The model's call: ${OUT[likeliest(U.pred)].label.toLowerCase()} (${Math.round(100 * U.pred[likeliest(U.pred)])}%). ` : "") + `Of the ${K} nearest ${NOUNS}: ` + tally.map(([o, c]) => `${c} ${OUT[o].label.toLowerCase()}`).join(", ") + ".";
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
    const U = S.user;
    const fuel = h("label"), sel = h("select"); fuel.style.flex = "0 0 auto"; fuel.style.minWidth = "0";
    for (const f of FUELS) { const o = h("option", "", cap(f)); o.value = f; sel.append(o); }
    sel.value = U.base; sel.onchange = () => { U.base = sel.value; updateUser(); };
    fuel.append(document.createTextNode(DS.groupLabel || ""), sel); if (FUELS.length) box.append(fuel);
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
    else { const badge = h("div", "badge"); badge.append(icon(counts[0][0]), document.createTextNode(`${counts[0][1]} of the ${K} nearest ${NOUNS}: ${OUT[counts[0][0]].label.toLowerCase()}`)); box.append(badge); }
    box.append(h("h3", "k", DS.nearTitle || "What the nearest tests did"));
    box.append(h("div", "sub", counts.map(([o, c]) => `${c} ${OUT[o].label.toLowerCase()}`).join(" · ")));
    if (far > 0.3) box.append(h("div", "warn", `No test was run close to this setting (the nearest differs by about ${Math.round(far * 50)}% of an axis). The prediction is least reliable here.`));
    if (!U.sameFuel && FUELS.length) box.append(h("div", "warn", `Too few ${NOUNS} with ${(DS.groupLabel || "group").toLowerCase()} "${U.base}" here; the nearest ${NOUNS} of any kind are used.`));
    box.append(h("h3", "k", `The ${K} nearest ${NOUNS}` + (U.sameFuel && FUELS.length ? ` · ${U.base}` : "")));
    const list = h("div", "near");
    for (const t of near) {
      const b = h("button", "", t.id); b.type = "button"; b.onclick = () => pin(t);
      list.append(icon(t.out), b, h("span", "m", SET.slice(0, 3).map((j) => withUnit(j, t.val[j])).join(" · ")), h("span", "d", outcomeShort(t)));
    }
    box.append(list);
    const dl = h("dl", "kv");
    for (const j of SET) dl.append(h("dt", "", spec(j, U.type).label), h("dd", "", withUnit(j, U.val[j])));
    box.append(h("h3", "k", "Your setting"), dl);
    const dl2 = h("dl", "kv");
    for (let j = 0; j < D; j++) if (!SET.includes(j) && U.val[j] != null) dl2.append(h("dt", "", spec(j, U.type).label), h("dd", "", "~" + withUnit(j, U.val[j])));
    box.append(h("h3", "k", "Averaged from those tests, not measured"), dl2);
  }
  const outcomeShort = (t) => (DS.line ? OUT[t.out].short.toLowerCase() : t.out === "none" ? "no flame" : J.dur == null ? OUT[t.out].short.toLowerCase() : secs(t.val[J.dur]));

  // ---- table view (the same tests as text) ---------------------------------------------------------------------
  const tableBox = $("#tablebox");
  function renderTable() {
    const pool = TESTS.filter((t) => t.type === S.type), on = pool.filter((t) => t.on || !t.inSpace);
    $("#table-sum").textContent = `Table view · ${on.length} ${on.length === 1 ? NOUN : NOUNS}`;
    if (!tableBox.open) return;
    const table = $("#table"); table.replaceChildren();
    const head = h("tr");
    const OUTD = DIMS.map((d, j) => (d.role === "out" ? j : -1)).filter((j) => j >= 0);
    for (const [label, cls] of [[cap(NOUN), ""], [DS.fuelLabel || DS.groupLabel || "Fuel", "l"], ...IN.map((j) => [spec(j, S.type).label + (DIMS[j].unit ? `, ${DIMS[j].unit}` : ""), ""]), [DS.outLabel || "Outcome", "l"], ...OUTD.map((j) => [spec(j, S.type).label + (DIMS[j].unit ? `, ${DIMS[j].unit}` : ""), ""])]) head.append(h("th", cls, label));
    const thead = h("thead"); thead.append(head);
    const body = h("tbody");
    for (const t of on) {
      const tr = h("tr"); tr.dataset.id = t.id;
      tr.append(h("td", "", t.id), h("td", "l", t.fuel || "—"));
      for (const j of IN) tr.append(h("td", "", fmt(j, t.val[j])));
      tr.append(h("td", "l", (OUT[t.out] ? OUT[t.out].short : "not recorded") + (t.cool ? " · cool flame" : "")));
      for (const j of OUTD) tr.append(h("td", "", fmt(j, t.val[j])));
      tr.onclick = () => { pin(S.pin === t ? null : t); if (t.inSpace) cv.scrollIntoView({ behavior: "smooth", block: "center" }); };
      body.append(tr);
    }
    table.append(thead, body); markRow();
  }
  function markRow() { for (const tr of document.querySelectorAll("#table tbody tr")) tr.classList.toggle("on", !!S.pin && tr.dataset.id === S.pin.id); }
  tableBox.addEventListener("toggle", renderTable);

  // ---- size key -----------------------------------------------------------------------------------------------
  (function sizeKey() {
    const key = DS.sizeKey || ["Dot size: flame lasted", [5, 60, 300], "s"];
    const box = $("#sizekey"); box.append(document.createTextNode(key[0]));
    if (J[DS.size] == null) { box.hidden = true; return; }
    for (const s of key[1]) { const w = h("span"), i = h("i"), r = radius(s); i.style.width = i.style.height = r * 2 + "px"; w.append(i, document.createTextNode(`${s} ${key[2]}`)); box.append(w); }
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
  if (Q.get("pane")) document.body.classList.add("pane");   // inside the Mir page's Dashboard / Lab tabs: no site header
  const asked = DS.diagram === "burner" && J.xa != null && qn("xa") != null && qn("p") != null ? { type: Q.get("type") === "I" ? "I" : "N", fuel: FUELS.includes(Q.get("fuel")) ? Q.get("fuel") : FUELS[0] } : null;
  if (asked) { S.type = asked.type; S.pin = null; }
  resize(); buildPC(); syncControls(); refilter(); renderDetail();
  new ResizeObserver(() => { resize(); buildPC(); }).observe($("#stage"));
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { S.dirty = true; buildPC(); });
  if (asked) { setUser(true); const U = S.user; U.base = asked.fuel; U.val[0] = qn("xa"); U.val[1] = qn("p"); if (qn("xb") != null) U.val[2] = qn("xb"); if (qn("m") != null) U.val[3] = qn("m"); buildUserBox(); updateUser(); }
  // ---- Help: the page carries almost no explanatory text; the round "?" button lays the explanations over each part ----
  const helpBtn = document.createElement("button");
  helpBtn.id = "help"; helpBtn.type = "button"; helpBtn.textContent = "?"; helpBtn.title = "What is on this page?"; helpBtn.setAttribute("aria-expanded", "false");
  const helpTip = h("button", "help-tip", "What's on this page? Click ? for a guide");
  helpTip.type = "button"; helpTip.onclick = () => openHelp();
  document.body.append(helpTip, helpBtn);
  let helpLayer = null;
  const shown = (el) => el && !el.hidden && el.getClientRects().length > 0;
  // [target, title, text, where the note sits on its target]
  function helpItems() {
    return [
      [$(".controls"), "Pick & filter", "Choose an experiment. Click a chip or color to hide those tests.", "right"],
      [$(".views"), "Change the view", "Each tab swaps the two axes." + (shown($("#predict")) ? " Shading = the model's guess." : ""), "right"],
      [$("#stage"), "The chart", "One dot = one test flown in orbit. Color = what the flame did. Drag to rotate.", "center"],
      [$("#diagram"), "The replay", "The selected test, drawn from its data. Click it to pause.", "center"],
      [$("#detail"), "Test details", "Every recorded value of the pinned test.", "center"],
      [$("#sel"), "Summary", "How the tests on the chart ended.", "center"],
      [$("#pc"), "All measurements", "Drag along any axis to keep only that range.", "center"],
      [$("#tablebox"), "Table & sources", "The same data as a table, with where it came from.", "below"],
    ].filter(([el]) => shown(el));
  }
  function closeHelp() { if (helpLayer) { helpLayer.remove(); helpLayer = null; } helpBtn.textContent = "?"; helpBtn.classList.remove("on"); helpTip.hidden = false; helpBtn.setAttribute("aria-expanded", "false"); }
  function openHelp() {
    closeHelp();
    const page = $(".page").getBoundingClientRect(), sx = scrollX, sy = scrollY;
    helpLayer = h("div", ""); helpLayer.id = "helplayer"; helpLayer.style.width = (page.right + sx + 8) + "px";
    document.body.append(helpLayer);
    let bottom = document.documentElement.scrollHeight;
    const pairs = [];
    helpItems().forEach(([el, title, text, where], i) => {
      const r = el.getBoundingClientRect(), R = { x: r.left + sx, y: r.top + sy, w: r.width, h: r.height };
      const ring = h("div", "help-ring"); Object.assign(ring.style, { left: R.x - 5 + "px", top: R.y - 5 + "px", width: R.w + 10 + "px", height: R.h + 10 + "px" });
      const card = h("div", "help-card"); card.innerHTML = "<b><i></i></b><p></p>"; card.querySelector("i").textContent = i + 1; card.querySelector("b").append(title); card.querySelector("p").textContent = text;
      card.style.maxWidth = (where === "below" ? 420 : Math.max(220, Math.min(300, R.w - 28))) + "px";
      helpLayer.append(ring, card);
      const w = card.offsetWidth, hh = card.offsetHeight;
      const x = where === "right" ? R.x + R.w - w - 6 : where === "below" ? R.x : el.id === "stage" ? R.x + 70 : R.x + (R.w - w) / 2;
      const y = where === "right" ? R.y + Math.max(2, (R.h - hh) / 2) : where === "below" ? R.y + R.h + 12 : el.id === "stage" ? R.y + 40 : R.y + Math.max(10, Math.min(R.h * .3, (R.h - hh) / 2));
      card.style.left = Math.max(8, x) + "px"; card.style.top = y + "px"; bottom = Math.max(bottom, y + hh + 24);
      const badge = h("span", "help-n", String(i + 1)); ring.append(badge);
      pairs.push({ ring, card, R });
    });
    helpLayer.style.height = bottom + "px";
    // a curved arrow from each card's number to the matching number on the corner of the part it explains
    const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
    svg.setAttribute("class", "help-wires"); svg.setAttribute("width", helpLayer.offsetWidth); svg.setAttribute("height", bottom);
    svg.innerHTML = `<defs><marker id="help-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#ff9a4d"/></marker></defs>`;
    helpLayer.prepend(svg);
    const L = helpLayer.getBoundingClientRect();
    for (const p of pairs) {
      const a = p.card.querySelector("i").getBoundingClientRect(), b = p.ring.querySelector(".help-n").getBoundingClientRect();
      const s0 = { x: a.left + a.width / 2 - L.left, y: a.top + a.height / 2 - L.top }, e0 = { x: b.left + b.width / 2 - L.left, y: b.top + b.height / 2 - L.top };
      const c = { x: e0.x + Math.sign(s0.x - e0.x) * Math.min(70, Math.abs(s0.x - e0.x) * .5), y: s0.y }, d = Math.hypot(e0.x - c.x, e0.y - c.y) || 1, ds = Math.hypot(c.x - s0.x, c.y - s0.y) || 1;
      const e = { x: e0.x - (e0.x - c.x) / d * 14, y: e0.y - (e0.y - c.y) / d * 14 }, st = { x: s0.x + (c.x - s0.x) / ds * 12, y: s0.y + (c.y - s0.y) / ds * 12 };
      const path = document.createElementNS(NS, "path");
      path.setAttribute("d", Math.hypot(e0.x - s0.x, e0.y - s0.y) < 40 ? "" : `M${st.x},${st.y} Q${c.x},${c.y} ${e.x},${e.y}`);
      path.setAttribute("marker-end", "url(#help-arrow)"); svg.append(path); p.path = path;
      const on = (v) => { helpLayer.classList.toggle("focus", v); for (const el of [p.ring, p.card, path]) el.classList.toggle("hot", v); };
      p.card.onmouseenter = () => on(true); p.card.onmouseleave = () => on(false);
    }
    // "Click it!": a ring on one real dot, away from the notes; clicking the callout pins that test and replays it
    const st = $("#stage"), cvR = cv.getBoundingClientRect(), cards = [...helpLayer.querySelectorAll(".help-card")].map((c) => c.getBoundingClientRect());
    const free = (x, y) => !cards.some((c) => x > c.left - 30 && x < c.right + 30 && y > c.top - 30 && y < c.bottom + 30);
    const cands = TESTS.filter((t) => t.sw > 0 && t.on && inType(t) && t.sx > 60 && t.sy > 60 && t.sx < cvR.width - 260 && t.sy < cvR.height - 70 && free(cvR.left + t.sx, cvR.top + t.sy));
    const pick = cands.sort((a, b) => (b.r || 0) - (a.r || 0) || (b.dur || 0) - (a.dur || 0))[0];
    if (pick && shown(st)) {
      const x = cvR.left + scrollX + pick.sx, y = cvR.top + scrollY + pick.sy;
      const ring = h("div", "help-dot"); Object.assign(ring.style, { left: x + "px", top: y + "px" });
      const go = h("button", "help-go"); go.type = "button"; go.innerHTML = "<b>Click it!</b><span>Click any dot to watch its flame replay</span>";
      Object.assign(go.style, { left: x + 26 + "px", top: y - 22 + "px" });
      go.onclick = (e) => { e.stopPropagation(); closeHelp(); pin(pick); };
      helpLayer.append(ring, go);
    }
    helpLayer.onclick = closeHelp;
    helpBtn.textContent = "×"; helpBtn.classList.add("on"); helpTip.hidden = true; helpBtn.setAttribute("aria-expanded", "true");
  }
  helpBtn.onclick = () => (helpLayer ? closeHelp() : openHelp());
  addEventListener("keydown", (e) => { if (e.key === "Escape") closeHelp(); });
  addEventListener("resize", () => { if (helpLayer) openHelp(); });

  window.WWGraph = { S, TESTS, setView, setTour, setType, pin, byId, setUser };
  requestAnimationFrame(frame);
})();
