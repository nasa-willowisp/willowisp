/* window.MirQA: the Q&A panel for the Mir pages, built on the shared Ask client (window.WWAsk, ask_client.js;
   loaded here when the page has not loaded it).
   MirQA.mount(el, {getSettings, initialQuestion, autoAsk}) -> {ask(question)}
     getSettings()   the current sim settings, called at every ask; sent as context with the question (WWAsk.withContext)
     initialQuestion fills the box; with autoAsk it is asked at once
   Citation numbers link to the cited PDF page or PSI table; "Explore data" opens the Lab on the answer's main study
   (needs window.WW_DATASETS from /graph/datasets.js, else the plain Lab). Fires document event "mir:question"
   {detail:{question}} on every ask. */
(function () {
  "use strict";
  var STYLE_ID = "mqa-style";
  var CSS = [
    ".mqa{display:flex;flex-direction:column;height:100%;min-height:0}",
    ".mqa-form{display:flex;gap:8px;align-items:flex-end;padding:12px 14px;border-bottom:1px solid var(--line)}",
    ".mqa-form textarea{flex:1;min-width:0;min-height:40px;resize:vertical;box-sizing:border-box;background:var(--sunk);color:var(--ink);border:1px solid var(--line-2);border-radius:8px;padding:9px 10px;font:inherit;font-size:14px;line-height:1.45}",
    ".mqa-form textarea:focus-visible{outline:2px solid var(--accent);outline-offset:1px}",
    ".mqa-btn{font:inherit;font-size:13.5px;font-weight:600;padding:8px 16px;border-radius:8px;border:1px solid var(--accent-line);background:var(--accent-soft);color:var(--ink);cursor:pointer}",
    ".mqa-btn:hover{border-color:var(--accent)}.mqa-btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}",
    ".mqa-btn[disabled]{opacity:.5;cursor:default}",
    ".mqa-out{flex:1;min-height:0;overflow:auto;padding:12px 14px;font-size:14px;line-height:1.55;color:var(--ink)}",
    ".mqa-q{font-weight:600;margin:0 0 8px;color:var(--ink-2)}",
    ".mqa-ans p{margin:0 0 .7em}.mqa-ans ul,.mqa-ans ol{margin:0 0 .7em;padding-left:1.3em}",
    ".mqa-ans pre{overflow:auto;background:var(--sunk);padding:8px;border-radius:6px;font-size:12.5px}",
    ".mqa-ans table{border-collapse:collapse;font-size:13px}.mqa-ans td,.mqa-ans th{border:1px solid var(--line);padding:3px 7px}",
    ".mqa-ans mark{background:var(--accent-soft);color:var(--ink);padding:0 2px;border-radius:3px}",
    ".mqa-cite{display:inline-block;min-width:17px;margin:0 1px;padding:0 4px;border-radius:5px;border:1px solid var(--line-2);background:var(--sunk);color:var(--ink-2);font:500 11px/16px var(--mono,monospace);text-align:center;text-decoration:none;vertical-align:1px}",
    "a.mqa-cite{color:var(--accent);border-color:var(--accent-line)}a.mqa-cite:hover{border-color:var(--accent)}",
    ".mqa-status{color:var(--muted);font-size:13px}",
    ".mqa-err{color:var(--warn);font-size:13.5px;margin-top:8px}",
    ".mqa-src{margin:12px 0 0;padding:10px 0 0;border-top:1px solid var(--line);font-size:12.5px;color:var(--muted)}",
    ".mqa-src ol{margin:0;padding-left:1.4em}.mqa-src li{margin:2px 0}",
    ".mqa-src a{color:var(--accent)}",
    ".mqa-links{margin-top:12px;font-size:12.5px}",
    ".mqa-explore{display:inline-block;padding:6px 12px;border:1px solid var(--accent-line);border-radius:8px;color:var(--ink);text-decoration:none;font-weight:600;background:var(--accent-soft)}",
    ".mqa-explore:hover{border-color:var(--accent)}.mqa-explore:focus-visible{outline:2px solid var(--accent);outline-offset:2px}"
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

  function mount(el, opts) {
    opts = opts || {};
    if (!document.getElementById(STYLE_ID)) {
      var st = document.createElement("style"); st.id = STYLE_ID; st.textContent = CSS; document.head.appendChild(st);
    }
    el.innerHTML =
      '<div class="mqa">' +
      '<form class="mqa-form">' +
      '<textarea rows="2" maxlength="1500" aria-label="Question" placeholder="Ask about this fire"></textarea>' +
      '<button class="mqa-btn" type="submit">Ask</button></form>' +
      '<div class="mqa-out" aria-live="polite"></div>' +
      "</div>";
    var form = el.querySelector("form"), ta = el.querySelector("textarea"),
        btn = el.querySelector(".mqa-btn"), out = el.querySelector(".mqa-out");
    var ctrl = null, seq = 0;

    function ask(question) {
      question = String(question == null ? "" : question).trim();
      if (!question) return;
      if (ctrl) { try { ctrl.abort(); } catch (e) { /* ignore */ } }
      ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
      var mine = ++seq, live = function () { return mine === seq; };
      ta.value = question;
      try { document.dispatchEvent(new CustomEvent("mir:question", { detail: { question: question } })); } catch (e) { /* ignore */ }

      out.innerHTML = '<p class="mqa-q"></p><div class="mqa-status">Searching…</div>' +
        '<div class="mqa-ans"></div><div class="mqa-src" hidden></div>';
      out.querySelector(".mqa-q").textContent = question;
      var statusEl = out.querySelector(".mqa-status"), ansEl = out.querySelector(".mqa-ans"), srcEl = out.querySelector(".mqa-src");
      btn.disabled = true;

      var text = "", sources = [], ranked = [], paintQueued = false;
      function paint() { paintQueued = false; if (!live()) return; ansEl.innerHTML = render(text); linkCitations(ansEl, sources); }
      function dropStatus() { if (statusEl.parentNode) statusEl.remove(); }
      function showSources(list) {
        sources = Array.isArray(list) ? list : [];
        srcEl.hidden = !sources.length;
        srcEl.innerHTML = "<ol>" + sources.map(function (s) {
          var table = /psi_tables\//.test(s.path || ""), href = sourceHref(s);
          var label = esc(s.title || "source") + (s.page != null ? (table ? ", part " : ", p. ") + esc(s.page) : "");
          return '<li value="' + esc(s.n) + '">' + (href ? '<a href="' + href + '" target="_blank" rel="noopener">' + label + "</a>" : label) + "</li>";
        }).join("") + "</ol>";
        if (text) paint();
      }
      function showError(msg) {
        dropStatus();
        var d = document.createElement("div"); d.className = "mqa-err"; d.textContent = msg; out.insertBefore(d, srcEl);
      }
      var on = {
        sources: function (d) { if (!live()) return; showSources(d); statusEl.textContent = "Reading " + sources.length + " excerpts…"; },
        more_sources: function (d) { if (live()) showSources(d); },
        delta: function (d) {
          if (!live()) return;
          text += typeof d === "string" ? d : "";
          dropStatus();
          if (!paintQueued) { paintQueued = true; requestAnimationFrame(paint); }
        },
        chart: function (d) {
          if (live() && d && d.type === "answer_path") ranked = (d.studies || []).map(function (u) { return u && u.id; }).filter(Boolean);
        },
        error: function (d) { if (live()) showError(typeof d === "string" ? d : "The answer failed."); }
      };

      var signal = ctrl ? ctrl.signal : undefined;
      client()
        .then(function (A) { return A.stream({ question: A.withContext(question, settings()), include_tests: true }, on, { signal: signal }); })
        .then(function () {
          if (!live()) return;
          dropStatus();
          if (text) {
            paint();
            var l = document.createElement("div"); l.className = "mqa-links";
            l.innerHTML = '<a class="mqa-explore" href="' + labHref(text, sources, ranked) + '" target="_blank" rel="noopener">Explore data &#9656;</a>';
            out.appendChild(l);
          }
        }, function (e) {
          if (!live() || (e && e.name === "AbortError")) return;
          if (ctrl) { try { ctrl.abort(); } catch (x) { /* ignore */ } }   // stop reading a stream that failed half way
          if (text) paint();
          var missing = !text && e && (e.status === 404 || e.status === 405 || e instanceof TypeError);
          showError(missing ? "Answers are not available on this server."
            : "The answer could not be loaded: " + (e && e.message ? e.message : "unknown error"));
        })
        .then(function () { if (live()) btn.disabled = false; });
    }

    function settings() {
      try { return opts.getSettings ? opts.getSettings() : null; } catch (e) { return null; }
    }

    form.addEventListener("submit", function (e) { e.preventDefault(); ask(ta.value); });
    ta.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); ask(ta.value); }
    });
    if (opts.initialQuestion) {
      ta.value = opts.initialQuestion;
      if (opts.autoAsk) setTimeout(function () { ask(opts.initialQuestion); }, 0);
    }
    return { ask: ask };
  }

  window.MirQA = { mount: mount };
})();
