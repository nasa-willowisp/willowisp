// The Kvant-1 fire scene in three.js, shared by the Mir pages: Main's internal view, the 3D result pane, the
// sweep nozzle map and the fly-in. The geometry (integer millimetres, world frame x along the module, z up) comes from
// /static/mir/scene.json, the same data as the team's geometry view. The nozzle is a free point, not a preset.
//   const api = await MirScene.create(host, { onPick(id) });   api.setCustom({ xyz: [2.1, .95, -.95], aim: "+x", label: "start point" }); api.setFan(true); api.setFire(40)
//   api.setLibraryPoints([{ xyz, aim, title }])                       small dots for existing library runs, title on hover
//   api.setCandidates([{ id, xyz, aim, label }]); api.setSelected(id)   labelled clickable points (the sweep map)
//   await api.loadFlow(url); api.showFrame(i); api.setSurface("temperature" | "smoke")   the viewer's .b64 iso-surfaces
//   api.flyIn(ms)   camera from far out to the home view, for the station-exterior page
//   api.setJet({ agent: "CO2" | "N2" | "He", flow: 2 | 6 | 20 | 60 } | null)   the jet arrow on the custom nozzle point: length by flow, colour by agent
//   api.setHatch(closed)   the core-module hatch at x = -0.1 m (r 0.4 m, on the axis): open outline, or a filled disc when closed
(function () {
  const W = (x, y, z) => new THREE.Vector3(x, z, -y);   // world (x,y,z), z up  ->  three (x,z,-y)
  let dataPromise = null;
  const load = () => (dataPromise = dataPromise || fetch("/static/mir/scene.json").then((r) => { if (!r.ok) throw new Error("scene.json " + r.status); return r.json(); }));

  const ISO = {   // the viewer's iso-surfaces (simulation/mir/analysis/flow3d.py)
    smoke_dense: { label: "Dense smoke (visibility < 3 m)", color: "#3b3f44", opacity: .62, surface: "smoke" },
    smoke_haze: { label: "Haze (visibility < 10 m)", color: "#9aa3a8", opacity: .16, surface: "smoke" },
    hot_200c: { label: "Hot gas > 200 °C", color: "#e0451f", opacity: .75, surface: "temperature" },
    warm_60c: { label: "Warm gas > 60 °C", color: "#f2a33a", opacity: .22, surface: "temperature" },
  };

  async function create(host, opts = {}) {
    if (!window.THREE) throw new Error("three.js did not load");
    const DATA = await load();
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.localClippingEnabled = true;
    const cvs = renderer.domElement;
    cvs.className = "ms-canvas"; host.appendChild(cvs);
    const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(38, 16 / 9, 0.05, 200);
    scene.add(new THREE.HemisphereLight(0xffffff, 0x445566, 0.9));
    const sun = new THREE.DirectionalLight(0xffffff, 0.7); sun.position.set(4, 8, 6); scene.add(sun);
    const clip = new THREE.Plane(new THREE.Vector3(0, 0, -1), 0); let cut = opts.cutaway !== false;
    clip.constant = cut ? 0 : 100;

    // ---- theme tokens (CSS custom properties on the host) ----
    const cv1 = document.createElement("canvas"); cv1.width = cv1.height = 1; const cx = cv1.getContext("2d", { willReadFrequently: true });
    const tok = (name, fb) => { const s = getComputedStyle(host).getPropertyValue(name).trim() || fb;
      try { cx.clearRect(0, 0, 1, 1); cx.fillStyle = "#000"; cx.fillStyle = s; cx.fillRect(0, 0, 1, 1); const d = cx.getImageData(0, 0, 1, 1).data; return new THREE.Color(d[0] / 255, d[1] / 255, d[2] / 255); }
      catch { return new THREE.Color(fb); } };
    let T = {};
    const readTokens = () => { T = { bg: tok("--ms-bg", "#0b0c10"), paper: tok("--ms-paper", "#171a22"), ink: tok("--ms-ink", "#eceef2"), muted: tok("--ms-muted", "#868a96"),
      line: tok("--ms-line", "#2c303b"), ember: tok("--ms-ember", "#ff9a4d"), emberSoft: tok("--ms-ember-soft", "#ffd2a3"), o2: tok("--ms-o2", "#58b4e6"), o2Soft: tok("--ms-o2-soft", "#1c3047") }; };
    const mix = (a, b, t) => a.clone().lerp(b, t);

    // ---- geometry ----
    const geomOf = (arr) => { const n = arr.length, pos = new Float32Array(n);
      for (let i = 0; i < n; i += 3) { pos[i] = arr[i] / 1000; pos[i + 1] = arr[i + 2] / 1000; pos[i + 2] = -arr[i + 1] / 1000; }
      const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(pos, 3)); g.computeVertexNormals(); return g; };
    const mk = (o) => { const m = new THREE.MeshStandardMaterial({ transparent: o.op < 1, opacity: o.op, side: THREE.DoubleSide, depthWrite: o.op >= 1, roughness: .8, metalness: .05, flatShading: !o.shell }); if (o.clip) m.clippingPlanes = [clip]; return m; };
    const M = { hull: mk({ op: .26, shell: 1, clip: 1 }), soyuz: mk({ op: .3, shell: 1, clip: 1 }), panel: mk({ op: 1, clip: 1 }), tgk: mk({ op: 1 }), cart: mk({ op: 1 }) };
    const edgeMats = [];
    Object.keys(DATA.parts).forEach((name) => {
      const g = geomOf(DATA.parts[name]);
      const m = name === "KV_HULL" || name === "CORE_PRK_HULL" ? M.hull : name === "SOYUZ_OM_HULL" ? M.soyuz : name === "TGK_HOUSING" ? M.tgk : name === "TGK_CARTRIDGE" ? M.cart : M.panel;
      const mesh = new THREE.Mesh(g, m);
      if (m === M.hull || m === M.soyuz) { const em = new THREE.LineBasicMaterial({ transparent: true, opacity: .5, clippingPlanes: [clip] }); edgeMats.push(em); mesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(g, 25), em)); }
      scene.add(mesh);
    });
    const grid = new THREE.GridHelper(16, 16, 0x888888, 0x888888); grid.material.transparent = true; grid.material.opacity = .18; grid.position.set(3.3, -2.0, 0); scene.add(grid);

    // ---- fire jet, fan duct ----
    const jetO = W(2.7, 1.0, -0.9), jetD = W(0, -1, 0).normalize();
    const flameM = new THREE.MeshBasicMaterial({ transparent: true, opacity: .55, side: THREE.DoubleSide, depthWrite: false });
    const coreM = new THREE.MeshBasicMaterial({ transparent: true, opacity: .85, side: THREE.DoubleSide, depthWrite: false });
    const fire = new THREE.Group(); scene.add(fire);
    const flame = new THREE.Mesh(new THREE.ConeGeometry(.11, 1, 24, 1, true), flameM);
    flame.quaternion.setFromUnitVectors(new THREE.Vector3(0, -1, 0), jetD); fire.add(flame);
    const core = new THREE.Mesh(new THREE.ConeGeometry(.05, .55, 18, 1, true), coreM); core.quaternion.copy(flame.quaternion); fire.add(core);
    let fireKw = 20;
    const placeFire = () => { const s = fireKw >= 40 ? 1.3 : 1; flame.scale.set(s, s, s); core.scale.set(s, s, s);
      flame.position.copy(jetO).addScaledVector(jetD, .5 * s); core.position.copy(jetO).addScaledVector(jetD, .275 * s); };
    placeFire();
    const duct = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(.6, .2, .4)), new THREE.LineBasicMaterial()); duct.position.copy(W(.3, 0, .5)); scene.add(duct);
    const fanArrow = new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), W(.6, 0, .5), 1.0, 0xffffff, .16, .09); scene.add(fanArrow);

    // ---- pick targets: the nozzle point, candidate points, library dots and probes (constant pixel size) ----
    const PRB = DATA.probes || {}, picks = [], labels = [];
    const sphGeo = new THREE.SphereGeometry(1, 16, 12);
    const mkLab = (txt, cls, pos) => { const d = document.createElement("div"); d.className = "ms-lab " + cls; d.textContent = txt; host.appendChild(d); const o = { d, pos }; labels.push(o); return o; };
    const addPick = (o) => { const mat = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true }); const s = new THREE.Mesh(sphGeo, mat); s.position.copy(o.pos);
      const h = new THREE.Mesh(sphGeo, new THREE.MeshBasicMaterial({ visible: false })); s.add(h); o.mesh = s; o.hit = h; o.mat = mat; scene.add(s); picks.push(o); return o; };
    if (opts.probes) Object.keys(PRB).forEach((k) => { const p = PRB[k]; addPick({ id: k, kind: "probe", px: 3.5, pos: W(p[0], p[1], p[2]) }); });
    if (opts.labels !== false) [["core module", W(-3.3, 0, 2.2)], ["Kvant-1", W(3.0, 0, 2.1)], ["Soyuz", W(7.9, 0, 1.3)], ["TGK fire", W(2.7, 1.5, -.6)], ["fan", W(.3, 0, .8)]].forEach((a) => mkLab(a[0], "part", a[1]));

    // ---- core-module hatch: a disc in the plane normal to x, not clipped by the cutaway ----
    const hatchLine = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(Array.from({ length: 64 }, (_, i) => { const a = i / 64 * Math.PI * 2; return W(-.1, .4 * Math.cos(a), .4 * Math.sin(a)); })), new THREE.LineBasicMaterial());
    const hatchFill = new THREE.Mesh(new THREE.CircleGeometry(.4, 48), new THREE.MeshBasicMaterial({ color: 0xff8a75, transparent: true, opacity: .85, side: THREE.DoubleSide }));
    hatchFill.rotation.y = Math.PI / 2; hatchFill.position.copy(W(-.1, 0, 0)); hatchFill.visible = false;
    scene.add(hatchLine); scene.add(hatchFill);
    let hatchClosed = false; const hatchLab = opts.labels !== false ? mkLab("core hatch", "part", W(-.1, 0, .6)) : null;

    let arrow = null, sel = null, fanOn = true, custom = null, customArrow = null;
    const dyn = [], libDots = [];   // candidate markers (replaced on each call) and library-run dots
    const applyTheme = () => { readTokens();
      M.hull.color.copy(T.muted); M.soyuz.color.copy(mix(T.muted, T.o2, .4)); M.panel.color.copy(mix(T.muted, T.paper, .45));
      M.tgk.color.copy(mix(T.ink, T.muted, .3)); M.cart.color.copy(mix(T.ember, T.ink, .35));
      edgeMats.forEach((m) => m.color.copy(T.muted));
      flameM.color.copy(T.ember); coreM.color.copy(T.emberSoft);
      duct.material.color.copy(T.o2); fanArrow.setColor(T.o2); grid.material.color.copy(T.line); hatchLine.material.color.copy(T.muted);
      recolor(); };
    const fmt = (v) => Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(2);
    function recolor() {
      picks.forEach((o) => {
        if (o.kind === "probe") { o.mat.color.copy(T.muted); return; }
        if (o.kind === "lib") { o.mat.color.copy(T.o2); o.mat.opacity = .75; return; }
        if (o.kind === "cand") { o.mat.color.copy(o === sel ? T.ember : T.emberSoft); o.mat.opacity = o.ok === false ? .4 : 1; o.lab.d.classList.toggle("sel", o === sel); return; }
        if (o.kind === "custom") { o.mat.color.copy(T.ember); return; }
      });
      if (opts.onScale) opts.onScale(null);
      need();
    }
    // ---- jet arrow: length by flow, colour by agent; the custom nozzle point and a selected candidate share it ----
    const JET_LEN = { 2: .4, 6: .7, 20: 1.0, 60: 1.3 }, JET_COL = { CO2: 0xd7b4ff, N2: 0x58b4e6, He: 0x4cc79a };
    let jet = null, customC = null;   // jet: {agent, flow} or null; customC: the last setCustom() argument
    const jetArrow = (dir, pos) => { const len = (jet && JET_LEN[jet.flow]) || .75, col = (jet && JET_COL[jet.agent]) || T.ember.getHex(), head = Math.min(.3, .18 * len / .75);
      return new THREE.ArrowHelper(dir, pos, len, col, head, head * .55); };
    const aimDir = (a) => /^[+-][xyz]$/.test(a || "") ? W(a[1] === "x" ? (a[0] === "-" ? -1 : 1) : 0, a[1] === "y" ? (a[0] === "-" ? -1 : 1) : 0, a[1] === "z" ? (a[0] === "-" ? -1 : 1) : 0) : null;
    const drawCustomArrow = () => { if (customArrow) { scene.remove(customArrow); customArrow = null; } const d = custom && customC && aimDir(customC.aim); if (d) { customArrow = jetArrow(d, custom.pos); scene.add(customArrow); } };
    // A fixed, automatic suppression outlet (not a hand-held bottle): a discharge head at the point, fed by a pipe drop
    // from the nearest panel (radially outward from the module axis, or the ceiling near the axis) and a supply line
    // running along the panel toward the agent tank. Simulation frame: x along the module, radius from the x axis.
    const extinguisher = (pos, dir) => {
      const g = new THREE.Group();
      const pipeM = new THREE.MeshStandardMaterial({ color: 0x9aa3ab, roughness: .35, metalness: .7 });
      const headM = new THREE.MeshStandardMaterial({ color: 0x2b2f33, roughness: .5, metalness: .4 });
      const redM = new THREE.MeshStandardMaterial({ color: 0xc8231b, roughness: .5 });
      const tube = (a, b, r, m) => { const d = b.clone().sub(a), L = d.length(); if (L < 1e-3) return;
        const c = new THREE.Mesh(new THREE.CylinderGeometry(r, r, L, 12), m); c.position.copy(a).add(b).multiplyScalar(.5);
        c.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), d.normalize()); g.add(c); };
      // world (three) -> simulation: x = X, y = -Z, z = Y; radial direction in the y-z plane
      const sy = -pos.z, sz = pos.y, r = Math.hypot(sy, sz);
      let out = r > .3 ? W(0, sy / r, sz / r) : W(0, 0, 1);
      if (Math.abs(out.dot(dir)) > .95) out = W(0, 0, 1).dot(dir) > .95 ? W(0, sy >= 0 ? 1 : -1, 0) : W(0, 0, 1);
      const wallR = 1.35, len = Math.max(.12, Math.min(.9, wallR - (r > .3 ? r : 0)));
      const wall = pos.clone().add(out.clone().multiplyScalar(len));
      tube(pos, wall, .018, pipeM);                                                   // pipe drop from the panel
      tube(wall.clone().add(W(-.45, 0, 0)), wall.clone().add(W(.25, 0, 0)), .022, pipeM);  // supply line along the panel
      const mount = new THREE.Mesh(new THREE.BoxGeometry(.09, .09, .09), redM); mount.position.copy(wall); g.add(mount);   // valve / tee, fire-system red
      const body = new THREE.Mesh(new THREE.CylinderGeometry(.03, .03, .06, 16), headM);   // discharge head along the aim
      body.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir); body.position.copy(pos); g.add(body);
      const tip = new THREE.Mesh(new THREE.CylinderGeometry(.045, .022, .04, 16, 1, true), headM);
      tip.quaternion.copy(body.quaternion); tip.position.copy(pos).add(dir.clone().multiplyScalar(.045)); g.add(tip);
      return g;
    };
    const select = (o, fire) => {
      sel = o; if (arrow) { scene.remove(arrow); arrow = null; }
      if (o && o.kind === "cand" && o.dir) { arrow = new THREE.ArrowHelper(o.dir, o.pos, .75, T.ember.getHex(), .18, .1); scene.add(arrow); }
      recolor();
      if (fire && opts.onPick) opts.onPick(o ? o.id : null);
    };

    // ---- orbit (minimal: drag to rotate, wheel / pinch to zoom) ----
    const target = new THREE.Vector3(2.45, -.2, 0); let rad = 16, th = 0, ph = 1;
    const homePose = () => { const d = new THREE.Vector3(.08, .42, .9).normalize(); const vh = camera.fov * Math.PI / 180, hh = 2 * Math.atan(Math.tan(vh / 2) * camera.aspect);
      return { th: Math.atan2(d.x, d.z), ph: Math.acos(d.y), rad: Math.max(6.9 / Math.tan(hh / 2), 4.5 / Math.tan(vh / 2)) * 1.02, target: new THREE.Vector3(2.45, -.2, 0) }; };
    const setPose = (p) => { th = p.th; ph = p.ph; rad = p.rad; target.copy(p.target); need(); };
    const home = () => setPose(homePose());
    const place = () => { const s = Math.sin(ph); camera.position.set(target.x + rad * s * Math.sin(th), target.y + rad * Math.cos(ph), target.z + rad * s * Math.cos(th)); camera.lookAt(target); };
    const ptrs = {}; let moved = 0, pinch0 = 0, rad0 = 0, anim = null;
    if (opts.interactive !== false) {
      cvs.addEventListener("pointerdown", (e) => { cvs.setPointerCapture(e.pointerId); ptrs[e.pointerId] = { x: e.clientX, y: e.clientY }; moved = 0; anim = null;
        const k = Object.keys(ptrs); if (k.length === 2) { const a = ptrs[k[0]], b = ptrs[k[1]]; pinch0 = Math.hypot(a.x - b.x, a.y - b.y); rad0 = rad; } });
      cvs.addEventListener("pointermove", (e) => { const p = ptrs[e.pointerId]; if (!p) return; const dx = e.clientX - p.x, dy = e.clientY - p.y; p.x = e.clientX; p.y = e.clientY;
        const k = Object.keys(ptrs); moved += Math.abs(dx) + Math.abs(dy);
        if (k.length === 1) { th -= dx * .006; ph = Math.max(.08, Math.min(Math.PI - .08, ph - dy * .006)); need(); }
        else if (k.length === 2) { const a = ptrs[k[0]], b = ptrs[k[1]], d = Math.hypot(a.x - b.x, a.y - b.y); if (pinch0 > 0) { rad = Math.max(2.5, Math.min(40, rad0 * pinch0 / d)); need(); } } });
      const up = (e) => { const had = ptrs[e.pointerId]; delete ptrs[e.pointerId]; if (had && e.type === "pointerup" && moved < 5 && !Object.keys(ptrs).length) click(e); };
      cvs.addEventListener("pointerup", up); cvs.addEventListener("pointercancel", up);
      cvs.addEventListener("wheel", (e) => { e.preventDefault(); rad = Math.max(2.5, Math.min(40, rad * Math.exp(e.deltaY * .001))); need(); }, { passive: false });
    }
    const ray = new THREE.Raycaster(), mv = new THREE.Vector2();
    if (opts.interactive !== false) cvs.addEventListener("pointermove", (e) => { if (Object.keys(ptrs).length || !libDots.length) return;
      const r = cvs.getBoundingClientRect(); mv.set((e.clientX - r.left) / r.width * 2 - 1, -((e.clientY - r.top) / r.height * 2 - 1)); ray.setFromCamera(mv, camera);
      const h = ray.intersectObjects(libDots.map((o) => o.hit), false)[0], o = h && libDots.find((d) => d.hit === h.object); cvs.title = o ? o.title : ""; });
    function click(e) {
      if (opts.pickable === false) return;
      const r = cvs.getBoundingClientRect(); mv.set((e.clientX - r.left) / r.width * 2 - 1, -((e.clientY - r.top) / r.height * 2 - 1)); ray.setFromCamera(mv, camera);
      const hits = ray.intersectObjects(picks.filter((o) => o.kind !== "lib").map((o) => o.hit), false);
      if (!hits.length) { if (opts.onPick) opts.onPick(null); return; }
      let best = null; hits.forEach((x) => { for (const o of picks) if (o.hit === x.object && !best) best = o; });
      select(best, true);
    }

    // ---- 3D results: the viewer's iso-surface pack ----
    const flowGroup = new THREE.Group(); scene.add(flowGroup);
    const FLOW = { data: null, frame: 0, meshes: {}, cache: {}, surface: "temperature" };
    async function loadFlow(url) {
      const res = await fetch(url); if (!res.ok) throw new Error(`flow ${res.status}`);
      const b64 = await res.text(); const bin = atob(b64.trim()), bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const buf = bytes.buffer, hl = new DataView(buf).getUint32(0, true);
      const H = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, hl)));
      Object.values(FLOW.meshes).forEach((m) => { flowGroup.remove(m); m.geometry.dispose(); });
      FLOW.meshes = {}; FLOW.cache = {}; FLOW.data = { H, buf, base: 4 + hl }; FLOW.frame = 0;
      showFrame(0);
      return { frames: H.frames.map((f) => f.t), isos: H.isos };
    }
    function isoGeometry(fi, ii) {
      const key = fi + ":" + ii; if (FLOW.cache[key] !== undefined) return FLOW.cache[key];
      const { H, buf, base } = FLOW.data, iso = H.frames[fi].iso[ii];
      if (!iso) return (FLOW.cache[key] = null);
      const q = new Uint16Array(buf, base + iso.v, iso.nv * 3), f = new Uint32Array(buf, base + iso.f, iso.nf * 3);
      const pos = new Float32Array(iso.nv * 3), [ox, oy, oz] = H.origin, [ex, ey, ez] = H.extent;
      for (let i = 0; i < iso.nv; i++) { const x = ox + q[3 * i] / 65535 * ex, y = oy + q[3 * i + 1] / 65535 * ey, z = oz + q[3 * i + 2] / 65535 * ez; pos[3 * i] = x; pos[3 * i + 1] = z; pos[3 * i + 2] = -y; }
      const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(pos, 3)); g.setIndex(new THREE.BufferAttribute(f.slice(), 1)); g.computeVertexNormals();
      return (FLOW.cache[key] = g);
    }
    function showFrame(fi) {
      if (!FLOW.data) return; const { H } = FLOW.data; FLOW.frame = fi;
      H.isos.forEach((iso, ii) => { const st = ISO[iso.name]; if (!st) return; let m = FLOW.meshes[iso.name];
        const on = st.surface === FLOW.surface, g = on ? isoGeometry(fi, ii) : null;
        if (!m) { m = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshStandardMaterial({ color: st.color, transparent: true, opacity: st.opacity, side: THREE.DoubleSide, depthWrite: false, roughness: .9 })); m.renderOrder = 2; flowGroup.add(m); FLOW.meshes[iso.name] = m; }
        m.visible = !!g; if (g) m.geometry = g; });
      need();
    }
    const clearFlow = () => { Object.values(FLOW.meshes).forEach((m) => { flowGroup.remove(m); m.geometry.dispose(); }); FLOW.meshes = {}; FLOW.cache = {}; FLOW.data = null; need(); };

    // ---- render on demand ----
    let raf = 0; const tmp = new THREE.Vector3();
    const need = () => { if (!raf) raf = requestAnimationFrame(draw); };
    function draw(ts) {
      raf = 0;
      if (anim) { const k = Math.min(1, (ts - anim.t0) / anim.ms), e = 1 - Math.pow(1 - k, 3);
        th = anim.a.th + (anim.b.th - anim.a.th) * e; ph = anim.a.ph + (anim.b.ph - anim.a.ph) * e; rad = anim.a.rad + (anim.b.rad - anim.a.rad) * e;
        target.lerpVectors(anim.a.target, anim.b.target, e);
        if (k >= 1) { const done = anim.done; anim = null; if (done) done(); } else need(); }
      place(); camera.updateMatrixWorld();
      const H = cvs.clientHeight || 1, tn = 2 * Math.tan(camera.fov * Math.PI / 360) / H, w = cvs.clientWidth;
      picks.forEach((o) => { const d = camera.position.distanceTo(o.pos), r = o.px * tn * d; o.mesh.scale.setScalar(r); o.hit.scale.setScalar(Math.max(1, 8 / o.px)); });
      renderer.render(scene, camera);
      picks.forEach((o) => { if (o.lab) placeLab(o.lab, o.pos, w, H); });
      labels.forEach((l) => { if (l.pos) placeLab(l, l.pos, w, H); });
    }
    function placeLab(l, pos, w, H) { tmp.copy(pos).project(camera); const vis = tmp.z < 1; l.d.style.display = vis ? "" : "none";
      if (vis) l.d.style.transform = `translate(${(tmp.x * .5 + .5) * w}px,${(-tmp.y * .5 + .5) * H}px) translate(-50%,-150%)`; }
    let first = true;
    function resize() { const w = host.clientWidth, h = host.clientHeight; if (!w || !h) return; renderer.setSize(w, h, false); cvs.style.width = "100%"; cvs.style.height = "100%";
      camera.aspect = w / h; camera.updateProjectionMatrix(); host.classList.toggle("ms-small", w < 560); if (first) { first = false; home(); } else need(); }
    const ro = window.ResizeObserver ? new ResizeObserver(resize) : null; if (ro) ro.observe(host); else window.addEventListener("resize", resize);
    const mo = new MutationObserver(applyTheme); mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "class"] });
    applyTheme(); resize(); need();

    return {
      setSelected: (id) => select(picks.find((o) => o.id === id && o.kind === "cand") || null, false),
      getSelected: () => (sel ? sel.id : null),
      // candidates: [{id, xyz, aim, ok, label}] in the world frame; clicking one calls onPick(id)
      setCandidates: (list) => {
        dyn.forEach((o) => { scene.remove(o.mesh); o.lab.d.remove(); picks.splice(picks.indexOf(o), 1); labels.splice(labels.indexOf(o.lab), 1); if (sel === o) sel = null; });
        dyn.length = 0;
        (list || []).forEach((c) => { const d = /^[+-][xyz]$/.test(c.aim || "") ? W(...[c.aim[1] === "x" ? (c.aim[0] === "-" ? -1 : 1) : 0, c.aim[1] === "y" ? (c.aim[0] === "-" ? -1 : 1) : 0, c.aim[1] === "z" ? (c.aim[0] === "-" ? -1 : 1) : 0]) : null;
          const o = addPick({ id: c.id, kind: "cand", px: 7.5, pos: W(c.xyz[0], c.xyz[1], c.xyz[2]), dir: d, ok: c.ok }); o.lab = mkLab(c.label != null ? c.label : c.id, "cand", null); dyn.push(o); });
        recolor();
      },
      // library runs as small dots: [{xyz, aim, title}]; the title shows on hover
      setLibraryPoints: (list) => {
        libDots.forEach((o) => { scene.remove(o.mesh); picks.splice(picks.indexOf(o), 1); });
        libDots.length = 0;
        (list || []).forEach((c) => { const o = addPick({ id: "lib", kind: "lib", px: 3.5, pos: W(c.xyz[0], c.xyz[1], c.xyz[2]) }); o.title = c.title || ""; libDots.push(o); });
        recolor();
      },
      // the nozzle: a fixed automatic discharge head on a pipe drop from the panel, and the jet arrow; no 3D label
      setCustom: (c) => {
        if (custom) { scene.remove(custom.mesh); custom = null; }
        if (customArrow) { scene.remove(customArrow); customArrow = null; }
        customC = c || null;
        if (!c) { need(); return; }
        const pos = W(c.xyz[0], c.xyz[1], c.xyz[2]), d = aimDir(c.aim) || W(1, 0, 0);
        custom = { pos, mesh: extinguisher(pos, d) };
        scene.add(custom.mesh);
        drawCustomArrow();
        recolor();
      },
      // j: {agent: "CO2"|"N2"|"He"|null, flow: 2|6|20|60|null} or null; re-draws the arrows
      setJet: (j) => { jet = j || null; if (sel) select(sel, false); drawCustomArrow(); need(); },
      // closed: a filled disc; open: outline only. Not clipped by the cutaway
      setHatch: (closed) => { hatchClosed = !!closed; hatchFill.visible = hatchClosed; if (hatchLab) hatchLab.d.textContent = hatchClosed ? "core hatch · closed" : "core hatch"; need(); },
      setFan: (on) => { fanOn = !!on; fanArrow.visible = fanOn; duct.visible = true; need(); },
      setFire: (kw) => { fireKw = kw || 20; placeFire(); need(); },
      showFire: (on) => { fire.visible = !!on; need(); },
      setCut: (on) => { cut = !!on; clip.constant = cut ? 0 : 100; need(); },
      getCut: () => cut,
      home,
      flyIn: (ms = 4200, done) => { const h = homePose(); setPose({ th: h.th + .9, ph: Math.min(1.35, h.ph + .25), rad: 46, target: new THREE.Vector3(1.5, .5, 0) });
        anim = { a: { th, ph, rad, target: target.clone() }, b: h, t0: performance.now(), ms, done }; need(); },
      loadFlow, showFrame, clearFlow,
      setSurface: (s) => { FLOW.surface = s; showFrame(FLOW.frame); },
      probes: PRB,
      refresh: () => { applyTheme(); resize(); },
      dispose: () => { if (ro) ro.disconnect(); mo.disconnect(); renderer.dispose(); labels.forEach((l) => l.d.remove()); cvs.remove(); },
    };
  }
  window.MirScene = { create, load, ISO };
})();
