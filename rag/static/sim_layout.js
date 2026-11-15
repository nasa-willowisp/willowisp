// Draggable dividers between the panes of the Main sim screen (global SimLayout), like VS Code's sashes.
// Classic script; styles in sim_layout.css.
//
//   SimLayout.mountShell(sh)          left column | centre and centre | chat dividers; sh = SimShell.mount(...)
//   SimLayout.attachSetup(centre)     setup view: 3D view / configuration bar divider
//   SimLayout.attachWorkbench(host)   result view: 3D | field map, and top row / charts dividers (call after each mount)
//   SimLayout.get() / SimLayout.reset([name])
//
// Sizes are CSS custom properties on the .sim-shell element (--sim-left-w, --sim-chat, --cfg-h, --sw-a/--sw-b, --sw-tg/--sw-cg),
// so a workbench mounted for another run picks them up at once. They are saved in localStorage ("sim-layout")
// and come back after a reload. Double-click a divider to go back to the default size; arrow keys move a
// focused divider by 16 px.
(function () {
  "use strict";
  const KEY = "sim-layout";
  const NAMES = ["left", "chat", "cfgH", "wbSplit", "wbTop"];
  let shell = null, sizes = {};

  function read() {
    try {
      const v = JSON.parse(localStorage.getItem(KEY) || "{}");
      if (v && typeof v === "object") return v;
    } catch (e) { /* defaults */ }
    return {};
  }
  function save() { try { localStorage.setItem(KEY, JSON.stringify(sizes)); } catch (e) { /* this page only */ } }
  const num = (v) => typeof v === "number" && isFinite(v);
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  // sizes -> CSS custom properties
  function apply() {
    if (!shell) return;
    const st = shell.style, s = sizes;
    const set = (k, v) => (v == null ? st.removeProperty(k) : st.setProperty(k, v));
    set("--sim-left-w", num(s.left) ? Math.round(s.left) + "px" : null);
    set("--sim-chat", num(s.chat) ? Math.round(s.chat) + "px" : null);
    set("--cfg-h", num(s.cfgH) ? Math.round(s.cfgH) + "px" : null);
    set("--sw-a", num(s.wbSplit) ? s.wbSplit.toFixed(4) + "fr" : null);
    set("--sw-b", num(s.wbSplit) ? (1 - s.wbSplit).toFixed(4) + "fr" : null);
    set("--sw-tg", num(s.wbTop) ? s.wbTop.toFixed(4) : null);
    set("--sw-cg", num(s.wbTop) ? (1 - s.wbTop).toFixed(4) : null);
  }
  function put(name, v) { if (v == null) delete sizes[name]; else sizes[name] = v; apply(); }

  // CSS px per screen px (Present mode zooms the body)
  const scale = () => { if (!shell) return 1; const w = shell.offsetWidth; return w ? shell.getBoundingClientRect().width / w : 1; };

  // A divider: drag (pointer), double-click (reset), arrow keys. axis "x" moves left/right, "y" up/down.
  // h.start() -> ctx; h.move(ctx, d) with d the pointer travel in CSS px since the start; h.reset().
  function gutter(cls, axis, label, h) {
    const g = document.createElement("div");
    g.className = "st-gutter " + cls + (axis === "x" ? " x" : " y");
    g.setAttribute("role", "separator");
    g.setAttribute("aria-orientation", axis === "x" ? "vertical" : "horizontal");
    g.setAttribute("aria-label", label);
    g.tabIndex = 0;
    g.title = label + " (drag; double-click to reset)";
    g.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      const ctx = h.start(), k = scale(), p0 = axis === "x" ? e.clientX : e.clientY;
      if (!ctx) return;
      g.setPointerCapture(e.pointerId);
      g.classList.add("drag");
      if (shell) shell.classList.add("st-dragging", axis === "x" ? "st-drag-x" : "st-drag-y");
      const mv = (ev) => { h.move(ctx, ((axis === "x" ? ev.clientX : ev.clientY) - p0) / k); };
      const up = () => {
        g.removeEventListener("pointermove", mv); g.removeEventListener("pointerup", up); g.removeEventListener("pointercancel", up);
        g.classList.remove("drag");
        if (shell) shell.classList.remove("st-dragging", "st-drag-x", "st-drag-y");
        save(); window.dispatchEvent(new Event("resize"));
      };
      g.addEventListener("pointermove", mv); g.addEventListener("pointerup", up); g.addEventListener("pointercancel", up);
    });
    g.addEventListener("dblclick", (e) => { e.preventDefault(); h.reset(); save(); window.dispatchEvent(new Event("resize")); });
    g.addEventListener("keydown", (e) => {
      const back = axis === "x" ? "ArrowLeft" : "ArrowUp", fwd = axis === "x" ? "ArrowRight" : "ArrowDown";
      if (e.key !== back && e.key !== fwd) return;
      e.preventDefault();
      const ctx = h.start(); if (!ctx) return;
      h.move(ctx, e.key === fwd ? 16 : -16); save(); window.dispatchEvent(new Event("resize"));
    });
    return g;
  }

  // ---- centre | chat
  function mountShell(sh) {
    shell = sh.root;
    sizes = read();
    NAMES.forEach((n) => { if (sizes[n] != null && !num(sizes[n])) delete sizes[n]; });
    apply();
    const gap = () => parseFloat(getComputedStyle(shell).columnGap) || 12;
    const g = gutter("st-g-chat", "x", "Resize the chat column", {
      start() {
        const left = shell.querySelector(".sim-left"), chat = sh.chat;
        if (!chat) return null;
        // the centre keeps at least 360 px
        const max = shell.clientWidth - (left ? left.offsetWidth : 0) - 4 * gap() - 360;
        return { w: chat.offsetWidth, min: 260, max: Math.max(260, max) };
      },
      move(c, d) { put("chat", clamp(c.w - d, c.min, c.max)); },
      reset() { put("chat", null); },
    });
    shell.appendChild(g);
    // left column | centre: 150-360 px, the centre keeping at least 360 px (folded, the column is a rail: no divider)
    const gl = gutter("st-g-left", "x", "Resize the left column", {
      start() {
        const left = shell.querySelector(".sim-left"), chat = sh.chat;
        if (!left || shell.classList.contains("left-folded")) return null;
        const max = shell.clientWidth - (chat ? chat.offsetWidth : 0) - 4 * gap() - 360;
        return { w: left.offsetWidth, min: 150, max: clamp(max, 150, 360) };
      },
      move(c, d) { put("left", clamp(c.w + d, c.min, c.max)); },
      reset() { put("left", null); },
    });
    shell.appendChild(gl);
    return { el: g, left: gl };
  }

  // ---- setup view: 3D view / configuration bar
  function attachSetup(centre) {
    if (centre.querySelector(":scope > .st-g-cfg")) return;
    const g = gutter("st-g-cfg", "y", "Resize the setup bar", {
      start() {
        const cfg = centre.querySelector(":scope > .cfg-bar");
        if (!cfg || centre.dataset.view !== "setup") return null;
        return { h: cfg.offsetHeight, min: 56, max: Math.max(56, centre.clientHeight - 180) };
      },
      move(c, d) { put("cfgH", clamp(c.h - d, c.min, c.max)); },
      reset() { put("cfgH", null); },
    });
    centre.appendChild(g);
  }

  // ---- result view (sim_workbench.js): 3D | field map, top row / charts
  function attachWorkbench(host) {
    const sw = host && host.querySelector(".sw"), top = sw && sw.querySelector(":scope > .sw-top"), charts = sw && sw.querySelector(":scope > .sw-charts");
    if (!top || top.querySelector(":scope > .st-g-wb")) return;
    const v3d = top.querySelector(":scope > .sw-3d");
    top.appendChild(gutter("st-g-wb", "x", "Resize the 3D view and the field map", {
      start() {
        const gp = parseFloat(getComputedStyle(top).columnGap) || 8, tot = top.clientWidth - gp;
        return v3d && tot > 0 ? { a: v3d.offsetWidth, tot } : null;
      },
      move(c, d) { put("wbSplit", clamp((c.a + d) / c.tot, 0.15, 0.85)); },
      reset() { put("wbSplit", null); },
    }));
    if (!charts) return;
    sw.insertBefore(gutter("st-g-rows", "y", "Resize the top row and the charts", {
      start() {
        const tot = top.offsetHeight + charts.offsetHeight;
        return tot > 0 ? { h: top.offsetHeight, tot } : null;
      },
      move(c, d) { put("wbTop", clamp((c.h + d) / c.tot, Math.min(0.9, 200 / c.tot), Math.max(0.1, 1 - 100 / c.tot))); },
      reset() { put("wbTop", null); },
    }), charts);
  }

  window.SimLayout = {
    mountShell, attachSetup, attachWorkbench,
    get: () => Object.assign({}, sizes),
    reset(name) { if (name) put(name, null); else { sizes = {}; apply(); } save(); },
  };
})();
