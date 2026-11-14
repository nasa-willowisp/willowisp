// Shared page chrome: top bar (brand, tabs, live corpus stats) and presentation mode.
// Usage: <header class="top" data-page="ask"></header> then <script src="/static/ww.js"></script>
(function () {
  const PAGES = [["ask", "/", "Ask"], ["investigations", "/investigations", "Investigations"],
                 ["gaps", "/gaps", "Knowledge gaps"], ["explore", "/explore", "Flight data"], ["graph", "/graph", "Graph"]];
  const LOGO = `<svg viewBox="0 0 32 32" aria-hidden="true"><defs><radialGradient id="wisp" cx="50%" cy="55%" r="50%">
    <stop offset="0" stop-color="#9fc0ff"/><stop offset=".45" stop-color="#2457d6"/><stop offset="1" stop-color="#2457d6" stop-opacity="0"/></radialGradient></defs>
    <circle cx="16" cy="16" r="15" fill="url(#wisp)" opacity=".35"/><circle cx="16" cy="16" r="9" fill="url(#wisp)"/><circle cx="16" cy="16.6" r="3.2" fill="#eaf1ff"/></svg>`;
  const fmt = (n) => Number(n).toLocaleString("en-US");

  try { if (localStorage.getItem("ww-present") === "1") document.documentElement.dataset.present = ""; } catch {}

  const header = document.querySelector("header.top");
  if (!header) return;
  const page = header.dataset.page;
  header.innerHTML = `<div class="top-in">
    <a class="brand" href="/">${LOGO}Willowisp <small>NASA PSI · microgravity fire safety</small></a>
    <nav class="tabs">${PAGES.map(([k, href, label]) => `<a href="${href}"${k === page ? ' class="on" aria-current="page"' : ""}>${label}</a>`).join("")}</nav>
    <div class="topstats" id="topstats"></div>
    <button class="btn present-btn" type="button" title="Presentation mode: larger text for projectors (P)">Present</button>
  </div>`;
  const btn = header.querySelector(".present-btn");
  const sync = () => btn.classList.toggle("on", "present" in document.documentElement.dataset);
  const toggle = () => {
    const on = !("present" in document.documentElement.dataset);
    if (on) document.documentElement.dataset.present = ""; else delete document.documentElement.dataset.present;
    try { localStorage.setItem("ww-present", on ? "1" : "0"); } catch {}
    sync(); window.dispatchEvent(new Event("resize"));  // let charts re-fit
  };
  btn.onclick = toggle; sync();
  document.addEventListener("keydown", (e) => {
    if ((e.key === "p" || e.key === "P") && !e.metaKey && !e.ctrlKey && !e.altKey && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) toggle();
  });

  window.WWCorpus = fetch("/api/investigations").then((r) => r.json()).then((r) => {
    const c = r.corpus;
    document.getElementById("topstats").innerHTML = `<span><b>${c.investigations}</b> investigations</span>
      <span><b>${fmt(c.documents)}</b> documents</span><span><b>${fmt(c.pages)}</b> pages</span>
      <span><b>${fmt(c.all_tests || c.flight_tests)}</b> test records</span><span class="live">online</span>`;
    return r;
  });
})();
