/* window.MirQA: "Ask the NASA data" panel for the Mir pages.
   MirQA.mount(el, {getSettings, initialQuestion, autoAsk}) -> {ask(question)}
   Streams POST /api/ask (SSE: sources, more_sources, delta, chart, tests, error, cached, done).
   Fires document event "mir:question" {detail:{question}} on every ask. */
(function () {
  "use strict";
  var STYLE_ID = "mqa-style";
  var CSS = [
    ".mqa{display:flex;flex-direction:column;height:100%;min-height:0}",
    ".mqa-form{display:flex;flex-direction:column;gap:8px;padding:12px 14px;border-bottom:1px solid var(--line)}",
    ".mqa-form textarea{width:100%;min-height:64px;resize:vertical;box-sizing:border-box;background:var(--sunk);color:var(--ink);border:1px solid var(--line-2);border-radius:8px;padding:9px 10px;font:inherit;font-size:14px;line-height:1.45}",
    ".mqa-form textarea:focus-visible{outline:2px solid var(--accent);outline-offset:1px}",
    ".mqa-row{display:flex;align-items:center;gap:10px;justify-content:space-between}",
    ".mqa-hint{font-size:12px;color:var(--muted)}",
    ".mqa-btn{font:inherit;font-size:13.5px;font-weight:600;padding:7px 16px;border-radius:8px;border:1px solid var(--accent-line);background:var(--accent-soft);color:var(--ink);cursor:pointer}",
    ".mqa-btn:hover{border-color:var(--accent)}.mqa-btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}",
    ".mqa-btn[disabled]{opacity:.5;cursor:default}",
    ".mqa-out{flex:1;min-height:0;overflow:auto;padding:12px 14px;font-size:14px;line-height:1.55;color:var(--ink)}",
    ".mqa-empty{color:var(--muted);font-size:13.5px}",
    ".mqa-q{font-weight:600;margin:0 0 8px;color:var(--ink-2)}",
    ".mqa-ans p{margin:0 0 .7em}.mqa-ans ul,.mqa-ans ol{margin:0 0 .7em;padding-left:1.3em}",
    ".mqa-ans pre{overflow:auto;background:var(--sunk);padding:8px;border-radius:6px;font-size:12.5px}",
    ".mqa-ans table{border-collapse:collapse;font-size:13px}.mqa-ans td,.mqa-ans th{border:1px solid var(--line);padding:3px 7px}",
    ".mqa-status{color:var(--muted);font-size:13px}",
    ".mqa-err{color:var(--warn);font-size:13.5px;margin-top:8px}",
    ".mqa-src{margin:12px 0 0;padding:10px 0 0;border-top:1px solid var(--line);font-size:12.5px;color:var(--muted)}",
    ".mqa-src h3{margin:0 0 4px;font-size:11px;letter-spacing:.08em;text-transform:uppercase;font-weight:600;color:var(--faint)}",
    ".mqa-src ol{margin:0;padding-left:1.4em}.mqa-src li{margin:2px 0}",
    ".mqa-src a{color:var(--accent)}",
    ".mqa-links{display:flex;align-items:center;gap:14px;margin-top:12px;font-size:12.5px}",
    ".mqa-links .mqa-explore{display:inline-block;padding:6px 12px;border:1px solid var(--accent-line);border-radius:8px;color:var(--ink);text-decoration:none;font-weight:600;background:var(--accent-soft)}",
    ".mqa-links a:focus-visible{outline:2px solid var(--accent);outline-offset:2px}",
    ".mqa-links .mqa-all{color:var(--muted)}"
  ].join("\n");

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function contextSuffix(getSettings) {
    var s = null;
    try { s = getSettings && getSettings(); } catch (e) { s = null; }
    if (!s || typeof s !== "object") return "";
    var parts = [];
    parts.push(s.env === "moon" ? "Moon Base what-if (30% O2 at 70.3 kPa)" : "Mir Kvant-1 oxygen-candle fire simulation");
    var x = s.ext;
    parts.push(x && x.position ? "extinguisher " + x.position + " " + x.agent + " " + x.flow_l_s + " L/s" : "no extinguisher");
    if (s.fan_on != null) parts.push("cabin fan " + (s.fan_on ? "on" : "off"));
    if (s.hrr_kw != null) parts.push("fire " + s.hrr_kw + " kW");
    return " [Context: " + parts.join("; ") + "]";
  }

  function render(md) {
    var html;
    try {
      if (window.marked && window.DOMPurify) {
        var raw = typeof window.marked.parse === "function" ? window.marked.parse(md) : window.marked(md);
        return window.DOMPurify.sanitize(raw);
      }
    } catch (e) { /* fall through */ }
    html = esc(md).replace(/\n/g, "<br>");
    return "<p>" + html + "</p>";
  }

  function mount(el, opts) {
    opts = opts || {};
    if (!document.getElementById(STYLE_ID)) {
      var st = document.createElement("style"); st.id = STYLE_ID; st.textContent = CSS; document.head.appendChild(st);
    }
    el.innerHTML =
      '<div class="mqa">' +
      '<form class="mqa-form" aria-label="Ask the NASA data">' +
      '<label class="mqa-hint" for="mqa-input">Ask the NASA data</label>' +
      '<textarea id="mqa-input" rows="2" maxlength="1500" placeholder="e.g. Where should the extinguisher sit?"></textarea>' +
      '<div class="mqa-row"><span class="mqa-hint">Answers cite NASA flight and PSI data</span>' +
      '<button class="mqa-btn" type="submit">Ask</button></div></form>' +
      '<div class="mqa-out" aria-live="polite"><div class="mqa-empty">Ask a question about fire in space. Answers are built from NASA experiment data and papers.</div></div>' +
      '</div>';
    var form = el.querySelector("form"), ta = el.querySelector("textarea"),
        btn = el.querySelector(".mqa-btn"), out = el.querySelector(".mqa-out");
    var ctrl = null;

    function sourceLink(s) {
      var label = esc(s.title || "source") + (s.page != null ? ", p. " + esc(s.page) : "");
      var path = typeof s.path === "string" ? s.path : "";
      var m = path.match(/psi_tables\/([^/]+)\/(.+)$/);
      var href = "";
      if (m) href = "/psi-table/" + encodeURIComponent(m[1]) + "/" + encodeURIComponent(m[2]);
      else if (path) href = "/pdf/" + path.split("/").map(encodeURIComponent).join("/") + (s.page != null ? "#page=" + encodeURIComponent(s.page) : "");
      return href ? '<a href="' + href + '" target="_blank" rel="noopener">' + label + "</a>" : label;
    }

    function ask(question) {
      question = String(question == null ? "" : question).trim();
      if (!question) return;
      if (ctrl) { try { ctrl.abort(); } catch (e) { /* ignore */ } }
      ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
      var mine = ctrl;
      ta.value = question;
      try { document.dispatchEvent(new CustomEvent("mir:question", { detail: { question: question } })); } catch (e) { /* ignore */ }

      out.innerHTML = '<p class="mqa-q"></p><div class="mqa-status">Reading the NASA data...</div>' +
        '<div class="mqa-ans"></div><div class="mqa-src" hidden></div>';
      out.querySelector(".mqa-q").textContent = question;
      var statusEl = out.querySelector(".mqa-status"), ansEl = out.querySelector(".mqa-ans"), srcEl = out.querySelector(".mqa-src");
      btn.disabled = true;

      var text = "", sources = [], failed = false, paintQueued = false;
      function paint() { paintQueued = false; ansEl.innerHTML = render(text); }
      function showSources() {
        if (!sources.length) { srcEl.hidden = true; return; }
        srcEl.hidden = false;
        srcEl.innerHTML = "<h3>Sources</h3><ol>" + sources.map(function (s) { return "<li>" + sourceLink(s) + "</li>"; }).join("") + "</ol>";
      }
      function showError(msg) {
        failed = true;
        statusEl.remove();
        var d = document.createElement("div"); d.className = "mqa-err"; d.textContent = msg; ansEl.after(d);
      }
      function finish() {
        if (mine !== ctrl) return;   // superseded by a newer question
        btn.disabled = false;
        if (statusEl.parentNode) statusEl.remove();
        if (text) paint();
        if (!failed || text) {
          var l = document.createElement("div"); l.className = "mqa-links";
          l.innerHTML = '<a class="mqa-explore" href="/graph">Explore Data &#9656;</a><a class="mqa-all" href="/explore">all flight data</a>';
          out.appendChild(l);
        }
      }

      var body = JSON.stringify({ question: (question + contextSuffix(opts.getSettings)).slice(0, 2000), include_tests: true });
      fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: body, signal: mine ? mine.signal : undefined })
        .then(function (res) {
          if (res.status === 404 || res.status === 405) throw new Error("NOT_HERE");
          if (!res.ok) {
            return res.json().catch(function () { return {}; }).then(function (j) { throw new Error(j && typeof j.detail === "string" ? j.detail : "HTTP " + res.status); });
          }
          var reader = res.body.getReader(), dec = new TextDecoder(), buf = "";
          function handle(raw) {
            var evm = /^event: (.*)$/m.exec(raw), dm = /^data: (.*)$/m.exec(raw);
            var ev = evm && evm[1], data = null;
            try { data = dm ? JSON.parse(dm[1]) : null; } catch (e) { return; }
            if (ev === "sources" || ev === "more_sources") {
              sources = Array.isArray(data) ? data : [];
              showSources();
              statusEl.textContent = "Reading " + sources.length + " excerpts...";
            } else if (ev === "delta") {
              text += typeof data === "string" ? data : "";
              if (statusEl.parentNode) statusEl.remove();
              if (!paintQueued) { paintQueued = true; requestAnimationFrame(paint); }
            } else if (ev === "error") {
              showError(typeof data === "string" ? data : "The answer failed.");
            }
          }
          function pump() {
            return reader.read().then(function (r) {
              if (r.done) return;
              buf += dec.decode(r.value, { stream: true });
              var i;
              while ((i = buf.indexOf("\n\n")) >= 0) { var raw = buf.slice(0, i); buf = buf.slice(i + 2); handle(raw); }
              return pump();
            });
          }
          return pump();
        })
        .then(finish)
        .catch(function (e) {
          if (e && e.name === "AbortError") return;
          if (mine !== ctrl) return;
          showError(e && e.message === "NOT_HERE" || e instanceof TypeError
            ? "Answers need the full Willowisp server (it isn't running here)."
            : "The answer could not be loaded: " + (e && e.message ? e.message : "unknown error"));
          btn.disabled = false;
        });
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
