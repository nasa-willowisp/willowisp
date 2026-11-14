# 2026-11-14 scenario sweep: Mir 1997 Kvant-1 fire

## Question

Three inputs of the Mir 1997 Kvant-1 fire are unknown:

- Whether the fan was on.
- How long the fire burned.
- How big the fire was.

Which one of them controls the outcome?

## Method

One baseline and four runs. Each run changes exactly one input from the baseline.

| run | what changes | why |
|---|---|---|
| baseline | 20 kW for 5 min, fan on at 0.1 m3/s through a duct at the core-module hatch | best estimate of the event |
| fan_off | fan off | fan state is unknown |
| short_90s | 90 s burn | early Russian account |
| long_14min | 14 min burn (the run stops at 10 min) | Linenger's account |
| hrr_40kw | 40 kW fire | fire size is a calibration knob |

Common settings:

- Ignition at 30 s.
- 0.2 m screening grid.
- 600 s of simulation time.
- NIST FDS 6.11.1.

Inputs are in `../../simulation/conditions.json` (scenarios block).
Rerun with `python simulation/mir/run.py`.
The probe results are condensed in `summary.json` (one summary per scenario).
All times in `summary.json` are simulation time. The table below subtracts the 30 s ignition.

## Results

Time is measured after ignition until visibility drops below 3 m.
"never" means visibility stayed at or above 3 m for the whole run.

| scenario | core_hatch | module_center | soyuz_hatch | min vis at module_center (m) | max T at module_center (C) | max CO at module_center (ppm) |
|---|---|---|---|---|---|---|
| baseline | 58 s | 102 s | never | 0.61 | 205.8 | 396 |
| fan_off | never | never | never | 4.43 | 43.2 | 35 |
| short_90s | 60 s | 88 s | never | 2.45 | 72.6 | 68 |
| long_14min | 42 s | 62 s | 500 s | 0.44 | 197.5 | 527 |
| hrr_40kw | 34 s | 38 s | 234 s | 0.64 | 136.3 | 323 |

Other numbers from the summaries:

- fan_off: the opposite wall is the only probe that goes dark (below 3 m at 73 s after ignition, minimum 0.16 m, 270 C, 1691 ppm CO).
- Soyuz hatch minimum visibility: baseline 3.72 m, short_90s 12.4 m, long_14min 2.6 m, hrr_40kw 1.69 m, fan_off 30 m.

## Findings

1. The fan decides where the smoke goes.
   With the fan off the smoke stays at the fire. Core hatch, Soyuz hatch and the Soyuz orbital module stay at 30 m visibility, and module_center thins only to 4.43 m.
   With the fan on (baseline) the core hatch goes below 3 m at 58 s after ignition.
   The likely cause is that the only exit for the fan's air is back through that hatch. The run shows the timing, not the cause, so this is a reading of the geometry.
2. The burn duration decides how bad it gets.
   The 90 s burn reaches the core hatch (60 s) and module center (88 s) but never the Soyuz hatch (minimum 12.4 m).
   The 14 min burn reaches the Soyuz hatch at 500 s, with the lowest module_center visibility (0.44 m) and the highest CO (527 ppm).
   The summaries hold only minimum visibility and first-crossing times, so they do not show whether the 90 s case clears by 10 min. That claim is not made here.
3. Fire size changes speed more than pattern.
   At 40 kW the core hatch crosses 3 m at 34 s instead of 58 s (1.7x faster) and module center at 38 s instead of 102 s (2.7x faster).
   The 40 kW run also reaches the Soyuz hatch (234 s), which the 20 kW baseline does not.
   So the pattern is the same but the speed-up is about 2x to 3x, and it moves the Soyuz hatch from "never" to reached.
4. The crew reported dense smoke for a long time. That fits the long burn better than the 90 s burn, because only the long burn and the 40 kW run reach the Soyuz hatch.
   This is a qualitative match only.
5. The escape route to the Soyuz was blocked by the flame itself, which sat between the crew and the Soyuz. It was not blocked by smoke.
   Soyuz hatch visibility stays above 3 m in the baseline, and above 12 m in the 90 s case.
   This follows from the fire placement, not from any run in this sweep.

Ranking by effect on the module_center outcome: fan state changes it from "dark in 102 s" to "never dark".
Burn duration changes the maximum CO from 68 to 527 ppm and decides the Soyuz hatch.
Fire size changes the timing.
Fan state is therefore the first-order input for where smoke goes, and burn duration for how severe it gets.

## Limits

- The 0.2 m grid is coarse. Read the results as patterns, not exact values.
- Fire size is a calibration knob, not a measured value.
- Flame extinction is switched off, so the fire does not self-limit from low oxygen.
- The O2 jet is a tracer, not a modelled oxygen source.
- Fan location and flow, and the TGK placement, are estimates (see `../../sources.md`).
