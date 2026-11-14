// Willowisp /graph: moving schematics for the investigations that are not a spherical burner or a solid in a duct.
//   droplet   a fuel droplet in still gas (FLEX, FLEX-2, CFI droplets, the droplet simulations)
//   jet       a gas flame on a nozzle or a flat disc, with or without co-flowing air or a charged mesh (BRE, CLD Flame, E-FIELD, SLICE, SPICE)
//   smoke     a heated sample giving off smoke into a slow air stream (SAME, SAME-R)
//   counter   two opposed nozzles with a flat flame between them (the counterflow cool flames)
// What each picture is drawn from is decided per dataset in graph/datasets.js (`as`), which hands this file a small
// description `t.dg`: the two captions, one sentence, a colour key and a few numbers scaled 0..1. Flame size, colour
// and timing are illustrative everywhere; the replay is a few seconds whatever the test lasted.
// Same interface as diagram.js: show(test, isExample, play, pinned); still until a dot is clicked; click to pause.
(function () {
  "use strict";
  const REG = (window.WWDiagrams = window.WWDiagrams || {});
  const root = document.getElementById("diagram");
  if (!root) { for (const k of ["droplet", "jet", "smoke", "counter"]) REG[k] = { show() {} }; return; }
  const cv = root.querySelector("canvas"), ctx = cv.getContext("2d");
  const $ = (s) => root.querySelector(s);
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const C = { fuel: "#f0c05a", o2: "#9fd8ff", n2: "#596070", he: "#b79ad6", co2: "#8a7a5c", smoke: "#c9ccd6", ink: css("--ink"), ink2: css("--ink-2"), muted: css("--muted"), faint: css("--faint"), line: css("--line-2"), bg: css("--bg") };
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, t) => a + (b - a) * t;
  const ramp = (a, b, v) => clamp((v - a) / (b - a), 0, 1);
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const LOOP = 7.5, REST = 1.3;
  const rnd = Math.random;

  let W = 0, H = 0, dpr = 1, T = null, clock = 0, last = 0, settle = 0, paused = false, visible = true, parts = [];
  function resize() { const r = cv.getBoundingClientRect(); dpr = Math.min(2, window.devicePixelRatio || 1); W = r.width; H = r.height; cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }

  function show(kind, t, example, play, pinned) {
    if (!t || !t.dg) return;
    const g = t.dg;
    if (!T || T.kind !== kind) parts = [];
    T = { kind, t, g, example: !!example, play: !!play && !reduced, pinned: !!pinned };
    clock = 0; settle = T.play ? 0 : 90; paused = false;
    root.classList.toggle("playing", T.play || T.pinned);
    const word = g.word || "test";
    $(".dg-id").textContent = t.custom ? "Your point (not a test)" : T.example ? `Example: ${word} ${t.id}` : `${word[0].toUpperCase() + word.slice(1)} ${t.id}`;
    for (const [sel, lab] of [[".dg-chamber", g.a], [".dg-burner", g.b]]) { $(sel + " i").textContent = lab[0]; $(sel + " b").textContent = lab[1] || "not recorded"; $(sel + " span").textContent = lab[2] || ""; }
    $(".dg-story").textContent = t.custom ? `${g.lead || ""} This is your own setting; nothing was run exactly here. ${t.story || ""}`.trim() : g.story;
    const key = $(".dg-key"); key.replaceChildren();
    for (const [c, name] of g.key || []) { const s = document.createElement("span"), i = document.createElement("i"); i.style.background = C[c] || c; s.append(i, name); key.append(s); }
  }

  function frame(ms) {
    requestAnimationFrame(frame);
    if (!T) { last = ms; return; }
    if (T.play) { if (!paused && visible) render(Math.min(0.05, (ms - last) / 1000 || 0)); last = ms; return; }
    last = ms;
    if (settle > 0) while (settle-- > 0) render(0.05, true);
  }

  // soft glow: an ellipse with a radial falloff, added to what is already drawn
  function glow(x, y, rx, ry, stops) {
    ctx.save(); ctx.translate(x, y); ctx.scale(rx / ry, 1);
    const g = ctx.createRadialGradient(0, 0, 0, 0, 0, ry);
    for (const [at, col] of stops) g.addColorStop(at, col);
    ctx.globalAlpha = 1; ctx.globalCompositeOperation = "lighter"; ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, ry, 0, 6.2832); ctx.fill();
    ctx.restore(); ctx.globalCompositeOperation = "source-over";
  }
  const dot = (x, y, r, col, a) => { ctx.globalAlpha = a; ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, r, 0, 6.2832); ctx.fill(); };

  const DRAW = {
    // ---- a droplet in still gas ---------------------------------------------------------------------------------
    droplet(g, u, still, dt) {
      const cx = W / 2, cy = H * 0.5, r0 = clamp(g.d0 || 3.5, 0.8, 7) * 3.4, dil = C[g.dil] || C.n2;
      const want = Math.round(60 * clamp(g.p || 1, 0.4, 3.2));
      while (parts.length < want) parts.push({ x: rnd() * W, y: lerp(H * 0.2, H * 0.8, rnd()), u: rnd() * 100, a: rnd() * 6.28 });
      parts.length = want;
      for (const d of parts) {   // still gas: molecules only jitter
        d.a += (rnd() - 0.5) * 2 * dt * 4; d.x += Math.cos(d.a) * 7 * dt; d.y += Math.sin(d.a) * 7 * dt;
        if (d.x < 6 || d.x > W - 6) d.a = Math.PI - d.a; if (d.y < H * 0.18 || d.y > H * 0.82) d.a = -d.a;
        if (Math.hypot(d.x - cx, d.y - cy) < r0 + 6) continue;
        const o2 = d.u < (g.o2 ?? 21); dot(d.x, d.y, o2 ? 2 : 1.6, o2 ? C.o2 : dil, o2 ? 0.9 : 0.5);
      }
      const tEnd = !g.hot ? 0.12 : g.cool ? 0.86 : 0.52, hotEnd = g.cool ? 0.5 : tEnd;
      const keepD = g.end === "burnout" ? 0.06 : g.end === "ext" ? clamp(g.keep ?? 0.5, 0.1, 0.95) : g.end === "burst" ? 0.7 : 1;
      const k = still || !g.hot ? 0 : ramp(0.12, tEnd, u), d = Math.sqrt(lerp(1, keepD * keepD, k)), r = r0 * d;   // d² falls in a straight line: the d-squared law
      const burst = g.end === "burst" && u > tEnd, gone = (g.end === "burnout" && u > tEnd) || burst;
      if (g.fiber) { ctx.globalAlpha = 0.55; ctx.strokeStyle = C.faint; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(cx - 90, cy); ctx.lineTo(cx + 90, cy); ctx.stroke(); }
      if (!still && u < 0.12) for (const s of [-1, 1]) { ctx.globalAlpha = 1; ctx.strokeStyle = "#ffb070"; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(cx + s * (r0 + 5), cy - 7); ctx.lineTo(cx + s * (r0 + 5), cy + 7); ctx.stroke(); glow(cx + s * (r0 + 5), cy, 12, 12, [[0, "rgba(255,170,90,.6)"], [1, "rgba(255,150,60,0)"]]); }
      const hot = !still && g.hot && u >= 0.12 && u < hotEnd, coolOn = !still && g.cool && u >= hotEnd && u < tEnd;
      if (hot) { const R = r0 * 3.1 * (0.85 + 0.25 * d), f = 0.9 + 0.08 * Math.sin(clock * 9) - 0.5 * ramp(hotEnd - 0.06, hotEnd, u);
        glow(cx, cy, R * 1.25, R * 1.25, [[0, "rgba(255,200,120,0)"], [0.55, `rgba(120,160,255,${0.1 * f})`], [0.78, `rgba(${g.sooty ? "255,190,110" : "130,170,255"},${0.75 * f})`], [1, "rgba(80,120,255,0)"]]); }
      if (coolOn) { const R = r0 * 2.0 * (0.8 + 0.3 * d), f = 0.8 + 0.1 * Math.sin(clock * 5) - 0.6 * ramp(tEnd - 0.05, tEnd, u);
        glow(cx, cy, R * 1.25, R * 1.25, [[0, "rgba(150,120,255,0)"], [0.6, `rgba(150,120,255,${0.08 * f})`], [0.8, `rgba(170,140,255,${0.45 * f})`], [1, "rgba(120,100,255,0)"]]); }
      if (burst) { const e = ramp(tEnd, tEnd + 0.12, u); for (let i = 0; i < 9; i++) { const a = i * 0.7 + 0.3; dot(cx + Math.cos(a) * (r + e * 70), cy + Math.sin(a) * (r + e * 70), 2.2 * (1 - e) + 0.6, C.fuel, 1 - e); } }
      if (!gone) { dot(cx, cy, r + 1.4, C.bg, 1); dot(cx, cy, r, C.fuel, 0.95); dot(cx - r * 0.3, cy - r * 0.3, r * 0.28, "#fff", 0.35); }
      return still ? null : u < 0.12 ? "Igniters on" : hot ? "Hot flame around the droplet" : coolOn ? "Cool flame: far dimmer than drawn" : !g.hot ? (g.end === "unknown" ? "Ignition unclear" : "No flame held")
        : g.end === "burnout" ? "The droplet burned out" : g.end === "burst" ? "The droplet broke up" : g.end === "ext" ? "Flame out, fuel left over" : "The record ends here";
    },

    // ---- a gas flame on a nozzle or a flat disc -------------------------------------------------------------------
    jet(g, u, still, dt) {
      const cx = W / 2, base = H * 0.72, w = 5 + clamp(g.wide ?? 0.1, 0, 1) * 70, top = H * 0.22;
      // co-flowing air: a column of dots rising past the nozzle
      const want = g.vc > 0 ? 70 : 34;
      while (parts.length < want) parts.push({ x: lerp(W * 0.14, W * 0.86, rnd()), y: lerp(top, base + 26, rnd()), u: rnd() * 100, j: rnd() });
      parts.length = want;
      const o2 = g.o2 ?? 21, vy = g.vc > 0 ? 16 + 130 * g.vc : 0;
      for (const d of parts) {
        d.y -= vy * (0.8 + 0.4 * d.j) * dt; if (d.y < top) { d.y = base + 26; d.x = lerp(W * 0.14, W * 0.86, rnd()); }
        if (Math.abs(d.x - cx) < w / 2 + 5 && d.y > base - 4) continue;
        const ox = d.u < o2; dot(d.x, d.y, ox ? 2 : 1.6, ox ? C.o2 : C.n2, ox ? 0.85 : 0.45);
      }
      // the burner: a tube, or for a wide one a flat porous disc on a stem
      ctx.globalAlpha = 1; ctx.fillStyle = "#c9ccd6";
      if (w > 30) { ctx.beginPath(); ctx.roundRect(cx - w / 2, base, w, 7, 2); ctx.fill(); ctx.fillRect(cx - 4, base + 7, 8, 26); }
      else { ctx.fillRect(cx - w / 2 - 2, base, 2, 34); ctx.fillRect(cx + w / 2, base, 2, 34); }
      if (g.mesh) { ctx.strokeStyle = C.ink2; ctx.lineWidth = 1.5; ctx.setLineDash([3, 4]); ctx.beginPath(); ctx.moveTo(cx - 80, top + 16); ctx.lineTo(cx + 80, top + 16); ctx.stroke(); ctx.setLineDash([]);
        ctx.font = '11.5px "JetBrains Mono", ui-monospace, monospace'; ctx.fillStyle = C.ink2; ctx.textAlign = "left"; ctx.textBaseline = "middle"; ctx.fillText(g.mesh, cx + 86, top + 16); }
      const end = g.end, lit = end !== "none", stop = end === "se" || end === "blown" ? 0.6 : 0.9, on = !still && lit && u >= 0.12 && u < stop;
      const fade = on ? Math.min(1, ramp(0.12, 0.18, u), 1 - ramp(stop - 0.07, stop, u) * 0.999) : 0;
      // fuel leaving the burner (shown while gas flows)
      if (!still && u < (end === "ft" || end === "steady" ? 0.92 : 0.8)) for (let i = 0; i < 7; i++) { const ph = (clock * (0.5 + 1.6 * (g.vf ?? 0.3)) + i / 7) % 1; dot(cx + (i % 3 - 1) * w * 0.28, base - ph * 26, 1.8, C.fuel, 0.9 * (1 - ph)); }
      if (fade > 0.01) {
        const h = (26 + 120 * clamp(g.len ?? 0.4, 0, 1)) * (g.dome ? 0.55 : 1), fw = g.dome ? w * 0.62 + 8 : w * 0.5 + 9 + h * 0.07, lift = end === "blown" ? ramp(stop - 0.25, stop, u) * 40 : g.lifted ? 14 : 0;
        const fl = 0.9 + 0.06 * Math.sin(clock * 10), y = base - h * 0.5 - 2 - lift;
        glow(cx, y, fw * 1.5, h * 0.62, [[0, `rgba(170,200,255,${0.2 * fade})`], [0.55, `rgba(90,150,255,${0.5 * fade * fl})`], [1, "rgba(60,120,255,0)"]]);
        if (g.soot) glow(cx, y - h * 0.16, fw * 0.95, h * 0.42, [[0, `rgba(255,205,120,${0.85 * fade * fl})`], [0.6, `rgba(255,150,60,${0.4 * fade})`], [1, "rgba(255,120,40,0)"]]);
      }
      if (!still && !lit && u > 0.12 && u < 0.24) glow(cx, base - 12, 16, 14, [[0, "rgba(160,190,255,.7)"], [1, "rgba(80,120,255,0)"]]);
      return still ? null : u < 0.12 ? "Igniter on" : on ? (g.onText || "Flame burning") : !lit ? (u < 0.24 ? "A brief flame" : "No flame held") : end === "blown" ? "Blown off" : end === "se" ? "Went out with the gas still flowing" : "Gas flow cut";
    },

    // ---- a heated sample giving off smoke ------------------------------------------------------------------------
    smoke(g, u, still, dt) {
      const sx = W * 0.3, cy = H * 0.5, t0 = H * 0.3, b0 = H * 0.7, v = g.v ?? 0.5, heat = still ? 0 : Math.min(ramp(0.06, 0.2, u), 1 - ramp(0.7, 0.8, u));
      ctx.strokeStyle = C.line; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(14, t0); ctx.lineTo(W - 14, t0); ctx.moveTo(14, b0); ctx.lineTo(W - 14, b0); ctx.stroke();
      ctx.fillStyle = C.muted; ctx.font = "11.5px Inter, system-ui, sans-serif"; ctx.textBaseline = "middle"; ctx.textAlign = "right"; ctx.fillText(g.aged ? "→  aging chamber, then detectors" : "→  to the detectors", W - 18, t0 - 12);
      // air (grey dots) moves at the inlet speed; smoke (pale dots, sized by the measured particle diameter) leaves the sample
      if (!parts.air) { parts.length = 0; parts.air = []; for (let i = 0; i < 46; i++) parts.air.push({ x: lerp(14, W - 14, rnd()), y: lerp(t0 + 6, b0 - 6, rnd()), j: rnd() }); }
      for (const d of parts.air) { d.x += (4 + 90 * v) * (0.8 + 0.4 * d.j) * dt * (v > 0 ? 1 : 0); if (d.x > W - 14) d.x = 14; dot(d.x, d.y, 1.6, C.n2, 0.5); }
      const rate = heat > 0.5 ? 0.35 + 2.2 * (g.count ?? 0.5) : 0;
      if (rnd() < rate * dt * 14 && parts.length < 160) parts.push({ x: sx + 8, y: cy + (rnd() - 0.5) * 10, vy: (rnd() - 0.5) * 16, a: 1, r: 1.2 + 4.2 * (g.size ?? 0.4) * (0.7 + 0.6 * rnd()) });
      for (const d of parts) { d.x += (v > 0 ? 6 + 90 * v : 5) * dt; d.y = clamp(d.y + d.vy * dt, t0 + 5, b0 - 5); d.a -= dt * (v > 0 ? 0.12 : 0.3); dot(d.x, d.y, d.r, C.smoke, clamp(d.a, 0, 1) * 0.55); }
      for (let i = parts.length - 1; i >= 0; i--) if (parts[i].a <= 0 || parts[i].x > W - 14) parts.splice(i, 1);
      // the sample with its heating wire
      ctx.globalAlpha = 1; ctx.fillStyle = g.tint || "#c9ccd6"; ctx.beginPath(); ctx.roundRect(sx - 16, cy - 9, 24, 18, 3); ctx.fill();
      ctx.strokeStyle = heat > 0.05 ? `rgb(255,${Math.round(lerp(190, 110, heat * (g.heat ?? 0.5)))},${Math.round(lerp(150, 50, heat))})` : C.faint; ctx.lineWidth = 1.6; ctx.beginPath();
      for (let i = 0; i <= 8; i++) ctx.lineTo(sx - 15 + i * 2.75, cy + (i % 2 ? -11 : 11)); ctx.stroke();
      if (heat > 0.05) glow(sx - 4, cy, 34, 26, [[0, `rgba(255,140,70,${0.5 * heat * (0.4 + 0.6 * (g.heat ?? 0.5))})`], [1, "rgba(255,120,40,0)"]]);
      return still ? null : u < 0.06 ? "Heater off" : heat > 0.5 ? "Heated: it smokes without flaming" : u < 0.2 ? "Warming up" : "Heater off: the smoke drifts on";
    },

    // ---- two opposed nozzles ---------------------------------------------------------------------------------------
    counter(g, u, still, dt) {
      const cx = W / 2, cy = H * 0.5, gap = H * 0.17, nw = 54, gone = !still && u > 0.74, strain = still ? 0.45 : lerp(0.35, 0.5 + 0.5 * (g.strain ?? 0.5), ramp(0.1, 0.74, u));
      ctx.fillStyle = "#c9ccd6"; ctx.globalAlpha = 1;
      for (const s of [-1, 1]) { ctx.fillRect(cx - nw / 2 - 2, cy + s * gap - (s < 0 ? 26 : 0), 2, 26); ctx.fillRect(cx + nw / 2, cy + s * gap - (s < 0 ? 26 : 0), 2, 26); }
      while (parts.length < 64) parts.push({ s: parts.length % 2 ? 1 : -1, x: cx + (rnd() - 0.5) * nw, y: 0, born: false });
      for (const d of parts) {   // stagnation flow: each stream slows toward the middle plane and turns outward
        if (!d.born) { d.y = cy + d.s * (gap + rnd() * 20); d.x = cx + (rnd() - 0.5) * (nw - 6); d.born = true; }
        const k = 0.9 + 3.2 * strain; d.y -= (d.y - cy) * k * dt * 0.9 + d.s * 6 * dt; d.x += (d.x - cx) * k * dt;
        if (Math.abs(d.x - cx) > W * 0.42 || Math.abs(d.y - cy) < 1.5) d.born = false;
        const top = d.s < 0, ox = top && (d.x * 7 % 3 < 2); dot(d.x, d.y, 1.8, top ? (g.o3 && !ox ? "#7ee0c2" : C.o2) : (Math.round(d.x) % 3 ? C.n2 : C.fuel), top ? 0.85 : 0.75);
      }
      if (!gone) { const f = (still ? 0.55 : 0.85 + 0.08 * Math.sin(clock * 8)) * (1 - ramp(0.68, 0.74, u) * (still ? 0 : 1)), hot = g.regime === "hot";
        glow(cx, cy - 3, 62, hot ? 9 : 7, hot ? [[0, `rgba(190,215,255,${0.9 * f})`], [0.5, `rgba(90,150,255,${0.55 * f})`], [1, "rgba(60,120,255,0)"]] : [[0, `rgba(180,150,255,${0.5 * f})`], [0.6, `rgba(150,120,255,${0.25 * f})`], [1, "rgba(120,100,255,0)"]]); }
      ctx.font = "11.5px Inter, system-ui, sans-serif"; ctx.fillStyle = C.muted; ctx.textAlign = "left"; ctx.textBaseline = "middle"; ctx.globalAlpha = 1;
      ctx.fillText(g.topText || "oxygen  ↓", cx + nw / 2 + 10, cy - gap - 12); ctx.fillText(g.bottomText || "fuel + nitrogen  ↑", cx + nw / 2 + 10, cy + gap + 12);
      return still ? null : u < 0.1 ? "Flame set between the two streams" : gone ? `Flame out at ${g.aText}` : "The streams speed up";
    },
  };

  function render(dt, quiet) {
    const still = !T.play;
    clock += still ? 0 : dt;
    const k = (clock % (LOOP + REST)) / LOOP, rest = !still && k > 1, u = still ? 0 : Math.min(1, k);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
    const said = DRAW[T.kind](T.g, u, still, quiet && still ? dt : dt);
    const word = T.g.word || "test";
    const state = paused ? "Paused. Click to resume" : still ? (T.t.custom ? "Your setting, not a test" : T.example ? `The setup. Click a dot to replay that ${word}` : T.pinned ? `This ${word}'s setup. Click here to replay it` : `This ${word}'s setup. Click the dot to replay it`) : rest ? "Replaying…" : said;
    ctx.globalAlpha = 1; ctx.font = "500 12.5px Inter, system-ui, sans-serif"; ctx.textAlign = "left"; ctx.textBaseline = "middle"; ctx.fillStyle = C.ink; ctx.fillText(state, 18, H - 14);
    ctx.font = '11.5px "JetBrains Mono", ui-monospace, monospace'; ctx.textAlign = "right"; ctx.fillStyle = C.muted; ctx.fillText(still ? "" : "illustration, not to time", W - 18, H - 14);
  }

  root.querySelector(".dg-stage").addEventListener("click", () => {
    if (!T) return;
    if (!T.play) { if (T.pinned && !reduced) show(T.kind, T.t, false, true, true); return; }
    paused = !paused; if (paused) render(0);
  });
  resize();
  new ResizeObserver(() => { resize(); if (T && !T.play) settle = 1; }).observe(cv);
  new IntersectionObserver((es) => { visible = es[0].isIntersecting; }).observe(cv);
  requestAnimationFrame(frame);
  for (const kind of Object.keys(DRAW)) REG[kind] = { show: (t, example, play, pinned) => show(kind, t, example, play, pinned) };
})();
