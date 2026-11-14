// Willowisp /graph: a moving schematic of one BASS-II burn (solid fuel in a small wind tunnel on the ISS).
//   the duct       air moves left to right; dot speed follows the air speed, the share of oxygen dots follows O2 %
//   the sample     a film, fabric strip, slab or rod held in the middle of the duct
//   the flame      spreads into the oncoming air (opposed), with it (concurrent), or sits on the end of a rod facing the air (stagnation),
//                  then does what that burn did: reaches the end, goes out part-way, is blown off, or never holds
// Drawn from data: oxygen, air speed at ignition, flow direction, kind of sample, how the burn ended. Illustrative only:
// the flame's size, color and speed, and how far it got before going out (the record has no flame positions or times).
// Same interface as diagram.js: show(test, isExample, play, pinned); still until a dot is clicked; click to pause.
(window.WWDiagrams = window.WWDiagrams || {}).duct = (function () {
  "use strict";
  const root = document.getElementById("diagram");
  if (!root) return { show() {} };
  const cv = root.querySelector("canvas"), ctx = cv.getContext("2d");
  const $ = (s) => root.querySelector(s);
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const C = { o2: "#9fd8ff", n2: "#596070", ink: css("--ink"), ink2: css("--ink-2"), muted: css("--muted"), faint: css("--faint"), line: css("--line-2"), bg: css("--bg") };
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, t) => a + (b - a) * t;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const FLOW = { O: ["opposed flow", "The flame spreads into the oncoming air."], C: ["concurrent flow", "The flame spreads the same way the air moves."], S: ["stagnation flow", "Air blows straight onto the burning end of the rod."] };
  const LOOP = 7.5, REST = 1.3;

  let W = 0, H = 0, dpr = 1, T = null, clock = 0, last = 0, settle = 0, paused = false, visible = true;
  const dots = [];
  function resize() { const r = cv.getBoundingClientRect(); dpr = Math.min(2, window.devicePixelRatio || 1); W = r.width; H = r.height; cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }

  function show(t, example, play, pinned) {
    if (!t) return;
    T = { t, example: !!example, play: !!play && !reduced, pinned: !!pinned, o2: t.o2 ?? 21, air: t.air ?? 5, type: FLOW[t.type] ? t.type : "O", base: t.base || "rod",
          out: t.out, blown: /blow/.test(t.endMode || ""), size: t.size };
    clock = 0; settle = T.play ? 0 : 90; paused = false;
    root.classList.toggle("playing", T.play || T.pinned);
    $(".dg-id").textContent = t.custom ? "Your point (not a test)" : T.example ? `Example: burn ${t.id}` : `Burn ${t.id}`;
    $(".dg-chamber i").textContent = "Air in the tunnel"; $(".dg-chamber b").textContent = `${T.o2.toFixed(1)}% oxygen, rest nitrogen`;
    $(".dg-chamber span").textContent = `${T.air} cm/s` + (Array.isArray(t.airSeq) && t.airSeq.length > 1 ? `, then ${t.airSeq.slice(1).join(", ")} cm/s` : " at ignition");
    $(".dg-burner i").textContent = "The sample"; $(".dg-burner b").textContent = t.custom ? T.base : (t.fuel || T.base);
    const flow = t.flowText || FLOW[T.type];   // a dataset whose samples are not sheets or rods says so itself (datasets.js: as)
    $(".dg-burner span").textContent = flow[0];
    const what = t.custom ? "This is your own setting; no burn was run exactly here. " + (t.story || "")
      : T.out === "ft" ? `It kept burning${t.endMode ? " (" + t.endMode + ")" : ""}.` : T.out === "se" ? (t.seText || (T.blown ? "The air blew the flame off." : "It went out by itself.")) : (t.ign === "brief" ? "Only a brief flame: it did not hold." : "It did not ignite.");
    $(".dg-story").textContent = flow[1] + " " + what;
    const key = $(".dg-key"); key.replaceChildren();
    for (const [c, name] of [[C.o2, "oxygen"], [C.n2, "nitrogen"]]) { const s = document.createElement("span"), i = document.createElement("i"); i.style.background = c; s.append(i, name); key.append(s); }
  }

  function frame(ms) {
    requestAnimationFrame(frame);
    if (!T) { last = ms; return; }
    if (T.play) { if (!paused && visible) render(Math.min(0.05, (ms - last) / 1000 || 0)); last = ms; return; }
    last = ms;
    if (settle > 0) while (settle-- > 0) render(0.05);
  }

  function render(dt) {
    const still = !T.play;
    clock += still ? 0 : dt;
    const k = (clock % (LOOP + REST)) / LOOP, rest = !still && k > 1, u = still ? 0 : Math.min(1, k);   // u: 0..1 through the replay
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
    const pad = 14, box = { l: pad, r: W - pad, t: H * 0.2, b: H * 0.78 }, cy = (box.t + box.b) / 2, sphere = T.base === "sphere", len = sphere ? clamp((T.size || 20) * 1.5, 14, 34) : (box.r - box.l) * 0.5, x0 = (box.l + box.r) / 2 - len / 2, x1 = x0 + len;

    // the duct, and which way the air goes
    ctx.strokeStyle = C.line; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(box.l, box.t); ctx.lineTo(box.r, box.t); ctx.moveTo(box.l, box.b); ctx.lineTo(box.r, box.b); ctx.stroke();
    ctx.fillStyle = C.muted; ctx.font = '11.5px Inter, system-ui, sans-serif'; ctx.textBaseline = "middle"; ctx.textAlign = "left";
    ctx.fillText("air  →", box.l + 4, box.t - 12); ctx.textAlign = "right"; ctx.fillText("→  to the fan", box.r - 4, box.t - 12);

    // air: dot speed follows the air speed (compressed so 1 and 40 cm/s both read), oxygen share follows O2 %
    const speed = 14 + 34 * Math.sqrt(T.air), want = Math.round(150 * (box.r - box.l) * (box.b - box.t) / (430 * 230));
    while (dots.length < want) dots.push({ x: lerp(box.l, box.r, Math.random()), y: lerp(box.t + 6, box.b - 6, Math.random()), u: Math.random() * 100, j: Math.random() });
    if (dots.length > want) dots.length = want;
    const thick = sphere ? len : T.base === "rod" ? clamp((T.size || 8) * 1.05, 7, 14) : T.base === "thick slab" ? clamp(2 + (T.size || 2) * 1.3, 4, 9) : T.base === "fabric" ? 3 : 2;
    for (const d of dots) {
      d.x += speed * (0.8 + 0.4 * d.j) * dt;
      if (d.x > box.r) { d.x = box.l; d.y = lerp(box.t + 6, box.b - 6, Math.random()); }
      const near = d.x > x0 - 14 && d.x < x1 + 8 && Math.abs(d.y - cy) < thick / 2 + 7;   // air slips round the sample
      if (near) d.y += (d.y < cy ? -1 : 1) * 40 * dt;
      const o2 = d.u < T.o2;
      ctx.globalAlpha = o2 ? 0.9 : 0.5; ctx.fillStyle = o2 ? C.o2 : C.n2; ctx.beginPath(); ctx.arc(d.x, d.y, o2 ? 2 : 1.6, 0, 6.2832); ctx.fill();
    }

    // where the flame is, and how much of the sample is left
    const lit = T.out !== "none", flash = !lit && u > 0.12 && u < 0.26;
    const reach = T.out === "ft" ? 1 : 0.55, travel = clamp((u - 0.12) / 0.7, 0, 1) * reach;     // how far along the sample the flame got
    const going = lit && u > 0.12 && (T.out === "ft" ? u < 0.9 : u < 0.12 + 0.7), fade = T.out === "se" ? clamp((0.12 + 0.7 - u) / 0.1, 0, 1) : clamp((0.97 - u) / 0.07, 0, 1);
    const from = T.type === "O" ? x1 : x0, dir = T.type === "O" ? -1 : 1;                           // opposed: lit downstream, spreads upstream
    const fx = T.type === "S" ? x0 : from + dir * len * travel;
    const burnt = T.type === "S" || still || !lit ? 0 : travel;

    // the sample (the burnt part is drawn faint) and its holder
    ctx.globalAlpha = 1; ctx.strokeStyle = C.faint; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo((x0 + x1) / 2, cy + thick / 2); ctx.lineTo((x0 + x1) / 2, box.b); ctx.stroke();
    const bar = (a, b, alpha) => { if (b - a < 0.5) return; ctx.globalAlpha = alpha; ctx.fillStyle = "#c9ccd6"; ctx.beginPath(); ctx.roundRect(a, cy - thick / 2, b - a, thick, Math.min(thick / 2, sphere ? thick : T.base === "rod" ? 6 : 1.5)); ctx.fill(); };
    if (dir < 0) { bar(x0, x1 - len * burnt, 1); bar(x1 - len * burnt, x1, 0.16); } else { bar(x0, x0 + len * burnt, 0.16); bar(x0 + len * burnt, x1, 1); }

    // the flame: a blue glow drawn out downstream by the air, with a warmer core on thick fuel
    const glow = (x, strength, scale) => {
      const stretch = 1 + Math.min(1.6, T.air / 14), rx = (20 + thick) * scale * stretch, ry = (15 + thick * 0.9) * scale;
      ctx.save(); ctx.translate(x + (T.type === "S" ? -2 : rx * 0.28), cy); ctx.scale(rx / ry, 1);
      const g = ctx.createRadialGradient(0, 0, 0, 0, 0, ry);
      g.addColorStop(0, `rgba(190,215,255,${0.85 * strength})`); g.addColorStop(0.35, `rgba(90,150,255,${0.5 * strength})`); g.addColorStop(1, "rgba(60,120,255,0)");
      ctx.globalAlpha = 1; ctx.globalCompositeOperation = "lighter"; ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, ry, 0, 6.2832); ctx.fill();
      if (thick > 5) { const c = ctx.createRadialGradient(0, 0, 0, 0, 0, ry * 0.45); c.addColorStop(0, `rgba(255,190,110,${0.5 * strength})`); c.addColorStop(1, "rgba(255,160,80,0)"); ctx.fillStyle = c; ctx.beginPath(); ctx.arc(0, 0, ry * 0.45, 0, 6.2832); ctx.fill(); }
      ctx.restore(); ctx.globalCompositeOperation = "source-over";
    };
    if (!still && !rest) {
      if (going) glow(fx, (0.85 + 0.1 * Math.sin(clock * 11)) * fade, 1);
      else if (lit && fade > 0 && T.out === "se") glow(fx + (T.blown ? (0.82 - u) * -260 * -1 : 0), fade * 0.7, T.blown ? 1.2 : 0.7);   // blown off: the flame is carried downstream as it dies
      if (flash) glow(from, 0.8, 0.6);
    }

    // what is happening now
    const state = paused ? "Paused. Click to resume" : still ? (T.t.custom ? "Your setting, not a test" : T.example ? "The setup. Click a dot to replay its burn" : T.pinned ? "This burn's setup. Click here to replay it" : "This burn's setup. Click the dot to replay it")
      : rest ? "Replaying…" : u < 0.12 ? "Igniter on" : flash ? "A brief flame" : !lit ? "No flame held" : going ? (T.type === "S" ? T.t.onText || "Burning on the rod's end" : "Flame spreading along the sample")
      : T.out === "ft" ? "Burned to the end" : T.blown ? "Blown off by the air" : "Went out";
    ctx.globalAlpha = 1; ctx.font = '500 12.5px Inter, system-ui, sans-serif'; ctx.textAlign = "left"; ctx.fillStyle = C.ink; ctx.fillText(state, box.l + 4, H - 14);
    ctx.font = '11.5px "JetBrains Mono", ui-monospace, monospace'; ctx.textAlign = "right"; ctx.fillStyle = C.muted; ctx.fillText(still || T.t.custom ? "" : "illustration, not to time", box.r - 4, H - 14);
  }

  root.querySelector(".dg-stage").addEventListener("click", () => {
    if (!T) return;
    if (!T.play) { if (T.pinned && !reduced) show(T.t, false, true, true); return; }
    paused = !paused; if (paused) render(0);
  });
  resize();
  new ResizeObserver(() => { resize(); if (T && !T.play) settle = 1; }).observe(cv);
  new IntersectionObserver((es) => { visible = es[0].isIntersecting; }).observe(cv);
  requestAnimationFrame(frame);
  return { show };
})();
