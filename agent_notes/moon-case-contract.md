# Moon case in the sim app: shared contract

Goal: `/mir/main?case=moon` shows the same lab page as the Mir case (3-D scene, Setup, Run, Result
with field slices and charts) for the lunar habitat geometry in `simulation/moon/`. The Mir case
(`case` absent or `mir`) must behave exactly as before: every existing test in `rag/test_sim_*.py`,
`rag/test_mir_*.py` and `tests/` keeps passing. Final goal is feature parity (chat, sweep, dashboard,
report); this pass delivers the core flow and hides what is not ready.

Five people work in this worktree at the same time. Stay inside your own files (listed in your brief).
Do not commit, push, stash, switch branches or run `git checkout`/`git restore` on files you do not own.

## 1. Case selection

- The page case is the `case` query parameter of the page URL (`moon` | `mir`, default `mir`);
  `env=moon` is an alias.
- Every request the page makes for the moon case carries `case=moon` as a query parameter:
  `/api/sim/*`, `/api/mir/*`, `/mir/viewer/*`, `/mir/fields/*`, `/mir/solve/*`.
  Frontend: `rag/static/sim_case.js` (loaded first) exposes `window.SimCase` and wraps `window.fetch`
  so same-origin requests to those prefixes get `case=moon` appended; `SimCase.url(u)` does the same
  for iframe/src URLs.
- Backend: a request-scoped `contextvars.ContextVar` in `rag/sim_routes.py`, `CASE` (default `"mir"`),
  set by an HTTP middleware from the query parameter, read through `current_case()`.
  Unknown values fall back to `"mir"`.

## 2. Moon bundle directory

`bundle_dir()` for case `moon` = `$WILLOWISP_SIM_DIR_MOON`, else `<repo>/simulation/moon/bundle`
(committed). Same layout as the Mir bundle:

```
simulation/moon/bundle/
  index.json                     schema "willowisp.mir.library/1" (same key set as the Mir sample)
  fields/meta.json               same format as simulation/mir/sample_bundle/fields/meta.json
  fields/moon_baseline.bin, .v.bin, .series.json
  solve/moon_baseline.json
  viewer/index.html              3-D viewer page speaking the mir:* postMessage protocol
  viewer/flow/index.json, flow_moon_baseline.b64.txt
```

Jobs of the moon case live in `<repo>/data/sim_moon/jobs/<id>/` (Mir: `data/sim/jobs/`).

## 3. Vocabulary

- Run id of the cached run: `moon_baseline`. FDS CHID of the cached run: `moon_baseline`.
- index.json: `"case": "moon_habitat"`, `"family": "moon"`, `"control": "moon_baseline"`,
  `"positions": {}`,
  `"atmospheres": {"moon": {"o2": 0.30, "p_kpa": 70.3, "label": "Moon base"}}`,
  `"factors": {"gravity_m_s2": [1.62, 0, 9.81], "atmosphere": ["moon"], "fan_on": [true], "hrr_kw": [20]}`.
- Run `params`: `{"gravity_m_s2": 1.62, "atmosphere": "moon", "o2": 0.30, "p_kpa": 70.3, "fan_on": true,
  "fan_flow_m3_s": 0.1, "hrr_kw": 20, "burn_s": 300, "t_end_s": 600, "ext": null}`.
- The one experiment property is gravity: factor key `gravity_m_s2`, levels 1.62 (Moon, default),
  0 (orbit), 9.81 (Earth). In the page settings it is `devices.gravity_m_s2`.
- Probes (FDS DEVC ids, each with `_temperature`, `_visibility`, `_oxygen`, `_carbon_monoxide`,
  `_background_pressure`): `above_fire`, `stair_top`, `upper_ceiling`, `upper_crew`, `airlock_hatch`,
  `lower_center`. Crew probes: `upper_crew`, `airlock_hatch`.
- Ignition at 30 s, burn 300 s, end 600 s. Frame: z up, floor z = 0, airlock on -x, fire on the
  battery rack at about (0, -1.1, 0.9) m. Grid: origin (-3.4, -2.2, 0.0), dx 0.2, 28 x 22 x 28 cells.

## 4. Source data that exists

- `simulation/moon/runs/baseline/`: the complete FDS output of the cached run (`.fds`, `.out`, `.smv`,
  24 `.sf` slices, 31 Plot3D `.q`, `_devc.csv`, `_hrr.csv`, `run.log`). Not committed (gitignored).
- `simulation/moon/simulation/`: `conditions.json`, `make_inputs.py` (`--reuse-grid` needs no CadQuery),
  `inputs/moon_<scenario>.fds`, `inputs/fds_grid.npz`.
- `simulation/moon/geometry/cad/scene.json` (triangles per part, m), `parts.json`.
- `simulation/moon/cached/flow_baseline.b64.txt` (3-D iso-surface snapshots, flow3d format).
- Python with numpy, scikit-image, cadquery:
  `/private/tmp/claude-501/-Users-eric-ws-0-misc-school-nasa-apps/f5d24bbf-3f26-42a0-8544-24146bcee866/scratchpad/cqvenv/bin/python`
  App Python (fastapi, pytest): `/Users/eric/ws/0_misc/school/nasa_apps/willowisp/.venv/bin/python`.
  FDS: `~/FDS/FDS-6.11.1/bin/fds` (set `OPAL_PREFIX=~/FDS/FDS-6.11.1/bin/openmpi`).

## 5. Rules

- Smallest change to shared Mir files; guard every moon branch on the case so Mir is untouched.
- English in code, comments and docs. No new dependencies.
- Do not start long-lived servers. Run the existing tests you might affect before reporting.
- Report honestly: what works, what you verified and how, what is stubbed or hidden, files changed.
