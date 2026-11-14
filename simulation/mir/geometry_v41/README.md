# Kvant-1 geometry v4.1 (parametric extinguisher)

The current CFD geometry for the 1997 Mir Kvant-1 fire, built with cad-skills feature programs
(`cad_program`) instead of CadQuery. It sits beside `../geometry/` (the v2 model the rest of
`simulation/mir/` runs on) and does not change it.

Viewer with the baseline and extinguisher results:
https://claude.ai/artifact/AK2EDCMEoh9nWa8TGgNp1r (ask Eric for access).

## What changed from v2 (`../geometry/`)

| Item | v2 | v4.1 |
|---|---|---|
| Kvant-1 equipment | four lumped banks, floor face at z = -1.45 m | same banks, floor raised to the deck traced from the NASA cutaway, z = -0.873 m (`1_parts/trace/`) |
| TGK candle | z = -0.9 m | z = -0.7 m, just above the raised floor |
| Vent | supply on the neck bulkhead above the core hatch, 0.1 m3/s | hose end inside the core hatch (Russian practice: a flexible duct through the open hatch), 0.065 m3/s (ISS Russian-segment intermodule spec) |
| Soyuz TM-24 | orbital module only, descent hatch closed | + descent module behind its 700 mm hatch, OPEN (ROP-19 nominal docked state); descent-module couches and equipment traced from a Sketchfab model; orbital-module divan and cupboard |
| Extinguisher | none | parametric nozzle, presets P1-P7, grid sweep, written per scenario |
| Gas volume | 62.9 m3 B-rep / 59.4 m3 voxel | 59.7 m3 B-rep / 56.2 m3 voxel; mesh 77 x 22 x 22 at 0.2 m |

Every dimension has a value, a CONFIRMED / SECONDARY / ESTIMATED tag and a source in
`1_parts/parameters.json`; boundary conditions and scenarios are in `4_conditions/conditions.json`.

## Layout

| Path | What |
|---|---|
| `1_parts/parameters.json` | all dimensions, interior items, extinguisher presets |
| `1_parts/trace/` | NASA cutaway, the traced points, calibration and an overlay to check the trace |
| `2_cad/` | one feature program per part (`.json`, mm) with its STEP (mm) and STL (m) |
| `parts/` | Soyuz descent-module parts traced from the Sketchfab model (feature programs, STEP, STL) |
| `3_assembly/` | named multi-body STEP, gas domain STEP/STL, `report.json` (volumes and checks) |
| `4_conditions/` | conditions, FDS inputs, the voxel grid (`fds_grid.npz`), results summary (`results.json`) |
| `viewer/` | standalone three.js viewer (`kvant1_viewer.html`) and the display-only Soyuz detail mesh |
| `build.py` | parameters -> CAD -> assembly -> voxel grid -> FDS inputs |

## Build and run

Rebuilding needs a cad-skills checkout with its `.venv` (OCP 7.9, cad_program, cadkit) and, for
the runs, NIST FDS 6.11.1. The committed CAD, grid and FDS inputs can be used without either.

```bash
export CADSKILLS=/path/to/cad-skills
$CADSKILLS/.venv/bin/python build.py                 # CAD, assembly, grid, the 8 standard inputs (~20 s)
./run_all.sh                                          # runs every 4_conditions/kvant1_*.fds into runs/
python3 postprocess.py                                # runs/*/ -> 4_conditions/results.json
uv run --with numpy --with scikit-image python postprocess_flow.py   # 3D smoke/temperature for the viewer
python3 make_viewer.py                                # viewer/kvant1_viewer.html
```

`run_all.sh` runs every input in `4_conditions/`, extinguisher ones included; move the ones you do
not want out first.

## Extinguisher position

A position is `(u, v, w)` in metres from the centre of the TGK candle face (x 2.8, y 1.1, z -0.7 m):
u along +x (aft, toward the Soyuz), v along the flame jet (from the TGK wall across the aisle),
w up. `aim` is `auto` (toward the candle, snapped to the nearest axis, because FDS vents face
+-x/y/z only), `jet` (co-flow), or an axis (`+x`, `-y`, ...). build.py places the nozzle in the grid
cell holding the point and rejects a position whose cell is not open air, whose aimed neighbour is
not open air, that overlaps the TGK unit, or that is the candle's own cell.

| Preset | Where | Aim |
|---|---|---|
| P1 | on the TGK panel just forward of the unit | with the jet (co-flow) |
| P2 | bracket 0.5 m forward, level with the unit's face | +x, with the fan |
| P3 | panel 0.4 m above the unit | -z, down across the candle face |
| P4 | opposite (right) panel | +y, into the jet (counterflow) |
| P5 | bracket 0.5 m aft | -x, against the fan |
| P6 | beside the vent at the core hatch | +x, flooding |
| P7 | aisle centre 1.1 m forward, chest height (where the crew fought the fire) | auto (+x) |

```bash
$CADSKILLS/.venv/bin/python build.py --scenario none --ext P4                        # one preset
$CADSKILLS/.venv/bin/python build.py --scenario none --ext all                       # P1-P7
$CADSKILLS/.venv/bin/python build.py --scenario none --ext sweep                     # grid in conditions.json
$CADSKILLS/.venv/bin/python build.py --scenario none --ext-uvw=-0.6,0.8,0.2 --aim=auto   # any point
```

Write `--ext-uvw=` with `=` so a leading minus is not read as an option. Each call logs valid and
skipped positions in `4_conditions/ext_<which>.json`. The committed inputs are the seven presets
(`kvant1_ext_P*.fds`) and the 89 valid points of the default sweep grid (`kvant1_ext_u*.fds`).
Agent, flow (20 L/s), start (60 s) and duration (20 s) are in `conditions.json` → `extinguisher`.
The viewer's BC / IC tab has the same placement as sliders, with the validity check and the
command to copy.

The standard inputs run with `&COMB SUPPRESSION=.FALSE.`: the agent dilutes but cannot put the
flame out. `baseline_supp` and `ext_P7_supp` turn the FDS extinction model on; compare an
extinguisher case only with that control. Extinction at 0.2 m is coarse: read out / not out and
the ranking, not the seconds.

## Results so far (`4_conditions/results.json`, 600 s each)

| Scenario | Peak HRR kW | Module centre visibility < 3 m (s) | Core hatch < 3 m (s) | Soyuz hatch < 3 m (s) |
|---|---|---|---|---|
| baseline | 26.0 | 194 | 84 | 442 |
| baseline_supp (extinction model on) | 29.2 | 206 | 84 | 552 |
| ext_P7_supp (P7, CO2 20 L/s at 60-80 s) | 28.6 | 176 | 84 | 414 |

P7 did not put the fire out: its aim snaps to +x along the aisle centre, 0.9 m beside the candle,
so CO2 at the flame base peaked at 0.8 % while the module centre reached 34 % CO2 and 13 % O2.
Positions that blow at the flame (P1, P4) are the next to test.

## Limits

- 0.2 m screening grid; panel depth, aisle width and the TGK position are ESTIMATED.
- The candle's O2 is a tracer and does not feed the flame (best case for an extinguisher).
- The Soyuz roll angle and its descent-hatch state on the day are ESTIMATED; `dm_hatch_closed`
  is the closed-hatch variant.
- `long_14min` burns 840 s but the runs end at 600 s.
- Research notes behind the numbers (paths in `parameters.json` under `agent_notes/`) are not in
  this repository.

## Credits

Soyuz descent-module interior: "Interior of a Soyuz Capsule / Descent Module" by Ulysse Cambier,
Sketchfab, CC-BY 4.0,
https://sketchfab.com/3d-models/interior-of-a-soyuz-capsule-descent-module-63255122c44442a4ae614df56d53dce4.
Used, scaled and simplified for `parts/SOYUZ_DM_*` and `viewer/detail/`; credit the author wherever
these are shown. The source `.glb` is not in this repository: `make_soyuz_detail.py` and the
trace pipeline expect it in `../soyuz_interior/source_model/` beside this folder. Kvant-1 cutaway: NASA (public domain). Soyuz data: GCTC/RSA *Soyuz Crew
Operations Manual* (ROP-19, 1999, NAS15-10110).
