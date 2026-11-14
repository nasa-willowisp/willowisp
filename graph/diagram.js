// Willowisp /graph: a moving schematic of one CFI-G test, so a reader sees at once what the experiment was.
//   a sealed chamber filled with gas (dots: more dots = higher pressure, mix = composition)
//   a small porous sphere, the burner, that gas flows out of in all directions (faster and denser = higher flow)
//   the flame, a glowing shell where the two gases meet, which then does what the test's flame did
// The test's own timeline is replayed in a few seconds and repeated. What is drawn from data: gas mix, pressure,
// burner gas, flow rate, when the flame lit and went out, when the flow was cut, and whether a cool flame followed.
// What is only illustrative: the flame's size and color (flame size was measured for the cool-flame tests alone).
(window.WWDiagrams = window.WWDiagrams || {}).burner = (function () {
  "use strict";
  const root = document.getElementById("diagram");
  if (!root) return { show() {} };
  const cv = root.querySelector("canvas"), ctx = cv.getContext("2d");
  const $ = (s) => root.querySelector(s);
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const C = { fuel: "#f0c05a", o2: "#9fd8ff", n2: "#596070", ink: css("--ink"), ink2: css("--ink-2"), muted: css("--muted"), faint: css("--faint"), line: css("--line-2"), bg: css("--bg") };
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, t) => a + (b - a) * t;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const FLOW_MAX = { N: 3.5, I: 10 };   // mg/s, the top of each flame type's flow axis

  let W = 0, H = 0, dpr = 1;
  // P = what is drawn now (eased toward the picked test, so a change is seen as a change); T = the picked test's values
  const P = { xa: 0.3, p: 1, xb: 0.5, f: 0.3 };
  let T = null, clock = 0, last = 0, visible = true, settle = 0, paused = false;
  const ambient = [], jets = [];

  function resize() {
    const r = cv.getBoundingClientRect();
    dpr = Math.min(2, window.devicePixelRatio || 1); W = r.width; H = r.height;
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  }

  // ---- the picked test -> what to draw ---------------------------------------------------------------------------
  // play = replay the test's timeline (a clicked test). Otherwise the diagram is a still picture of the setting:
  // the chamber gas and the burner's outflow as they were set, with no flame and nothing moving.
  function show(t, example, play, pinned) {
    if (!t) return;
    const type = FLOW_MAX[t.type] ? t.type : "N", fuel = t.base || "fuel", out = t.out;   // a dataset with other type names restates its record first (datasets.js: as)
    const flow = t.flow ?? 40;                                   // s the burner flow was on
    const span = out === "none" ? null : (t.span ?? t.dur ?? t.burnTable ?? null);
    let lit = null, dark = null;
    if (span != null) { dark = clamp(flow + (t.outVsFlow ?? 0), 2, 1e4); lit = Math.max(0.5, dark - span); }
    const flash = out === "none" ? Math.min(flow * 0.35, 8) : null;   // an ignition attempt that did not hold
    const coolFor = t.cool && t.coolDur && t.coolDur.length ? d3.sum(t.coolDur) : 0;
    const total = Math.max(flow, (dark ?? 0) + coolFor) * 1.06 + 1;
    T = { t, type, fuel, out, example: !!example, xa: t.xa ?? 0.3, p: t.p ?? 1, xb: t.xb ?? 0.5, f: clamp(t.fRel ?? (t.m ?? 1) / FLOW_MAX[type], 0.03, 1),
          flow, lit, dark, flash, coolFor, total, loop: clamp(4.5 + total / 45, 5.5, 10),
          hue: /yellow/.test(t.color || "") ? "yellow" : "blue" };
    T.play = !!play && !reduced; T.pinned = !!pinned;
    clock = 0; settle = T.play ? 0 : 70; paused = false;
    root.classList.toggle("playing", T.play || T.pinned);
    caption();
  }

  const pct = (v) => (v * 100).toFixed(v * 100 < 10 ? 1 : 0) + "%";
  const secs = (v) => (v >= 10 ? Math.round(v) : v.toFixed(1)) + " s";
  function caption() {
    const t = T.t, N = T.type === "N", cap = t.cap || {};   // cap: captions a dataset supplies where the CFI-G wording does not fit
    $(".dg-id").textContent = t.custom ? "Your point (not a test)" : T.example ? `Example: test ${t.id}` : `Test ${t.id}`;
    $(".dg-chamber b").textContent = cap.chamber ? cap.chamber : t.xa == null ? "not recorded" : `${pct(t.xa)} ${N ? "oxygen" : T.fuel}, rest nitrogen`;
    $(".dg-chamber span").textContent = cap.chamberSub != null ? cap.chamberSub : t.p == null ? "" : `${t.p.toFixed(2)} bar (${(t.p * 14.5038).toFixed(1)} psi)`;
    $(".dg-burner b").textContent = cap.burner ? cap.burner : t.xb == null ? "not recorded" : `${pct(t.xb)} ${N ? T.fuel : "oxygen"}` + (t.xb < 0.995 ? ", rest nitrogen" : "");
    $(".dg-burner span").textContent = cap.burnerSub != null ? cap.burnerSub : t.m == null ? "" : `${t.m.toFixed(2)} mg/s of ${N ? "fuel" : "oxygen"}`;
    const what = T.out === "ft" ? `The flame burned for ${secs(T.dark - T.lit)}, until the gas flow was cut.`
      : T.out === "se" ? `The flame burned for ${secs(T.dark - T.lit)}, then went out by itself while gas was still flowing.`
      : t.dur ? `Only a brief flash (${secs(t.dur)}): the flame did not hold.` : "The igniter fired, but no flame held.";
    const story = cap.story ? cap.story + " " : N ? `${T.fuel[0].toUpperCase() + T.fuel.slice(1)} flows out of the burner into an oxygen atmosphere. ` : `Inside-out: oxygen flows out of the burner into ${/^[aeiou]/.test(T.fuel) ? "an" : "a"} ${T.fuel} atmosphere. `;
    if (t.custom) { $(".dg-story").textContent = story + "This is your own setting; no test was run exactly here. " + (t.story || ""); keyRow(); return; }
    $(".dg-story").textContent = story + what + (t.cool ? " A cool flame, too faint to see by eye, then kept burning." : "");
    keyRow();
  }
  function keyRow() {
    const key = $(".dg-key"); key.replaceChildren();
    for (const [c, name] of [[C.fuel, T.fuel], [C.o2, "oxygen"], [C.n2, (T.t.cap || {}).dil || "nitrogen"]]) { const s = document.createElement("span"), i = document.createElement("i"); i.style.background = c; s.append(i, name); key.append(s); }
  }

  // ---- drawing ---------------------------------------------------------------------------------------------------
  function phase(now) {   // where the replay is, in the test's own seconds
    const k = (now % (T.loop + 1.4)) / T.loop;                  // 1.4 s rest between replays
    return { time: Math.min(1, k) * T.total, rest: k > 1 };
  }
  function frame(ms) {
    requestAnimationFrame(frame);
    if (!T) { last = ms; return; }
    if (T.play && !visible) { last = ms; return; }   // a replay pauses off screen; a still picture is drawn once regardless
    if (T.play) { if (!paused) render(Math.min(0.05, (ms - last) / 1000 || 0)); last = ms; return; }
    last = ms;
    if (settle > 0) { while (settle-- > 0) render(0.05); }   // advance to a settled picture in one go, then hold it
  }
  function render(dt) {
    const still = !T.play;
    clock += still ? 0 : dt;
    const e = 1 - Math.exp(-dt * 5);
    for (const k of ["xa", "p", "xb", "f"]) P[k] = still ? T[k] : lerp(P[k], T[k], e);
    const { time, rest } = still ? { time: 0, rest: false } : phase(clock);
    const flowing = !rest && time < T.flow;
    const hot = !still && T.lit != null && time >= T.lit && time < T.dark;
    const cool = !still && T.coolFor > 0 && time >= T.dark && time < T.dark + T.coolFor;
    const flashing = !still && T.flash != null && time >= T.flash && time < T.flash + Math.max(1.2, T.total * 0.04);

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
    const pad = 14, box = { l: pad, t: pad, r: W - pad, b: H - 34 }, cx = (box.l + box.r) / 2, cy = (box.t + box.b) / 2 - 4;
    const R0 = 9, half = Math.min(box.r - box.l, box.b - box.t) / 2;
    const Rf = lerp(0.2, 0.62, Math.sqrt(P.f)) * half;                       // illustrative flame radius
    const N = T.type === "N", burnerGas = N ? C.fuel : C.o2, chamberGas = N ? C.o2 : C.fuel;

    // chamber
    ctx.strokeStyle = C.line; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.roundRect(box.l, box.t, box.r - box.l, box.b - box.t, 26); ctx.stroke();

    // gas in the chamber: number of dots follows pressure, their mix follows composition
    const want = Math.round(clamp(P.p, 0.3, 3.6) * 70 * ((box.r - box.l) * (box.b - box.t)) / (430 * 400));
    while (ambient.length < want) ambient.push({ x: lerp(box.l, box.r, Math.random()), y: lerp(box.t, box.b, Math.random()), vx: 0, vy: 0, u: Math.random(), a: 0 });
    if (ambient.length > want) ambient.length = want;
    for (const a of ambient) {
      a.vx = (a.vx + (Math.random() - 0.5) * 40 * dt) * 0.985; a.vy = (a.vy + (Math.random() - 0.5) * 40 * dt) * 0.985;
      a.x += a.vx * dt * 6; a.y += a.vy * dt * 6;
      if (a.x < box.l + 8 || a.x > box.r - 8) { a.vx *= -1; a.x = clamp(a.x, box.l + 8, box.r - 8); }
      if (a.y < box.t + 8 || a.y > box.b - 8) { a.vy *= -1; a.y = clamp(a.y, box.t + 8, box.b - 8); }
      const d = Math.hypot(a.x - cx, a.y - cy), reactive = a.u < P.xa;
      // the burner's outflow (and a flame) keeps chamber gas out of the middle; a reactive dot that reaches a flame is used up
      const keep = flowing || hot ? Rf * (hot ? 1 : 0.8) : R0 + 6;
      if (d < keep) { const push = (keep - d + 1) / Math.max(d, 1); a.x += (a.x - cx) * push; a.y += (a.y - cy) * push; if (hot && reactive) { a.a = 0; a.x = lerp(box.l, box.r, Math.random()); a.y = Math.random() < 0.5 ? box.t + 10 : box.b - 10; } }
      a.a = Math.min(1, a.a + dt * 1.5);
      ctx.globalAlpha = a.a * (reactive ? 0.9 : 0.55); ctx.fillStyle = reactive ? chamberGas : C.n2;
      ctx.beginPath(); ctx.arc(a.x, a.y, reactive ? 2.1 : 1.7, 0, 6.2832); ctx.fill();
    }

    // gas leaving the burner: more dots and faster with higher flow; it slows as it spreads (same gas through a bigger sphere)
    if (flowing) {
      let n = (14 + 150 * P.f) * dt; n = Math.floor(n) + (Math.random() < n % 1 ? 1 : 0);
      for (let i = 0; i < n; i++) { const th = Math.random() * 6.2832; jets.push({ th, r: R0 + 1, u: Math.random(), a: 1 }); }
    }
    const v0 = 26 + 210 * P.f;
    for (let i = jets.length - 1; i >= 0; i--) {
      const j = jets[i], reactive = j.u < P.xb;
      j.r += Math.max(7, v0 * Math.pow(R0 * 2.2 / Math.max(j.r, R0 * 2.2), 1.25)) * dt;
      if ((hot || cool) && reactive && j.r > Rf * (cool ? 0.45 : 1) - 3) { jets.splice(i, 1); continue; }   // burned at the flame
      if (j.r > Rf * 0.8) j.a -= dt * (reactive ? 0.9 : 1.6);
      if (j.a <= 0 || j.r > half * 1.3) { jets.splice(i, 1); continue; }
      ctx.globalAlpha = clamp(j.a, 0, 1) * (reactive ? 0.95 : 0.6); ctx.fillStyle = reactive ? burnerGas : C.n2;
      ctx.beginPath(); ctx.arc(cx + Math.cos(j.th) * j.r, cy + Math.sin(j.th) * j.r, reactive ? 2.1 : 1.7, 0, 6.2832); ctx.fill();
    }

    // the flame: a thin glowing shell where burner gas meets chamber gas
    const shell = (radius, rgb, strength, width) => {
      const g = ctx.createRadialGradient(cx, cy, Math.max(0, radius - width), cx, cy, radius + width);
      g.addColorStop(0, `rgba(${rgb},0)`); g.addColorStop(0.5, `rgba(${rgb},${strength})`); g.addColorStop(1, `rgba(${rgb},0)`);
      ctx.globalAlpha = 1; ctx.globalCompositeOperation = "lighter"; ctx.fillStyle = g;
      ctx.beginPath(); ctx.arc(cx, cy, radius + width, 0, 6.2832); ctx.fill(); ctx.globalCompositeOperation = "source-over";
    };
    if (hot) {
      const grow = clamp((time - T.lit) / Math.max(1, T.total * 0.05), 0, 1), fade = T.out === "se" ? clamp((T.dark - time) / Math.max(1, T.total * 0.06), 0, 1) : 1;
      const flick = 1 + 0.03 * Math.sin(clock * 9) + 0.02 * Math.sin(clock * 23), r = Rf * lerp(0.35, 1, grow) * flick;
      shell(r, "70,140,255", 0.20 * fade, r * 0.9);                       // soft halo
      shell(r, T.hue === "yellow" ? "255,200,110" : "120,180,255", 0.85 * fade, 9);
      if (T.hue === "yellow") shell(r * 0.86, "255,150,60", 0.35 * fade, 12);
    }
    if (cool) shell(Rf * 0.45 * (1 + 0.02 * Math.sin(clock * 5)), "170,150,255", 0.32, 10);
    if (flashing) shell(R0 + 14, "255,240,200", 0.9, 16);

    // burner: a small porous sphere on its feed tube
    ctx.globalAlpha = 1; ctx.strokeStyle = C.faint; ctx.lineWidth = 3;
    ctx.beginPath(); ctx.moveTo(cx, cy + R0); ctx.lineTo(cx, box.b); ctx.stroke();
    ctx.fillStyle = "#c9ccd6"; ctx.beginPath(); ctx.arc(cx, cy, R0, 0, 6.2832); ctx.fill();
    ctx.fillStyle = C.bg; for (let k = 0; k < 7; k++) { const a = k * 0.9; ctx.beginPath(); ctx.arc(cx + Math.cos(a) * 4.6 * (k ? 1 : 0), cy + Math.sin(a) * 4.6 * (k ? 1 : 0), 1, 0, 6.2832); ctx.fill(); }

    // what is happening now, and the replay's clock
    const state = paused ? "Paused. Click to resume" : still ? (T.t.custom ? "Your setting, not a test" : T.example ? "The setup. Click a dot to replay its test" : T.pinned ? "This test's setup. Click here to replay it" : "This test's setup. Click the dot to replay it") : rest ? "Replaying…" : hot ? "Flame burning" : cool ? "Cool flame (too faint to see by eye)" : flashing ? "Ignition attempt" : !flowing ? "Gas flow cut"
      : T.lit != null && time < T.lit ? "Gas flowing, igniter about to fire" : T.lit != null ? "Flame went out; gas still flowing" : "Gas flowing; no flame";
    ctx.font = '500 12.5px Inter, system-ui, sans-serif'; ctx.textBaseline = "middle"; ctx.textAlign = "left"; ctx.fillStyle = C.ink;
    ctx.fillText(state, box.l + 4, H - 14);
    ctx.font = '11.5px "JetBrains Mono", ui-monospace, monospace'; ctx.textAlign = "right"; ctx.fillStyle = C.muted;
    ctx.fillText(T.t.custom ? "" : still ? `${Math.round(T.total)} s test` : `${Math.round(Math.min(time, T.total))} s of ${Math.round(T.total)} s`, box.r - 4, H - 14);
    // timeline: flow (grey) and flame (white) on the test's own time axis, with the replay position
    const x0 = box.l + 4, x1 = box.r - 4, y = H - 28, X = (s) => lerp(x0, x1, clamp(s / T.total, 0, 1));
    if (T.t.custom) return;
    ctx.lineCap = "round"; ctx.lineWidth = 3; ctx.strokeStyle = C.line; ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke();
    ctx.strokeStyle = C.faint; ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(X(T.flow), y); ctx.stroke();
    if (T.lit != null) { ctx.strokeStyle = "#dfe6f5"; ctx.beginPath(); ctx.moveTo(X(T.lit), y); ctx.lineTo(X(T.dark), y); ctx.stroke(); }
    if (T.coolFor) { ctx.strokeStyle = "rgb(170,150,255)"; ctx.beginPath(); ctx.moveTo(X(T.dark), y); ctx.lineTo(X(T.dark + T.coolFor), y); ctx.stroke(); }
    if (!still) { ctx.fillStyle = C.ink; ctx.beginPath(); ctx.arc(X(time), y, 4, 0, 6.2832); ctx.fill(); }
    ctx.lineCap = "butt";
  }

  // clicking the diagram pauses a replay where it is, and resumes it
  root.querySelector(".dg-stage").addEventListener("click", () => {
    if (!T) return;
    if (!T.play) { if (T.pinned && !reduced) show(T.t, false, true, true); return; }   // a pinned test that is not playing yet: start it
    paused = !paused; if (paused) render(0);
  });
  resize();
  new ResizeObserver(() => { resize(); if (T && !T.play) settle = 1; }).observe(cv);
  new IntersectionObserver((es) => { visible = es[0].isIntersecting; }).observe(cv);
  requestAnimationFrame(frame);
  return { show, state: () => ({ T, P, jets: jets.length, ambient: ambient.length }) };
})();
