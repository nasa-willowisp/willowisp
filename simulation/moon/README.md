# Lunar habitat: battery/electrical rack fire (draft, counterpart of `simulation/mir`)

Mir 1997 is a real fire with unknowns about the day. A Moon base has no fire history, so this case is
designed: the same cabin and the same fire are run under different conditions to show what the
environment changes. Status: runs in the app's lab page next to Mir. One run (`moon_baseline`, lunar gravity) is cached; other gravities run as live FDS jobs; the other scenarios in `conditions.json` have inputs only.

The question: *a battery/cable fire starts in a rack on the lower level of a two-level lunar habitat.
Where do smoke and heat go, how fast does smoke reach the upper level through the stairwell and the
airlock hatch, and what changes with gravity, ventilation and cabin atmosphere?*

## What is modelled

| Part | Model | Confidence |
|---|---|---|
| Hull | vertical cylinder, 4.0 m inner diameter, two levels of 2.4 m, chamfered top | ESTIMATED (HDU-class; replace with NASA HDU numbers) |
| Mid deck | 150 mm disc with one 0.9 m stairwell opening at 315 deg | ESTIMATED |
| Racks | 3 lower (one is the battery rack that burns), 3 upper; 0.7 x 1.2 x 1.9 m | ESTIMATED |
| Airlock | horizontal tube, 1.2 m clear diameter, 1.2 m long, at 180 deg, closed | ESTIMATED |
| Fire | 20 kW source cell on the battery rack face, 5 min | calibration knob |
| Ventilation | balanced HVAC, 0.1 m3/s: supply on the lower wall, return on the upper wall; one-cell relief vent | ISS/Mir proxy; relief size is our choice |
| Atmosphere | 70.3 kPa, 30 % O2, 22 C | ESTIMATED, verify |
| Gravity | 1.62 m/s2 | CONFIRMED |

The HDU GLB we have shows only the outer shell, so the interior is our own simplification. Nothing in
`parts.json` is CONFIRMED yet except gravity.

Build result: interior 65.2 m3, gas domain 55.2 m3 (free fraction 0.83), one valid solid, deck-level
gas area 0.636 m2 (= the stairwell opening, so the two levels connect only through it).

## Scenarios (`simulation/conditions.json`)

| Scenario | Change from baseline | Why |
|---|---|---|
| baseline | lunar g, 70.3 kPa, 30 % O2, fan on, 20 kW | the Moon case |
| microgravity | g = 0 | what the Mir case assumes: no buoyancy |
| earth_g | g = 9.81 | Earth reference |
| fan_off | HVAC stopped | Mir found the fan decides smoke routing |
| earth_air | 101.3 kPa, 21 % O2 | isolates the atmosphere effect |
| hrr_40kw | 40 kW | fire size sensitivity |
| sealed | no relief vent | upper bound of the pressure rise |

Outputs to compare with Mir: time for visibility < 3 m to reach the upper level, time at the airlock
hatch, peak upper-ceiling temperature, pressure rise (the cabin is sealed, unlike Mir's open end).

## Run

The moon case runs in the same lab page as the Mir case (`rag/static/mir_main.html`), selected with
`?case=moon`. From the repo root:

```bash
python -m rag.sim_routes --port 8010        # then open http://127.0.0.1:8010/mir/main?case=moon
```

The page shows the 3-D scene, a Setup with one property (gravity: Moon 1.62, orbit 0, Earth 9.81),
Run, and the Result screen (3-D smoke and heat, Plan / Side / Section field slices, charts, solve log).
Moon 1.62 m/s² is the cached run `moon_baseline` (`bundle/`, about 5 MB, committed), so it opens
at once. Any other gravity starts a real FDS job (about 10 min; needs FDS, see
[../README.md](../README.md)) under `data/sim_moon/jobs/`; a finished job shows its run card and
charts.

To rebuild after a change:

```bash
python simulation/moon/run.py geometry inputs    # parts.json / conditions.json changed (CadQuery)
python simulation/moon/run.py run baseline       # FDS, about 10 min -> runs/baseline/
python simulation/moon/run.py analyze viewer     # runs/baseline/ -> bundle/ ; the 3-D viewer page
```

`analyze` needs numpy and scikit-image (for the 3-D smoke surfaces; without it the flow file is kept
as it is).

## Layout

The folder follows the Mir case: `geometry/` (`parts.json` -> `build.py` -> `cad/`), `simulation/`
(`conditions.json`, `scenarios.py`, `make_inputs.py`, `run_fds.py`, `inputs/`), `viewer/`
(`template.html` -> `build.py`), `run.py`, plus `library/export.py`, which writes `bundle/` in the
format of the Mir run bundle (`simulation/mir/sample_bundle/`): `index.json`, `fields/`, `solve/`,
`viewer/`. The viewer page is the Mir v4.1 viewer with the moon scene and the same `mir:*` message
protocol.

In the app, the case comes from the `case` query parameter (`rag/sim_routes.py` `current_case()`,
`rag/static/sim_case.js`). See `agent_notes/moon-case-contract.md`.

What the moon case does not have yet (hidden in the page): the chat agent cards (the chat column itself is shown; it needs the full server to answer),
Sweep run, Dashboard, the saved Result page, Final report, and any extinguisher. Field slices show
temperature, air speed and visibility only (the Mir bundle has 19 fields), and a finished live job
has charts but no field slices.

## Modelling notes

- The cabin is closed (FDS domain edges are solid walls) with adiabatic panels, so 20 kW for 5 min
  would raise pressure unphysically. A one-cell pressure-relief duct (0.04 m2, OPEN vent on the
  domain edge) caps it; scenario `sealed` removes it. The relief size is not a lunar-habitat value.
- HVAC is balanced: supply on the lower level wall (90 deg, z = 2.0 m), return on the upper level
  wall (270 deg, z = 4.5 m), 0.1 m3/s each.
- Grid is dx = 0.2 m (28 x 22 x 28 cells, 54.5 m3 voxel gas vs 55.2 m3 exact). Screening only;
  use 0.1 m to confirm.
- Baseline result (dx 0.2 m): visibility drops below 3 m at the stairwell top 26 s after ignition,
  at the airlock hatch after 154 s and at upper-level head height after 194 s; peak 147 C above the fire.

## Known gaps
- PSI evidence for partial-gravity and elevated-O2 flammability (`sources.md` lists what to look for).
- NASA HDU dimensions to replace the ESTIMATED numbers.
