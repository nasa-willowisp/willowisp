/* window.MirQA: the chat column for the Mir pages, built on the shared Ask client (window.WWAsk, ask_client.js;
   loaded here when the page has not loaded it).
   MirQA.mount(el, opts) -> {ask(question), refresh()}
     getSettings()      the current sim settings, read at every ask; sent as context with the question (WWAsk.withContext)
     getContextLabel()  the context chip's text ("P2 · CO₂ 20 L/s · fan on", "EXP1 · P2", "SWEEP1 · 8 runs");
                        default: built from getSettings(). refresh() redraws the chip after the page's setup changed.
     initialQuestion    asked at once with autoAsk (not again when the thread already has it),
                        else put in the input
     exploreHref(a)     the "Explore data" target for an answer a = {text, sources, studies, lab}; default a.lab, the
                        Lab on the answer's main study (needs window.WW_DATASETS from /graph/datasets.js, else /lab)
     storageKey         sessionStorage key of the thread (default "mir-qa-thread"), so Main, 4a and DoE share it
     extraBody()        optional: fields merged into the /api/ask body at every ask (Main's Goal A context: {goal})
     pipeline           true: ask /api/sim/ask (rag/sim_pipeline.py) instead; only its "status" lines show while it works,
                        then its "final" response: summary, renderFinal(host, final) (Main: candidates, graph, DAG), the long
                        answer, the citations
     welcome, examples  an empty chat shows the welcome line and the example questions (a click asks one)
     renderFinal(host, final)  with pipeline: draws the final response's candidates, graph and DAG into host
     afterAnswer(t, {question, text, cards})  optional: called once an answer is complete; may return (a promise of)
                        {text?, extra?}: text replaces the answer (Main: the formatted answer), extra is saved with the turn
                        and handed to redrawExtra(t, extra) when the turn is drawn again
     renderCards(t, cards)  optional: draws the answer's proposed runs (the "setup_runs" event) into the turn element t;
                        also called for a saved turn that had cards
   Each ask appends a turn (question bubble, answer with citation links, folded sources, Explore data). Citation
   numbers link to the cited PDF page or PSI table. Fires document event "mir:question" {detail:{question}}. */
(function () {
  "use strict";
  var STYLE_ID = "mqa-style", MAX_TURNS = 20;
  var CSS = [
    ".mqa{display:flex;flex-direction:column;height:100%;min-height:0}",
    ".mqa-thread{flex:1;min-height:0;overflow:auto;padding:12px 14px;font-size:14px;line-height:1.55;color:var(--ink)}",
    ".mqa-turn{margin:0 0 18px}",
    ".mqa-q{margin:0 0 10px auto;max-width:85%;width:fit-content;padding:7px 11px;border-radius:12px 12px 3px 12px;background:var(--sunk);border:1px solid var(--line-2);color:var(--ink);white-space:pre-wrap;word-break:break-word}",
    ".mqa-ans p{margin:0 0 .7em}.mqa-ans ul,.mqa-ans ol{margin:0 0 .7em;padding-left:1.3em}",
    ".mqa-ans h1,.mqa-ans h2,.mqa-ans h3{font-size:15px;margin:.4em 0 .5em}",
    ".mqa-ans pre{overflow:auto;background:var(--sunk);padding:8px;border-radius:6px;font-size:12.5px}",
    ".mqa-ans table{border-collapse:collapse;font-size:13px}.mqa-ans td,.mqa-ans th{border:1px solid var(--line);padding:3px 7px}",
    ".mqa-ans mark{background:var(--accent-soft);color:var(--ink);padding:0 2px;border-radius:3px}",
    ".mqa-cite{display:inline-block;min-width:17px;margin:0 1px;padding:0 4px;border-radius:5px;border:1px solid var(--line-2);background:var(--sunk);color:var(--ink-2);font:500 11px/16px var(--mono,monospace);text-align:center;text-decoration:none;vertical-align:1px}",
    "a.mqa-cite{color:var(--accent);border-color:var(--accent-line)}a.mqa-cite:hover{border-color:var(--accent)}",
    ".mqa-status{color:var(--muted);font-size:13px}",
    ".mqa-hi{margin:auto 0 0;padding:14px 4px;color:var(--ink-2)}",
    ".mqa-hi-t{margin:0 0 10px;font-size:14px;line-height:1.5}",
    ".mqa-ex{display:flex;flex-direction:column;gap:6px;align-items:flex-start}",
    ".mqa-ex button{text-align:left;border:1px solid var(--line-2);background:var(--sunk);color:var(--ink);border-radius:10px;padding:6px 10px;font:inherit;font-size:13px;cursor:pointer}",
    ".mqa-ex button:hover{border-color:var(--accent-line);color:var(--accent)}",
    ".mqa-log{display:grid;gap:3px;margin:0 0 10px;padding:8px 10px;border-radius:8px;background:var(--sunk);font:12px/1.45 var(--mono,monospace);color:var(--ink-2)}",
    ".mqa-step{padding-left:18px;position:relative}",
    ".mqa-step::before{content:'•';position:absolute;left:4px;color:var(--muted)}",
    ".mqa-step.ok::before{content:'✓';left:2px;color:var(--ok)}",
    ".mqa-step.now{color:var(--ink)}",
    ".mqa-step.now::before{content:'›';color:var(--accent)}",
    ".mqa-think{padding-left:18px;color:var(--accent)}",
    ".mqa-think::after{content:'';animation:mqa-dots 1.2s steps(4,end) infinite}",
    "@keyframes mqa-dots{0%{content:''}25%{content:'.'}50%{content:'..'}75%{content:'...'}}",
    ".mqa-logd{margin:0 0 10px;font:12px var(--mono,monospace);color:var(--muted)}",
    ".mqa-logd summary{cursor:pointer}.mqa-logd .mqa-log{margin-top:6px}",
    ".mqa-sum{font-size:14.5px;line-height:1.5;margin:0 0 10px;padding:9px 12px;border-left:3px solid var(--accent);background:var(--sunk);border-radius:0 8px 8px 0}",
    ".mqa-sum p{margin:0}.mqa-sum mark{background:var(--accent-soft);color:var(--ink);padding:0 2px;border-radius:3px}",
    ".mqa-extra{display:grid;gap:12px;margin:0 0 12px;min-width:0}",
    ".mqa-err{color:var(--warn);font-size:13.5px;margin-top:8px}",
    ".mqa-retry{margin-left:8px;font:inherit;font-size:12.5px;background:none;border:1px solid var(--line-2);border-radius:6px;color:var(--ink-2);padding:1px 8px;cursor:pointer}",
    ".mqa-src{margin:10px 0 0;font-size:12.5px;color:var(--muted)}",
    ".mqa-src summary{cursor:pointer;color:var(--muted)}",
    ".mqa-src ol{margin:6px 0 0;padding-left:1.4em}.mqa-src li{margin:2px 0}",
    ".mqa-src a{color:var(--accent)}",
    ".mqa-links{margin-top:10px;font-size:12.5px}",
    ".mqa-explore{display:inline-block;padding:5px 11px;border:1px solid var(--accent-line);border-radius:8px;color:var(--ink);text-decoration:none;font-weight:600;background:var(--accent-soft)}",
    ".mqa-explore:hover{border-color:var(--accent)}.mqa-explore:focus-visible{outline:2px solid var(--accent);outline-offset:2px}",
    ".mqa-foot{flex:none;display:flex;flex-direction:column;gap:8px;padding:10px 12px 12px;border-top:1px solid var(--line)}",
    ".mqa-meta{display:flex;align-items:center;justify-content:space-between;gap:8px;min-width:0}.mqa-meta .mqa-ctx{min-width:0}.mqa-meta .mqa-rp{flex:none;margin-left:auto}",
    ".mqa-av{min-width:0}",
    ".mqa-ctx{align-self:flex-start;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font:500 11.5px/20px var(--mono,monospace);padding:0 9px;border-radius:999px;border:1px solid var(--line-2);background:var(--sunk);color:var(--ink-2)}",
    ".mqa-form{display:flex;align-items:flex-end;gap:6px;padding:4px 4px 4px 12px;border:1px solid var(--line-2);border-radius:20px;background:var(--sunk)}",
    ".mqa-form:focus-within{border-color:var(--accent-line)}",
    ".mqa-form textarea{flex:1;min-width:0;max-height:120px;resize:none;border:0;outline:0;background:transparent;color:var(--ink);font:inherit;font-size:14px;line-height:1.45;padding:6px 0}",
    ".mqa-btn{flex:none;width:32px;height:32px;border-radius:50%;border:1px solid var(--accent-line);background:var(--accent-soft);color:var(--ink);font:600 15px/1 inherit;cursor:pointer}",
    ".mqa-btn:hover{border-color:var(--accent)}.mqa-btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}"
  ].join("\n");

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  // The page a source opens: an official PSI table, or the PDF at its page; "" for a PSI record (no file).
  function sourceHref(s) {
    var path = s && typeof s.path === "string" ? s.path : "";
    var m = path.match(/psi_tables\/([^/]+)\/(.+)$/);
    if (m) return "/psi-table/" + encodeURIComponent(m[1]) + "/" + encodeURIComponent(m[2]);
    if (path) return "/pdf/" + path.split("/").map(encodeURIComponent).join("/") + (s.page != null ? "#page=" + encodeURIComponent(s.page) : "");
    return "";
  }

  // [3], [1, 4], [2-5] -> one small link per cited number (the Ask page's citation syntax). Runs on the rendered
  // answer's text nodes only (never inside a link, code or an attribute), after the HTML was sanitised.
  var CITE = /\[(\d+(?:\s*[,\u2013-]\s*\d+)*)\]/g;
  function citeNums(inner) {
    var nums = [];
    inner.split(/\s*,\s*/).forEach(function (part) {
      var r = part.split(/\s*[\u2013-]\s*/).map(Number);
      if (r.length === 2 && r[1] >= r[0] && r[1] - r[0] < 20) { for (var k = r[0]; k <= r[1]; k++) nums.push(k); }
      else nums.push.apply(nums, r);
    });
    return nums;
  }
  function citeEl(n, sources) {
    var s = null;
    for (var i = 0; i < sources.length; i++) if (sources[i].n === n) { s = sources[i]; break; }
    var href = s ? sourceHref(s) : "", el = document.createElement(href ? "a" : "span");
    el.className = "mqa-cite"; el.textContent = String(n);
    if (s && s.title) el.title = String(s.title);
    if (href) { el.href = href; el.target = "_blank"; el.rel = "noopener"; }
    return el;
  }
  function linkCitations(root, sources) {
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), nodes = [];
    while (walker.nextNode()) {
      var t = walker.currentNode;
      if (!t.parentElement.closest("a, code, pre")) { CITE.lastIndex = 0; if (CITE.test(t.nodeValue)) nodes.push(t); }
    }
    nodes.forEach(function (t) {
      var str = t.nodeValue, frag = document.createDocumentFragment(), last = 0, m;
      CITE.lastIndex = 0;
      while ((m = CITE.exec(str))) {
        frag.appendChild(document.createTextNode(str.slice(last, m.index)));
        citeNums(m[1]).forEach(function (n) { frag.appendChild(citeEl(n, sources)); });
        last = m.index + m[0].length;
      }
      frag.appendChild(document.createTextNode(str.slice(last)));
      t.parentNode.replaceChild(frag, t);
    });
  }

  function render(md) {
    var mark = function (html) { return html.replace(/==(?=\S)([^=<>\n]{2,160}?)==/g, "<mark>$1</mark>"); };
    var html = null;
    try {
      if (window.marked && window.DOMPurify) {
        html = window.DOMPurify.sanitize(mark(typeof window.marked.parse === "function" ? window.marked.parse(md) : window.marked(md)));
      }
    } catch (e) { html = null; }
    return html == null ? "<p>" + esc(md).replace(/\n/g, "<br>") + "</p>" : html;
  }

  // The Lab view for the answer: its diagram's studies first, then studies by how often the cited sources name them.
  function labHref(text, sources, ranked) {
    var sets = window.WW_DATASETS || {}, cited = {}, count = {}, m, rx = /\[(\d+)/g;
    while ((m = rx.exec(text))) cited[+m[1]] = true;
    sources.forEach(function (s) {
      if (cited[s.n]) (s.accessions || []).forEach(function (a) { count[a] = (count[a] || 0) + 1; });
    });
    var accs = ranked.concat(Object.keys(count).sort(function (a, b) { return count[b] - count[a]; }));
    for (var i = 0; i < accs.length; i++) {
      for (var k in sets) if (Object.prototype.hasOwnProperty.call(sets, k) && sets[k] && sets[k].id === accs[i]) return "/lab?d=" + encodeURIComponent(k);
    }
    return "/lab";
  }

  // The Ask client; a page that did not load it gets it loaded once, here.
  var clientP = null;
  function client() {
    if (window.WWAsk) return Promise.resolve(window.WWAsk);
    if (!clientP) {
      clientP = new Promise(function (resolve, reject) {
        var s = document.createElement("script");
        s.src = "/static/ask_client.js";
        s.onload = function () { if (window.WWAsk) resolve(window.WWAsk); else reject(new TypeError("no Ask client")); };
        s.onerror = function () { clientP = null; reject(new TypeError("no Ask client")); };
        document.head.appendChild(s);
      });
    }
    return clientP;
  }

  // The chip's default text: the setup the next question carries.
  function defaultLabel(settings) {
    if (!settings || typeof settings !== "object") return "";
    var d = settings.devices && typeof settings.devices === "object" ? settings.devices : settings, x = d.ext;
    if (!x || !x.position) return "No extinguisher";
    var agent = String(x.agent || "CO2").replace("CO2", "CO₂");
    return x.position + " · " + agent + " " + (x.flow_l_s != null ? x.flow_l_s : 20) + " L/s · fan " + (d.fan_on === false ? "off" : "on");
  }

  function mount(el, opts) {
    opts = opts || {};
    var key = opts.storageKey || (window.SimCase ? window.SimCase.key("mir-qa-thread") : "mir-qa-thread");
    if (!document.getElementById(STYLE_ID)) {
      var st = document.createElement("style"); st.id = STYLE_ID; st.textContent = CSS; document.head.appendChild(st);
    }
    el.innerHTML =
      '<div class="mqa">' +
      '<div class="mqa-thread" aria-live="polite"></div>' +
      '<div class="mqa-foot"><div class="mqa-meta"><span class="mqa-ctx" hidden></span><span class="mqa-rp"></span></div>' +
      '<form class="mqa-form"><textarea rows="1" maxlength="1500" aria-label="Question" placeholder="Ask a follow-up…"></textarea>' +
      '<button class="mqa-btn" type="submit" aria-label="Ask">↑</button></form></div>' +
      "</div>";
    var form = el.querySelector("form"), ta = el.querySelector("textarea"),
        thread = el.querySelector(".mqa-thread"), chip = el.querySelector(".mqa-ctx");
    var ctrl = null, seq = 0, saved = [];
    var AV = function () { return window.AnswerViz || null; };
    if (AV()) { try { AV().replayControl(el.querySelector(".mqa-rp")); } catch (e) { console.error(e); } }

    function settings() {
      try { return opts.getSettings ? opts.getSettings() : null; } catch (e) { return null; }
    }
    function refresh() {
      var label = "";
      try { label = opts.getContextLabel ? opts.getContextLabel() : defaultLabel(settings()); } catch (e) { label = ""; }
      chip.textContent = label || ""; chip.hidden = !label;
    }
    function store() {
      try { sessionStorage.setItem(key, JSON.stringify(saved.slice(-MAX_TURNS))); } catch (e) { /* private mode: thread lives on this page only */ }
    }
    function explore(a) {
      var lab = labHref(a.text, a.sources, a.studies);
      if (opts.exploreHref) { try { return opts.exploreHref({ text: a.text, sources: a.sources, studies: a.studies, lab: lab }) || lab; } catch (e) { return lab; } }
      return lab;
    }

    // One turn's DOM: question bubble, status, answer, error, folded sources, Explore data.
    function turnEl(question) {
      var t = document.createElement("div"); t.className = "mqa-turn";
      t.innerHTML = '<div class="mqa-q"></div><div class="mqa-status" hidden></div><div class="mqa-ans"></div><div class="mqa-av"><div class="mqa-badge"></div><div class="mqa-path" hidden></div><div class="mqa-trace" hidden></div><div class="av-bar mqa-pinbar"></div></div>' +
        '<details class="mqa-src" hidden><summary></summary><ol></ol></details>';
      t.querySelector(".mqa-q").textContent = question;
      thread.appendChild(t);
      return t;
    }
    function drawSources(t, sources) {
      var box = t.querySelector(".mqa-src");
      box.hidden = !sources.length;
      box.querySelector("summary").textContent = "Sources (" + sources.length + ")";
      box.querySelector("ol").innerHTML = sources.map(function (s) {
        var table = /psi_tables\//.test(s.path || ""), href = sourceHref(s);
        var label = esc(s.title || "source") + (s.page != null ? (table ? ", part " : ", p. ") + esc(s.page) : "");
        return '<li value="' + esc(s.n) + '">' + (href ? '<a href="' + href + '" target="_blank" rel="noopener">' + label + "</a>" : label) + "</li>";
      }).join("");
    }
    function drawAnswer(t, text, sources) {
      var a = t.querySelector(".mqa-ans");
      a.innerHTML = text ? render(text) : "";
      linkCitations(a, sources);
    }
    // the answer-path diagram, trace, badge and pin button of a turn (AnswerViz, answer_viz.js); each piece is optional
    function drawPath(t, spec, cards) { var a = AV(); if (a && spec) { try { a.path(t.querySelector(".mqa-path"), spec, cards); } catch (e) { console.error(e); } } }
    function drawTrace(t, steps) { var a = AV(); if (a && steps && steps.length) { try { a.trace(t.querySelector(".mqa-trace"), steps); } catch (e) { console.error(e); } } }
    function drawBadge(t, on) {
      var a = AV(), b = t.querySelector(".mqa-badge");
      if (a && on && b && !b.firstChild) { try { a.badge(b, "No PSI evidence"); } catch (e) { console.error(e); } }
    }
    function drawPin(t, turn) {
      var a = AV(), bar = t.querySelector(".mqa-pinbar");
      if (a && turn && turn.id && bar && !bar.firstChild) { try { a.pinButton(bar, turn, store); } catch (e) { console.error(e); } }
    }
    function drawError(t, msg, question) {
      var d = document.createElement("div"); d.className = "mqa-err"; d.textContent = msg;
      var b = document.createElement("button"); b.type = "button"; b.className = "mqa-retry"; b.textContent = "Retry";
      b.onclick = function () { ask(question); };
      d.appendChild(b);
      t.insertBefore(d, t.querySelector(".mqa-src"));
    }
    function drawLink(t, href) {
      var l = document.createElement("div"); l.className = "mqa-links";
      l.innerHTML = '<a class="mqa-explore" href="' + esc(window.SimCase ? window.SimCase.url(href) : href) + '" target="_blank" rel="noopener">Explore data &#9656;</a>';
      t.appendChild(l);
    }
    function redraw(rec) {   // a saved turn, drawn again without asking
      var t = turnEl(rec.q), sources = Array.isArray(rec.sources) ? rec.sources : [];
      drawSources(t, sources);
      drawAnswer(t, rec.text || "", sources);
      if (rec.error) drawError(t, rec.error, rec.q);
      if (rec.text && rec.href) drawLink(t, rec.href);
      drawPath(t, rec.path, rec.cards);
      drawTrace(t, rec.trace);
      drawBadge(t, rec.noPsi);
      if (rec.text) drawPin(t, rec.turn);
      if (opts.renderCards && Array.isArray(rec.cards) && rec.cards.length) { try { opts.renderCards(t, rec.cards); } catch (e) { console.error(e); } }
      if (opts.redrawExtra && rec.extra) { try { opts.redrawExtra(t, rec.extra); } catch (e) { console.error(e); } }
    }

    function ask(question) {
      question = String(question == null ? "" : question).trim();
      if (!question) return;
      if (ctrl) { try { ctrl.abort(); } catch (e) { /* ignore */ } }
      ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
      var mine = ++seq, live = function () { return mine === seq; };
      ta.value = "";
      refresh();
      try { document.dispatchEvent(new CustomEvent("mir:question", { detail: { question: question } })); } catch (e) { /* ignore */ }

      var hello = thread.querySelector(".mqa-hi"); if (hello) hello.remove();   // the greeting goes once a question is asked
      var t = turnEl(question), statusEl = t.querySelector(".mqa-status");
      statusEl.textContent = "Searching PSI datasets…"; statusEl.hidden = false;
      thread.scrollTop += t.getBoundingClientRect().top - thread.getBoundingClientRect().top - 8;   // the new turn at the top, page not scrolled

      var text = "", sources = [], studies = [], cards = [], paintQueued = false;
      var turn = null, pathSpec = null, steps = [], noPsi = false;
      function paint() { paintQueued = false; if (live()) drawAnswer(t, text, sources); }
      function dropStatus() { if (statusEl.parentNode) statusEl.remove(); }
      function setSources(list) { sources = Array.isArray(list) ? list : []; drawSources(t, sources); if (text) paint(); }
      var errors = [];
      function fail(msg) { dropStatus(); errors.push(msg); drawError(t, msg, question); }
      function save(href) {
        var rec = { q: question, text: text, sources: sources, error: errors.join(" "), href: href || "", cards: cards,
          path: pathSpec, trace: steps, noPsi: noPsi, turn: turn };
        saved.push(rec);
        store();
        return rec;
      }
      var on = {
        sources: function (d) { if (!live()) return; setSources(d); statusEl.textContent = "Searching PSI datasets… " + sources.length + " excerpts found"; },
        more_sources: function (d) { if (live()) setSources(d); },
        delta: function (d) {
          if (!live()) return;
          text += typeof d === "string" ? d : "";
          dropStatus();
          if (!paintQueued) { paintQueued = true; requestAnimationFrame(paint); }
        },
        chart: function (d) {
          if (live() && d && d.type === "answer_path") {
            studies = (d.studies || []).map(function (u) { return u && u.id; }).filter(Boolean);
            pathSpec = d; drawPath(t, d, cards);
          }
        },
        turn: function (d) { if (live() && d && d.id) turn = { id: d.id, key: d.key, pinned: !!d.pinned }; },
        trace: function (d) { if (live() && d) { steps.push(d); drawTrace(t, steps); } },
        sendback: function () {   // the model is asked again: drop the text streamed so far, keep the sources
          if (!live()) return;
          text = "";
          drawAnswer(t, "", sources);
          statusEl.textContent = "checking PSI evidence\u2026"; statusEl.hidden = false;
          t.insertBefore(statusEl, t.querySelector(".mqa-ans"));
        },
        no_psi: function () { if (live()) { noPsi = true; drawBadge(t, true); } },
        setup_runs: function (d) {
          if (!live()) return;
          if (!opts.renderCards) { cards = Array.isArray(d) ? d : []; drawPath(t, pathSpec, cards); return; }
          cards = Array.isArray(d) ? d : [];
          dropStatus();
          try { opts.renderCards(t, cards); } catch (e) { console.error(e); }
          drawPath(t, pathSpec, cards);
        },
        error: function (d) { if (live()) fail(typeof d === "string" ? d : "The answer failed."); },
        // pipeline mode (opts.pipeline, /api/sim/ask): progress lines while the agents work, then one final response
        status: function (d) { if (live() && typeof d === "string") logLine(d); },
        final: function (d) { if (live() && d && typeof d === "object") final = d; }
      };
      var final = null, logEl = null, logN = 0, t0 = Date.now();
      // the agents' steps as a log, like a coding assistant's: done lines ticked, the newest one still going
      function logLine(msg) {
        if (!logEl) {
          logEl = document.createElement("div"); logEl.className = "mqa-log";
          statusEl.hidden = true; statusEl.after(logEl);
        }
        var prev = logEl.querySelector(".now");
        if (prev) prev.classList.remove("now");
        var done = /^Done:/.test(msg), li = document.createElement("div");
        li.className = "mqa-step" + (done ? " ok" : " now");
        li.textContent = done ? msg.replace(/^Done:\s*/, "Done: ") : msg;
        logEl.appendChild(li); logN++;
        var th = logEl.querySelector(".mqa-think"); if (th) th.remove();
        th = document.createElement("div"); th.className = "mqa-think"; th.textContent = "Thinking"; logEl.appendChild(th);
      }
      function foldLog() {   // once the answer is shown: "Worked for 74 s · 9 steps", the log folded inside
        if (!logEl) return;
        var th = logEl.querySelector(".mqa-think"); if (th) th.remove();
        logEl.querySelectorAll(".now").forEach(function (e) { e.classList.remove("now"); e.classList.add("ok"); });
        var d = document.createElement("details"); d.className = "mqa-logd";
        var sm = document.createElement("summary"); sm.textContent = "Worked for " + Math.round((Date.now() - t0) / 1000) + " s · " + logN + " steps";
        d.appendChild(sm); logEl.replaceWith(d); d.appendChild(logEl);
      }
      function drawFinal(f) {   // summary, the page's extras (candidates, graph, DAG), the long answer, the citations
        sources = Array.isArray(f.sources) ? f.sources : [];
        text = String(f.answer || "");
        var sum = document.createElement("div"); sum.className = "mqa-sum";   // not .mqa-ans: drawAnswer writes into the first .mqa-ans
        sum.innerHTML = f.summary ? render(f.summary) : ""; linkCitations(sum, sources);
        var extra = document.createElement("div"); extra.className = "mqa-extra";
        var ans = t.querySelector(".mqa-ans");
        ans.before(sum); ans.before(extra);
        if (opts.renderFinal) { try { opts.renderFinal(extra, f); } catch (e) { console.error(e); } }
        if (text) { drawAnswer(t, text, sources); ans.classList.add("mqa-long"); }
        drawSources(t, sources);
        if (f.note) { var n = document.createElement("div"); n.className = "mqa-status"; n.textContent = f.note; t.appendChild(n); }
      }

      var signal = ctrl ? ctrl.signal : undefined;
      client()
        .then(function (A) {
          var body = { question: A.withContext(question, settings()), include_tests: true };
          if (opts.extraBody) { try { Object.assign(body, opts.extraBody() || {}); } catch (e) { console.error(e); } }
          return A.stream(body, on, { signal: signal, url: opts.pipeline ? "/api/sim/ask" : undefined });
        })
        .then(function () {
          if (!live()) return;
          dropStatus();
          if (opts.pipeline) {   // nothing was shown while the agents worked: the final response, in its order
            foldLog();
            if (final) drawFinal(final);
            else if (!errors.length) fail("The assistant gave no answer.");
            save("");
            return;
          }
          var href = "";
          if (text) {
            paint();
            href = explore({ text: text, sources: sources, studies: studies });
            drawLink(t, href);
            drawPin(t, turn);
          }
          var rec = save(href);
          // the second pass (Main: the answer's candidates as the first row, sim_candidates.py); kept with the turn
          if (text && opts.afterAnswer) {
            Promise.resolve().then(function () { return opts.afterAnswer(t, { question: question, text: text, cards: cards }); })
              .then(function (r) {
                if (!r) return;
                if (typeof r.text === "string" && r.text.trim()) { rec.raw = rec.text; rec.text = r.text; drawAnswer(t, r.text, sources); }   // the formatted answer
                if (r.extra) rec.extra = r.extra;
                store();
              }, function (e) { console.error(e); });
          }
        }, function (e) {
          if (e && e.name === "AbortError") {   // replaced by a newer question: drop the turn if it showed no answer yet
            if (!live() && !t.querySelector(".mqa-ans").textContent) t.remove(); else dropStatus();
            return;
          }
          if (!live()) { dropStatus(); return; }
          if (ctrl) { try { ctrl.abort(); } catch (x) { /* ignore */ } }   // stop reading a stream that failed half way
          if (text) paint();
          var missing = !text && e && (e.status === 404 || e.status === 405 || e instanceof TypeError);
          fail(missing ? "Answers are not available on this server."
            : "The answer could not be loaded: " + (e && e.message ? e.message : "unknown error"));
          save("");
        });
    }

    // Every visit starts with an empty chat: earlier turns are not brought back (turns still go to sessionStorage, so a
    // later version can choose to restore them)
    try { sessionStorage.removeItem(key); } catch (e) { /* nothing stored */ }
    saved = [];
    if (!Array.isArray(saved)) saved = [];
    saved.forEach(function (rec) { if (rec && rec.q) redraw(rec); });
    thread.scrollTop = thread.scrollHeight;
    // an empty chat greets the user: a line and a few questions to click (opts.welcome, opts.examples)
    if (!thread.children.length && (opts.welcome || (opts.examples || []).length)) {
      var hi = document.createElement("div"); hi.className = "mqa-hi";
      hi.innerHTML = '<p class="mqa-hi-t"></p><div class="mqa-ex"></div>';
      hi.querySelector(".mqa-hi-t").textContent = opts.welcome || "Ask anything.";
      (opts.examples || []).forEach(function (q) {
        var b = document.createElement("button"); b.type = "button"; b.textContent = q;
        b.onclick = function () { ask(q); };
        hi.querySelector(".mqa-ex").appendChild(b);
      });
      thread.appendChild(hi);
    }
    refresh();

    form.addEventListener("submit", function (e) { e.preventDefault(); ask(ta.value); });
    ta.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(ta.value); }
    });
    ta.addEventListener("focus", refresh);
    var q0 = String(opts.initialQuestion || "").trim();
    if (q0) {
      var seen = saved.some(function (rec) { return rec && rec.q === q0; });   // a reload or a way back does not ask it again
      if (opts.autoAsk && !seen) setTimeout(function () { ask(q0); }, 0);
      else if (!opts.autoAsk) ta.value = q0;
    }
    return { ask: ask, refresh: refresh };
  }

  window.MirQA = { mount: mount };
})();
