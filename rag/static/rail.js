// The Willowisp side rail: one vertical set of apps that stays on the right of every page except the start screen
// (it replaces the old top bar). It also carries "Back to your question" once a question was asked.
// Self-contained (its own styles and icons), so the Lab, the Ask page and the static pages all load the same file.
(function () {
  if (window.top !== window || new URLSearchParams(location.search).get("embed") || document.querySelector(".sim-shell")) return;   // sim screens draw their own frame
  const ICONS = {"lab": "<svg viewBox=\"0 0 48 48\" aria-hidden=\"true\"><path d=\"M19 9h10M21 9v11L11.5 36.5A3 3 0 0 0 14.1 41h19.8a3 3 0 0 0 2.6-4.5L27 20V9\" fill=\"none\" stroke=\"#fff\" stroke-width=\"2.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/><path d=\"M16.2 31h15.6l3 5.4a1.6 1.6 0 0 1-1.4 2.4H14.6a1.6 1.6 0 0 1-1.4-2.4z\" fill=\"#fff\" opacity=\".9\"/><circle cx=\"22\" cy=\"26\" r=\"1.5\" fill=\"#fff\"/><circle cx=\"26.5\" cy=\"23\" r=\"1.1\" fill=\"#fff\"/></svg>", "paper": "<svg viewBox=\"0 0 48 48\" aria-hidden=\"true\"><path d=\"M14 7h14l8 8v23a3 3 0 0 1-3 3H14a3 3 0 0 1-3-3V10a3 3 0 0 1 3-3z\" fill=\"#fff\"/><path d=\"M28 7v6a2 2 0 0 0 2 2h6z\" fill=\"#000\" opacity=\".22\"/><path d=\"M16.500 22h15M16.500 27.500h15M16.500 33h9.500\" stroke=\"#000\" stroke-opacity=\".38\" stroke-width=\"2.2\" stroke-linecap=\"round\"/></svg>", "gaps": "<svg viewBox=\"0 0 48 48\" aria-hidden=\"true\"><path d=\"M33.900 11.300A16 16 0 1 0 39.500 20\" fill=\"none\" stroke=\"#f07a2b\" stroke-width=\"2.800\" stroke-linecap=\"round\"/><circle cx=\"38\" cy=\"14\" r=\"2.300\" fill=\"#f07a2b\"/><path d=\"M20.300 20.200a4 4 0 1 1 5.600 4.300c-1.200.700-1.900 1.500-1.900 2.900\" fill=\"none\" stroke=\"#1d1f25\" stroke-width=\"2.600\" stroke-linecap=\"round\"/><circle cx=\"24\" cy=\"32.300\" r=\"1.700\" fill=\"#1d1f25\"/></svg>", "flight": "<svg viewBox=\"0 0 48 48\" aria-hidden=\"true\"><ellipse cx=\"24\" cy=\"25\" rx=\"17\" ry=\"7.5\" fill=\"none\" stroke=\"#fff\" stroke-opacity=\".55\" stroke-width=\"2.2\" transform=\"rotate(-22 24 25)\"/><circle cx=\"24\" cy=\"25\" r=\"6.5\" fill=\"#fff\"/><circle cx=\"38.5\" cy=\"17.5\" r=\"3\" fill=\"#7fe3d2\"/></svg>", "plus": "<svg viewBox=\"0 0 48 48\" aria-hidden=\"true\"><path d=\"M24 13v22M13 24h22\" stroke=\"#fff\" stroke-width=\"3.2\" stroke-linecap=\"round\"/></svg>", "back": "<svg viewBox=\"0 0 48 48\" aria-hidden=\"true\"><path d=\"M20 15l-8 8 8 8\" fill=\"none\" stroke=\"#fff\" stroke-width=\"3\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/><path d=\"M13 23h14a9 9 0 0 1 0 18h-4\" fill=\"none\" stroke=\"#fff\" stroke-width=\"3\" stroke-linecap=\"round\"/></svg>", "sim": "<svg viewBox=\"0 0 48 48\" aria-hidden=\"true\"><path d=\"M24 7l14.5 8.2v17.6L24 41 9.5 32.800V15.2z\" fill=\"none\" stroke=\"#fff\" stroke-width=\"2.6\" stroke-linejoin=\"round\"/><path d=\"M9.5 15.2L24 23.500l14.500-8.300M24 23.500V41\" fill=\"none\" stroke=\"#fff\" stroke-width=\"2.6\" stroke-linejoin=\"round\"/><path d=\"M24 23.500l14.500-8.300v17.600L24 41z\" fill=\"#fff\" opacity=\".28\"/></svg>"};
  const path = location.pathname.replace(/\/+$/, "") || "/";
  const here = path === "/graph" ? "/lab" : path === "/mir" || path.startsWith("/mir/") ? "/mir" : path;
  let last = null;
  try { last = JSON.parse(localStorage.getItem("ww-last-q") || "null"); } catch { last = null; }
  const css = document.createElement("style");
  css.textContent = `
:root { --rail-w: clamp(264px, 19vw, 320px); }
body { padding-right: var(--rail-w) !important; box-sizing: border-box; }
body:has(#empty) { padding-right: 0 !important; }
body:has(#empty) .ww-rail { display: none; }
header.top, header.bar { display: none !important; }
.ww-rail { position: fixed; top: 0; right: 0; bottom: 0; width: var(--rail-w); z-index: 40; box-sizing: border-box; display: flex; flex-direction: column; gap: 9px;
  padding: 16px 14px 16px; overflow-y: auto; scrollbar-width: thin; border-left: 1px solid rgba(255,255,255,.07);
  background: linear-gradient(180deg, rgba(18,15,14,.96), rgba(10,10,12,.98)); font: 14px/1.4 Inter, system-ui, sans-serif; color: #eceef2; }
.ww-rail * { box-sizing: border-box; }
.ww-rail .rw-mark { display: block; text-align: center; text-decoration: none; color: #fff; font: 400 34px/1.1 "Great Vibes", cursive; padding: 2px 0 6px;
  text-shadow: 0 0 16px rgba(255,120,40,.4); }
.ww-rail .rw-h { display: flex; align-items: center; gap: 8px; padding: 6px 4px 2px; font: 600 11.5px "JetBrains Mono", ui-monospace, monospace; letter-spacing: .14em; text-transform: uppercase; color: #ff9a4d; }
.ww-rail .rw-h i { width: 7px; height: 7px; border-radius: 50%; background: #ff9a4d; animation: rw-pulse 2.2s ease-out infinite; }
@keyframes rw-pulse { 0% { box-shadow: 0 0 0 0 rgba(255,154,77,.55); } 70%, 100% { box-shadow: 0 0 0 8px rgba(255,154,77,0); } }
.ww-rail a.rw { position: relative; display: flex; align-items: center; gap: 12px; padding: 10px 12px 10px 10px; border-radius: 15px; text-decoration: none; color: inherit;
  border: 1px solid rgba(255,255,255,.11); background: linear-gradient(180deg, rgba(255,255,255,.05), rgba(255,255,255,.015)); box-shadow: 0 6px 16px rgba(0,0,0,.25);
  transition: transform .18s cubic-bezier(.2,.8,.2,1), border-color .18s, background .18s, box-shadow .18s; }
.ww-rail a.rw:hover { transform: translateY(-2px); border-color: rgba(255,154,77,.6); background: linear-gradient(180deg, rgba(255,154,77,.12), rgba(255,154,77,.03));
  box-shadow: 0 12px 26px rgba(0,0,0,.4), 0 0 0 3px rgba(255,154,77,.08); }
.ww-rail a.rw:active { transform: scale(.99); }
.ww-rail a.rw.on { border-color: rgba(255,154,77,.75); background: linear-gradient(180deg, rgba(255,154,77,.16), rgba(255,154,77,.05)); }
.ww-rail a.rw.on::before { content: ""; position: absolute; left: -15px; top: 14px; bottom: 14px; width: 3px; border-radius: 0 3px 3px 0; background: #ff9a4d; }
.ww-rail .ri { flex: none; width: 42px; height: 42px; border-radius: 22.5%; display: grid; place-items: center; position: relative; overflow: hidden;
  border: 1px solid rgba(255,255,255,.14); box-shadow: 0 6px 14px rgba(0,0,0,.45), inset 0 1px 0 rgba(255,255,255,.2); transition: transform .18s cubic-bezier(.2,.8,.2,1); }
.ww-rail .ri::after { content: ""; position: absolute; inset: 0; background: linear-gradient(rgba(255,255,255,.13), transparent 48%); pointer-events: none; }
.ww-rail .ri svg { width: 60%; height: 60%; filter: drop-shadow(0 1px 2px rgba(0,0,0,.4)); }
.ww-rail a.rw:hover .ri { transform: scale(1.07) rotate(-3deg); }
.ww-rail .ri.k-lab { background: linear-gradient(160deg, #f0792b, #8f2a0b); }
.ww-rail .ri.k-paper { background: linear-gradient(160deg, #4a4d57, #1b1c21); }
.ww-rail .ri.k-gaps { background: linear-gradient(160deg, #ffffff, #dcdde2); }
.ww-rail .ri.k-flight { background: linear-gradient(160deg, #1d6f6a, #0b2c30); }
.ww-rail .ri.k-sim { background: linear-gradient(160deg, #6f9a5c, #24402a); }
.ww-rail .ri.k-back { background: linear-gradient(160deg, #b9803f, #4d2c0e); }
.ww-rail .ri.k-plus { background: linear-gradient(160deg, rgba(255,154,77,.28), rgba(255,154,77,.08)); border-color: rgba(255,154,77,.55); }
.ww-rail .rt { display: grid; gap: 1px; min-width: 0; flex: 1; line-height: 1.32; }
.ww-rail .rt b { font-size: 14.5px; font-weight: 600; color: #eceef2; }
.ww-rail .rt span { font-size: 12px; color: #a9adb8; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.ww-rail .rg { flex: none; width: 26px; height: 26px; border-radius: 50%; display: grid; place-items: center; font-size: 13px; color: #868a96;
  border: 1px solid rgba(255,255,255,.12); transition: transform .18s, color .18s, background .18s, border-color .18s; }
.ww-rail a.rw:hover .rg { transform: translateX(3px); color: #1a0d05; background: #ff9a4d; border-color: #ff9a4d; }
.ww-rail a.rw.on .rg { display: none; }
.ww-rail .rw-here { font: 500 10.5px "JetBrains Mono", monospace; letter-spacing: .08em; text-transform: uppercase; color: #ff9a4d; }
.ww-rail .rw-lede { margin: -4px 4px 4px; font-size: 12.5px; color: #a9adb8; }
.ww-rail .rw-gap { flex: 1; min-height: 6px; }
.ww-rail a.rw.back .rt span { -webkit-line-clamp: 2; color: #c9cdd6; }
.ww-rail a.rw.new { border-style: dashed; border-color: rgba(255,154,77,.45); background: transparent; box-shadow: none; padding: 8px 12px 8px 10px; }
.ww-rail a.rw.new .ri { width: 34px; height: 34px; }
.ww-rail a.rw.new .rt b { color: #ff9a4d; font-size: 14px; }
.ww-rail a.rw.new:hover .ri.k-plus { background: linear-gradient(160deg, #f0792b, #8f2a0b); }
.ww-rail a.rw.new .rg { display: none; }
#ww-back { display: none !important; }`;
  document.head.append(css);
  const fams = [["Great+Vibes", "family=Great+Vibes"], ["Inter", "family=Inter:wght@400;450;500;600"], ["JetBrains+Mono", "family=JetBrains+Mono:wght@500;600"]]
    .filter(([n]) => !document.querySelector(`link[href*="${n}"]`)).map(([, q]) => q);
  if (fams.length) { const f = document.createElement("link"); f.rel = "stylesheet"; f.href = `https://fonts.googleapis.com/css2?${fams.join("&")}&display=swap`; document.head.append(f); }
  const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const card = (href, k, title, sub, cls = "") => {
    const on = href === here && k !== "plus";
    return `<a class="rw ${cls}${on ? " on" : ""}" href="${href}"${on ? ' aria-current="page"' : ""}><span class="ri k-${k}">${ICONS[k]}</span>
      <span class="rt"><b>${esc(title)}</b>${on ? '<span class="rw-here">You are here</span>' : `<span>${esc(sub)}</span>`}</span><span class="rg" aria-hidden="true">→</span></a>`;
  };
  const onAnswer = path === "/ask";   // the question page; the Simulation card is left off it
  const rail = document.createElement("aside");
  rail.className = "ww-rail"; rail.setAttribute("aria-label", "Willowisp");
  rail.innerHTML = `<a class="rw-mark" href="/" title="Start screen">Willowisp</a>
    <div class="rw-h"><i></i>${onAnswer ? "Try this" : "Go to"}</div>${onAnswer ? '<p class="rw-lede">The data behind this answer, up close</p>' : ""}` +
    card("/lab", "lab", "Lab", onAnswer ? "Replay the tests behind this answer" : "Turn the flight tests around and watch any flame replay") +
    card("/investigations", "paper", "Paper", onAnswer ? "Read the papers it cites, page by page" : "The papers and reports, page by page") +
    card("/gaps", "gaps", "Knowledge gaps", onAnswer ? "What this answer could not cover" : "What no test has covered yet") +
    card("/explore", "flight", "Flight data", onAnswer ? "Check every test record yourself" : "Filter every test record yourself") +
    (onAnswer ? "" : card("/mir", "sim", "Simulation", "The 1997 Mir fire, rebuilt in 3D")) +
    `<div class="rw-gap"></div>` +
    (!onAnswer && last && last.q ? card(last.href || ("/ask?ask=" + encodeURIComponent(last.q) + (last.inv ? "&inv=" + encodeURIComponent(last.inv) : "")), "back", last.href ? "Back to the simulation" : "Back to your question", last.q, "back") : "") +
    card("/ask", "plus", "New question", "Start a fresh search", "new");
  const put = () => document.body.append(rail);
  if (document.body) put(); else addEventListener("DOMContentLoaded", put);
})();
