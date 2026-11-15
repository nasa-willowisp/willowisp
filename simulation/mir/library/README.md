# Mir simulation library: contract for the app

For the Start page, Main page, Q&A panel, Dashboard (Hyungju) and the parameter table / sweep / DoE
view (Yuin). Freeze: **Sun 15 Nov 12:00 KST**. Owner of this side: Eric.

This describes what is in the code on branch `mir-flow` (uncommitted at the time of writing), not
the plan. Code: `library.py` (lookups), `export.py` (bundle builder), `rag/sim_routes.py` (HTTP),
`viewer/template.html` (3-D viewer), fly-in page (`local_dev/modeling/mir_exterior/viewer/flyin_template.html`).

## 0. v4.1 update (SA-18, 15 Nov): read this first

The library now follows the locked Kvant-1 geometry **v4.1** and the **ext360** run family
(`local_dev/agent_notes/app_plan/sim_contract_changes.md`). Where the sections below say v2
(P1-P6, `ext_P*_*_q*`, Moon Base, agent/flow sweeps), this section wins.

- **Runs**: `ext360_control` (group `control`, no discharge) and `ext360_P1` ... `ext360_P7`
  (group `extinguisher`). All: cabin air, fan on (0.065 m3/s), 20 kW, ignition 30 s, burn 300 s,
  CO2 20 L/s from 60 s for 20 s, T_END 360 s, EXTINCTION 2.
- **Factors** keep every key, each with one level (SA-4); only `ext_position` varies:
  `[null, "P1", ..., "P7"]`. Adding levels later is a data change.
- **New top-level keys**: `family` (`"ext360"`), `control` (the control run id), `caveat`
  (show on the run card: the candle O2 is a tracer, results are a best case; read out / not out
  and the ranking, not the seconds), `geometry`:
  `{"version": "v4.1", "origin": [-4.2, -2.2, -2.2], "dx": 0.2, "shape": [77, 22, 22],
  "candle_xyz": [2.8, 1.1, -0.7], "jet_axis": "-y", "candle_cell": [34, 15, 7], "fluid_b64": ...}`
  (`fluid_b64` = the open-air mask of `fds_grid.npz`, one bit per cell, (k, j, i) order, MSB first).
- **`positions[Pn]`**: `label`, `about`, `uvw` and `aim_spec` (what to send for the preset),
  `aim` (resolved axis; `dir` is the same, kept for old pages), `xyz` (nozzle cell centre FDS
  uses) and `xyz_m` (the point asked for, the contract table's numbers; P3, P4, P7 sit on a cell
  face, so `xyz` differs from `xyz_m` by 0.1 m there).
- **`params.ext`** of a run: `position` (preset id), `agent`, `flow_l_s`, `start_s`,
  `duration_s`, plus `uvw`, `xyz` (nozzle cell centre) and `aim`, so the viewer can place the
  marker without the resolver.
- **Free-point runs** (`export.py --extra <manifest> --into <bundle>`, e.g. the demo answer's
  candidates in `sample_bundle`, manifest `runs/demo_cache/cached_demo_runs.json`): `params.ext.position`
  is `"pt"` (the app's key for a free point, not a preset) and `xyz` / `aim` say where the nozzle is;
  `/mir/main` matches them by coordinates (`mir_goal_a.js` `findRun`: within 0.35 m, same aim, same
  agent, flow and start; `duration_s` is not compared). Run ids drop the folder's `full`:
  `runs/demo_cache/ext360full_C2_CO2q3` is `ext360_C2_CO2q3`. They carry `"seed": false`, so a
  first visit's job list (`sim_jobs.js` `seedRuns`) still gets only the other runs. Their solver fields are added with
  `agent_notes/sim-app/sim-runs/field-board/add_bundle_fields.py` (the bundle's colour scales are kept).
- **A position in a query or sweep** is a preset id or `{"u", "v", "w", "aim"}` (m from the
  candle face centre; u +x aft, v along the jet (-y), w up; aim `auto` | `jet` | `+x` ... `-z`,
  default `auto`). On HTTP send the object as JSON text, URL-encoded (`JSON.stringify`, then `encodeURIComponent` or
  `URLSearchParams`): `?ext_position=%7B%22u%22%3A0%2C%22v%22%3A2.6%2C%22w%22%3A0%2C%22aim%22%3A%22%2By%22%7D`.
  A raw `+` in the query string arrives as a space and is a 400.
  `library.resolve_position(index, pos)` places it on its 0.2 m nozzle cell with build.py's own
  arithmetic (it reproduces all 89 `kvant1_ext_u*` sweep inputs) and checks build.py's rules
  (nozzle cell and the cell it blows into are open air, not the candle cell); the routes answer
  400 otherwise. A preset and a point in the same cell with the same aim are the same run
  (`match: "exact"`). Otherwise the position difference carries `distance_m` and weighs
  10 per metre (+2 if the aim differs). Click-to-place: snap the click to the nearest cached
  run's `params.ext.xyz` and send that run's preset id.
- **Metrics** of the real runs are read from the run folders by `export.py` (no CO2 probe in
  ext360: crew `*_max_co2` is the agent CO2 fraction, 0 in the control, so `crew_co2_excess` is
  the agent CO2 that reached the crew). Outcome rules are unchanged (section 9).

Build the real bundle (outside git; `data/` is ignored):

```bash
cd <repo>   # this checkout
G=~/ws/0_misc/school/nasa_apps/local_dev/modeling/mir_geometry
<venv>/bin/python simulation/mir/library/export.py --geo $G --flow $G/viewer/flow_ext360 --out data/sim
# serve it: the app reads <repo>/data/sim by default, or WILLOWISP_SIM_DIR=<dir>
```

It reads `runs/ext360_*/` (`kvant1_<id>_hrr.csv`, `_devc.csv`, `.out`), copies the flow files
listed in `<flow>/index.json` for these ids (`--flow`, default `<geo>/viewer/flow`; the ext360
flow from `postprocess_flow.py` is in `viewer/flow_ext360`) to `<out>/viewer/flow/`, and then
writes the v4.1 viewer page (`geometry_v41/make_viewer.py`) to `<out>/viewer/index.html`: the
router serves flow files only next to the page it serves. With no flow files it writes no page
and the router assembles the current one. It also copies the fly-in page. Runs still writing show
as `running`, missing ones as `pending`; rerun the command when they finish. `--mock` rewrites
`mock/index.json` (8 synthetic runs, same shape, no flow).

## 1. What this is

- A **library of precomputed FDS runs** of the 1997 Mir Kvant-1 oxygen-candle fire. Nothing is
  simulated on request. One FDS run takes 5-10 min on Eric's machine, so the app only looks up
  runs that already exist.
- When the user sets knobs and presses **Run**, Main calls `POST /api/sim/run` and shows the run
  only if it is **exactly** that setting; otherwise it says "not simulated yet" and never shows a
  different run. `GET /api/sim/nearest` still answers the nearest run (for tools and click-to-place);
  where it is shown, label it that way:
  - `match: "exact"` → "Precomputed run: <label>"
  - `match: "nearest"` → "Nearest precomputed run: <label>. Differs in: <factor> (asked X, shown Y)"
    from `differences`.
  - `mock: true` (or header `X-Sim-Mock: 1`) → show a visible "synthetic numbers" badge.
- Two run families:

| Family | Ids | Extinction model | Length |
|---|---|---|---|
| Classic smoke-spread runs | `baseline`, `fan_off`, `short_90s`, `long_14min`, `hrr_40kw`, `moon_base` | off (fire cannot go out) | 600 s |
| Extinguisher study | `ext_control`, `ext_P*_*_q*`, `ext_P1_CO2_q20_<variant>` | on (AIT 200 C, critical flame temp 1420 C) | 360 s |

Timeline of every run: fan spins up 0-30 s, ignition at 30 s (5 s ramp), fire burns `burn_s`
(300 s default), discharge (extinguisher runs) starts at `start_s` (60 s default) for 20 s.

## 2. Bundle layout and how to build it

The server reads one directory, the **bundle**: `$WILLOWISP_SIM_DIR`, else `<repo>/data/sim`.
If `<dir>/index.json` is missing, the committed mock `simulation/mir/library/mock/index.json` is
served instead.

```
<bundle>/index.json                  run library, schema "willowisp.mir.library/1"
<bundle>/viewer/index.html           v4.1 viewer page (written only with flow files)
<bundle>/viewer/flow/index.json      which runs have 3-D results
<bundle>/viewer/flow/flow_<id>.b64.txt
<bundle>/flyin.html                  fly-in page (about 9.6 MB, three.js from cdn.jsdelivr.net)
```

Build (Eric, on the machine with the FDS runs):

| Step | Command | Writes |
|---|---|---|
| 1. FDS runs | `runs/ext360_*/` in `<geo>` (the mir_geometry folder) | CSVs and `.out` per run |
| 2. 3-D flow | `postprocess_flow.py` in `<geo>` | `<geo>/viewer/flow_ext360/` |
| 3. bundle | `python simulation/mir/library/export.py --geo <geo> --flow <geo>/viewer/flow_ext360 --out data/sim` | `data/sim/` (layout above, viewer page included) |
| mock only | `python simulation/mir/library/export.py --mock` | `simulation/mir/library/mock/index.json` (deterministic) |

Notes that matter for teammates:
- `data/` and `viewer/dist/` are gitignored. **A git pull never brings the bundle.** On a machine
  without one you get the mock index, `/mir/viewer/` serves the v4.1 page assembled from the
  committed template (no 3-D results), and `/mir/flyin` redirects to `next` (a same-site path, else `/mir/main`).
- `export.py` copies the fly-in from a path on Eric's Mac (`--flyin` overrides) only if that path
  exists. An export on another machine prints one "fly-in page ... skipped" line and the bundle has
  no `flyin.html`.

## 3. `index.json` schema (`willowisp.mir.library/1`)

Top level:

| Key | Type | Meaning |
|---|---|---|
| `schema` | string | `"willowisp.mir.library/1"` (the loader rejects anything else) |
| `mock` | bool | `true` = synthetic numbers |
| `generated` | ISO time | build time (fixed `2026-11-15T00:00:00+09:00` in the mock) |
| `case` | string | `"mir_kvant1_1997"` |
| `note` | string | mock only: "synthetic numbers for UI development; not simulation results" |
| `atmospheres` | object | `{"cabin": {"o2": 0.21, "p_kpa": 101.325, "label": "Mir cabin"}, "moon": {"o2": 0.3, "p_kpa": 70.3, "label": "Moon Base"}}` |
| `positions` | object | `P1`..`P6` → `{label, about, dir, xyz}` (nozzle centre, metres, FDS frame) |
| `factors` | object | levels present in this library (build knob dropdowns from this) |
| `runs` | array | one object per run, below |

`factors` in the mock (the full library):

```json
{"atmosphere": ["cabin", "moon"], "fan_on": [true, false], "hrr_kw": [20, 40],
 "ext_position": [null, "P1", "P2", "P3", "P4", "P5", "P6"], "ext_agent": ["CO2", "N2", "He"],
 "ext_flow_l_s": [2, 6, 20, 60], "discharge_start_s": [60, 150]}
```

Run object:

| Key | Meaning |
|---|---|
| `id` | scenario id, e.g. `ext_P1_CO2_q20` (also the FDS folder name) |
| `label` | display label, e.g. `P1 co-flow ring · CO2 · 20 L/s` |
| `group` | `scenario` \| `control` \| `extinguisher` \| `moon` (`moon_base` and every `*_moon` run) |
| `params` | `atmosphere, o2, p_kpa, fan_on, fan_flow_m3_s, hrr_kw, burn_s, t_end_s, ext` (`ext` is `null` or `{position, agent, flow_l_s, start_s, duration_s}`) |
| `status` | `done` \| `running` \| `failed` \| `pending`. **Only `done` is a real result.** `running` = FDS is still writing it (not completed, no error line in `runs/<id>/run.log`, `t_last_s` below `t_end_s`). `failed` = a real crash (an `ERROR` / non-success `STOP` line in run.log, or it stopped short with no STOP). `pending` = input file only |
| `metrics` | flat dict of numbers, below. Empty `{}` when pending |
| `series` | `{"hrr": [[t_s, kW], ...]}` about 150 points (decimated). Only in `/api/sim/run/{id}` and `/api/sim/library`, not in nearest or sweep |
| `flow` | `null` or `{file, frames, bytes}`: the run has 3-D results in the viewer |

`metrics` keys (all runs): `completed, t_last_s, peak_hrr_kw`, and per probe
`<probe>_vis_below_3m_s` (first time visibility < 3 m, s from t=0, `null` = never),
`<probe>_min_vis_m` (30 = clear), `<probe>_max_temp_c`, `<probe>_max_co_ppm` for probes
`soyuz_hatch, core_hatch, module_center, opposite_wall, soyuz_om, core_ro`.

Extra keys on extinguisher runs and `ext_control` (times in s **after discharge start**):

| Key | Meaning |
|---|---|
| `position, agent, flow` | `P1`, `CO2`, `q20` (all `null` on ext_control) |
| `outcome` .. `crew_co2_excess` | derived metrics, next table |
| `agent_kg` | agent mass in the 20 s burst (from the inputs, so it is real even in the mock) |
| `t_out_after_discharge_s` | first HRR sample below 10 % of design HRR (< 2 kW), `null` = never |
| `reignited_s` | first sample back above 50 % (> 10 kW) after that, `null` = stayed out. Present only when `t_out` is not null |
| `mean_hrr_after_discharge_kw` | mean HRR from discharge start to fire end (60-330 s) |
| `flame_base_min_o2`, `flame_base_max_agent` | at the flame base probe, discharge start to discharge end + 10 s |
| `<crew>_max_agent`, `<crew>_max_co2`, `<crew>_min_o2` | whole run, crew probes `core_hatch, module_center, soyuz_hatch`. `max_co2` includes agent CO2 in CO2 runs |

Derived metrics (added by `export.py`, `add_derived`, to every **done** run; a missing key means
the run is not done; show "-"). Window = the 60 s after discharge start. Control = `ext_control`
of the same atmosphere, else the cabin `ext_control`, else none:

| Key | Meaning |
|---|---|
| `outcome` | `"reached"` (Agent reached flame) \| `"partial"` (Partial) \| `"missed"` (Missed) \| `null` (run has no discharge, or no `flame_base_max_agent`: show no badge; the control reads "No discharge") |
| `knockdown_mean_hrr_kw` | mean HRR over [start, start + 60 s], from `series.hrr` (time-weighted) |
| `knockdown_pct` | `1 - knockdown_mean / control mean in the same window`, clipped to 0..1; `null` without a control |
| `min_hrr_after_discharge_kw` | lowest HRR sample from discharge start to fire end |
| `crew_co2_excess` | `core_hatch_max_co2` minus the control's (the fire's own CO2 removed); `null` without a control |

Outcome rule (desk decision D3): from `flame_base_max_agent`, the peak CO2 fraction at the flame base during
the discharge: `reached` at >= 0.20 (the FLEX CO2 level), `partial` at 0.05 to < 0.20, `missed` below 0.05.
HRR and temperature are not used (they sit inside the control's own noise); `knockdown_pct` etc. are still
reported. The badge never says "put out". ext360 values: P5 0.36, P4 0.28 (reached), P1-P3 about 0.10 (partial),
P6 and P7 0 (missed).

One run from the mock (synthetic numbers; `series` cut to 3 of 40 points):

```json
{"id": "ext_P1_CO2_q20", "label": "P1 co-flow ring · CO2 · 20 L/s", "group": "extinguisher",
 "params": {"atmosphere": "cabin", "o2": 0.21, "p_kpa": 101.325, "fan_on": true, "fan_flow_m3_s": 0.1,
            "hrr_kw": 20, "burn_s": 300, "t_end_s": 360,
            "ext": {"position": "P1", "agent": "CO2", "flow_l_s": 20, "start_s": 60, "duration_s": 20}},
 "status": "done",
 "metrics": {"completed": true, "t_last_s": 360.0, "peak_hrr_kw": 21.2,
   "soyuz_hatch_vis_below_3m_s": null, "soyuz_hatch_min_vis_m": 24.84, "soyuz_hatch_max_temp_c": 25.4, "soyuz_hatch_max_co_ppm": 11.0,
   "core_hatch_vis_below_3m_s": null, "core_hatch_min_vis_m": 24.62, "core_hatch_max_temp_c": 25.5, "core_hatch_max_co_ppm": 12.0,
   "module_center_vis_below_3m_s": null, "module_center_min_vis_m": 18.2, "module_center_max_temp_c": 32.0, "module_center_max_co_ppm": 38.0,
   "opposite_wall_vis_below_3m_s": null, "opposite_wall_min_vis_m": 17.02, "opposite_wall_max_temp_c": 33.5, "opposite_wall_max_co_ppm": 45.0,
   "soyuz_om_vis_below_3m_s": null, "soyuz_om_min_vis_m": 26.37, "soyuz_om_max_temp_c": 25.1, "soyuz_om_max_co_ppm": 7.0,
   "core_ro_vis_below_3m_s": null, "core_ro_min_vis_m": 27.01, "core_ro_max_temp_c": 25.0, "core_ro_max_co_ppm": 6.0,
   "position": "P1", "agent": "CO2", "flow": "q20", "agent_kg": 0.72,
   "t_out_after_discharge_s": 4.0, "reignited_s": null, "mean_hrr_after_discharge_kw": 0.3,
   "flame_base_min_o2": 0.096, "flame_base_max_agent": 0.4,
   "core_hatch_max_agent": 0.0019, "core_hatch_max_co2": 0.0025, "core_hatch_min_o2": 0.2056,
   "module_center_max_agent": 0.006, "module_center_max_co2": 0.0066, "module_center_min_o2": 0.2047,
   "soyuz_hatch_max_agent": 0.0018, "soyuz_hatch_max_co2": 0.0024, "soyuz_hatch_min_o2": 0.2056},
 "series": {"hrr": [[0.0, 0.0], [9.2, 0.0], [18.5, 0.0]]},
 "flow": null}
```

The mock says this run goes out in 4 s and stays out. **The real run does not** (section 8).
Design the card for all three outcome classes. Seven mock runs show re-ignition (e.g.
`ext_P5_CO2_q20`, `ext_P1_CO2_q6`) if you need one to test with.

## 4. HTTP routes

Mounted in the main app (`rag/server.py`) and in the standalone dev server. All `/api/sim/*`
responses carry `X-Sim-Mock: 1` when serving synthetic data. Bad values give 400 with a message
that says what is allowed. Unknown query keys are a 400, not ignored.

| Route | Returns |
|---|---|
| `GET /api/sim/library` | whole index.json (about 80 KB in the mock) |
| `GET /api/sim/run/{id}` | one run with `series`; 404 if unknown |
| `POST /api/sim/recommend` | `{question, settings}` → a proposed sweep (`source`, `rationale`, `factors`, `evidence`, `note`); see `rag/sim_routes.py` |
| `GET /api/sim/nearest?<factors>` | `{run, match, distance, differences, mock}` (run without `series`) |
| `POST /api/sim/sweep` | body `{"factors": {factor: [levels]}}` → `{rows, missing, columns}` |
| `GET /mir/viewer/` | the 3-D viewer (`/mir/viewer` redirects, query kept) |
| `GET /mir/viewer/flow/{name}` | flow files for the viewer |
| `GET /mir/flyin` | the fly-in page (`$WILLOWISP_FLYIN`, else the local_dev default, else the bundle's `flyin.html`; set but empty = none); with no page, 307 to `next` (a same-site path) or `/mir/main` |
| `GET /mir/main` | `rag/static/mir_main.html` if it exists, else 307 → `/mir/viewer/?embed=1` |
| `GET /mir`, `/mir/doe`, `/mir/dashboard` | the start, sweep-results and dashboard pages in `rag/static/` |
| `POST /api/sim/run` | `{factor: level, ...}` (same keys as nearest) → the exact precomputed run for a setting, or `not_simulated` (never the nearest) |
| `GET /api/sim/viewer` | `{built, scenarios}`: whether a 3-D viewer can be served and which runs have 3-D results |

Factor keys (query string for nearest, keys of `factors` for sweep):

| Key | Values |
|---|---|
| `atmosphere` | `cabin` \| `moon` |
| `fan_on` | `true` \| `false` |
| `hrr_kw` | number > 0 (library: 20, 40) |
| `ext_position` | `none` \| a preset (`P1`..`P7` in the v4.1 mock) \| a `{u, v, w, aim}` point (JSON `null` also works in sweep) |
| `ext_agent` | `CO2` \| `N2` \| `He` (case-insensitive) |
| `ext_flow_l_s` | number > 0 (library: 2, 6, 20, 60) |
| `discharge_start_s` | number >= 0 (library: 60, 150) |

### nearest

```bash
curl -s 'localhost:8010/api/sim/nearest?ext_position=P3&ext_agent=N2&ext_flow_l_s=6'
```
```json
{"run": {"id": "ext_P3_CO2_q20", "label": "P3 floor · CO2 · 20 L/s", "group": "extinguisher", "params": {...}, "status": "done", "metrics": {...}, "flow": null},
 "match": "nearest", "distance": 8.473931,
 "differences": [{"factor": "ext_agent", "asked": "N2", "got": "CO2"},
                 {"factor": "ext_flow_l_s", "asked": 6, "got": 20}],
 "mock": true}
```

Rules (from `library.nearest`), so the UI is not surprised:
- Only `done` runs are candidates (`running`, `failed` and `pending` are treated alike: skipped).
- A factor you leave out is free. No `ext_*` key at all means "no extinguisher".
- Atmosphere is matched first; the other atmosphere is used only if none matches.
- Distance: extinguisher on/off 100, position 10, agent 5, flow 2 x |log2 ratio|, fan 4,
  fire size 2 per 20 kW, discharge start 1.
- When an extinguisher is asked, ties go to the plain run over the stage-3 variants
  (`_fan_off`, `_late`, `_hrr40`, `_moon`).
- No-extinguisher query ties go to `ext_control` over `baseline`. So `GET /api/sim/nearest` with
  no query returns `ext_control` (360 s, extinction on), not `baseline` (600 s). Send
  `hrr_kw`/`fan_on` and pick `baseline` yourself if the Main page wants the 600 s smoke run.

More examples (mock):

| Query | Run | match |
|---|---|---|
| (none) | `ext_control` | exact |
| `ext_position=P1&ext_agent=CO2&ext_flow_l_s=20&fan_on=false` | `ext_P1_CO2_q20_fan_off` | exact |
| `atmosphere=moon&ext_position=P3` | `ext_P1_CO2_q20_moon` | nearest (position) |
| `ext_position=P4&ext_agent=He&ext_flow_l_s=60&hrr_kw=40` | `ext_P4_CO2_q20` | nearest (agent, flow, hrr) |
| `ext_position=P7` | 400 `ext_position must be none or one of P1, ..., P6` | |

### sweep

```bash
curl -s -X POST localhost:8010/api/sim/sweep -H 'content-type: application/json' -d '{"factors": {
  "atmosphere": ["cabin"], "fan_on": [true], "hrr_kw": [20], "discharge_start_s": [60],
  "ext_position": ["P1", "P2"], "ext_agent": ["CO2", "N2", "He"], "ext_flow_l_s": [2, 6, 20, 60]}}'
```
```json
{"rows": [{"id": "ext_P1_CO2_q2", "label": "P1 co-flow ring · CO2 · 2 L/s", "params": {...}, "metrics": {...}, "status": "done"}, "... 24 rows"],
 "missing": [],
 "columns": ["outcome", "knockdown_pct", "min_hrr_after_discharge_kw", "crew_co2_excess",
             "t_out_after_discharge_s", "reignited_s", "mean_hrr_after_discharge_kw", "agent_kg",
             "flame_base_min_o2", "flame_base_max_agent", "core_hatch_max_co2", "core_hatch_min_o2",
             "module_center_vis_below_3m_s", "soyuz_hatch_min_vis_m", "peak_hrr_kw"]}
```

- Rows are runs of **any status** whose value of every listed factor is one of its levels, in
  level order. Check `status` per row.
- **Pin every factor you do not vary.** A factor left out is free, so
  `{"ext_position": ["P1","P2"], "ext_agent": ["CO2"]}` returns 12 rows: all four flows plus the
  fan-off, late, 40 kW and Moon variants of P1.
- `missing` = level combinations with no run, e.g. `{"ext_position": ["P3"], "ext_agent": ["N2"]}`
  → `rows: []`, `missing: [{"ext_position": "P3", "ext_agent": "N2"}]`. Show these as empty cells.
  A combination of `ext_position: none` with any other `ext_*` level is always missing.
- Each factor: non-empty list, at most 32 levels. Body keys other than `factors` are a 400.
- Rows have no `series`. Fetch `/api/sim/run/{id}` for HRR curves.

## 5. Viewer embed

The served viewer is the v4.1 Kvant-1 viewer. Build it from the repo root (output is ignored by git):

    python3 simulation/mir/geometry_v41/make_viewer.py --out simulation/mir/geometry_v41/viewer/dist

`/mir/viewer/` serves the first `index.html` found in: the bundle's `viewer/`, that v4.1 build,
the v2 build (`simulation/mir/viewer/dist/`). URL: `/mir/viewer/?embed=1&scenario=<id>&q=temp|smoke|both`.

| Param | Effect |
|---|---|
| `embed=1` | 3-D view only: dark site theme, side panel collapsed, layer/scenario/iso toggles hidden; extinguisher off until `highlight`/`setPosition`; nothing loaded until `setScenario` (unless `scenario` is given). While a run is loaded: the playback box (Play, time, slider) and a Temp / Smoke / Both switch |
| `scenario=<id>` | run to load first, if the flow index has it (both modes) |
| `q` | iso-surfaces: `temp` (60 °C, 200 °C), `smoke` (dense, haze), `both` (both modes) |

**Ids.** Run ids, flow scenario ids and viewer ids: letters, digits, `_`, `.`, `+`, `-`, 1–128
characters (e.g. `ext_u-1p2_v+0p4_w+0p3`). Flow files are `flow_<id>.b64.txt`. In a query string,
always `encodeURIComponent` an id (`+` would decode to a space).

**Routes.** `GET /api/sim/viewer` → `{"built": bool, "scenarios": [ids with 3-D results]}`.
`GET /mir/viewer/flow/{name}` (a missing `index.json` answers `{}` when a viewer is built).
`GET /mir/viewer/detail/{soyuz_dm.json|soyuz_dm.b64.txt|soyuz_dm.bin}` from the viewer's `detail/`,
else the committed `simulation/mir/geometry_v41/viewer/detail/`.

Messages (embed only; accepted only from the parent window at the viewer's own origin, known `type`,
valid fields; the viewer posts only when framed, to its own origin):

| Parent → viewer | Effect |
|---|---|
| `{type:'mir:setScenario', id \| null}` | known id: load and show; `null` or unknown id: clear the result; before the index loads: remembered (last wins) |
| `{type:'mir:highlight', position \| null}` | preset id (`'P4'`): extinguisher on at that preset; `null`: off |
| `{type:'mir:setPosition', u, v, w, aim?}` | metres from the candle face centre, clamped (u −4…3, v −0.4…3, w −1…1.8); `aim` one of `auto, jet, ±x, ±y, ±z` (default `auto`) |
| `{type:'mir:setQuantity', q}` | `temp`, `smoke` or `both`; the Temp / Smoke / Both switch follows |

| Viewer → parent | When |
|---|---|
| `{type:'mir:ready', scenarios, positions}` | once, after the flow index fetch; `scenarios` `[]` without 3-D results, `positions` P1–P7 |
| `{type:'mir:loaded', id, frames}` | a requested run is shown; on failure `frames: 0, error` |
| `{type:'mir:pick', position}` | the user clicked a preset sphere or tag |

Use the bridge (`rag/static/sim_viewer.js`, global `SimViewer`) instead of raw postMessage. It asks
`/api/sim/viewer` first and shows "3D view not available" when nothing is built:

```html
<div id="mir3d" style="width:100%;aspect-ratio:16/9"></div>
<script src="/static/sim_viewer.js"></script>
<script>
const view = SimViewer.mount(document.getElementById('mir3d'), { scenario: 'ext_control', q: 'smoke' });
view.highlight('P4');                                   // or null; setPosition({u, v, w, aim})
view.on('pick', p => setPositionKnob(p));               // your handler; on() returns an unsubscribe
function showRun(id) { view.setScenario(view.has3d(id) ? id : null); }   // has3d: true once ready
</script>
```

## 6. Fly-in

`/mir/flyin?next=<url>`: 16 s camera flight from Mir's exterior into Kvant-1. "Enter Kvant-1" and
"Skip" go to `next`, default `/mir/main`.

- `next` must be same-origin (a path like `/mir/main?env=moon` or a full URL on this origin).
  Checked with `new URL(next, location.href)`: http(s) only, `origin` equal to this page's, and no
  control characters or backslashes in the raw value. Anything else (`//evil.com`, `/\t/evil.com`,
  `javascript:`, another host) falls back to `/mir/main`.
- It navigates the top window when it can, and posts `{type: 'mir:flyinDone'}` to the parent
  first when framed.
- Other params: `autoplay`, `nav=0` (hide buttons), `title=0`.
- Needs internet (three.js from cdn.jsdelivr.net) and is 9.6 MB, so link to it rather than
  preloading it.

## 7. Knobs and what is in the library

| Knob | Levels | Notes |
|---|---|---|
| Atmosphere | `cabin` 21 % O2, 101.3 kPa; `moon` 30 % O2, 70.3 kPa | Moon is a what-if: extinction temp and AIT were calibrated at cabin conditions |
| Position | P1-P6 | below |
| Agent | CO2 (44 g/mol), N2 (28), He (4) | |
| Flow | 2, 6, 20, 60 L/s (at 25 C, 1 atm) | flame air demand is 5.8 L/s; 60 L/s = 60 % of the cabin fan |
| Fan | on (0.1 m3/s) / off | |
| Fire size | 20 / 40 kW | |
| Discharge start | 60 s (30 s after ignition) / 150 s ("late") | duration 20 s, 1 s valve ramp |
| Burn length | 300 s; 90 s and 14 min classic runs only | |

Positions (`index.positions`):

| Id | Label | Blows | Where |
|---|---|---|---|
| P1 | co-flow ring | -y | 10 cm ring around the TGK unit, along the flame jet |
| P2 | upstream bracket | +x | 0.5 m upstream (fan side), across the jet base with the fan flow |
| P3 | floor | +z | floor panel in front of the TGK face, up across the jet base |
| P4 | opposed | +y | opposite panel, back into the flame jet |
| P5 | downstream bracket | -x | 0.5 m downstream, against the fan flow |
| P6 | fan duct | +x | beside the cabin-fan duct at the core hatch, carried by the fan |

Agent mass per 20 s burst (`agent_kg`, cabin):

| L/s | CO2 | N2 | He |
|---|---|---|---|
| 2 | 0.072 | 0.046 | 0.007 |
| 6 | 0.216 | 0.137 | 0.020 |
| 20 | 0.720 | 0.458 | 0.065 |
| 60 | 2.159 | 1.374 | 0.196 |

Moon, CO2 20 L/s: 0.499 kg (lower pressure).

Combinations in the library (39 runs):

| Stage | Runs | Count | Real status (Sun 15 Nov 00:30) |
|---|---|---|---|
| Classic | baseline, fan_off, short_90s, long_14min, hrr_40kw | 5 | not in `runs/` now, so `pending` in a real export; no extinction model |
| Moon | moon_base | 1 | pending |
| 0 | ext_control (extinction on, no discharge) | 1 | **done** (AIT 200 C) |
| 1 | P1-P6 × CO2 × 20 L/s | 6 | P1 **done**; P2-P6 running now |
| 2 | P1, P2 × CO2, N2, He × 2, 6, 20, 60 L/s | 24 (22 new) | pending |
| 3 | P1 · CO2 · 20 L/s + fan off / late / 40 kW / moon | 4 | pending |

- **Stage 2 positions are provisional.** P1 and P2 are the design's guesses; they will be replaced
  by the best two stage-1 positions once the post-AIT stage-1 runs finish. The stage 3 base
  (P1 CO2 20 L/s) is provisional too. Build from `index.factors` and `index.runs`, never hard-code
  P1/P2.
- **Stage-1 data from before the AIT fix is invalid for extinction.** Those runs (Sat 14 Nov, before
  the auto-ignition temperature was set) used FDS's default AIT, so every extinguished cell lit
  again as soon as the agent passed. They are being replaced by tonight's reruns. Any run whose
  `runs/<id>/*.fds` lacks `AUTO_IGNITION_TEMPERATURE=200` must not be shown as an extinction
  result. The index has no field for this yet.

## 8. Tonight's gate run (Sun 15 Nov 00:30, AIT 200 C)

| Run | HRR | probes.py metrics |
|---|---|---|
| `ext_control` | ~19 kW to 335 s (mean 19.3 kW over 60-330 s) | `t_out` null |
| `ext_P1_CO2_q20` | ~20 kW cut to 9-12 kW during and just after the 20 s discharge (60-80 s), minimum 1.8 kW; the 480 C candle jet re-lit it by ~100 s | `t_out_after_discharge_s` 20.5, `reignited_s` 32.5, mean 18.4 kW |

- This matches the real crew, who could not put the fire out. **"Knocked down then re-lit" is a
  real outcome class**, and for P1 at 20 L/s it is the main one.
- `t_out` came from two HRR samples (about 2.5 s, 80-82 s) below 2 kW. Treat `t_out` without `reignited_s` as
  "out", and `t_out` with `reignited_s` as a knock-down, not an extinction.
- `mean_hrr_after_discharge_kw` hardly moves (18.4 vs 19.3 kW) because the window runs to 330 s.
  The 60-120 s mean separates the two (14.1 vs 19.3 kW); compute it from `series.hrr`.

## 9. Suggested metrics for a run card and the DoE table

| Metric | How | Source |
|---|---|---|
| Outcome | **out in N s**: `t_out_after_discharge_s` set, `reignited_s` null. **knocked down then re-lit**: both set, or min HRR during discharge < 50 % of control. **not affected**: neither | metrics + `series.hrr` |
| Mean HRR after discharge | vs ~19 kW no-discharge control (`ext_control`); also the 60-120 s mean from the series | `mean_hrr_after_discharge_kw`, `series.hrr` |
| Min HRR during discharge | min of `series.hrr` over `start_s` .. `start_s + duration_s + 10` | `/api/sim/run/{id}` (sweep rows have no series) |
| Agent used | kg | `agent_kg` |
| Flame base vs FLEX limits | `flame_base_min_o2`, `flame_base_max_agent` against the PSI-69 limits below | metrics |
| Crew line | `core_hatch_max_co2` minus control's, `core_hatch_min_o2` minus control's (control subtraction removes the fire's own CO2) | metrics of the run and of `ext_control` |
| Soyuz hatch | pass = `soyuz_hatch_vis_below_3m_s` null (never below 3 m visibility); show `soyuz_hatch_min_vis_m` | metrics |

- Compare extinguisher runs with `ext_control` (same 360 s, same extinction model), not with
  `baseline` (600 s, no extinction model). Smoke metrics of a 360 s run cover only 30 s after the
  fire ends.
- The `late` variant discharges at 150 s, so its HRR window differs from the control's.

FLEX oxidizer limits (PSI-69 table, 1 atm, from `conditions.json`):

| Agent | Still burning at |
|---|---|
| CO2 | heptane at X_O2 0.17 with 20 % CO2; methanol at 0.14 with 36 % CO2 |
| N2 | heptane down to X_O2 0.13; methanol to 0.12 |
| He | heptane at X_O2 0.16 with 25 % He; methanol at 0.13 with 40 % He |

A flame-base O2 well below these limits that still shows a burning fire means the jet is
re-lighting it (section 8), not that the limit is wrong.

## 10. Develop against the mock

```bash
cd willowisp
.venv/bin/python -m rag.sim_routes --port 8010     # only the sim routes, no RAG stack, no API keys
curl -si localhost:8010/api/sim/nearest | head -5   # x-sim-mock: 1
```

- With no `data/sim/index.json` (and no `WILLOWISP_SIM_DIR`) you get the mock: 39 runs, all
  `done`, synthetic numbers, no 3-D flow files.
- `/mir/viewer/` works only after `python simulation/mir/viewer/build.py` (needs
  `simulation/mir/geometry/cad/scene.json`, which is in the repo).
- **The standalone server sends no CORS headers.** A page served from another port cannot call
  `/api/sim/*` (POST preflight gets 405). Either put your page in `rag/static/` and run the full
  app, or proxy `/api` and `/mir` to port 8010 from your dev server.
- The Main page lives at `rag/static/mir_main.html` (served at `/mir/main`). Relative URLs in it
  resolve under `/mir/`, so reference assets as `/static/<name>` (top-level files in `rag/static/`).
- Tests: `.venv/bin/python -m pytest rag/test_sim_routes.py simulation/mir/tests/test_library.py`.

## 11. Proposed `recommend_experiment` tool (not implemented)

For Hyungju to add in `rag/chat.py` next to the other tools. Claude proposes a sweep; the app sends
`input.factors` unchanged as the body of `POST /api/sim/sweep` and shows the result in the DoE
view. Build the enums from `index.factors` at request time so Claude can only pick levels that
exist (shown here with the full library).

```json
{
  "name": "recommend_experiment",
  "description": "Propose the next comparison to look at in the precomputed Mir Kvant-1 FDS run library. Choose only from the listed levels; every factor you do not vary must be pinned to one level. The app runs it as a sweep over existing runs (nothing new is simulated) and shows a DoE table.",
  "input_schema": {
    "type": "object", "additionalProperties": false,
    "required": ["question", "factors", "rationale"],
    "properties": {
      "question": {"type": "string", "description": "What the comparison answers, one sentence"},
      "rationale": {"type": "string", "description": "Why these levels, two sentences at most"},
      "factors": {
        "type": "object", "additionalProperties": false,
        "required": ["atmosphere", "fan_on", "hrr_kw", "ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s"],
        "properties": {
          "atmosphere":        {"type": "array", "minItems": 1, "uniqueItems": true, "items": {"enum": ["cabin", "moon"]}},
          "fan_on":            {"type": "array", "minItems": 1, "uniqueItems": true, "items": {"type": "boolean"}},
          "hrr_kw":            {"type": "array", "minItems": 1, "uniqueItems": true, "items": {"enum": [20, 40]}},
          "ext_position":      {"type": "array", "minItems": 1, "uniqueItems": true, "items": {"enum": ["none", "P1", "P2", "P3", "P4", "P5", "P6"]}},
          "ext_agent":         {"type": "array", "minItems": 1, "uniqueItems": true, "items": {"enum": ["CO2", "N2", "He"]}},
          "ext_flow_l_s":      {"type": "array", "minItems": 1, "uniqueItems": true, "items": {"enum": [2, 6, 20, 60]}},
          "discharge_start_s": {"type": "array", "minItems": 1, "uniqueItems": true, "items": {"enum": [60, 150]}}
        }
      }
    }
  }
}
```

- Output: `{"factors": input.factors}` → `POST /api/sim/sweep`. Do not forward `question` or
  `rationale`: the route rejects body keys other than `factors`.
- Tool result back to Claude: row count, `missing`, and per row `id`, `status` and the outcome
  metrics of section 9. Tell Claude when `mock` is true.
- The library is not a full factorial (section 7). Expect `missing`; the tool result should list it
  so Claude can say "not in the library" instead of inventing numbers.
- Context to send with the question:
  - current Main settings (the query sent to `/api/sim/nearest`) and its result's `run.id`,
    `match` and `differences`;
  - `index.factors`, `index.positions` (labels) and the run ids with `status`;
  - sections 7 and 8 of this file (provisional stage 2, invalid pre-AIT stage 1, the re-light finding).

## 12. Known gaps tonight

| Gap | Effect | Fix (owner Eric unless noted) |
|---|---|---|
| No CORS on the standalone server | cross-origin dev pages cannot fetch | add `CORSMiddleware` for localhost origins in `make_app()`, or use a proxy |
| No AIT/validity flag per run | a pre-AIT result would look like a valid extinction run | export `ait_c` from `runs/<id>/*.fds` into `params` |
| `t_out` from any HRR sample below 2 kW | a 2-3 s dip reads as "out" (`outcome` no longer depends on `t_out`) | smooth HRR (5 s mean) in probes.py |
| Bundle not in git | prod shows mock data, `/mir/viewer/` has no 3-D results, and `/mir/flyin` skips to Main until a bundle is copied in | agree with Hyungju where prod runs and how `data/sim` gets there |
