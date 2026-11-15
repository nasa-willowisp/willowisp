// Answer path: how an answer was built, as a left-to-right diagram.
//   your question  ->  the PSI investigations it draws on (one card each, with what that study shows for this question)  ->  the bottom line
// Under the question sits a small map of all 24 combustion studies (fuel lane x physics column), with the ones used lit up.
// The cards, the map and the links between studies come from the team's PSI Control Tower (tower/data/tower.json);
// the takeaways and the bottom line are written by the model; test counts are looked up in the test database.
// Cards are HTML (so text wraps); the arrows are one SVG laid over them and redrawn whenever the layout changes.
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const h = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const s = (tag, attrs) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };
  const ROLE = { direct: "Direct evidence", supporting: "Supporting", context: "Background" };
  const OUT = [["burned", "kept burning", "--series-2"], ["out", "went out", "--series-1"], ["none", "never lit", "--neutral"], ["other", "ending not recorded", "--faint"]];
  const KIND = { flight: "flown in microgravity", ground: "ground reanalysis of flight data" };

  function answerPath(root, spec, opts = {}) {
    const lanes = Object.fromEntries(spec.lanes), used = new Map(spec.studies.map((u) => [u.id, u]));
    root.className = "path" + (opts.vertical ? " vertical" : ""); root.replaceChildren();
    const wires = s("svg", { class: "path-wires", "aria-hidden": "true" });
    const defs = s("defs", {}), mk = s("marker", { id: "path-arrow", viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto" });
    mk.append(s("path", { d: "M1 1.5L9 5L1 8.5", fill: "none", stroke: "context-stroke", "stroke-width": 1.6, "stroke-linecap": "round", "stroke-linejoin": "round" }));
    defs.append(mk); wires.append(defs);

    // 1. the question, and where the studies used sit among all 24
    const left = h("div", "path-col path-left"), q = h("div", "path-q");
    q.append(h("span", "path-k", "Your question"), h("p", "", spec.question));
    const map = h("div", "path-map"), grid = h("div", "path-grid");
    grid.style.gridTemplateColumns = `auto repeat(${spec.cols.length}, 1fr)`;
    for (const [lane, label] of spec.lanes) {
      grid.append(h("span", "path-lane", label));
      spec.cols.forEach((col, ci) => {
        const cell = h("span", "path-cell"); cell.title = `${label} · ${col}`;
        for (const g of spec.grid.filter((g) => g.lane === lane && g.col === ci)) {
          const d = h("button", "path-dot" + (used.has(g.id) ? " on" : "")); d.type = "button"; d.dataset.id = g.id;
          d.style.setProperty("--lane", `var(--lane-${lane})`);
          d.title = `${g.acr}${g.acr !== g.id ? " (" + g.id + ")" : ""}: ${g.what || ""}` + (used.has(g.id) ? "" : " · not used in this answer");
          d.setAttribute("aria-label", d.title);
          if (used.has(g.id)) d.onclick = () => openStudy(used.get(g.id)); else d.disabled = true;
          cell.append(d);
        }
        grid.append(cell);
      });
    }
    const foot = h("div", "path-cols"); foot.style.gridTemplateColumns = grid.style.gridTemplateColumns;
    foot.append(h("span")); for (const c of spec.cols) foot.append(h("span", "", c.split(" · ")[0]));
    map.append(h("span", "path-k", `${spec.studies.length} of the ${spec.grid.length} PSI combustion studies`), grid, foot);
    left.append(q, map);

    // 2. one card per investigation used
    const mid = h("div", "path-col path-mid"), cards = new Map();
    for (const u of spec.studies) {
      const c = h("button", "path-card role-" + u.role); c.type = "button"; c.dataset.id = u.id;
      c.style.setProperty("--lane", `var(--lane-${u.lane})`);
      const top = h("div", "path-top"), name = h("b", "", u.acr !== u.id ? u.acr : u.id);
      top.append(name, h("span", "path-what", u.what || u.title), h("span", "path-tag lane", lanes[u.lane] || u.lane), h("span", "path-tag", ROLE[u.role]));
      c.append(top, h("p", "path-take", u.takeaway));
      if (u.tests && Object.keys(u.tests).length) {
        const n = Object.values(u.tests).reduce((a, b) => a + b, 0), row = h("div", "path-tests"), bar = h("span", "path-bar");
        for (const [k, , color] of OUT) if (u.tests[k]) { const i = h("i"); i.style.flex = `${u.tests[k]} 0 0`; i.style.background = `var(${color})`; bar.append(i); }
        row.append(bar, h("span", "", `${n} test${n > 1 ? "s" : ""}: ` + OUT.filter(([k]) => u.tests[k]).map(([k, label]) => `${u.tests[k]} ${label}`).join(" · ")));
        c.append(row);
      }
      c.onclick = () => openStudy(u);
      c.onmouseenter = () => focus(u.id); c.onmouseleave = () => focus(null); c.onfocus = () => focus(u.id); c.onblur = () => focus(null);
      cards.set(u.id, c); mid.append(c);
    }
    if (spec.links.length) {
      const rel = h("div", "path-rel");
      for (const l of spec.links) {
        const row = h("div", l.status === "confirmed" ? "" : "proposed"), a = used.get(l.from), b = used.get(l.to);
        row.append(h("b", "", `${a.acr} → ${b.acr}`), document.createTextNode(` ${spec.relation_types[l.type] || l.type}. ${l.claim}`), l.status === "confirmed" ? "" : h("span", "", " (proposed link)"));
        rel.append(row);
      }
      mid.append(rel);
    }

    // 3. the bottom line
    const right = h("div", "path-col path-right"), a = h("div", "path-a");
    a.append(h("span", "path-k", "Result"), h("p", "", spec.bottom_line));
    const slot = opts.graph ? h("div", "path-slot") : null;   // the graph sits in the top right, above the bottom line, inside the same diagram
    if (slot) { right.append(slot); a.classList.add("path-top"); }   // with a graph: the result runs across the top of everything left of the graph
    else right.append(a);
    root.classList.toggle("with-graph", !!slot);
    if (slot) root.append(wires, a, left, mid, right); else root.append(wires, left, mid, right);

    const paths = [];
    function draw() {
      const R = root.getBoundingClientRect();
      if (!R.width) return;
      for (const p of paths) p.el.remove(); paths.length = 0;
      wires.setAttribute("viewBox", `0 0 ${R.width} ${R.height}`); wires.setAttribute("width", R.width); wires.setAttribute("height", R.height);
      const box = (el) => { const r = el.getBoundingClientRect(); return { l: r.left - R.left, r: r.right - R.left, t: r.top - R.top, b: r.bottom - R.top, cy: (r.top + r.bottom) / 2 - R.top }; };
      if (opts.vertical) {   // top to bottom: a trunk runs from the question down the left of the cards to the bottom line, with a branch into each card
        const Q = box(q), A = box(a), M = box(mid), x = M.l + 15;   // the trunk runs in the cards' left padding
        const trunk = s("path", { d: `M${x} ${Q.b + 2} L${x} ${A.t - 4}`, class: "wire role-direct", "marker-end": "url(#path-arrow)" });
        wires.append(trunk); paths.push({ el: trunk, ids: spec.studies.map((u) => u.id) });
        for (const u of spec.studies) {
          const C = box(cards.get(u.id)), el = s("path", { d: `M${x} ${C.cy} L${C.l - 3} ${C.cy}`, class: "wire role-" + u.role, "marker-end": "url(#path-arrow)" });
          wires.append(el); paths.push({ el, ids: [u.id] });
        }
        for (const l of spec.links) {
          const c1 = box(cards.get(l.from)), c2 = box(cards.get(l.to)), xr = c1.r + 3, y1 = c1.cy, y2 = c2.cy, bulge = 16 + Math.min(14, Math.abs(y2 - y1) * 0.08);
          const el = s("path", { d: `M${xr} ${y1} C${xr + bulge} ${y1} ${xr + bulge} ${y2} ${xr} ${y2}`, class: "wire rel " + l.status, "marker-end": "url(#path-arrow)" });
          const t = s("title", {}); t.textContent = l.claim; el.append(t); wires.append(el); paths.push({ el, ids: [l.from, l.to], rel: true });
        }
        return;
      }
      const stacked = box(mid).t > box(q).b - 4;   // narrow layout: the columns sit under each other, so no arrows
      root.classList.toggle("stacked", stacked);
      if (stacked) return;
      const Q = box(q), A = box(a), n = spec.studies.length;
      const curve = (x1, y1, x2, y2) => { const dx = (x2 - x1) * 0.5; return `M${x1} ${y1} C${x1 + dx} ${y1} ${x2 - dx} ${y2} ${x2} ${y2}`; };
      spec.studies.forEach((u, i) => {
        const C = box(cards.get(u.id)), spread = (i - (n - 1) / 2) * Math.min(9, 44 / n);
        // result on top: each study's arrow leaves its right edge, climbs the gap beside the graph and turns into the result's right side
        const xg = A.r + 12 + (n - 1 - i) * 8, ya = A.cy + (i - (n - 1) / 2) * 9, rr = 10;
        const up = `M${C.r + 2} ${C.cy} L${xg - rr} ${C.cy} Q${xg} ${C.cy} ${xg} ${C.cy - rr} L${xg} ${ya + rr} Q${xg} ${ya} ${xg - rr} ${ya} L${A.r + 4} ${ya}`;
        for (const d of slot ? [curve(Q.r + 2, Q.cy + spread, C.l - 3, C.cy), up] : [curve(Q.r + 2, Q.cy + spread, C.l - 3, C.cy), curve(C.r + 2, C.cy, A.l - 3, A.cy + spread)]) {
          const el = s("path", { d, class: "wire role-" + u.role, "marker-end": "url(#path-arrow)" });
          wires.append(el); paths.push({ el, ids: [u.id] });
        }
      });
      for (const l of spec.links) {   // how two of the studies relate: an arc down the left edge of their cards
        const c1 = box(cards.get(l.from)), c2 = box(cards.get(l.to)), x = c1.l - 3, y1 = c1.cy + 13, y2 = c2.cy - 13, bulge = 22 + Math.min(26, Math.abs(y2 - y1) * 0.12);
        const el = s("path", { d: `M${x} ${y1} C${x - bulge} ${y1} ${x - bulge} ${y2} ${x} ${y2}`, class: "wire rel " + l.status, "marker-end": "url(#path-arrow)" });
        const t = s("title", {}); t.textContent = l.claim; el.append(t);
        wires.append(el); paths.push({ el, ids: [l.from, l.to], rel: true });
      }
    }
    function focus(id) {
      for (const p of paths) { p.el.classList.toggle("hot", !!id && p.ids.includes(id)); p.el.classList.toggle("dim", !!id && !p.ids.includes(id)); }
      for (const [k, c] of cards) c.classList.toggle("dim", !!id && k !== id && !spec.links.some((l) => (l.from === id && l.to === k) || (l.to === id && l.from === k)));
      for (const d of grid.querySelectorAll(".path-dot.on")) d.classList.toggle("hot", d.dataset.id === id);
    }
    for (const d of grid.querySelectorAll(".path-dot.on")) { d.onmouseenter = () => focus(d.dataset.id); d.onmouseleave = () => focus(null); }
    new ResizeObserver(draw).observe(root);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(draw);
    draw();

    // a study's card from the Control Tower, in the page's dialog
    function openStudy(u) {
      if (typeof opts.onStudy === "function") { opts.onStudy(u); return; }   // the page handles a study itself (sim chat: a Lab tab)
      const $ = (id) => document.getElementById(id);
      if (!$("dlg")) return;
      $("dlg-title").textContent = (u.acr !== u.id ? `${u.acr} · ` : "") + u.title;
      $("dlg-sub").textContent = `${u.id} · ${lanes[u.lane] || u.lane} · ${KIND[u.kind] || u.kind || ""}`;
      const link = $("dlg-pdf");
      if (u.teardown) { link.href = u.teardown; link.textContent = "Open its data teardown ↗"; link.style.display = ""; } else if (u.url) { link.href = u.url; link.textContent = "NASA PSI page ↗"; link.style.display = ""; } else link.style.display = "none";
      const body = $("dlg-body"); body.replaceChildren();
      const sec = (title, node) => { const w = h("div", "path-sec"); w.append(h("span", "path-k", title), node); body.append(w); };
      const list = (items) => { const ul = h("ul"); for (const it of items) ul.append(h("li", "", it)); return ul; };
      const lead = h("p", "path-lead", u.what ? u.what + "." : ""); body.append(lead);
      if (u.why) body.append(h("p", "muted", u.why));
      sec("For this question", h("p", "", u.takeaway));
      if (u.cites && u.cites.length && opts.onCite) {
        const row = h("p"); row.append("Sources used: ");
        for (const n of u.cites) { const b = h("button", "cite", String(n)); b.type = "button"; b.onclick = () => { $("dlg").close(); opts.onCite(n); }; row.append(b, " "); }
        body.lastChild.append(row);
      }
      if (u.vars.length) sec("What was varied", list(u.vars));
      if (u.outs.length) sec("What was measured", list(u.outs));
      if (u.links.length) sec("Linked studies", list(u.links.map((l) => `${l.dir === "out" ? "→" : "←"} ${l.other_acr} (${spec.relation_types[l.type] || l.type}${l.status === "confirmed" ? "" : ", proposed"}): ${l.claim}`)));
      if (u.issues.length) sec("Known data issues", list(u.issues));
      if (u.teardown && u.url) { const p = h("p"), al = h("a", "", "NASA PSI page ↗"); al.href = u.url; al.target = "_blank"; al.rel = "noopener"; p.append(al); body.append(p); }
      $("dlg").showModal();
    }
    return { draw, slot };
  }

  window.WWPath = { answerPath };
})();
