"""Investigation summaries, mission-relevance ranking and condition coverage (for /investigations and /gaps).

    python -m rag.summarize                 # all 24 investigations -> data/summaries.json
    python -m rag.summarize PSI-25 PSI-69   # only these (merged into the existing file)
    python -m rag.summarize --synthesis     # only redo the cross-investigation gap synthesis

For each investigation: its PSI record (objectives, approach, hypothesis, impacts) plus the most relevant
pages of its own documents (several targeted searches, merged and de-duplicated) go to Claude, which
returns a structured, cited summary. Generated once and stored, so the pages load instantly and cost
nothing during a demo. A final call reads all summaries and writes the cross-cutting knowledge gaps.
"""
import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import anthropic

from . import config
from .retrieve import DOCS_POOL, Retriever

OUT = config.DATA / "summaries.json"
MODEL = "claude-opus-5-5"
QUERIES = [
    "main results, findings and conclusions",
    "test conditions: oxygen concentration, pressure, flow velocity, gravity level, fuel and sample",
    "implications for spacecraft fire safety and material flammability",
    "objectives and experiment description, hardware and diagnostics",
    "limitations, open questions and future work",
]
PER_QUERY, MAX_EXCERPTS, MAX_CHARS = 6, 22, 1800
_search_lock = threading.Lock()  # the embedder / Chroma client are shared between worker threads

MISSIONS = {
    "spacecraft_cabin": "Spacecraft cabin (ISS / Gateway / Orion): microgravity, ~21% O2 at ~101 kPa, forced ventilation",
    "lunar_habitat": "Lunar surface habitat: 1/6 g, likely exploration atmosphere ~34% O2 at ~56.5 kPa",
    "mars_mission": "Mars transit and surface: long-duration microgravity then 3/8 g, reduced pressure / elevated O2, no rescue",
}
ENUMS = {
    "gravity": ["microgravity_orbit", "microgravity_drop_or_aircraft", "partial_gravity", "normal_gravity"],
    "oxygen": ["below_air", "air", "above_air"],
    "pressure": ["reduced", "ambient", "elevated"],
    "fuel": ["solid", "liquid", "gas"],
    "scale": ["small_lab", "large_scale"],
    "topic": ["flame_spread", "extinction_limits", "ignition", "soot_radiation", "cool_flames", "droplet_combustion",
              "laminar_flames", "smoke_detection", "fire_suppression", "material_flammability_screening"],
}

SYSTEM = """You are a combustion scientist writing for a NASA fire-safety dashboard read by engineers planning spacecraft, lunar and Mars missions. You summarize one investigation from NASA's Physical Science Informatics (PSI) repository using only the material provided: its PSI record and numbered excerpts from its documents.

Rules:
- Ground every factual statement in the material. Cite excerpts inline as [n]; the PSI record is [0]. Do not cite numbers you were not given.
- Prefer concrete results with conditions (fuel, O2 %, pressure, flow, gravity) over descriptions of intent. If the excerpts contain no results, say what was planned or measured and state that results are not in the provided documents.
- Condition coverage lists only conditions the investigation actually tested or ran (not ones it merely mentions).
- Relevance scores are 0-5 for how directly the results inform fire safety in that mission setting (5 = directly applicable data; 0 = no bearing). Give a one-sentence reason naming the specific condition match or mismatch.
- Gaps are what this investigation leaves unanswered for exploration fire safety (e.g. untested gravity level, atmosphere, scale, material), stated concretely.
- Be concise and specific; no marketing language."""


def _str(desc):
    return {"type": "string", "description": desc}


def _score(desc):
    return {"type": "object", "additionalProperties": False, "required": ["score", "reason"],
            "properties": {"score": {"type": "integer", "description": "0-5"}, "reason": _str(desc)}}


SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["one_liner", "summary", "key_findings", "coverage", "o2_min_pct", "o2_max_pct", "pressure_note",
                 "relevance", "gaps", "data_products"],
    "properties": {
        "one_liner": _str("What this investigation is, max 18 words, no citation"),
        "summary": _str("3-5 sentences: what was studied, how, and the headline outcome, with [n] citations"),
        "key_findings": {"type": "array", "description": "3-6 concrete findings, most important first",
                         "items": {"type": "object", "additionalProperties": False, "required": ["finding", "cites"],
                                   "properties": {"finding": _str("One finding with conditions, may include [n]"),
                                                  "cites": {"type": "array", "items": {"type": "integer"}}}}},
        "coverage": {"type": "object", "additionalProperties": False, "required": list(ENUMS),
                     "properties": {k: {"type": "array", "items": {"type": "string", "enum": v}} for k, v in ENUMS.items()}},
        "o2_min_pct": {"type": ["number", "null"], "description": "Lowest O2 vol % tested, null if not stated"},
        "o2_max_pct": {"type": ["number", "null"], "description": "Highest O2 vol % tested, null if not stated"},
        "pressure_note": _str("Pressures tested, short, e.g. '1 atm' or '50-101 kPa' or 'not stated'"),
        "relevance": {"type": "object", "additionalProperties": False, "required": list(MISSIONS),
                      "properties": {k: _score(f"Why, for: {v}") for k, v in MISSIONS.items()}},
        "gaps": {"type": "array", "items": _str("One unanswered question for exploration fire safety"), "description": "2-4 items"},
        "data_products": {"type": "array", "items": _str("e.g. 'flight video', 'per-test data sheets', 'final report'")},
    },
}

SYNTH_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["headline", "gaps"],
    "properties": {
        "headline": _str("Two sentences: the overall state of microgravity fire-safety knowledge and the biggest hole"),
        "gaps": {"type": "array", "description": "5-7 cross-cutting gaps, most consequential first",
                 "items": {"type": "object", "additionalProperties": False,
                           "required": ["title", "why_it_matters", "closest_evidence", "suggested_experiment", "missions"],
                           "properties": {
                               "title": _str("Short name of the gap"),
                               "why_it_matters": _str("1-2 sentences"),
                               "closest_evidence": _str("Which investigations come closest and what they lack; name them by acronym"),
                               "suggested_experiment": _str("One concrete experiment that would close it"),
                               "missions": {"type": "array", "items": {"type": "string", "enum": list(MISSIONS)}}}}},
    },
}


def profile_text(inv: dict) -> str:
    keep = ["Title", "Acronym", "Flight Platform", "SubResearch Area", "Investigation Start Date", "Investigation End Date",
            "Keywords", "Objectives", "Approach", "Hypothesis", "Research Impacts/Earth Benefits", "Experiment Hardware",
            "Publication Title"]
    return "\n".join(f"{k}: {' '.join(str(inv.get(k) or '').split())}" for k in keep if inv.get(k))


def gather(retriever: Retriever, acc: str):
    seen, hits = set(), []
    for q in QUERIES:
        for h in retriever.rank(q, PER_QUERY, DOCS_POOL, acc, merge_pages=True):
            key = h.id.rsplit(":c", 1)[0]
            if key in seen or h.meta["doc_type"] == "profile":
                continue
            seen.add(key); hits.append(h)
    hits.sort(key=lambda h: -(h.sim or 0))
    return hits[:MAX_EXCERPTS]


def _call(client, system, user, schema, max_tokens=8000):
    for attempt in range(4):
        try:
            r = client.beta.messages.create(
                model=MODEL, max_tokens=max_tokens, system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"effort": "high", "format": {"type": "json_schema", "schema": schema}},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        except (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError) as e:
            time.sleep(15 * (attempt + 1)); last = e; continue
        if r.stop_reason == "refusal":
            raise RuntimeError("model declined")
        if r.stop_reason == "max_tokens":
            raise RuntimeError("output truncated at max_tokens")
        text = next(b.text for b in r.content if b.type == "text")
        return json.loads(text), r.usage
    raise last


def summarize_one(client, retriever, inv):
    acc = inv["Accession"]
    with _search_lock:
        hits = gather(retriever, acc)
    blocks = [f'<excerpt n="0" source="PSI investigation record">\n{profile_text(inv)}\n</excerpt>']
    sources = [{"n": 0, "title": "PSI investigation record", "path": None, "page": None, "doc_type": "profile"}]
    for n, h in enumerate(hits, 1):
        m = h.meta
        body = h.text.partition("\n")[2][:MAX_CHARS]
        blocks.append(f'<excerpt n="{n}" source="{m["filename"]}, page {m["page"]}" type="{m["doc_type"]}">\n{body}\n</excerpt>')
        sources.append({"n": n, "title": m["title"], "path": m["path"], "page": m["page"], "doc_type": m["doc_type"],
                        "sim": round(h.sim, 3) if h.sim is not None else None})
    name = inv.get("Acronym") or acc
    user = (f"Investigation {acc} ({name}): {inv['Title'].strip()}\n\n" + "\n\n".join(blocks) +
            f"\n\nMission settings for the relevance scores:\n" + "\n".join(f"- {k}: {v}" for k, v in MISSIONS.items()) +
            f"\n\nWrite the structured summary of {name}.")
    data, usage = _call(client, SYSTEM, user, SCHEMA)
    data.update({"accession": acc, "acronym": inv.get("Acronym") or "", "title": inv["Title"].strip(),
                 "platform": (inv.get("Flight Platform") or "").strip(), "subarea": (inv.get("SubResearch Area") or "").strip(),
                 "evidence": "documents" if hits else "metadata_only", "sources": sources,
                 "usage": {"input": usage.input_tokens, "output": usage.output_tokens}})
    return data


def synthesize(client, summaries):
    digest = []
    for s in summaries:
        cov = "; ".join(f"{k}: {', '.join(v) or '-'}" for k, v in s["coverage"].items())
        digest.append(f"## {s['acronym'] or s['accession']} ({s['accession']}) - {s['title']}\n{s['one_liner']}\n"
                      f"Coverage: {cov}; O2 {s['o2_min_pct']}-{s['o2_max_pct']}%; pressure {s['pressure_note']}\n"
                      f"Own gaps: {' | '.join(s['gaps'])}")
    user = ("Summaries of every combustion investigation in NASA PSI:\n\n" + "\n\n".join(digest) +
            "\n\nMission settings:\n" + "\n".join(f"- {k}: {v}" for k, v in MISSIONS.items()) +
            "\n\nIdentify the cross-cutting knowledge gaps that most limit fire-safety design for these missions.")
    system = ("You are a NASA fire-safety research strategist. Using only the investigation summaries given, identify where the "
              "evidence base is thin. Be concrete about conditions (gravity level, O2, pressure, scale, material) and name "
              "investigations by acronym. No speculation beyond what the summaries support.")
    data, usage = _call(client, system, user, SYNTH_SCHEMA)
    data["usage"] = {"input": usage.input_tokens, "output": usage.output_tokens}
    return data


def cost(summaries, synthesis):
    tin = sum(s["usage"]["input"] for s in summaries) + (synthesis or {}).get("usage", {}).get("input", 0)
    tout = sum(s["usage"]["output"] for s in summaries) + (synthesis or {}).get("usage", {}).get("output", 0)
    return round(tin / 1e6 * 4 + tout / 1e6 * 20, 2)  # Opus 5.5: $4 / $20 per MTok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("only", nargs="*", help="accessions to (re)do; default all")
    ap.add_argument("--synthesis", action="store_true", help="only redo the cross-investigation synthesis")
    a = ap.parse_args()
    client = anthropic.Anthropic()
    invs = json.load(open(config.INVESTIGATIONS))
    old = json.loads(OUT.read_text()) if OUT.exists() else {"investigations": {}, "synthesis": None}
    results = old["investigations"]
    if not a.synthesis:
        todo = [i for i in invs if not a.only or i["Accession"] in a.only]
        print(f"loading retriever; summarizing {len(todo)} investigations with {MODEL} ...", flush=True)
        retriever = Retriever()

        def run(inv):
            try:
                s = summarize_one(client, retriever, inv)
                print(f"  {inv['Accession']:8} {s['acronym'][:22]:22} {len(s['sources']) - 1:2} excerpts  "
                      f"in {s['usage']['input']:6} out {s['usage']['output']:5}", flush=True)
                return inv["Accession"], s
            except Exception as e:  # noqa: BLE001
                print(f"  {inv['Accession']:8} FAILED: {e}", flush=True)
                return inv["Accession"], None

        with ThreadPoolExecutor(4) as ex:  # retrieval is quick; the API calls overlap
            for acc, s in ex.map(run, todo):
                if s:
                    results[acc] = s
        OUT.write_text(json.dumps({"investigations": results, "synthesis": old.get("synthesis")}, indent=1))
    ordered = [results[i["Accession"]] for i in invs if i["Accession"] in results]
    if len(ordered) < len(invs):
        print(f"{len(invs) - len(ordered)} investigations missing; rerun to fill them before the synthesis", flush=True)
        sys.exit(1)
    print("cross-investigation gap synthesis ...", flush=True)
    synthesis = synthesize(client, ordered)
    OUT.write_text(json.dumps({"investigations": results, "synthesis": synthesis,
                               "model": MODEL, "missions": MISSIONS, "enums": ENUMS,
                               "generated": time.strftime("%Y-%m-%d %H:%M")}, indent=1))
    print(f"done -> {OUT.relative_to(config.ROOT)}  (approx. cost ${cost(ordered, synthesis)})", flush=True)


if __name__ == "__main__":
    main()
