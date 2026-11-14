"""Does letting the model search again get the right page in front of it more often?

    python -m rag.evaluate_routed            -> data/eval/routed.json, printed summary

For each question in data/eval/questions.jsonl: run the normal first search, then the real answer loop with the
search_documents tool, and record whether the gold page was among the excerpts before / after the model's own
searches, and how many searches it made. Costs one answer per question (about 38 Sonnet calls).
"""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import anthropic

from . import config, testdb
from .chat import stream_with_tools
from .retrieve import Retriever

page = lambda h: h.id.rsplit(":c", 1)[0]  # noqa: E731


def main():
    qs = [json.loads(l) for l in open(config.EVAL_DIR / "questions.jsonl")]
    r, lock, client = Retriever(), threading.Lock(), anthropic.Anthropic()

    def one(q):
        gold, t0 = set(q["gold"]), time.time()
        with lock:
            hits = r.search(q["q"])
        final, n_search = hits, 0

        def search(query, acc):
            with lock:
                return r.search(query, accession=acc, k_docs=6, k_tests=2)
        con = testdb.connect()
        try:
            for ev, data in stream_with_tools(client, con, q["q"], hits, config.LLM_MODEL, search=search):
                if ev == "more_sources":
                    final, n_search = data, n_search + 1
        finally:
            con.close()
        return {"q": q["q"], "before": bool({page(h) for h in hits} & gold), "after": bool({page(h) for h in final} & gold),
                "searches_that_added": n_search, "excerpts": len(final), "seconds": round(time.time() - t0, 1)}

    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(one, qs))
    n = len(res)
    summary = {"questions": n, "gold_before": sum(x["before"] for x in res), "gold_after": sum(x["after"] for x in res),
               "questions_with_a_search": sum(1 for x in res if x["searches_that_added"]),
               "median_seconds": sorted(x["seconds"] for x in res)[n // 2], "model": config.LLM_MODEL}
    (config.EVAL_DIR / "routed.json").write_text(json.dumps({"summary": summary, "results": res}, indent=1))
    print(json.dumps(summary, indent=1))
    for x in res:
        if x["before"] != x["after"]:
            print(("  GAINED " if x["after"] else "  LOST   ") + x["q"][:90])


if __name__ == "__main__":
    main()
