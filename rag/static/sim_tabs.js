// Open runs as editor tabs on Main (global SimTabs), the way VS Code opens files. Classic script; load after
// sim_state.js. Styles: sim_layout.css.
//
//   const t = SimTabs.create({key, exists});   exists(id) -> false drops a tab whose job is gone (prune)
//   t.preview(id)   single click: show id in the one preview tab (italic, replaced by the next single click);
//                   a tab that is already open is only activated
//   t.pin(id)       double click: open id as a kept tab (a preview tab becomes kept); activates it
//   t.activate(id)  id = null is Main, the tab that is always open and never closes
//   t.close(id)     returns the tab that is active afterwards (the right neighbour, else the left, else Main)
//   t.prune()       drops tabs whose job no longer exists
//   t.move(id, i)   puts tab id at index i among the tabs (Main is not one of them: it stays first); a preview tab
//                   that is moved becomes kept, as in VS Code
//   t.view(id) / t.setView(id, v)   per-tab view state the page keeps ({tab, time, scroll, chartsScroll})
//   t.state()       {tabs: [{id, pinned}], active}      t.has(id)      t.on(fn) -> off
//   t.mountBar(host, {label, onActivate, before})       draws the tab strip; returns {el, render, tick(id, text)}
//     label(id) -> {name, detail, mark, status}; the detail (the run's setting) shows only in the tab's hover title, not
//     on the tab. onActivate(id) runs after a click, a double click or a close
//     changed the active tab. The strip goes into host (before `before` when given). Tabs are dragged to a new place
//     (Main is fixed); Ctrl+Shift+PageUp / PageDown moves the focused tab one place.
// Tabs, the active tab and the view state are saved in localStorage (key, default "sim-tabs"), so a reload
// or a later visit restores them.
(function () {
  "use strict";
  const esc = (window.SimState && SimState.esc) || ((s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])));
  const okId = (id) => typeof id === "string" && id.length > 0 && id.length <= 128;

  function create(o) {
    o = o || {};
    const KEY = o.key || (window.SimCase ? window.SimCase.key("sim-tabs") : "sim-tabs");
    const exists = typeof o.exists === "function" ? o.exists : () => true;
    let tabs = [], active = null, views = {}, mem = null;
    const subs = [];

    (function load() {
      let v = null;
      try { v = JSON.parse(localStorage.getItem(KEY) || "null"); } catch (e) { v = mem; }
      if (!v || typeof v !== "object") return;
      const seen = {};
      tabs = (Array.isArray(v.tabs) ? v.tabs : []).filter((t) => t && okId(t.id) && !seen[t.id] && (seen[t.id] = true))
        .map((t) => ({ id: t.id, pinned: !!t.pinned }));
      // at most one preview tab: keep the last one, pin the others
      let p = -1;
      tabs.forEach((t, i) => { if (!t.pinned) { if (p >= 0) tabs[p].pinned = true; p = i; } });
      active = okId(v.active) && tabs.some((t) => t.id === v.active) ? v.active : null;
      views = v.views && typeof v.views === "object" ? v.views : {};
    })();

    function save() {
      const keep = {};
      tabs.forEach((t) => { if (views[t.id]) keep[t.id] = views[t.id]; });
      views = keep;
      const v = { v: 1, tabs, active, views };
      mem = JSON.parse(JSON.stringify(v));
      try { localStorage.setItem(KEY, JSON.stringify(v)); } catch (e) { /* memory only */ }
    }
    function emit() { save(); subs.slice().forEach((fn) => { try { fn(api.state()); } catch (e) { console.error(e); } }); }
    const idx = (id) => tabs.findIndex((t) => t.id === id);

    function preview(id) {
      if (!okId(id)) return;
      if (idx(id) < 0) {
        const p = tabs.findIndex((t) => !t.pinned);
        if (p >= 0) { delete views[tabs[p].id]; tabs[p] = { id, pinned: false }; }   // the preview slot is reused in place
        else tabs.push({ id, pinned: false });
      }
      active = id; emit();
    }
    function pin(id) {
      if (!okId(id)) return;
      const i = idx(id);
      if (i < 0) tabs.push({ id, pinned: true }); else tabs[i].pinned = true;
      active = id; emit();
    }
    function activate(id) {
      active = id && idx(id) >= 0 ? id : null; emit();
    }
    function close(id) {
      const i = idx(id);
      if (i < 0) return active;
      tabs.splice(i, 1); delete views[id];
      if (active === id) active = (tabs[i] || tabs[i - 1] || { id: null }).id;
      emit();
      return active;
    }
    function move(id, to) {
      const i = idx(id);
      if (i < 0) return;
      const t = tabs.splice(i, 1)[0];
      to = Math.max(0, Math.min(tabs.length, to | 0));
      t.pinned = true;
      tabs.splice(to, 0, t);
      emit();
    }
    function prune() {
      const before = tabs.length, act = active;
      tabs = tabs.filter((t) => exists(t.id));
      if (active && idx(active) < 0) active = null;
      if (tabs.length !== before || active !== act) emit();
    }

    function mountBar(host, b) {
      b = b || {};
      const el = document.createElement("div");
      el.className = "st-bar";
      el.setAttribute("role", "tablist");
      el.setAttribute("aria-label", "Open runs");
      if (b.before && b.before.parentNode === host) host.insertBefore(el, b.before); else host.appendChild(el);
      const go = (id) => { if (typeof b.onActivate === "function") b.onActivate(id); };
      const lab = (id) => (typeof b.label === "function" ? b.label(id) : null) || { name: id };

      function tabHtml(t) {
        const L = lab(t.id), on = active === t.id, name = esc(L.name || t.id);
        const tip = esc((L.name || t.id) + (L.detail ? " · " + L.detail : "") + (t.pinned ? "" : " (preview: double-click to keep)"));
        return `<div class="st-tab${t.pinned ? "" : " preview"}${on ? " on" : ""}${L.status ? " " + esc(L.status) : ""}" role="tab" draggable="true" tabindex="${on ? 0 : -1}" aria-selected="${on}" data-id="${esc(t.id)}" title="${tip}">` +
          `<span class="st-nm">${name}</span>` +
          `<span class="st-mk">${esc(L.mark || "")}</span><button type="button" class="st-x" tabindex="-1" aria-label="Close ${name}">&times;</button></div>`;
      }
      function render() {
        el.innerHTML = `<div class="st-tab st-main${active ? "" : " on"}" role="tab" tabindex="${active ? -1 : 0}" aria-selected="${!active}" data-id="" title="Main: the setup (always open)">` +
          `<span class="st-nm">&#8962; Main</span></div>` + tabs.map(tabHtml).join("");
        const cur = el.querySelector(".st-tab.on");
        if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
      function tick(id, text) {
        const m = el.querySelector(`.st-tab[data-id="${CSS && CSS.escape ? CSS.escape(id) : id}"] .st-mk`);
        if (m) m.textContent = text;
      }
      const tabOf = (e) => e.target.closest(".st-tab");
      const idOf = (t) => t.dataset.id || null;
      function closeTab(id) { const was = active, now = close(id); if (now !== was || id === was) go(now); else render(); }
      function keep(id) { if (id && idx(id) >= 0 && !tabs[idx(id)].pinned) { pin(id); go(id); } }

      // The first click of a double click re-renders the strip, so the browser may not fire dblclick on the
      // replaced tab: two clicks on the same tab within 500 ms count as a double click too.
      let last = { id: undefined, t: 0 };
      el.addEventListener("click", (e) => {
        const t = tabOf(e);
        if (!t) return;
        if (e.target.closest(".st-x")) { e.stopPropagation(); closeTab(idOf(t)); return; }
        const id = idOf(t), now = Date.now(), dbl = last.id === id && now - last.t < 500;
        last = { id, t: dbl ? 0 : now };
        if (dbl) { keep(id); return; }
        if (id !== active) { activate(id); go(id); }
      });
      el.addEventListener("dblclick", (e) => {
        const t = tabOf(e);
        if (t && !e.target.closest(".st-x")) keep(idOf(t));
      });
      el.addEventListener("mousedown", (e) => { if (e.button === 1 && tabOf(e)) e.preventDefault(); });   // no autoscroll
      el.addEventListener("auxclick", (e) => {
        const t = tabOf(e);
        if (e.button === 1 && t && idOf(t)) { e.preventDefault(); closeTab(idOf(t)); }
      });
      el.addEventListener("keydown", (e) => {
        const t = tabOf(e);
        if (!t) return;
        const all = [...el.querySelectorAll(".st-tab")], i = all.indexOf(t);
        if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
          const n = all[(i + (e.key === "ArrowRight" ? 1 : all.length - 1)) % all.length];
          e.preventDefault(); n.focus();
        } else if (e.key === "Enter" || e.key === " ") {
          e.preventDefault(); const id = idOf(t); if (id !== active) { activate(id); go(id); }
        } else if ((e.key === "PageUp" || e.key === "PageDown") && (e.ctrlKey || e.metaKey) && e.shiftKey && idOf(t)) {
          e.preventDefault(); const id = idOf(t);
          move(id, idx(id) + (e.key === "PageDown" ? 1 : -1)); render();
          const n = el.querySelector(`.st-tab[data-id="${CSS && CSS.escape ? CSS.escape(id) : id}"]`); if (n) n.focus();
        } else if ((e.key === "Delete" || e.key === "Backspace") && idOf(t)) {
          e.preventDefault(); closeTab(idOf(t));
          const n = el.querySelector(".st-tab.on"); if (n) n.focus();
        }
      });
      // drag a tab to a new place: a line shows where it lands (before or after the tab under the pointer, by its
      // half); dropping on Main or left of every tab puts it first. Main itself does not drag.
      let dragId = null;
      const clearMark = () => el.querySelectorAll(".drop-before, .drop-after").forEach((x) => x.classList.remove("drop-before", "drop-after"));
      function dropIndex(e) {
        const t = tabOf(e);
        if (!t || !idOf(t)) return t ? 0 : tabs.length;          // Main: first; empty strip: last
        const r = t.getBoundingClientRect(), after = e.clientX > r.left + r.width / 2, i = idx(idOf(t));
        return { i: after ? i + 1 : i, t, after };
      }
      el.addEventListener("dragstart", (e) => {
        const t = tabOf(e);
        if (!t || !idOf(t)) { e.preventDefault(); return; }
        dragId = idOf(t); t.classList.add("dragging");
        try { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", dragId); } catch (err) { /* old browsers */ }
      });
      el.addEventListener("dragover", (e) => {
        if (!dragId) return;
        e.preventDefault();
        try { e.dataTransfer.dropEffect = "move"; } catch (err) { /* ignore */ }
        clearMark();
        const d = dropIndex(e);
        if (d && d.t) d.t.classList.add(d.after ? "drop-after" : "drop-before");
        else { const m = el.querySelector(".st-main"); if (m && d === 0) m.classList.add("drop-after"); }
      });
      el.addEventListener("dragleave", (e) => { if (!el.contains(e.relatedTarget)) clearMark(); });
      el.addEventListener("drop", (e) => {
        if (!dragId) return;
        e.preventDefault();
        const d = dropIndex(e), from = idx(dragId);
        let to = typeof d === "number" ? d : d.i;
        if (from >= 0 && to > from) to -= 1;                    // the tab leaves its old place first
        const id = dragId; dragId = null; clearMark();
        move(id, to); render();
      });
      el.addEventListener("dragend", () => { dragId = null; clearMark(); el.querySelectorAll(".dragging").forEach((x) => x.classList.remove("dragging")); });
      render();
      return { el, render, tick };
    }

    const api = {
      preview, pin, activate, close, prune, move, mountBar,
      has: (id) => idx(id) >= 0,
      active: () => active,
      view: (id) => (id && views[id] ? JSON.parse(JSON.stringify(views[id])) : null),
      setView(id, v) {
        if (!id || idx(id) < 0) return;
        views[id] = v && typeof v === "object" ? JSON.parse(JSON.stringify(v)) : undefined;
        if (!views[id]) delete views[id];
        save();
      },
      state: () => ({ tabs: tabs.map((t) => ({ id: t.id, pinned: t.pinned })), active }),
      on(fn) { subs.push(fn); return () => { const i = subs.indexOf(fn); if (i >= 0) subs.splice(i, 1); }; },
    };
    return api;
  }

  window.SimTabs = { create };
})();
