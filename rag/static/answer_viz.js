/* window.AnswerViz: small pieces drawn under a chat answer (Mir chats). Classic script, no libraries, inline DOM/SVG only.
   Colours come from the page's CSS variables only (--accent --ink --ink-2 --muted --line --line-2 --panel --sunk --ok --warn --o2).
     AnswerViz.path(host, spec, cards)   left-to-right answer path: question -> PSI investigations -> key tests -> proposed
                                         cards -> Apply in 3D. spec = the `chart` event data (type answer_path). Call again
                                         with the same host to redraw; cards omitted keeps the cards given before.
     AnswerViz.trace(host, steps)        "How this answer was built": collapsed; steps = [{kind,label,detail,ok}]
     AnswerViz.badge(host, text)         a quiet badge ("No PSI evidence")
     AnswerViz.pinButton(host, turn, onChange)  turn = {id, key, pinned}; mutates turn.key / turn.pinned, then onChange(turn)
     AnswerViz.replayControl(host)       a small "Replay" button that opens a panel: replay on/off and the pins */
(function () {
  "use strict";
  var CSS = [
    ".av-ask{padding:6px}.av-ask .path{max-width:100%}",
    ".av-ask .path-a p,.av-ask .path.vertical .path-a p{color:var(--ink)}.av-ask .path-a{box-shadow:none}",
    ".av-plot{height:240px;margin:2px 0 6px}",
    ".av-next{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:6px}",
    ".av-chip{border:1px solid var(--line-2);border-radius:999px;padding:1px 8px;font:11.5px var(--mono,monospace);color:var(--ink-2)}",
    ".av-apply{border:1px solid var(--accent);background:var(--accent);color:var(--paper);border-radius:6px;padding:2px 10px;font:600 11.5px var(--sans,sans-serif);cursor:pointer}",
    ".av-path{margin:10px 0 4px;border:1px solid var(--line-2);border-radius:8px;background:var(--panel);padding:8px 9px;max-width:100%;min-width:0}",
    ".av-h{font:11px var(--mono,monospace);color:var(--muted);text-transform:uppercase;letter-spacing:.04em;margin:0 0 6px;display:flex;gap:10px;flex-wrap:wrap;align-items:center}",
    ".av-key{display:inline-flex;gap:3px;align-items:center;text-transform:none;letter-spacing:0}",
    ".av-key i{display:inline-block;width:8px;height:8px;border-radius:2px}",
    ".av-scroll{overflow-x:auto;max-width:100%;padding-bottom:4px}",
    ".av-row{display:flex;align-items:stretch;gap:0;width:max-content;min-width:100%}",
    ".av-col{flex:none;display:flex;flex-direction:column;gap:5px;width:138px}",
    ".av-col.wide{width:210px}",
    ".av-arrow{flex:none;width:18px;display:flex;align-items:center;justify-content:center;color:var(--muted);font:14px/1 var(--mono,monospace)}",
    ".av-lab{font:10.5px var(--mono,monospace);color:var(--muted);text-transform:uppercase;letter-spacing:.04em}",
    ".av-node{border:1px solid var(--line-2);border-left-width:3px;border-radius:6px;background:var(--sunk);padding:4px 7px;font-size:12px;line-height:1.4;color:var(--ink-2);min-width:0;overflow-wrap:anywhere}",
    ".av-node b{color:var(--ink);font-size:12.5px}",
    ".av-node small{display:block;font:10.5px var(--mono,monospace);color:var(--muted);margin-top:2px}",
    ".av-node.q{border-left-color:var(--ink-2);color:var(--ink)}",
    ".av-node.direct{border-left-color:var(--accent)}",
    ".av-node.supporting{border-left-color:var(--o2,var(--ink-2))}",
    ".av-node.context{border-left-color:var(--muted)}",
    ".av-node.test{border-left-color:var(--line-2);font:11px var(--mono,monospace);padding:2px 6px}",
    ".av-node.card{border-left-color:var(--ok)}.av-node.card.no{border-left-color:var(--warn);opacity:.7}",
    ".av-node.go{border-color:var(--accent);border-left-color:var(--accent);color:var(--ink);font-weight:600;cursor:pointer;background:var(--panel)}",
    ".av-node.none{opacity:.6;font-style:italic}",
    ".av-trace{margin:8px 0 2px;font-size:12.5px}",
    ".av-tbtn{font:inherit;font-size:12px;background:none;border:0;padding:0;color:var(--muted);cursor:pointer;text-align:left}",
    ".av-tbtn:hover{color:var(--ink-2)}.av-tbtn:focus-visible,.av-pin:focus-visible,.av-rp-btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}",
    ".av-steps{margin:8px 0 0 4px;padding:0;list-style:none}",
    ".av-step{position:relative;padding:0 0 9px 18px;min-width:0}",
    ".av-step::before{content:'';position:absolute;left:4px;top:11px;bottom:-1px;width:1px;background:var(--line-2)}",
    ".av-step:last-child::before{display:none}",
    ".av-step::after{content:'';position:absolute;left:0;top:4px;width:9px;height:9px;border-radius:50%;background:var(--muted)}",
    ".av-step.ok::after{background:var(--ok)}.av-step.bad::after{background:var(--warn)}",
    ".av-step b{color:var(--ink);font-weight:600}.av-step .k{font:10.5px var(--mono,monospace);color:var(--muted);margin-left:6px}",
    ".av-step div{color:var(--muted);font-size:12px;overflow-wrap:anywhere}",
    ".av-step.bad b{color:var(--warn)}",
    ".av-badge{display:inline-block;margin:6px 0 0;padding:1px 9px;border:1px solid var(--warn);border-radius:999px;color:var(--warn);font:500 11.5px/18px var(--mono,monospace)}",
    ".av-bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:6px 0 0}",
    ".av-pin{font:inherit;font-size:12px;background:none;border:1px solid var(--line-2);border-radius:6px;color:var(--ink-2);padding:1px 9px;cursor:pointer}",
    ".av-pin:hover{border-color:var(--accent)}.av-pin.on{border-color:var(--accent);color:var(--accent)}.av-pin:disabled{opacity:.5;cursor:default}",
    ".av-rp{position:relative;display:inline-block}",
    ".av-rp-btn{font:500 11px/18px var(--mono,monospace);background:none;border:1px solid var(--line-2);border-radius:999px;color:var(--muted);padding:0 9px;cursor:pointer}",
    ".av-rp-btn:hover{color:var(--ink-2);border-color:var(--accent-line,var(--line-2))}",
    ".av-rp-btn i{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--ok);margin-right:5px;vertical-align:1px}",
    ".av-panel{position:absolute;right:0;bottom:calc(100% + 6px);z-index:30;width:min(320px,86vw);max-height:260px;overflow:auto;background:var(--panel);border:1px solid var(--line-2);border-radius:8px;padding:9px 10px;font-size:12.5px;color:var(--ink-2);text-align:left}",
    ".chat-head .av-panel{bottom:auto;top:calc(100% + 6px);text-transform:none;letter-spacing:0;font:12.5px var(--sans,sans-serif)}",
    ".chat-head .av-panel button{border:0;background:none;padding:0}",
    ".av-panel label{display:flex;gap:7px;align-items:center;color:var(--ink);cursor:pointer}",
    ".av-pins{list-style:none;margin:8px 0 0;padding:0;display:grid;gap:5px}",
    ".av-pins li{display:flex;gap:6px;align-items:baseline;justify-content:space-between;border-top:1px solid var(--line);padding-top:5px}",
    ".av-pins span{min-width:0;overflow-wrap:anywhere}.av-pins small{color:var(--muted);font:10.5px var(--mono,monospace);display:block}",
    ".av-pins button{flex:none;font:inherit;font-size:11.5px;background:none;border:0;color:var(--accent);cursor:pointer;padding:0}",
    ".av-empty{color:var(--muted);margin-top:6px}"
  ].join("\n");

  function style() {
    if (document.getElementById("av-style")) return;
    var st = document.createElement("style"); st.id = "av-style"; st.textContent = CSS; document.head.appendChild(st);
  }
  function h(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = String(text);
    return e;
  }
  function clear(e) { while (e.firstChild) e.removeChild(e.firstChild); }

  // ------------------------------------------------------------------ answer path
  // The Ask page's own diagram (rag/static/path.js WWPath.answerPath, vertical for the chat column) with the test graph
  // under it when Plotly is loaded (ww.js WW.evidenceMap), then the cards this answer proposed and "Apply in 3D".
  function askPath(host, spec, cards) {
    host.hidden = false; host.classList.add("av-path", "av-ask");
    var sp = Object.assign({}, spec, { question: String(spec.question || "").replace(/\s*\[Context:[^\]]*\]\s*$/, "") });
    var box = h("div", "av-askbox"); host.appendChild(box);
    var view = window.WWPath.answerPath(box, sp, { vertical: true, graph: false });
    var ev = spec.evidence && spec.evidence.points && spec.evidence.points.length && window.WW && WW.evidenceMap && window.Plotly ? spec.evidence : null;
    if (ev) {
      var k = h("div", "av-lab", "The tests behind it · " + ev.points.length + " tests from " + ev.groups.length + " experiment" + (ev.groups.length > 1 ? "s" : "") + " · ringed = used in the answer");
      var plot = h("div", "av-plot"); host.appendChild(k); host.appendChild(plot);
      setTimeout(function () { try { WW.evidenceMap(plot, ev, { height: 240, compact: true }); } catch (e) { plot.remove(); k.remove(); } }, 0);
    }
    var accepted = cards.filter(function (c) { return c && c.accepted !== false; });
    if (accepted.length) {
      var row = h("div", "av-next");
      row.appendChild(h("span", "av-lab", "Proposed runs"));
      accepted.forEach(function (c) { row.appendChild(h("span", "av-chip", c.name || "run")); });
      var go = h("button", "av-apply", "Apply in 3D ↓"); go.type = "button";
      go.onclick = function () { var t = host.closest("[class*=turn], .msg, .answer") || host.parentElement; var c = t && t.querySelector(".ga-cards, .cards"); if (c) c.scrollIntoView({ behavior: "smooth", block: "start" }); };
      row.appendChild(go); host.appendChild(row);
    }
    if (view && view.draw) setTimeout(view.draw, 0);
  }
  var ROLES = ["direct", "supporting", "context"];
  function path(host, spec, cards) {
    if (!host) return;
    style();
    var st = host._av || (host._av = {});
    if (spec) st.spec = spec;
    if (cards !== undefined) st.cards = Array.isArray(cards) ? cards : [];
    spec = st.spec; cards = st.cards || [];
    clear(host);
    if (spec && window.WWPath && Array.isArray(spec.lanes)) return askPath(host, spec, cards);
    var studies = spec && Array.isArray(spec.studies) ? spec.studies.filter(Boolean) : [];
    if (!studies.length) { host.hidden = true; return; }
    host.hidden = false;
    host.classList.add("av-path");

    var head = h("div", "av-h");
    head.appendChild(h("span", null, "Answer path"));
    ROLES.forEach(function (r) {
      var k = h("span", "av-key");
      var sw = h("i"); sw.style.background = r === "direct" ? "var(--accent)" : r === "supporting" ? "var(--o2,var(--ink-2))" : "var(--muted)";
      k.appendChild(sw); k.appendChild(document.createTextNode(r));
      head.appendChild(k);
    });
    host.appendChild(head);

    var scroll = h("div", "av-scroll"), row = h("div", "av-row");
    function col(label, cls) {
      if (row.children.length) row.appendChild(h("div", "av-arrow", "›"));
      var c = h("div", "av-col" + (cls ? " " + cls : ""));
      c.appendChild(h("div", "av-lab", label));
      row.appendChild(c);
      return c;
    }
    var q = col("Question");
    q.appendChild(h("div", "av-node q", spec.question || ""));

    var sc = col("PSI investigations", "wide"), ids = [], seen = {};
    studies.forEach(function (s) {
      var role = ROLES.indexOf(s.role) >= 0 ? s.role : "context";
      var n = h("div", "av-node " + role);
      n.appendChild(h("b", null, s.acr || s.id || "PSI"));
      if (s.id && s.acr && s.id !== s.acr) n.appendChild(document.createTextNode(" " + s.id));
      if (s.takeaway) n.appendChild(h("div", null, s.takeaway));
      var tids = Array.isArray(s.test_ids) ? s.test_ids : [];
      var cnt = s.n_tests != null ? s.n_tests : tids.length;
      var meta = (cnt ? cnt + " test" + (cnt === 1 ? "" : "s") : "") + (tids.length ? (cnt ? " · " : "") + tids.slice(0, 3).join(", ") + (tids.length > 3 ? "…" : "") : "");
      if (meta) n.appendChild(h("small", null, role + " · " + meta));
      else n.appendChild(h("small", null, role));
      sc.appendChild(n);
      tids.forEach(function (id) { if (!seen[id]) { seen[id] = 1; ids.push(id); } });
    });

    var tc = col("Key tests");
    if (!ids.length) tc.appendChild(h("div", "av-node test none", "none named"));
    ids.slice(0, 6).forEach(function (id) { tc.appendChild(h("div", "av-node test", id)); });
    if (ids.length > 6) tc.appendChild(h("div", "av-node test none", "+" + (ids.length - 6) + " more"));

    var cc = col("Proposed cards");
    var accepted = cards.filter(function (c) { return c && c.accepted !== false; });
    if (!cards.length) cc.appendChild(h("div", "av-node none", "no cards"));
    cards.forEach(function (c) {
      if (c) cc.appendChild(h("div", "av-node card" + (c.accepted === false ? " no" : ""), c.name || "card"));
    });

    if (accepted.length) {
      var gc = col("Next");
      var go = h("div", "av-node go", "Apply in 3D");
      go.tabIndex = 0; go.setAttribute("role", "button");
      var jump = function () {
        var turn = host.closest(".mqa-turn, .msg") || document, b = turn.querySelector(".ga-cards, .cards");
        if (b && b.scrollIntoView) b.scrollIntoView({ block: "nearest", behavior: "smooth" });
      };
      go.onclick = jump;
      go.onkeydown = function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); jump(); } };
      gc.appendChild(go);
    }
    scroll.appendChild(row); host.appendChild(scroll);
  }

  // ------------------------------------------------------------------ trace
  function trace(host, steps) {
    if (!host) return;
    style();
    steps = Array.isArray(steps) ? steps.filter(Boolean) : [];
    var open = host._avOpen === true;
    clear(host);
    if (!steps.length) { host.hidden = true; return; }
    host.hidden = false; host.classList.add("av-trace");
    var btn = h("button", "av-tbtn", (open ? "▾ " : "▸ ") + "How this answer was built · " + steps.length + " step" + (steps.length === 1 ? "" : "s"));
    btn.type = "button"; btn.setAttribute("aria-expanded", open ? "true" : "false");
    var list = h("ol", "av-steps"); list.hidden = !open;
    steps.forEach(function (s) {
      var li = h("li", "av-step" + (s.ok === true ? " ok" : s.ok === false ? " bad" : ""));
      var b = h("b", null, s.label || s.kind || "step");
      li.appendChild(b);
      if (s.kind) li.appendChild(h("span", "k", s.kind));
      if (s.detail) li.appendChild(h("div", null, s.detail));
      list.appendChild(li);
    });
    btn.onclick = function () {
      host._avOpen = !host._avOpen;
      trace(host, steps);
    };
    host.appendChild(btn); host.appendChild(list);
  }

  // ------------------------------------------------------------------ badge
  function badge(host, text) {
    if (!host) return;
    style();
    var b = h("span", "av-badge", text || "No PSI evidence");
    b.title = "This answer cites no PSI source and used no evidence tool";
    host.appendChild(b);
    return b;
  }

  // ------------------------------------------------------------------ pin
  function pinButton(host, turn, onChange) {
    if (!host || !turn) return null;
    style();
    var b = h("button", "av-pin"); b.type = "button";
    function paint() {
      b.textContent = turn.pinned ? "Pinned" : "Pin";
      b.classList.toggle("on", !!turn.pinned);
      b.title = turn.pinned ? "Click to unpin" : "Keep this answer to replay it";
    }
    paint();
    b.onclick = function () {
      b.disabled = true;
      var req = turn.pinned
        ? fetch("/api/pins/" + encodeURIComponent(turn.key), { method: "DELETE" })
        : fetch("/api/pins", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ turn: turn.id }) });
      req.then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (d) {
          if (turn.pinned) { turn.pinned = false; }
          else { turn.pinned = true; if (d && d.key) turn.key = d.key; }
          paint();
          if (onChange) { try { onChange(turn); } catch (e) { /* ignore */ } }
        })
        .catch(function (e) { b.textContent = String(e && e.message) === "404" ? "Not kept (too old)" : "Could not pin"; })
        .then(function () { b.disabled = false; });
    };
    host.appendChild(b);
    return b;
  }

  // ------------------------------------------------------------------ replay control
  function replayControl(host) {
    if (!host) return null;
    style();
    var wrap = h("span", "av-rp"), btn = h("button", "av-rp-btn", "Replay"), panel = null, replay = false;
    btn.type = "button"; btn.setAttribute("aria-haspopup", "true"); btn.title = "Replay pinned answers";
    wrap.appendChild(btn); host.appendChild(wrap);
    function mark() {
      btn.textContent = "Replay";
      if (replay) { var d = h("i"); btn.insertBefore(d, btn.firstChild); }
    }
    function close() { if (panel) { panel.remove(); panel = null; } btn.setAttribute("aria-expanded", "false"); }
    function draw(data) {
      if (!panel) return;
      clear(panel);
      replay = !!(data && data.replay); mark();
      var lab = h("label"), cb = document.createElement("input");
      cb.type = "checkbox"; cb.checked = replay;
      cb.onchange = function () {
        fetch("/api/replay", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ on: cb.checked }) })
          .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); })
          .then(function (d) { replay = !!d.replay; cb.checked = replay; mark(); }, function () { cb.checked = replay; });
      };
      lab.appendChild(cb); lab.appendChild(document.createTextNode("Replay pinned answers"));
      panel.appendChild(lab);
      var pins = data && Array.isArray(data.pins) ? data.pins : [];
      if (!pins.length) { panel.appendChild(h("div", "av-empty", "No pinned answers yet.")); return; }
      var ul = h("ul", "av-pins");
      pins.forEach(function (p) {
        var li = h("li"), s = h("span", null, p.question || p.key);
        if (p.seconds != null) s.appendChild(h("small", null, Math.round(p.seconds) + " s · " + (p.events != null ? p.events + " events" : "")));
        var u = h("button", null, "Unpin"); u.type = "button";
        u.onclick = function () {
          fetch("/api/pins/" + encodeURIComponent(p.key), { method: "DELETE" }).then(load, load);
        };
        li.appendChild(s); li.appendChild(u); ul.appendChild(li);
      });
      panel.appendChild(ul);
    }
    function load() {
      fetch("/api/pins").then(function (r) { return r.ok ? r.json() : null; }).then(draw, function () { draw(null); });
    }
    btn.onclick = function () {
      if (panel) { close(); return; }
      panel = h("div", "av-panel"); panel.appendChild(h("div", "av-empty", "Loading…"));
      wrap.appendChild(panel); btn.setAttribute("aria-expanded", "true");
      load();
    };
    document.addEventListener("click", function (e) { if (panel && !wrap.contains(e.target)) close(); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && panel) { close(); btn.focus(); } });
    return wrap;
  }

  window.AnswerViz = { path: path, trace: trace, badge: badge, pinButton: pinButton, replayControl: replayControl };
})();
