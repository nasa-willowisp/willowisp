# Mir 1997: the Kvant-1 oxygen-candle fire

On 23-24 February 1997 a solid-fuel oxygen generator (a TGK or "Vika" candle) failed in Mir's
Kvant-1 module with six people aboard. Its thin steel wall burned through and a jet of flame about
1 m long shot across the module. The flame cut the crew off from the Soyuz docked at Kvant-1's far
end, dense smoke spread through the station and took hours to clear.

This case rebuilds Kvant-1 and its neighbours in 3D and runs the fire in NASA-validated CFD
(NIST FDS) to see how the smoke moves, and which unknowns about that day matter.


## Quickstart (no CAD needed)

Install Python packages and FDS as in [../README.md](../README.md), then from the repo root:

```bash
python simulation/mir/run.py          # 5 scenarios in parallel (~8 min on a 10-core laptop), analysis, viewer
python simulation/mir/run.py serve    # open http://localhost:8000
```

One scenario only: `python simulation/mir/run.py run baseline analyze viewer`.

In the viewer: **Hide panel** gives the 3D view the whole window; **3D results** (top right)
plays smoke and temperature contours and flow tracers for any scenario; the **Results** tab
has time series and a summary table.

## What is modelled

| Part | Model | Confidence |
|---|---|---|
| Kvant-1 hull | neck, cone, lab compartment (Ø3.8 m), transfer chamber (Ø2.0 m); 5.8 m, 40.06 m³ sealed | size and volume from NASA; shape from a NASA cutaway, ±4 % |
| Mir core module | 1 m of the working compartment, cone, hatch, aft transfer chamber | dimensions from TsPK/encyclopedias; cone estimated |
| Soyuz TM-24 | orbital module, two spheroid caps and a belt; descent hatch closed | secondary sources |
| Equipment | four lumped panel banks (floor, ceiling with the gyrodynes, left, right), airlock dome | estimated from the cutaway and Mir-era layout |
| TGK candle | 190 x 190 mm unit, 0.4 m out from the lower left wall, mid-module | position from NASA's photo caption; size scaled from photos |
| Fire | one source cell on the unit's face: fuel surrogate (ethylene) at 20 kW plus the candle's 0.86 kg of O₂ | 20 kW gives the reported ~1 m flame |
| Ventilation | 0.1 m³/s supply duct at the core-module hatch; the core end is an open boundary | ISS Russian segment proxy |
| Atmosphere | 101.3 kPa, 21 % O₂, 25 °C, microgravity | Mir nominal |

Every number, with its source and a CONFIRMED / SECONDARY / ESTIMATED tag, is in
[`geometry/parts.json`](geometry/parts.json) and [`simulation/conditions.json`](simulation/conditions.json);
the references are in [`sources.md`](sources.md).

## Scenarios and what we found

Three inputs are unknown for the day: whether the fan ran, how long the candle burned (90 s in the
early Russian account, 14 min in Linenger's) and how big the fire was. One baseline plus one run per
unknown answers which of them matters. Full write-up:
[`experiments/2026-11-14_scenario_sweep/`](experiments/2026-11-14_scenario_sweep/).

| Scenario | Change from baseline | Smoke past the core hatch (visibility < 3 m) |
|---|---|---|
| baseline | 20 kW, 5 min, fan on | about 1 min after ignition |
| fan_off | fan off | never: the smoke stays at the fire |
| short_90s | 90 s burn | about 1 min, clears after the fire stops |
| long_14min | 14 min burn | about 40 s, keeps building, reaches the Soyuz hatch |
| hrr_40kw | 40 kW | about 30 s |

- **The fan decides where the smoke goes.** Its air enters at the core hatch and can only leave
  the same way, so it carries the smoke into the module where the crew was.
- **Burn time decides how bad it gets.** The crew's report of smoke for hours fits the long burn.
- **Fire size mostly changes speed.**

### Extinguisher sweep (designed, not run yet)

32 more inputs, `ext_*`, test an inert-gas extinguisher: 6 nozzle positions around the TGK unit,
4 flow levels and 3 agents (CO₂, N₂, He, chosen and calibrated from the FLEX droplet data, PSI-69).
They switch local extinction on and add a 0.1 m mesh around the fire. The sweep is defined under
`sweeps` and `extinguisher` in `simulation/conditions.json` and expanded by `simulation/scenarios.py`.
Design, FLEX evidence, run order and caveats:
[`experiments/2026-11-14_extinguisher_sweep/`](experiments/2026-11-14_extinguisher_sweep/notes.md).

The grid is 0.2 m on purpose: these are patterns, not exact values.

## Pipeline

| Stage | Command | In -> out | Needs |
|---|---|---|---|
| geometry | `run.py geometry` | `geometry/parts.json` -> `geometry/cad/` | CadQuery |
| inputs | `run.py inputs` | `simulation/conditions.json` -> `simulation/inputs/*.fds` | CadQuery |
| run | `run.py run [scenarios]` | inputs -> `runs/<scenario>/` | FDS |
| analyze | `run.py analyze` | runs -> `analysis/out/`, `viewer/dist/flow/` | numpy, scikit-image |
| viewer | `run.py viewer` | all of the above -> `viewer/dist/index.html` | - |

`geometry/cad/` and `simulation/inputs/` are committed, so the first two stages are only needed
after changing a dimension or a condition. How to edit the geometry, with a CadQuery primer:
[`geometry/README.md`](geometry/README.md).

To ask a new "what if": add an entry under `scenarios` in `simulation/conditions.json`
(e.g. `"fan_fast": {"changes": {"boundaries.cabin_fan.volume_flow_m3_s": 0.2}}`), run
`python simulation/mir/run.py inputs run fan_fast analyze viewer`, and record what you asked and
found in a new `experiments/<date>_<name>/` folder.

Check after any change: `python -m pytest simulation/mir/tests`.

## Known gaps

- No interior drawings of Kvant-1 or the TGK unit are public; panel depths, TGK size and place are estimates.
- No Mir fan positions or flow rates were found; the fan is an ISS-based estimate.
- The fire is a calibrated source (fuel surrogate + O₂), not a model of the candle's chemistry or the burning steel wall.
- Flame extinction is switched off in the five scenarios above: at this grid the microgravity flame cell is too coarse for FDS's extinction model. The `ext_*` runs switch it on with a 0.1 m fire-zone mesh.
- The candle's O₂ is tracked as a tracer and does not feed the flame.
