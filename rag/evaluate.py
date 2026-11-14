"""Retrieval evaluation on data/eval/questions.jsonl.

Each question was written from one specific chunk; "gold" lists the
doc_id:page(s) that answer it. A retrieved chunk counts as a hit if it comes
from a gold page. This is a lower bound: other pages may also answer a
question, which are counted as misses here.

    python -m rag.evaluate                  # every model with a complete index, + bm25
    -> data/eval/report.md, data/eval/results.json
"""
import json
import sys
import time

from . import config
from .index import get_collection
from .retrieve import Retriever

KS = (1, 3, 5, 10)


def page_key(chunk_id: str) -> str:
    return chunk_id.rsplit(":c", 1)[0]


def evaluate(retriever: Retriever, questions):
    hits_at = {k: 0 for k in KS}
    mrr, prod_hits, per_q, t0 = 0.0, 0, [], time.time()
    for q in questions:
        gold = set(q["gold"])
        ranked = [page_key(h.id) for h in retriever.rank(q["q"], max(KS))]
        first = next((i for i, p in enumerate(ranked, 1) if p in gold), None)
        for k in KS:
            hits_at[k] += bool(first and first <= k)
        mrr += 1 / first if first else 0
        # What the answering step actually receives (8 docs + 3 test sheets)
        prod = {page_key(h.id) for h in retriever.search(q["q"])}
        prod_hits += bool(prod & gold)
        per_q.append({"q": q["q"], "rank": first})
    n = len(questions)
    return {**{f"hit@{k}": round(hits_at[k] / n, 3) for k in KS},
            "mrr@10": round(mrr / n, 3), "hit@prod11": round(prod_hits / n, 3),
            "sec_per_query": round((time.time() - t0) / n, 2), "per_question": per_q}


def complete_models():
    n = sum(1 for _ in open(config.CHUNKS))
    out = []
    for key in config.EMBEDDERS:
        try:
            if get_collection(key).count() >= n:
                out.append(key)
        except Exception:
            pass
    return out


def main(models=None):
    questions = [json.loads(l) for l in open(config.EVAL_DIR / "questions.jsonl")]
    models = models or complete_models()
    configs = [("bm25", "bge-base", "bm25")] + [(f"{m} dense", m, "dense") for m in models] \
        + [(f"{m} hybrid", m, "hybrid") for m in models]
    results = {}
    for name, model, mode in configs:
        print(f"evaluating {name} ...", flush=True)
        results[name] = evaluate(Retriever(model, mode), questions)
        r = results[name]
        print(f"  hit@1 {r['hit@1']}  hit@5 {r['hit@5']}  hit@10 {r['hit@10']}  mrr {r['mrr@10']}  "
              f"prod {r['hit@prod11']}", flush=True)

    (config.EVAL_DIR / "results.json").write_text(json.dumps(results, indent=1))
    lines = [f"# Retrieval evaluation ({len(questions)} questions)", "",
             "Hit = a retrieved chunk is from the page the question was written from (lower bound).",
             f"`prod` = hit anywhere in what Claude actually receives (up to {config.TOP_K_DOCS} document pages + "
             f"{config.TOP_K_TESTS} test-sheet / table pages).", "",
             "| Config | hit@1 | hit@3 | hit@5 | hit@10 | MRR@10 | prod | s/query |",
             "|---|---|---|---|---|---|---|---|"]
    for name, r in sorted(results.items(), key=lambda kv: -kv[1]["mrr@10"]):
        lines.append(f"| {name} | {r['hit@1']} | {r['hit@3']} | {r['hit@5']} | {r['hit@10']} | "
                     f"{r['mrr@10']} | {r['hit@prod11']} | {r['sec_per_query']} |")
    lines += ["", "## Per-question rank of first gold hit (- = not in top 10)", "",
              "| # | Question | " + " | ".join(results) + " |", "|---|---|" + "---|" * len(results)]
    for i, q in enumerate(questions):
        ranks = [str(results[c]["per_question"][i]["rank"] or "-") for c in results]
        lines.append(f"| {i} | {q['q'][:80]} | " + " | ".join(ranks) + " |")
    (config.EVAL_DIR / "report.md").write_text("\n".join(lines) + "\n")
    print(f"report -> {(config.EVAL_DIR / 'report.md').relative_to(config.ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1:] or None)
