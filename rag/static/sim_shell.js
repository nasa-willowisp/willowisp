// Shared frame of the Mir sim screens (global SimShell): the top bar, the left column (Run box and
// saved runs) and the chat column; the page fills the centre. Main, a single run and DoE all call it.
// Classic script; load after sim_state.js (and mir_qa.js when the chat should work); layout is in mir.css.
//
//   const sh = SimShell.mount(document.body, {onMain, onOpen, onRun, extra, getSettings, mock});
//   sh.centre      the <main class="sim-centre" data-view="setup|run|sweep"> the page fills
//   sh.runBtn      #runBtn          sh.status   #runStatus (setStatus(text, "ok"|"warn"|""))
//   sh.runbox      the Run box section (a page may add fields above #runBtn: sh.runBtn.before(el))
//   sh.list        #exp, the left list; a page that draws its own entries (Main's jobs, sim_jobs.js) fills it itself
//   sh.mode()      "current" | "recommended" ("recommended" exists only when window.MirSweep is loaded)
//   sh.folded() / sh.setFolded(bool)   the left column folded to a rail (« / », Ctrl+B; kept in localStorage "sim-left-folded")
//   sh.openHistory() / sh.closeHistory()   the History drawer (◷ History in the Run box, ◷ on the rail), as on /mir
//   sh.setView(v)  sets the centre's data-view
//   sh.renderSaved({main: bool, run: id|null, sweep: encoded f|null})   SWEEPn entries come from SimState.sweeps()   redraws the left list
//   sh.refreshContext()   redraws the chat's context chip (its text comes from opts.getContextLabel)
//   sh.setMock(bool)   Synthetic data badge
//   sh.qa          MirQA handle ({ask}) or null
//   SimShell.theme() / SimShell.setTheme("dark"|"light")   the sim screens' palette: always dark (space) at load; the UI offers no
//                  toggle and a stored "sim-theme" = "light" is ignored and cleared. setTheme still works programmatically
//                  (html[data-sim-theme], not persisted); a change fires window "sim-theme" ({detail: theme}) after re-colouring
//                  the Plotly charts on the page; the 3D view and the field maps listen to it.
// Credits: the top bar carries a footer line "Mir 3D model by tashtego (CC BY-NC 4.0)" and a "Credits" button that opens a popover
// (model, interior, data and simulation credits; Esc or a click outside closes it). The 3D view itself shows no credit text.
//
// Options. onMain() / onOpen(entry): called on a plain click of the pinned ⌂ Main entry / an EXPn
// entry; return true when the page handled it without a reload (the click's default is prevented).
// Without a handler the entry is an ordinary link carrying the setup in ?s=, so it works from any sim page.
// runInCentre: the page moves sh.runBtn and sh.status into its centre (Main's Setup panel); the left Run box keeps History and «.
// onRun(): the Run button in "current setup" mode. onRecommend(): the Run button in "recommended" mode (Main checks the
// run name and opens the sweep popup itself); without it "recommended" opens MirSweep.openRecommended directly.
// extra(): more list entries [{label, href, on, mark}].
// title: the screen name in the top bar (default from the path: Main, Sweep, Dashboard).
// getSettings(): what the chat sends with a question (see mir_qa.js). mock: show the badge at once.
// getContextLabel(): text of the context chip, which MirQA draws above the chat input (mir_qa.js).
// exploreHref(a): the "Explore data" target of an answer; default is the Lab (mir_qa.js). DoE passes its own.
// historyRuns(): the runs the History drawer lists, [{id, name, detail, at (ms), status, progress}]; onHistoryRun(id) opens
// one. The drawer's questions come from the shared workspace (GET /api/mir/store history, the full app), as on /mir.
(function () {
  "use strict";
  const esc = SimState.esc;
  const MOON = window.SimCase && window.SimCase.isMoon ? window.SimCase : null;   // Moon: other texts, parts hidden (sim_case.js)
  const MAIN = "/mir/main";
  const TITLES = { "/mir/main": "Main", "/mir/doe": "Sweep", "/mir/dashboard": "Dashboard" };

  const posText = (e) => (e.devices && e.devices.ext ? e.devices.ext.position : "none");

  // ---- theme: set before the shell mounts (this script loads in the head), so the first paint already has it
  const THEME_KEY = "sim-theme";
  const theme = () => (document.documentElement.dataset.simTheme === "light" ? "light" : "dark");
  (function initTheme() {
    try { localStorage.removeItem(THEME_KEY); } catch (e) { /* nothing stored */ }   // dark is fixed; drop an old "light"
    document.documentElement.dataset.simTheme = "dark";
  })();
  const TOKENS = ["--bg", "--paper", "--panel", "--soft", "--sunk", "--ink", "--ink-2", "--muted", "--faint", "--line", "--line-2", "--grid",
    "--ember", "--accent", "--accent-line", "--fire", "--o2", "--agent", "--ok", "--warn", "--reduced", "--series-1", "--series-2", "--series-3", "--neutral"];
  function tokenValues() {
    const cs = getComputedStyle(document.documentElement), out = {};
    TOKENS.forEach((n) => { out[n] = cs.getPropertyValue(n).trim().toLowerCase(); });
    return out;
  }
  // Plotly charts were drawn with the token values of the time (mir_doe.js, charts.js): swap each old value for the new one
  function recolourPlots(before, after) {
    if (!window.Plotly) return;
    const map = {};
    TOKENS.forEach((n) => { if (before[n] && after[n] && before[n] !== after[n]) map[before[n]] = after[n]; });
    const swap = (v) => {
      if (typeof v === "string") { const k = v.trim().toLowerCase(); return Object.prototype.hasOwnProperty.call(map, k) ? map[k] : v; }
      if (Array.isArray(v)) return v.map(swap);
      if (v && typeof v === "object") { const o = {}; Object.keys(v).forEach((k) => { if (k[0] !== "_") o[k] = swap(v[k]); }); return o; }
      return v;
    };
    document.querySelectorAll(".js-plotly-plot").forEach((gd) => {
      try { window.Plotly.react(gd, (gd.data || []).map(swap), swap(gd.layout || {})); }   // no config: the chart keeps its own
      catch (e) { /* that chart keeps its colours until it is drawn again */ }
    });
  }
  function setTheme(t) {
    t = t === "light" ? "light" : "dark";
    if (t === theme()) return;
    const before = tokenValues();
    document.documentElement.dataset.simTheme = t;
    recolourPlots(before, tokenValues());
    window.dispatchEvent(new CustomEvent("sim-theme", { detail: t }));
  }
  function mount(root, opts) {
    opts = opts || {};
    const shell = document.createElement("div");
    shell.className = "sim-shell";
    const title = opts.title || TITLES[location.pathname.replace(/\/+$/, "")] || "Main";
    shell.innerHTML =
      `<header class="sim-top">
        <a class="back" href="/">&larr; Start</a><span class="sim-title">${esc(title)}</span><span class="env">${MOON ? esc(MOON.title) : "Mir 1997 &middot; Kvant-1"}</span>${opts.envLabel ? `<span class="env moon">${esc(opts.envLabel)}</span>` : ""}
        <span class="end"><span class="mir-badge mock" id="simMock" hidden>Synthetic data</span>
          <span class="sim-credit-foot">${MOON ? esc(MOON.creditFoot) : "Mir 3D model by tashtego (CC BY-NC 4.0)"}</span>
          <button class="sim-credits-btn" id="simCredits" type="button" aria-haspopup="dialog" aria-expanded="false" aria-controls="simCreditsPop">Credits</button></span>
      </header>
      <aside class="sim-left" aria-label="Run">
        <section class="panel sim-runbox">
          <div class="sim-rowtop">
            <button class="sim-hist" id="simHist" type="button" aria-haspopup="dialog" aria-controls="simDrawer">&#9719; History</button>
            <button class="sim-fold" id="simFold" type="button" aria-label="Collapse the left column" aria-expanded="true" title="Collapse (Ctrl+B)">&laquo;</button>
          </div>
          <div class="sim-mode" id="simMode" role="radiogroup" aria-label="Mode" hidden></div>
          <button class="mir-btn fire" id="runBtn" type="button">&#9654; Run</button>
          <div class="sim-status" id="runStatus" aria-live="polite"></div>
        </section>
        <nav class="sim-saved" id="exp" aria-label="Saved runs"></nav>
        <nav class="panel sim-rail" id="simRail" aria-label="Run (collapsed)">
          <button class="sim-rail-btn sim-unfold" type="button" data-act="unfold" title="Expand (Ctrl+B)" aria-label="Expand the left column">&raquo;</button>
          <button class="sim-rail-btn run" type="button" data-act="run" title="Run" aria-label="Run">&#9654;</button>
          <button class="sim-rail-btn" type="button" data-act="main" title="Main" aria-label="Main">&#8962;</button>
          <button class="sim-rail-btn" type="button" data-act="hist" title="History" aria-label="History" aria-haspopup="dialog">&#9719;</button>
          <div class="sim-rail-dots" id="simRailDots"></div>
        </nav>
      </aside>
      <main class="sim-centre" id="simCentre" data-view="setup"></main>
      <section class="panel sim-chat" id="qa" aria-label="Questions">
      </section>
      <div class="sim-credits" id="simCreditsPop" role="dialog" aria-label="Credits" hidden>
        <h3>Credits</h3>
        ${MOON ? MOON.credits : `        <p>Mir station model: tashtego, <a href="https://sketchfab.com/3d-models/mir-station-with-soyuz-and-progress-docked-bd6ac084ae5645848a67597b17665579" target="_blank" rel="noopener">Sketchfab</a>, CC BY-NC 4.0, modified. Display only.</p>
        <p>Soyuz descent-module interior: Ulysse Cambier, <a href="https://sketchfab.com/3d-models/interior-of-a-soyuz-capsule-descent-module-63255122c44442a4ae614df56d53dce4" target="_blank" rel="noopener">Sketchfab</a>, CC BY 4.0. Display only.</p>
        <p>Flight-test data: NASA PSI. Simulations: Willowisp (FDS 6).</p>`}
      </div>
      <div class="sim-scrim" id="simScrim" hidden></div>
      <aside class="sim-drawer" id="simDrawer" role="dialog" aria-modal="true" aria-label="History" hidden>
        <div class="dh">History<button class="x" id="simDrawerX" type="button" aria-label="Close">&times;</button></div>
        <a class="new" href="/">+ New question</a>
        <div class="filters" id="simHistF" role="group" aria-label="Show"><button class="on" data-f="all" type="button" aria-pressed="true">All</button><button data-f="q" type="button" aria-pressed="false">Questions</button><button data-f="r" type="button" aria-pressed="false">Runs</button></div>
        <div class="hlist" id="simHList"></div>
        <div class="dfoot">Q opens its answer &middot; &#9654; opens its result here</div>
      </aside>`;
    root.appendChild(shell);
    const $ = (id) => shell.querySelector("#" + id);
    const runBtn = $("runBtn"), status = $("runStatus"), list = $("exp"), centre = $("simCentre"), chat = $("qa");
    let last = { main: true, run: null, sweep: null };

    // ---- Credits popover: Esc or a click outside closes it
    const credBtn = $("simCredits"), credPop = $("simCreditsPop");
    const setCredits = (on) => { credPop.hidden = !on; credBtn.setAttribute("aria-expanded", String(on)); };
    credBtn.onclick = (e) => { e.stopPropagation(); setCredits(credPop.hidden); };
    document.addEventListener("click", (e) => { if (!credPop.hidden && !credPop.contains(e.target)) setCredits(false); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !credPop.hidden) { setCredits(false); credBtn.focus(); } });

    // ---- Run box: the mode radios exist only when the sweep popup is on the page
    // opts.runInCentre (Main): the page puts Run, its name box and the status in its own centre (the Setup panel), so the
    // Run box keeps only History and «; no mode radios and no ▶ on the folded rail
    let mode = "current";
    if (opts.runInCentre) {
      shell.classList.add("run-in-centre");
      const rr = shell.querySelector('#simRail [data-act="run"]'); if (rr) rr.remove();
    }
    if (window.MirSweep && !opts.runInCentre) {
      const m = $("simMode"); m.hidden = false;
      m.innerHTML = `<label><input type="radio" name="simMode" value="current" checked> current setup</label>
        <label><input type="radio" name="simMode" value="recommended"> recommended</label>`;
      m.onchange = (e) => { mode = e.target.value; };
    }
    // "recommended" opens the sweep popup over this page; "current setup" is the page's own Run
    runBtn.addEventListener("click", () => {
      if (mode === "recommended" && window.MirSweep) {
        if (typeof opts.onRecommend === "function") opts.onRecommend(); else window.MirSweep.openRecommended(SimState.get());
        return;
      }
      if (typeof opts.onRun === "function") opts.onRun();
    });

    // ---- « folds the left column to a thin rail (» at the top, where « was, to open it again; ▶ Run, ⌂ Main, a dot per run still going);
    // the centre widens into the space. Ctrl+B (⌘B) toggles it too. Remembered in localStorage (App Plan, app-wide rules).
    const FOLD_KEY = "sim-left-folded", rail = $("simRail"), dots = $("simRailDots"), foldBtn = $("simFold");
    function setFolded(on, keep) {
      shell.classList.toggle("left-folded", !!on);
      foldBtn.setAttribute("aria-expanded", String(!on));
      if (keep !== false) { try { localStorage.setItem(FOLD_KEY, on ? "1" : "0"); } catch (e) { /* this page only */ } }
      window.dispatchEvent(new Event("resize"));
    }
    const isFolded = () => shell.classList.contains("left-folded");
    let startFolded = false;
    try { startFolded = localStorage.getItem(FOLD_KEY) === "1"; } catch (e) { /* open */ }
    shell.classList.toggle("left-folded", startFolded);
    foldBtn.setAttribute("aria-expanded", String(!startFolded));
    foldBtn.onclick = () => { setFolded(true); const u = rail.querySelector(".sim-unfold"); if (u) u.focus(); };
    rail.addEventListener("click", (e) => {
      const b = e.target.closest("[data-act], .sim-rail-dot");
      if (!b) return;
      if (b.classList.contains("sim-rail-dot")) { const a = list.querySelector(`.sj-row[data-id="${b.dataset.id}"] .sj-job`); if (a) a.click(); return; }
      if (b.dataset.act === "unfold") { setFolded(false); foldBtn.focus(); }
      else if (b.dataset.act === "run") runBtn.click();
      else if (b.dataset.act === "main") { const m = list.querySelector("a.sim-entry"); if (m) m.click(); }
      else if (b.dataset.act === "hist") openHistory();
    });
    // the rail mirrors the list: ⌂ lights up when Main is open, one dot per run still going (queued or solving)
    function paintRail() {
      const m = list.querySelector("a.sim-entry");
      rail.querySelector('[data-act="main"]').classList.toggle("on", !!(m && m.classList.contains("on")));
      const going = [...list.querySelectorAll(".sj-row.solving, .sj-row.queued")];
      dots.innerHTML = going.map((r) => {
        const nm = r.querySelector(".nm"), st = r.classList.contains("solving") ? "solving" : "queued";
        const name = nm ? nm.textContent : "run";
        return `<button type="button" class="sim-rail-dot ${st}" data-id="${esc(r.dataset.id || "")}" title="${esc(name + " · " + st)}" aria-label="${esc(name + ", " + st)}"></button>`;
      }).join("");
    }
    if (window.MutationObserver) new MutationObserver(paintRail).observe(list, { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });
    document.addEventListener("keydown", (e) => {
      if ((e.key === "b" || e.key === "B") && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) {
        e.preventDefault(); setFolded(!isFolded());
      }
    });

    // ---- History drawer (as on /mir): the questions asked on Start / Ask (the shared workspace) and this page's runs,
    // newest first under Today / Yesterday / Older; All | Questions | Runs. A question opens its answer on the Ask page,
    // a run opens in its tab here. Esc, × or the scrim close it.
    const drawer = $("simDrawer"), scrim = $("simScrim"), hlist = $("simHList");
    let histF = "all", histQs = [], lastFocus = null;
    const loadQs = () => fetch("/api/mir/store").then((r) => (r.ok ? r.json() : null)).then((j) => { histQs = (j && j.history) || []; }, () => { histQs = []; });
    function renderHistory() {
      const runs = typeof opts.historyRuns === "function" ? opts.historyRuns() || [] : [];
      const items = histQs.map((h) => ({ kind: "q", at: (h.at || 0) * 1000, q: h.q, inv: h.inv }))
        .concat(runs.map((r) => ({ kind: "r", at: r.at || 0, r })))
        .filter((i) => histF === "all" || i.kind === histF).sort((a, b) => b.at - a.at);
      if (!items.length) { hlist.innerHTML = `<div class="empty">Your questions and runs show here.</div>`; return; }
      const today = new Date(); today.setHours(0, 0, 0, 0);
      const day = (t) => { const d = new Date(t); d.setHours(0, 0, 0, 0); const n = Math.round((today - d) / 864e5); return n <= 0 ? "Today" : n === 1 ? "Yesterday" : "Older"; };
      let last = "", html = "";
      for (const it of items) {
        const dd = day(it.at);
        if (dd !== last) { last = dd; html += `<div class="day">${dd}</div>`; }
        if (it.kind === "q") html += `<a class="hitem" href="/?ask=${encodeURIComponent(it.q)}${it.inv ? "&inv=" + encodeURIComponent(it.inv) : ""}"><span class="ic">Q</span><span class="tx">${esc(it.q)}</span></a>`;
        else {
          const r = it.r, going = r.status === "queued" || r.status === "solving";
          html += `<button type="button" class="hitem" data-run="${esc(r.id)}" title="${esc(r.name + (r.detail && r.name.indexOf(r.detail) < 0 ? " · " + r.detail : ""))}"><span class="ic r">&#9654;</span><span class="tx">${esc(r.name)} &middot; ${MOON ? esc(MOON.historyLabel) : "Mir"}${r.status === "missing" ? " &middot; not simulated" : ""}</span>${going ? `<span class="bar"><i style="width:${Math.round((r.progress || 0) * 100)}%"></i></span>` : ""}</button>`;
        }
      }
      hlist.innerHTML = html;
    }
    function openHistory() {
      lastFocus = document.activeElement;
      drawer.hidden = false; scrim.hidden = false; renderHistory();
      $("simDrawerX").focus();
      loadQs().then(() => { if (!drawer.hidden) renderHistory(); });
    }
    function closeHistory() {
      if (drawer.hidden) return;
      drawer.hidden = true; scrim.hidden = true;
      if (lastFocus && lastFocus.focus) lastFocus.focus();
    }
    $("simHist").onclick = openHistory;
    $("simDrawerX").onclick = closeHistory;
    scrim.onclick = closeHistory;
    $("simHistF").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-f]");
      if (!b) return;
      histF = b.dataset.f;
      [...$("simHistF").children].forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", String(x === b)); });
      renderHistory();
    });
    hlist.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-run]");
      if (!b) return;
      closeHistory();
      if (typeof opts.onHistoryRun === "function") opts.onHistoryRun(b.dataset.run);
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !drawer.hidden) { e.preventDefault(); closeHistory(); } });

    // ---- Presentation mode (everything ~22 % larger for a projector; same key and storage as ww.js): the P key only,
    // no button in the sim screens' top bar
    const togglePresent = () => {
      const on = !("present" in document.documentElement.dataset);
      if (on) document.documentElement.dataset.present = ""; else delete document.documentElement.dataset.present;
      try { localStorage.setItem("ww-present", on ? "1" : "0"); } catch (e) { /* not persisted */ }
      window.dispatchEvent(new Event("resize"));
    };
    document.addEventListener("keydown", (e) => {
      if ((e.key === "p" || e.key === "P") && !e.metaKey && !e.ctrlKey && !e.altKey && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) togglePresent();
    });

    // ---- saved runs: pinned ⌂ Main, then EXPn (oldest first), then the page's extras
    function entry(href, text, mark, on, handler) {
      const a = document.createElement("a");
      a.className = "sim-entry" + (on ? " on" : ""); a.href = href;
      if (on) a.setAttribute("aria-current", "true");
      a.innerHTML = `<span>${esc(text)}</span>` + (mark ? `<span class="ok">${esc(mark)}</span>` : "");
      if (handler) a.addEventListener("click", (e) => {
        if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        if (handler() === true) e.preventDefault();
      });
      return a;
    }
    function renderSaved(now) {
      if (now) last = now;
      const s = SimState.get();
      list.innerHTML = "";
      list.appendChild(entry(SimState.url(MAIN, Object.assign({}, s, { run: null })), "⌂ Main", "", !!last.main,
        () => (typeof opts.onMain === "function" ? opts.onMain() : false)));
      const sep = document.createElement("div"); sep.className = "sim-sep"; list.appendChild(sep);
      SimState.saved().forEach((e) => {
        list.appendChild(entry(SimState.url(MAIN, Object.assign({}, s, { run: e.run.id })), `EXP${e.n}  ${posText(e)}`, "✓",
          last.run === e.run.id, () => (typeof opts.onOpen === "function" ? opts.onOpen(e) : false)));
      });
      SimState.sweeps().forEach((w) => {
        list.appendChild(entry(SimState.sweepUrl(w.f, s), `SWEEP${w.n} · ${w.runs}`, "✓", last.sweep === w.f));
      });
      (typeof opts.extra === "function" ? opts.extra() : []).forEach((x) => list.appendChild(entry(x.href, x.label, x.mark, !!x.on)));
    }

    // ---- chat: MirQA fills this host (SA-13 replaces it through the same mount point); the context
    // chip sits above its input
    let qa = null;
    if (MOON && MOON.hide.chat) shell.classList.add("no-chat");   // the chat column is not offered: the layout takes its width
    if (window.MirQA && !(MOON && MOON.hide.chat)) {
      qa = window.MirQA.mount(chat, {
        getSettings: opts.getSettings, getContextLabel: opts.getContextLabel, exploreHref: opts.exploreHref,
        initialQuestion: SimState.get().question, autoAsk: !!SimState.get().question,
        extraBody: opts.extraBody, renderCards: opts.renderCards, afterAnswer: opts.afterAnswer, redrawExtra: opts.redrawExtra,
        pipeline: opts.pipeline, renderFinal: opts.renderFinal, welcome: opts.welcome, examples: opts.examples,
      });
      const ta = chat.querySelector("textarea");
      if (ta) { ta.setAttribute("aria-label", "Ask a follow-up"); ta.placeholder = "Ask a follow-up…"; }
    }

    function setMock(on) { $("simMock").hidden = !on; }
    setMock(!!opts.mock);

    return {
      root: shell, centre, runBtn, status, chat, qa, renderSaved, setMock, list, runbox: shell.querySelector(".sim-runbox"),
      mode: () => mode,
      folded: isFolded, setFolded: (on) => setFolded(on), openHistory, closeHistory,
      setView: (v) => { centre.dataset.view = v; },
      setStatus(text, kind) { status.textContent = text || ""; status.className = "sim-status" + (kind ? " " + kind : ""); },
      refreshContext: () => { if (qa) qa.refresh(); },
    };
  }

  window.SimShell = { mount, theme, setTheme };
})();
