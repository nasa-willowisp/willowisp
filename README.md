# Willowisp

**Flame in Freefall** — NASA Space Apps Challenge 2026, Team Willowisp (Seoul).

A web dashboard that summarizes, ranks, and interprets NASA microgravity combustion
investigations so that fire-safety insights for crewed spacecraft, lunar bases, and
pressurized rovers are easy to find, compare, and act on.

## The problem

NASA's [Physical Sciences Informatics (PSI) repository](https://psi.nasa.gov/physci/repo)
publishes decades of low-gravity combustion data, but it is hard to find, harder to
compare, and harder yet to interpret. In microgravity there is no buoyancy, so flames
behave nothing like they do on Earth — a candle burns as a pale blue sphere fed only by
diffusion. Understanding that behavior is what makes fire prevention, detection, and
suppression possible off Earth.

The planned Moon Base and pressurized rovers will run at **30% or more oxygen at 10.2 psi
or less** to shorten spacesuit pre-breathing. That is over a 40% increase in oxygen
concentration versus Earth's atmosphere, which makes materials far more flammable — so
knowing which experiments actually cover those conditions matters.

## Scope: gas combustion in microgravity

We focus on **flames of gaseous fuels**, 7 PSI investigations:

| Accession | Acronym | Notes |
|---|---|---|
| PSI-10 | ACME / Flame Design | Spherical diffusion flames; soot-inception and extinction limits |
| PSI-21 | ACME CLD Flame | Coflow laminar diffusion flames |
| PSI-22 | ACME E-FIELD Flames | Electric-field effects; proxy for partial gravity |
| PSI-23 | ACME s-Flame | Structure and response of spherical flames |
| PSI-60 | — | SPICE data analysis (gaseous) |
| PSI-107 | SPICE | Smoke Point In Co-flow Experiment |
| PSI-159 | ACME CFI-G | Cool Flames with Gases — reaches **85% O₂**, closest to Moon Base conditions |

PSI-10, -21, -22, -23 and -159 are five of the six ACME experiments, all flown with the
same modular hardware in the Combustion Integrated Rack (CIR) on the ISS. The sixth,
**PSI-20 (ACME BRE)**, is not in the set above and is worth adding — despite burning
gaseous fuel it was a materials-flammability study.

## Goals

1. Identify the investigations most relevant to fire safety in habitable crew environments.
2. Extract data that supports predictive modeling of flammability and fire scenarios.
3. Highlight research that informs next-generation fire-safety controls and equipment.
4. Surface the Earth spin-offs — fine-water-mist extinguishers, smoke detection, firefighter gear.

## Repository layout

```
rag/               the web app and pipeline (python -m rag.<module>)
  server.py          FastAPI app behind https://willowisp.app
  extract / index / bm25 / retrieve   PDFs and NASA tables -> chunks -> Voyage vectors + BM25 -> hybrid search
  answer.py, chat.py Claude answers with citations and database tools
  testdb.py, psi_tables.py, exptables.py   the per-test database (data/tests.db)
  static/            the pages (Ask, Investigations, Knowledge gaps, Flight data) and charts
scripts/           downloads (PDFs, PSI experimental tables), deploy.sh, embeddings export
data_preprocessed/ team-derived per-test results for PSI-10 and PSI-159
research/          notes on what each PSI record contains
data/              PDFs, indexes, database (not in git)
```

Pushing to `main` deploys to the live site within a minute (scripts/deploy.sh).

## Run the simulation app

```bash
python3 -m venv .venv && .venv/bin/pip install fastapi uvicorn
.venv/bin/python -m rag.sim_routes --port 8010
```

Open http://127.0.0.1:8010/mir/main. The sim router needs only `fastapi` and `uvicorn` (everything else it
imports is the standard library; `anthropic` is optional and only lets Recommend ask Claude).

Only one sample run (P5) is in git (`simulation/mir/sample_bundle/`); set `WILLOWISP_SIM_DIR` to a full run
bundle to serve all runs. The full site (`rag.server`) needs `requirements.txt` (chromadb needs onnxruntime,
which has no Python 3.15 wheel yet) and the RAG data in `data/`, which is not in git.

## Data access

Investigation **metadata** for all PSI records is open and needs no authentication, via
the Elasticsearch-backed API behind the SPA:

```bash
# One full investigation record
curl 'https://psi.nasa.gov/geode-py/ws/repo/investigations/PSI-10'

# Every combustion investigation in one call
curl 'https://psi.nasa.gov/geode-py/ws/repo/search?term=&ffield=Research%20Area&fvalue=Combustion%20Science&size=100'
```

**File downloads are open too.** The manifest's `remote_url` paths return 404, but the endpoint the PSI site itself
uses returns a presigned S3 URL with no login: `GET /geode-py/ws/studies/<ACC>/download?file=<bare file_name>&version=1&redirect=false`
(see `research/PSI-159.md` and `scripts/download_psi_tables.py`).

See `research/` for detailed notes on PSI-10, PSI-60 and PSI-159, including file manifests and gotchas.

## Team

Willowisp — Seoul local event, NASA Space Apps Challenge 2026.
