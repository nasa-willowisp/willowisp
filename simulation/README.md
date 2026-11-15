# simulation

3D models and fire simulations (CFD) of spacecraft fire cases (one real incident, one designed case),
built so anyone on the team can rerun them and ask "what if?".

| Case | What | Status |
|---|---|---|
| [`mir/`](mir/) | The Feb 1997 oxygen-candle fire in Mir's Kvant-1 module | geometry, 5 scenarios, 3D viewer |
| [`moon/`](moon/) | A designed rack fire in a two-level lunar habitat (new geometry, same pipeline) | geometry, 7 scenario inputs, 1 cached run, 3D viewer |

Each case folder is self-contained: geometry, simulation inputs, analysis, viewer, experiments.

## Install

**1. Python 3.10-3.12** and the small set of packages for running and viewing:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r simulation/requirements.txt
```

Only if you will change the geometry (dimensions, parts) also install CadQuery:

```bash
pip install -r simulation/requirements-geometry.txt
```

**2. FDS**, NIST's Fire Dynamics Simulator, version 6.11.1. Download the installer for your OS from
the official release: https://github.com/firemodels/fds/releases/tag/FDS-6.11.1
(manuals: https://pages.nist.gov/fds-smv/).

| OS | Installer | Notes |
|---|---|---|
| macOS | `FDS-6.11.1_SMV-6.11.2_osx.sh` | Run `bash FDS-*_osx.sh` and pick option 2 (`~/FDS/FDS6`). Intel build; on Apple Silicon it runs under Rosetta (`softwareupdate --install-rosetta` if asked). |
| Linux | `FDS-6.11.1_SMV-6.11.2_lnx.sh` | Same as macOS. |
| Windows | `FDS-6.11.1_SMV-6.11.2_win.exe` | Run the installer; use the "CMDfds" prompt it adds so `fds` and `mpiexec` are on PATH. |

The runner finds FDS on PATH or in the usual install folders. If it does not, point it at the binary:
`export FDS=/path/to/bin/fds` (Windows: `set FDS=C:\...\bin\fds.exe`).

## Run a case

```bash
python simulation/mir/run.py          # run all scenarios, analyse, build the viewer (~8 min)
python simulation/mir/run.py serve    # open http://localhost:8000
```

See the case README for what the scenarios are and what we found.

## Layout of a case

```
<case>/
  README.md        the incident, what we model, results, known gaps
  sources.md       where every number comes from
  run.py           one command for every stage
  geometry/        parts.json (tagged dimensions) -> build.py (CadQuery) -> cad/ (STEP, STL)
  simulation/      conditions.json (BC / IC / scenarios) -> make_inputs.py -> inputs/*.fds -> run_fds.py
  analysis/        probes.py (time series), flow3d.py (3D contours + flow tracers)
  viewer/          template.html -> build.py -> dist/index.html
  experiments/     one folder per question asked: what changed, what we found
  tests/           checks that catch real mistakes
  runs/            FDS output (not committed)
```

What is committed: inputs, code, the built CAD (`geometry/cad/`), the FDS input files and experiment
summaries. What is not: FDS output (`runs/`), `analysis/out/` and `viewer/dist/`. They regenerate
in minutes.
