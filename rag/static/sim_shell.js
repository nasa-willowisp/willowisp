// Shared frame of the Mir sim screens (global SimShell): the top bar, the left column (Run box and
// saved runs) and the chat column; the page fills the centre. Main, a single run and DoE all call it.
// Classic script; load after sim_state.js (and mir_qa.js when the chat should work); layout is in mir.css.
//
//   const sh = SimShell.mount(document.body, {onMain, onOpen, onRun, onRecommended, extra, getSettings, mock});
//   sh.centre      the <main class="sim-centre" data-view="setup|run|sweep"> the page fills
//   sh.runBtn      #runBtn          sh.status   #runStatus (setStatus(text, "ok"|"warn"|""))
//   sh.runbox      the Run box section (a page may add fields above #runBtn: sh.runBtn.before(el))
//   sh.list        #exp, the left list; a page that draws its own entries (Main's jobs, sim_jobs.js) fills it itself
//   sh.mode()      "current" | "recommended" ("recommended" exists only when window.MirSweep is loaded)
//   sh.setView(v)  sets the centre's data-view
//   sh.renderSaved({main: bool, run: id|null, sweep: encoded f|null})   SWEEPn entries come from SimState.sweeps()   redraws the left list
//   sh.refreshContext()   redraws the chat's context chip (its text comes from opts.getContextLabel)
//   sh.setMock(bool)   Synthetic data badge
//   sh.qa          MirQA handle ({ask}) or null
//
// Options. onMain() / onOpen(entry): called on a plain click of the pinned ⌂ Main entry / an EXPn
// entry; return true when the page handled it without a reload (the click's default is prevented).
// Without a handler the entry is an ordinary link carrying the setup in ?s=, so it works from any sim page.
// onRun(): the Run button in "current setup" mode; onRecommended(): the Run button in "recommended" mode (without it,
// MirSweep.openRecommended). extra(): more list entries [{label, href, on, mark}].
// title: the screen name in the top bar (default from the path: Main, Sweep, Dashboard).
// getSettings(): what the chat sends with a question (see mir_qa.js). mock: show the badge at once.
// getContextLabel(): text of the context chip, which MirQA draws above the chat input (mir_qa.js).
// exploreHref(a): the "Explore data" target of an answer; default is the Lab (mir_qa.js). DoE passes its own.
(function () {
  "use strict";
  const esc = SimState.esc;
  const MAIN = "/mir/main";
  const TITLES = { "/mir/main": "Main", "/mir/doe": "Sweep", "/mir/dashboard": "Dashboard" };

  const posText = (e) => (e.devices && e.devices.ext ? e.devices.ext.position : "none");

  function mount(root, opts) {
    opts = opts || {};
    const shell = document.createElement("div");
    shell.className = "sim-shell";
    const title = opts.title || TITLES[location.pathname.replace(/\/+$/, "")] || "Main";
    shell.innerHTML =
      `<header class="sim-top">
        <a class="back" href="/">&larr; Start</a><span class="sim-title">${esc(title)}</span><span class="env">Mir 1997 &middot; Kvant-1</span>
        <span class="end"><span class="mir-badge mock" id="simMock" hidden>Synthetic data</span>
        <button class="btn present-btn" type="button" title="Presentation mode (P)">Present</button></span>
      </header>
      <aside class="sim-left" aria-label="Run">
        <section class="panel sim-runbox">
          <div class="sim-mode" id="simMode" role="radiogroup" aria-label="Mode" hidden></div>
          <button class="mir-btn fire" id="runBtn" type="button">&#9654; Run</button>
          <div class="sim-status" id="runStatus" aria-live="polite"></div>
        </section>
        <nav class="sim-saved" id="exp" aria-label="Saved runs"></nav>
      </aside>
      <main class="sim-centre" id="simCentre" data-view="setup"></main>
      <section class="panel sim-chat" id="qa" aria-label="Questions">
      </section>`;
    root.appendChild(shell);
    const $ = (id) => shell.querySelector("#" + id);
    const runBtn = $("runBtn"), status = $("runStatus"), list = $("exp"), centre = $("simCentre"), chat = $("qa");
    let last = { main: true, run: null, sweep: null };

    // ---- Run box: the mode radios exist only when the sweep popup is on the page
    let mode = "current";
    if (window.MirSweep) {
      const m = $("simMode"); m.hidden = false;
      m.innerHTML = `<label><input type="radio" name="simMode" value="current" checked> current setup</label>
        <label><input type="radio" name="simMode" value="recommended"> recommended</label>`;
      m.onchange = (e) => { mode = e.target.value; };
    }
    // "recommended" is the page's onRecommended (Main: the helper plan, sim_helper.js), else the sweep popup;
    // "current setup" is the page's own Run
    runBtn.addEventListener("click", () => {
      if (mode === "recommended" && typeof opts.onRecommended === "function") { opts.onRecommended(); return; }
      if (mode === "recommended" && window.MirSweep) { window.MirSweep.openRecommended(SimState.get()); return; }
      if (typeof opts.onRun === "function") opts.onRun();
    });

    // ---- Present (same key and storage as ww.js)
    const presentBtn = shell.querySelector(".present-btn");
    const syncPresent = () => presentBtn.classList.toggle("on", "present" in document.documentElement.dataset);
    const togglePresent = () => {
      const on = !("present" in document.documentElement.dataset);
      if (on) document.documentElement.dataset.present = ""; else delete document.documentElement.dataset.present;
      try { localStorage.setItem("ww-present", on ? "1" : "0"); } catch (e) { /* not persisted */ }
      syncPresent(); window.dispatchEvent(new Event("resize"));
    };
    presentBtn.onclick = togglePresent; syncPresent();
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
    if (window.MirQA) {
      qa = window.MirQA.mount(chat, {
        getSettings: opts.getSettings, getContextLabel: opts.getContextLabel, exploreHref: opts.exploreHref,
        initialQuestion: SimState.get().question, autoAsk: !!SimState.get().question,
      });
      const ta = chat.querySelector("textarea");
      if (ta) { ta.setAttribute("aria-label", "Ask a follow-up"); ta.placeholder = "Ask a follow-up…"; }
    }

    function setMock(on) { $("simMock").hidden = !on; }
    setMock(!!opts.mock);

    return {
      root: shell, centre, runBtn, status, chat, qa, renderSaved, setMock, list, runbox: shell.querySelector(".sim-runbox"),
      mode: () => mode,
      setView: (v) => { centre.dataset.view = v; },
      setStatus(text, kind) { status.textContent = text || ""; status.className = "sim-status" + (kind ? " " + kind : ""); },
      refreshContext: () => { if (qa) qa.refresh(); },
    };
  }

  window.SimShell = { mount };
})();
