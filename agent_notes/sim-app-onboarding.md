# sim-app onboarding (for coding agents)

Read this first, then the code. Branch `sim-app` of the shared team repo, written against commit 5f4b94e.

## 1. What this is

Willowisp sim is a fire-simulation app for the Kvant-1 module of the Mir station (1997). The owner frames it as a CAE tool: a CFD-like workbench with agentic features. You set up a fire and an extinguisher, look at the solved result, compare runs in a sweep, and ask questions grounded in NASA test data. Today it is cache-only. "Run" looks up a run that FDS (the Fire Dynamics Simulator) already solved. It never starts a solve. The real run data (8 runs) lives outside git. Without it, the app serves a synthetic mock library.

## 2. Quick start

```sh
# from the repo root; Python venv with the sim dependencies
python -m venv .venv && .venv/bin/pip install fastapi uvicorn httpx pytest numpy anthropic
.venv/bin/python -m pytest -q rag simulation/mir/tests      # 631 passed at 5f4b94e
```

- `anthropic` is only needed for the Claude path of `/api/sim/recommend`. It is imported lazily.
- `rag/test_sim_viewer_bg.py` and other node-run logic tests skip when `node` is not on PATH.
- The full `requirements.txt` is for the RAG stack (torch, chromadb). You do not need it for sim work.

Run the sim app on its own (no RAG stack):

```sh
WILLOWISP_SIM_DIR=<run-bundle-dir> .venv/bin/python -m rag.sim_routes --port 8010
# open http://127.0.0.1:8010/mir/main
```

- Without `WILLOWISP_SIM_DIR`, the bundle dir is `<repo>/data/sim`. If it has no `index.json`, the server serves the committed mock (`simulation/mir/library/mock/index.json`). Then every `/api/sim/*` response has the header `X-Sim-Mock: 1`, and the top bar shows a "Synthetic data" badge.
- The mock has 8 done runs with made-up numbers. It has no 3D flow, solve logs or field files. So the 3D view says "not available", the result has no field map, and jobs have nothing to replay.
- In standalone mode, `POST /api/ask` returns an SSE `error` frame, so the Q&A column does not answer. This is expected.
- The full server (`rag/server.py`, port 8000) mounts the same routes. It needs the RAG data in `data/`, which is not in git.

## 3. Architecture

```mermaid
flowchart LR
  subgraph Browser
    S1[Start / index.html] -->|/mir/flyin| S2[Main /mir/main]
    S2 --> S3[DoE /mir/doe]
    S3 --> S4[Dashboard /mir/dashboard]
    S2 & S3 & S4 --> M[Shared JS: SimState, SimLibrary, SimShell, SimViewer, MirQA, WWAsk]
    M -->|postMessage mir:*| V[Viewer iframe /mir/viewer/?embed=1]
  end
  M -->|fetch /api/sim/*| R[rag/sim_routes.py router]
  M -->|/mir/fields, /mir/solve| R
  V -->|flow/*.b64.txt| R
  R --> L[simulation/mir/library/library.py]
  L --> B[(Run bundle on disk: WILLOWISP_SIM_DIR)]
  R --> B
```

A **run bundle** is one directory that holds `index.json` and the per-run files (section 5.4). The **run library** is `library.py`: it loads the index and implements `nearest` and `sweep`.

| Path | Owns | Used by |
|---|---|---|
| `rag/sim_routes.py` | All `/api/sim/*`, `/mir/*` routes, standalone `make_app()` | `rag/server.py:224-225`, tests |
| `rag/server.py` | Main app; 2 lines mount the sim router | production server |
| `simulation/mir/library/library.py` | Index schema, factors, `nearest`, `sweep`, `resolve_position` | `sim_routes.py` (loaded by file path) |
| `simulation/mir/library/export.py` | Builds a bundle (real or `--mock`) | run by hand |
| `simulation/mir/library/solve_log.py` | Parses FDS `.out` into `solve/<id>.json` | run by hand |
| `simulation/mir/geometry_v41/viewer_template.html`, `make_viewer.py` | The v4.1 3D viewer page | `/mir/viewer/`, export |
| `rag/static/sim_state.js` | `SimState`: state object, `?s=` URL, saved EXP/SWEEP lists | all sim screens |
| `rag/static/sim_library.js` | `SimLibrary`: client for `/api/sim/*` | all sim screens |
| `rag/static/sim_shell.js` | `SimShell`: frame, Run box, left list, Present, Q&A mount | Main, DoE, Dashboard |
| `rag/static/sim_viewer.js` | `SimViewer`: iframe bridge | Main, workbench, DoE 3D tab |
| `rag/static/sim_jobs.js` | `SimJobs`: named jobs, solve-log replay, solver monitor | Main |
| `rag/static/sim_runcard.js` | `SimRunCard`: run card, outcome badge, mini charts | workbench (Main) |
| `rag/static/sim_config.js/.css` | Bottom config bar (device cards) | Main |
| `rag/static/sim_workbench.js/.css` | Result screen, shared clock, chart grid | Main |
| `rag/static/sim_helper.js/.css`, `rag/sim_helper.py` | Helper view and `/api/sim/helper/*` (ask, plan, summary, evidence) | Main |
| `rag/static/sim_fields.js` | Field map: 3 linked cuts, cell inspector | workbench |
| `rag/static/mir_sweep.js` | Recommended-sweep dialog | Main (via SimShell), DoE |
| `rag/static/mir_qa.js`, `ask_client.js` | `MirQA` chat, `WWAsk` SSE client | sim screens, Ask page |
| `rag/static/mir.css` | Light theme tokens and sim layout | sim screens |
| `rag/static/mir_main.*`, `mir_doe.*`, `mir_dashboard.*` | One screen each | routes |

Every front-end module is a classic IIFE script that sets one `window.*` global. Load order: state, library, jobs, runcard, viewer, qa, shell, then the page script (`rag/static/mir_main.html:19-32`).

## 4. Click path and screens

**Start** (`/`, `rag/static/index.html`). The Simulation tile links to `/mir/flyin?autoplay=1&clean=1&next=/mir/main` (`:377`). Typed question text rides along as `next=/mir/main?q=...` (`:471-476`).

**Fly-in** (`/mir/flyin`). A 3D approach to the station. The page is outside git (9.6 MB, non-commercial licence), set by `WILLOWISP_FLYIN`. With no file, the server sends a 307 to `next` (same-site paths only), else to `/mir/main`.

**Main** (`/mir/main`). Shared frame: top bar, left column (Run box, job list), centre, Q&A on the right (`rag/static/mir.css:157-164`). The centre has three views (`data-view`): `setup` shows the 3D viewer and the config bar. `solve` shows the solver monitor while a job replays. The result view shows the workbench. Run in "current" mode makes a named job (`run-1`, ...). "recommended" opens the sweep dialog. URL: `?s=<state>&job=<id>`.

**Result workbench** (inside Main, `sim_workbench.js`). Run card on top. Below it, 3D (3fr) beside the field map and inspector (7fr), then a chart grid (HRR and energy, mass flows, 8 probes, gas mass). One clock: `moved(t, from)` moves the 3D time, the field map and every chart cursor.

**Sweep dialog** (`mir_sweep.js`). "Run selected (N)" saves the sweep as SWEEPn and goes to `/mir/doe?f=<factors>&s=<state>`.

**DoE** (`/mir/doe?f&s&sel`). DoE means design of experiments: the sweep result. Best-run banner, "Backed by" chips (FLEX PSI-69, BASS PSI-26, Saffire), two charts, the run table, and a Charts / 3D toggle. "Open" goes to `/mir/main?s=` with `run` set and saves an EXPn entry.

**Dashboard** (`/mir/dashboard?f&s&sel&d`). Runs best first, each beside its evidence from static Lab files `/graph/data/*.json`. `d=psi-69|psi-26|saffire` picks the evidence set.

**Helper** (inside Main, `sim_helper.js`, routes in `rag/sim_helper.py`). Run in "recommended" mode, a question carried from Start, or `helper=1` fills the centre (`data-view="plan"`). One question gives, top to bottom: a table of 3-5 candidates (spot, u/v/w from the candle face, aim, agent, flow, why with citations, whether the library has the run, Place / Run buttons); the Kvant-1 geometry with those candidates drawn in it (`mir:setCandidates` hides the P1-P7 preset spots; clicking a marker or a row selects it); the answer cited to numbered PSI evidence items; the answer-path DAG and evidence map of the Ask page (`WWPath.answerPath`, `WW.evidenceMap`, built server-side by `chat.run_tool("show_answer_path")`); and charts (plan and side views of the candidates, the library's CO₂-at-flame per preset, FLEX, BASS jets, BASS/Saffire air speeds). Every candidate is placed with `library.resolve_position`; rejected points go back to the model once, then are dropped. `POST /api/sim/helper/ask` (Claude Sonnet 5.5, `tool_choice` auto, effort medium, 8000 tokens, 120 s); rules answer without a key, over the per-IP limit or on any error. A bundle's built `viewer/index.html` must be rebuilt (export.py) to get `mir:setCandidates`.

`/mir` (`mir_start.html`) is a legacy start page with an environment picker. It is not on the path. Leave it alone.

## 5. Contracts

### 5.1 Library API

Schema `willowisp.mir.library/1` (`simulation/mir/library/library.py:67`). Query and factor keys: `atmosphere`, `fan_on`, `hrr_kw`, `ext_position`, `ext_agent`, `ext_flow_l_s`, `discharge_start_s`, `burn_s`, `dm_hatch`. Validation is in `_parse_level` (`rag/sim_routes.py:283-326`). A bad value gives 400 listing the allowed values.

| Route | Returns |
|---|---|
| `GET /api/sim/library` | Whole index; non-mock runs get `fields` URLs |
| `GET /api/sim/run/{id}` | One run with `series`, plus `fields` and `solve` URLs when those files exist |
| `GET /api/sim/nearest?<keys>` | `{run, match: exact\|nearest, distance, differences, mock}` |
| `POST /api/sim/run` | `{status: done, match: exact, run}` or `{status: not_simulated, run: null}` |
| `POST /api/sim/sweep` | `{rows, missing (first 200), missing_count, columns}`; max 32 levels per factor, 2048 combos |
| `POST /api/sim/recommend` | `{source: claude\|rules, rationale, factors, fixed, evidence, note}`; varies `ext_position` only; max 24 runs |
| `POST /api/sim/helper/ask` | `{source, bottom_line, answer (with [n] cites), evidence, candidates [{id, label, u, v, w, aim, xyz, cell, preset, nearest, agent, flow_l_s, why, position, cached, at_flame}], path (answer_path spec), charts, geometry, note}` |
| `POST /api/sim/helper/plan` | `{source, sections[agent, position, flow], evidence[n...], runs (cached flag), bottom_line, note}` |
| `POST /api/sim/helper/summary` | `{source, summary, best, ranking, rows, flex_limits, thresholds}` for up to 16 run ids |
| `GET /api/sim/viewer` | `{built, scenarios}` |
| `GET /mir/viewer/`, `/mir/viewer/flow/{name}`, `/mir/viewer/detail/{name}` | Viewer page and its data |
| `GET /mir/fields/{name}`, `/mir/solve/{id}.json` | Field binaries, parsed solve log |
| `GET /mir/main`, `/mir/doe`, `/mir/dashboard`, `/mir`, `/mir/flyin` | Pages |

The client only uses `POST /api/sim/run` for Run (`rag/static/sim_library.js:63-65`). Any key left out of the body is free. Recommend falls back to rules when `ANTHROPIC_API_KEY` is absent, when the per-IP limit (`WILLOWISP_RECOMMEND_PER_HOUR`, default 20) is hit, or on any error.

### 5.2 State object and URL carriage

`SimState` holds `{question, devices, run}`. `devices` is `{fan_on, hrr_kw, burn_s, dm_hatch, ext: {position, agent, flow_l_s, start_s} | null}` (`rag/static/sim_state.js:6-8`).

- `?s=` is base64url JSON of `{devices, question?, run?}`. A legacy `?q=` becomes the question.
- `set(patch)` replaces `devices` whole, calls `history.replaceState`, and notifies subscribers.
- `toQuery(state)` pins every factor for the API (`ext_position: "none"` with no extinguisher).
- `sweepUrl(f, s)` builds the DoE link. `f` is base64 factors.
- sessionStorage `sim-exp` and `sim-sweeps` hold the EXP and SWEEP lists. localStorage `sim-jobs` holds jobs. sessionStorage `mir-qa-thread` holds the chat (20 turns).

### 5.3 Viewer postMessage protocol

`SimViewer.mount(host, {scenario, q})` inserts an iframe at `/mir/viewer/?embed=1[&q=][&bg=]`. Messages use `location.origin` as target, and both sides accept same-origin only.

| Direction | Messages |
|---|---|
| parent to viewer | `mir:setScenario {id\|null}`, `mir:highlight {position\|null}`, `mir:setPosition {u,v,w,aim?}`, `mir:setQuantity {q}`, `mir:setTime {t}` |
| viewer to parent | `mir:ready {scenarios, positions}`, `mir:loaded {id, frames, error?}`, `mir:pick {position}`, `mir:time {t}` |

The bridge buffers everything until `mir:ready`, then sends ext, q, scenario, time. On `mir:loaded` it re-sends the held time. `?bg=` passes the host's `--viewer-bg`; light backgrounds switch the viewer to its light tokens. The v2 viewer (`simulation/mir/viewer/template.html`) lacks setPosition, setTime and bg, so these need the v4.1 page.

### 5.4 Run bundle layout

```
<run-bundle-dir>/
  index.json                    # schema willowisp.mir.library/1
  viewer/index.html             # only if at least one flow file was copied
  viewer/flow/index.json, flow_<id>.b64.txt
  fields/meta.json, <id>.bin, <id>.v.bin, <id>.series.json
  solve/<id>.json               # from solve_log.py
  flyin.html                    # optional
```

Each run has `id, label, group, params, status (done|running|failed|pending), metrics, series, flow`. Only `done` is a real result.

Fields format, in short. Nothing in the repo produces `fields/`; the producer lives outside the repo.
- `meta.json` has 37 frames (0-360 s, every 10 s), order `["z","y","x"]`, 19 quantities, and per-field `lo/hi/scale`.
- Three cuts: z = -0.7 (77×22), y = 0.1 (77×22), x = 2.7 (22×22).
- `<id>.bin` is uint8, no header. Loop order: field, plane, frame, row (top first), column. Value = `lo + s·(hi-lo)` with `s = (b-1)/254`, squared when scale is `sqrt`.
- `<id>.v.bin` is int8 in-plane velocity, m/s = `int8·0.6/127`.
- Trust `meta.json` for ranges over any written example.

### 5.5 Run ids and factors

- Ids match `^[A-Za-z0-9_.+-]{1,128}$`. Cached ids: `ext360_control` and `ext360_P1` to `ext360_P7`. `ext360` is the run family. CHID is `kvant1_<id>`.
- Fixed family: cabin air, fan on (0.065 m³/s), 20 kW fire, burn 300 s, end 360 s, CO₂ at 20 L/s from 60 s for 20 s, extinction model on.
- Every factor has one level in the index except `ext_position`: `[null, P1..P7]`. `burn_s` and `dm_hatch` are query factors only. A run without them counts as 300 s and `open`.
- A free position is `{u,v,w,aim}`: metres from the candle face centre, snapped to its 0.2 m cell. The cell must be open air.

## 6. Conventions

- **Shared modules first.** Screens use `SimState`, `SimLibrary`, `SimShell`, `SimViewer`, `MirQA`. Never re-implement state, fetches, the frame or the bridge in a page script. One known duplicate exists: the outcome rule is copied in `sim_runcard.js:27`, `mir_doe.js:11-13` and `mir_dashboard.js:22-24`. Keep them in step, or fold them into one.
- **Colours only through tokens.** CSS uses `var(--...)`. Canvas and Plotly code reads tokens at draw time (`mir_doe.js:255-258`, `sim_fields.js:102-112`). No new hex literals.
- **Light theme.** Tokens are set on `html:has(> body > .sim-shell)` in `rag/static/mir.css:11-34`. Only SimShell pages turn light. Start, Ask and Lab stay dark.
- **Minimal UI.** No explanatory text on screens. Nothing beyond the plan.
- **Knob levels come from the index**, never hard-coded.
- **Tests next to code.** Python and route tests in `rag/test_*.py` and `simulation/mir/tests/`. JS logic is tested by running it in node from pytest, plus source guards. No JS test framework.

**Worked example: a chart on the workbench.**
1. Find the chart sections in `sim_workbench.js:19-79` and add an entry there.
2. Read data from the run's `series` or `fields.series` (`<id>.series.json`). Handle its absence the way the existing charts do.
3. Colour with `var(--series-n)` or tokens read at draw time.
4. Register a cursor with the shared clock so `moved(t)` updates it, and let a click seek.
5. Add a test in `rag/test_sim_workbench.py`.

**Worked example: a new run factor, end to end.**
1. `library.py`: add it to the factor list (`:72-73`), give a default for runs that lack it (as `burn_s` does, `:75,313`), and a distance weight in `nearest` (`:370-381`).
2. `export.py`: write its levels into `factors` and its value into each run's `params`.
3. `sim_routes.py`: accept and validate it in `_parse_level`. Sweep and nearest pick it up from the factor list.
4. `sim_state.js`: add it to `devices`, `FIXED`, `KNOBS`, `toQuery`, `FACTOR_NAME`.
5. `sim_config.js`: add a chip row on the right device card, levels from `SimLibrary.levels`.
6. Tests in `simulation/mir/tests/test_library.py` and `rag/test_sim_routes.py`.
7. A schema change is a contract change. Write it down and get it agreed before code relies on it.

## 7. Rules

- This is the team's shared repo. Pull before editing. Keep changes small and clear.
- Work only on `sim-app`. Never merge or push to `main`: pushing `main` deploys the live site within about a minute (`scripts/deploy.sh`).
- Do not push `sim-app`, open PRs or comment on GitHub without the owner's OK.
- Per-issue work goes on an `sa-<n>` branch off `sim-app`, reviewed, then merged locally into `sim-app`. No GitHub PR.
- `local_dev/` is the owner's private workspace, not part of the repo.
- Large or licensed assets stay out of git: run bundles, the fly-in page, `data/`.
- English in code, notes and commits. Commits end with the Co-Authored-By line.

## 8. Decisions and open questions

Decided:
- Kvant-1 geometry is locked at v4.1. Nozzle presets P1-P7, or a `(u,v,w)` point snapped to the 0.2 m grid.
- The ext360 run family settings are fixed (section 5.5).
- Run reads the cache only. Live FDS runs and a job worker are later work.
- The request/response shape stays compatible with a future live job API.
- Jobs replay the recorded FDS solve log. They are not live solves.
- No exact cached run: show "not simulated yet" and no other run. Disabling Run for uncached settings comes later. This replaces the older "nearest run" default; some comments still say "nearest".
- The device panel varies only nozzle position. Other settings are fixed, shown as muted text.
- The outcome badge measures CO₂ agent at the flame base: reached at 0.20 or more, partial 0.05-0.20, missed below 0.05. It never says "put out".
- Temperature is a crew-side metric, not the badge.
- The run card states that candle O₂ is a tracer, so results are a best case.
- Every solver field is saved for every run.
- Sim screens are light; the site rail hides on them; each draws its own frame.
- Start has no environment picker.

Open:
- Should the viewer keep time and quantity when switching runs? It does today.
- How to rank "best run" for DoE and Dashboard.
- How the 3D view collapses at narrow width on Main.

## 9. Known gaps and caveats

- No run puts the fire out: the fixed fuel flow and the hot candle jet re-light cells once the agent passes. All seven nozzle runs show "No effect", so the DoE "best" run is nominal.
- HRR differences between presets are within the control's own noise (one run per setting). What separates presets is CO₂ at the flame: P5 about 36 %, P4 28 %, P1-P3 about 10 %, P6/P7 0.
- P2, P3 and P5 blow into an equipment box; P7 misses the flame by about 1 m. A 36-run aim-fix batch (new presets like `P2a`) is prepared but not run. The owner said not to run it yet. Ids and parsers do not support it yet.
- Nothing in the repo produces `fields/`. A bundle built before the `bg` change must be rebuilt to get it.
- `simulation/mir/library/README.md`: only §0 is current. §1-§12 describe the older v2 library (39 runs, P1-P6).
- `conditions.json` and `make_inputs.py` belong to the v2 pipeline. Moon Base leftovers (`mir_start.html`, `atmosphere=moon`, `kvant1_moon_base.fds`) are out of scope. Do not build on them.
- Dead code: Main's old 3D | Fields toggle (`mir_main.js:77-96`), never shown.
- `/api/sim/library` adds `fields` but not `solve`, against its docstring (`sim_routes.py:23,402`).
- With no `positions` in the index, the preset fallback is P1..P6 (`sim_routes.py:311`), not P1..P7.
- Start's question is not URL-encoded inside `next` (`index.html:476`), so a `&` cuts it. Untested.
- Jobs use localStorage, EXP/SWEEP lists use sessionStorage (per tab), so saved EXP names do not survive a new tab.
- Some colour fallbacks are still hard-coded dark-theme hex (`sim_state.js:250`, `mir_doe.js:257`, `sim_viewer.js:31-33,99`).
- `data/tests.db` is missing locally, so `/api/db/*` fails, which breaks FLEX points on the Dashboard until it is copied.
- Unknown: whether the remaining low items from the last click-path check are fixed. The click path has no automated test; it is checked by hand in a browser.

## 10. Where to look next

| For | Read |
|---|---|
| Every route and its rules | `rag/sim_routes.py` (docstring at top, routes from `:398`) |
| Factor model, nearest, sweep | `simulation/mir/library/library.py` |
| Bundle building, metrics, mock | `simulation/mir/library/export.py` |
| Current library contract | `simulation/mir/library/README.md` §0 (`:10-66`), viewer messages §5 (`:319`) |
| State and URL | `rag/static/sim_state.js` |
| Main's flow | `rag/static/mir_main.js`, then `sim_workbench.js`, `sim_fields.js` |
| Viewer side | `simulation/mir/geometry_v41/viewer_template.html:997-1034` |
| Theme tokens | `rag/static/mir.css:11-34` |
| Route tests and fixtures | `rag/test_sim_routes.py` |
