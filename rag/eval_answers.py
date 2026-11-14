"""Answer-quality evaluation: are the claims in Willowisp's answers supported by the sources they cite?

    python -m rag.eval_answers                 # needs the server running (python -m rag.server)
    python -m rag.eval_answers --url http://127.0.0.1:8000

Each question is sent to the running web app exactly as a visitor would (so the answers are also
stored in the answer cache, which warms the demo). A separate grader call (Claude Opus) then
splits each answer into factual claims and checks every one against the excerpts it cites:
  supported   - the cited excerpt(s) state it
  partial     - the gist is there but a number, condition or scope is off / overstated
  unsupported - the cited excerpts do not say this
  uncited     - a factual claim with no citation (allowed for clearly labelled background)
Output: data/eval/answers.json and data/eval/answers_report.md (also shown on the Ask page).
"""
import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

import anthropic
import httpx2 as httpx

from . import config

GRADER = "claude-opus-5-5"
QUESTIONS = [
    # the example questions shown on the Ask page (also warms the demo cache)
    "What happens to flames at 16% oxygen in microgravity?",
    "Which samples could still burn below 17% O2, and at what air speeds?",
    "Do flames survive at lower oxygen in opposed or concurrent flow?",
    "What did Saffire learn about large-scale fire growth in a spacecraft?",
    "Which suppressants did FLEX test and how effective were they?",
    "How did SAME-R smoke detectors respond to different materials?",
    "What data exists at elevated oxygen relevant to a 30% O2 lunar habitat?",
    "How does oxygen concentration affect flame spread over PMMA in microgravity?",
    "Where are the biggest gaps in microgravity fire data for exploration missions?",
    # plain-language questions a judge or engineer might ask
    "Why do flames look like spheres in space?",
    "Is a fire on the space station more or less dangerous than on Earth?",
    "What are cool flames and why did they surprise researchers?",
    "Does lowering the cabin pressure make materials less flammable?",
    "How fast does a flame spread over cotton-fiberglass fabric in microgravity?",
    "What is a flammability limit and how was it measured on the ISS?",
]

SYSTEM = """You audit answers produced by a retrieval-augmented assistant about NASA microgravity combustion research. You are given the numbered source excerpts the assistant was shown and its answer, which cites excerpts as [n].

Split the answer into its distinct factual claims (skip hedges, headings, restatements of the question and statements that information is missing). For each claim decide:
- supported: the cited excerpt(s) state it (paraphrase is fine; numbers and conditions must match)
- partial: the gist is in the cited excerpts but a number, condition, scope or certainty is overstated or slightly off
- unsupported: the cited excerpts do not support it (even if it may be true in general)
- uncited: a factual claim with no citation. Mark labelled_background true if the answer explicitly flags it as general background rather than a source finding.
Each excerpt's investigation attribute is part of the source (the assistant saw it too), so naming the investigation an excerpt belongs to counts as supported. Statements describing what the assistant's own test database or tools contain are "tool".
Claims that come from the flight-test database tool (test IDs like O13b, P17, B14 with conditions) are tool results, not excerpt claims: label them "tool" and do not judge them against excerpts.
Be strict and literal. Quote the claim briefly."""

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["claims", "notes"],
    "properties": {
        "claims": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["claim", "cites", "verdict", "labelled_background", "why"],
            "properties": {
                "claim": {"type": "string"},
                "cites": {"type": "array", "items": {"type": "integer"}},
                "verdict": {"type": "string", "enum": ["supported", "partial", "unsupported", "uncited", "tool"]},
                "labelled_background": {"type": "boolean"},
                "why": {"type": "string", "description": "One short sentence; for partial/unsupported say what is wrong"}}}},
        "notes": {"type": "string", "description": "One sentence on overall faithfulness and completeness"},
    },
}


def ask(url, q):
    t0 = time.time()
    sources, text, charts, tests, cached, err = [], "", 0, 0, False, None
    with httpx.Client(timeout=300) as c, c.stream("POST", f"{url}/api/ask", json={"question": q, "model": config.LLM_MODEL}) as r:
        if r.status_code != 200:
            return {"error": f"HTTP {r.status_code}: {r.read()[:200]!r}"}
        buf = ""
        for chunk in r.iter_text():
            buf += chunk
            while "\n\n" in buf:
                raw, buf = buf.split("\n\n", 1)
                ev = re.search(r"^event: (.*)$", raw, re.M).group(1)
                data = json.loads(re.search(r"^data: (.*)$", raw, re.M).group(1))
                if ev == "sources": sources = data
                elif ev == "delta": text += data
                elif ev == "chart": charts += 1
                elif ev == "tests": tests += len(data)
                elif ev == "cached": cached = True
                elif ev == "error": err = data
    return {"sources": sources, "answer": text, "charts": charts, "tests": tests, "cached": cached,
            "seconds": round(time.time() - t0, 1), "error": err}


def grade(client, q, res):
    ex = "\n\n".join(f'<excerpt n="{s["n"]}" investigation="{", ".join(s["acronyms"] or s["accessions"])}" '
                     f'source="{s["title"][:80]}, p.{s["page"]}">\n{s["text"][:4000]}\n</excerpt>' for s in res["sources"])
    user = f"<excerpts>\n{ex}\n</excerpts>\n\n<question>{q}</question>\n\n<answer>\n{res['answer']}\n</answer>"
    for attempt in range(4):
        try:
            r = client.beta.messages.create(
                model=GRADER, max_tokens=16000, system=SYSTEM, messages=[{"role": "user", "content": user}],
                output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default")
            break
        except (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError):
            time.sleep(20 * (attempt + 1))
    if r.stop_reason in ("refusal", "max_tokens"):
        raise RuntimeError(f"grader stopped: {r.stop_reason}")
    out = json.loads(next(b.text for b in r.content if b.type == "text"))
    out["usage"] = {"in": r.usage.input_tokens, "out": r.usage.output_tokens}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None, help="server base URL (default: this machine's Tailscale IP, port 8000)")
    a = ap.parse_args()
    if not a.url:
        from .server import tailscale_ip
        a.url = f"http://{tailscale_ip() or '127.0.0.1'}:8000"
    client = anthropic.Anthropic()
    results = []
    for i, q in enumerate(QUESTIONS, 1):  # one at a time: the server keeps searches serial anyway
        res = ask(a.url, q)
        print(f"[{i:2}/{len(QUESTIONS)}] {res.get('seconds', 0):5}s {'cached' if res.get('cached') else 'live  '} "
              f"{len(res.get('sources', []))} src {res.get('charts', 0)} chart  {q[:60]}", flush=True)
        results.append({"question": q, **res})

    def g(r):
        if r.get("error") or not r.get("answer"):
            return r
        try:
            r["grade"] = grade(client, r["question"], r)
        except Exception as e:  # noqa: BLE001
            r["grade_error"] = str(e)
        return r
    with ThreadPoolExecutor(4) as ex:
        results = list(ex.map(g, results))

    tally = {"supported": 0, "partial": 0, "unsupported": 0, "uncited": 0, "uncited_background": 0, "tool": 0}
    for r in results:
        for c in r.get("grade", {}).get("claims", []):
            if c["verdict"] == "uncited" and c["labelled_background"]:
                tally["uncited_background"] += 1
            else:
                tally[c["verdict"]] += 1
    judged = tally["supported"] + tally["partial"] + tally["unsupported"]
    cited_share = judged / max(1, judged + tally["uncited"])
    summary = {
        "questions": len(results), "graded": sum(1 for r in results if "grade" in r), "claims": sum(tally.values()), **tally,
        "supported_pct": round(100 * tally["supported"] / max(1, judged), 1),
        "supported_or_partial_pct": round(100 * (tally["supported"] + tally["partial"]) / max(1, judged), 1),
        "cited_pct": round(100 * cited_share, 1),
        "median_seconds_live": sorted(r["seconds"] for r in results if not r.get("cached") and "seconds" in r)[len(results) // 2]
        if any(not r.get("cached") for r in results) else None,
        "with_chart": sum(1 for r in results if r.get("charts")), "answer_model": config.LLM_MODEL, "grader": GRADER,
        "date": time.strftime("%Y-%m-%d %H:%M"),
    }
    out = {"summary": summary, "results": results}
    (config.EVAL_DIR / "answers.json").write_text(json.dumps(out, indent=1))
    lines = [f"# Answer-quality evaluation ({summary['questions']} questions, {summary['date']})", "",
             f"Answers by `{summary['answer_model']}` through the web app; each claim checked against its cited excerpts by `{GRADER}`.", "",
             "| | Count |", "|---|---|"] + [f"| {k} | {v} |" for k, v in tally.items()] + [
             "", f"**{summary['supported_pct']}%** of cited claims fully supported, **{summary['supported_or_partial_pct']}%** supported or "
             f"partially supported; {summary['cited_pct']}% of source-type claims carry a citation.", "",
             "## Problems found", ""]
    for r in results:
        for c in r.get("grade", {}).get("claims", []):
            if c["verdict"] in ("partial", "unsupported") or (c["verdict"] == "uncited" and not c["labelled_background"]):
                lines.append(f"- **{c['verdict']}** · _{r['question']}_ · “{c['claim'][:160]}” {c['cites']} · {c['why']}")
    (config.EVAL_DIR / "answers_report.md").write_text("\n".join(lines) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
