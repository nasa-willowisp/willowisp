# 2026-11-14 · Extinguisher sweep (designed, not run yet)

**Question.** Where should an inert-gas extinguisher sit, how much should it deliver, and which gas,
to put out the Kvant-1 TGK flame fastest while keeping the cabin breathable?

**Status.** The 32 FDS inputs are generated and pass the consistency tests. None has been run:
the machine they were written on has no FDS. Run stage 0 first (below): the new FDS lines
(agent species, extinction, fire-zone mesh) have not yet been through FDS itself.

## Variables

**Position** (the TGK unit's room-facing side: x 2.6–2.8, y 1.0, z −1.0 to −0.8 m; the flame jet
points −y; the fan blows +x from the core hatch).

| ID | Nozzle | Blows | Angle to jet | Relation to fan | PSI analog |
|---|---|---|---|---|---|
| P1 | 10 cm ring on the panel around the unit, 0.12 m² | −y | 0° co-flow | neutral | SPICE, SLICE, CLD co-flow burners |
| P2 | bracket 0.5 m upstream, level with the unit's face, 0.01 m² | +x | 90° | with the fan | BASS concurrent spread |
| P3 | floor panel in front of the unit, 0.01 m² | +z | 90° | neutral | – |
| P4 | opposite (right) panel, 0.01 m² | +y | 180° counterflow | neutral | PSI-142 counterflow |
| P5 | bracket 0.5 m downstream, 0.01 m² | −x | 90° | against the fan | BASS opposed spread |
| P6 | beside the fan duct at the core hatch, 0.04 m² | +x | – (flooding) | carried by the fan | – |

**Flow level** (volume at 25 °C, 1 atm; 20 s discharge from t = 60 s, 30 s after ignition).

| Level | L/s | CO₂ g/s | N₂ g/s | He g/s | CO₂ per run, kg | Why |
|---|---|---|---|---|---|---|
| q2 | 2 | 3.6 | 2.3 | 0.33 | 0.07 | 1/3 of the flame's air intake (5.8 L/s) |
| q6 | 6 | 10.8 | 6.9 | 0.98 | 0.22 | about the flame's air intake |
| q20 | 20 | 36 | 23 | 3.3 | 0.72 | 3× the intake |
| q60 | 60 | 108 | 69 | 9.8 | 2.2 | 60 % of the cabin fan |

Flooding all 40 m³ of Kvant-1 to 19 % CO₂ would take ~15 kg, so every level is a local discharge.

**Agent**, from the FLEX table (PSI-69, `data_preprocessed/psi-69_preprocess.csv`, table rows at 1 atm;
Dext/D0 near 1 = the flame died at once, i.e. at the limit). `flex_limits.py` reprints all of it.

| Agent | Heptane | Methanol | Thermal model in FDS needs (agent in air) | Model vs FLEX |
|---|---|---|---|---|
| N₂ | burns to X_O2 0.13 (Dext/D0 0.98) | to 0.12 (0.73) | 0.38–0.43 | used to calibrate |
| CO₂ | at the limit at 0.17 with 20 % CO₂ (0.97) | 0.14 with 36 % CO₂ (0.87) | 0.28–0.32 | model needs more CO₂ than FLEX for sooty heptane (radiative extinction is not in the criterion) |
| He | still burning well at 0.16 with 25 % He (0.46) | at the limit at 0.13 with 40 % He (0.99) | 0.49–0.54 | close for methanol; the model has no helium diffusion effect |

Per mole CO₂ is strongest; per kilogram He is far ahead (11× the moles of CO₂).
SF₆ and Xe are left out: SF₆ has no table rows, Xe rows are raw-log only with doubtful mixtures.

## Fixed settings

| | |
|---|---|
| Fire | baseline: 20 kW ethylene surrogate, 300 s burn, ignition at 30 s, fan 0.1 m³/s |
| Extinction | on (`EXTINCTION 2`), critical flame temperature 1420 °C = the stoichiometric flame temperature at FLEX's N₂-only limit (X_O2 0.12) |
| Grid | 0.2 m, plus a 0.1 m slab over x 1.8–3.8 m (all of y and z) around the fire and the nozzles |
| Meshes | 3 (two coarse on MPI process 0, the fire zone on process 1): 2 processes per run like before |
| End | 360 s (the fire stops at 335 s) |

## Runs (32 inputs in `simulation/inputs/kvant1_ext_*.fds`)

| Stage | Runs | Names |
|---|---|---|
| 0 control | 1 | `ext_control`: extinction on, fire-zone mesh, no discharge |
| 1 position | 6 | `ext_P1…P6_CO2_q20` |
| 2 flow × agent | 22 new (24 minus the 2 already in stage 1) | `ext_{P1,P2}_{CO2,N2,He}_{q2,q6,q20,q60}` |
| 3 robustness | 3 | `ext_P1_CO2_q20_{fan_off,late,hrr40}`: fan off; discharge at 150 s; 40 kW fire |

Stage 2's positions (P1, P2) and stage 3's base (P1, CO₂, q20) are **provisional**. After stage 1,
put the two best positions in `conditions.json` → `sweeps.stage2.positions` (and the best stage-2
run in `sweeps.stage3.base`), then regenerate: stale `ext_*` inputs are removed automatically.

## Measured per run (`analysis/out/results.json` → `summary.extinguisher`)

| Metric | Meaning |
|---|---|
| `t_out_after_discharge_s` | discharge start → HRR below 10 % of the design HRR |
| `reignited_s` | HRR back above 50 % before the candle stops (the fuel keeps flowing) |
| `mean_hrr_after_discharge_kw` | average HRR from discharge to the end of the burn |
| `flame_base_min_o2`, `flame_base_max_agent` | probe 15 cm in front of the unit, during the discharge + 10 s; compare with the FLEX limits above |
| `agent_kg` | agent used |
| `<crew probe>_max_agent`, `_max_co2`, `_min_o2` | core hatch, module center, Soyuz hatch |
| (unchanged) visibility < 3 m times | smoke on the escape routes |

## How to run

```bash
python simulation/mir/run.py run ext_control                        # stage 0: check FDS accepts the new lines
python simulation/mir/run.py run --jobs 3 ext_P1_CO2_q20 ext_P2_CO2_q20 ext_P3_CO2_q20 ext_P4_CO2_q20 ext_P5_CO2_q20 ext_P6_CO2_q20
python simulation/mir/run.py analyze viewer
```

After editing `sweeps` in conditions.json: `python simulation/mir/run.py inputs --reuse-grid`
(no CadQuery needed), then `python -m pytest simulation/mir/tests`.

Run time is not measured yet. The fire zone roughly doubles the cell count and halves the time step,
so expect about 4× a screening run per simulated second, cut by the shorter 360 s end time.

## Caveats

- **The candle feeds its own fire.** With the 300 s burn the candle gives 2.86 g/s O₂ and the
  fuel needs 1.58 g/s (181 %), so no inert gas could starve the real jet; this fits the crew being
  unable to put it out. In the model the candle's O₂ is a tracer that does not burn, so the flame
  lives on cabin air and these runs are a **best case** for the extinguisher. Making the candle's O₂
  react needs a non-lumped reaction (`&REAC` with `SPEC_ID_NU`); that is not done, which is why
  stage 3 has no "reacting candle" run.
- **Untested FDS syntax.** The agent is a lumped species (`&SPEC ID='AGENT', SPEC_ID(1)='CARBON DIOXIDE', …`).
  If FDS rejects it, change `extinguisher.agents.<agent>.fds_spec` in conditions.json, for example
  to `&SPEC ID='AGENT', FORMULA='CO2' /` (the pattern `O2_JET` already uses), and regenerate.
- **0.1 m is still coarse for extinction.** Treat out/not-out and the ranking as the result, not the seconds.
- **Agent at 25 °C.** A CO₂ bottle discharges much colder; that extra cooling is not modelled.
