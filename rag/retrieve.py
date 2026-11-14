"""Step 3: question -> ranked chunks.

Modes:
  dense  - query embedding, cosine top-k from ChromaDB
  bm25   - keyword top-k
  hybrid - both, fused with Reciprocal Rank Fusion: score = sum 1/(RRF_K + rank)

Knowledge documents (papers, reports, requirements, guides, profiles...) and
per-test data sheets are ranked as separate pools, then merged, so test sheets
add detail without drowning out the documents that explain them.
"""
import json
from dataclasses import dataclass

from . import config
from .index import get_collection, get_embedder


@dataclass
class Hit:
    id: str
    text: str
    meta: dict
    score: float  # ranking score - dense: cosine similarity; bm25: BM25 score; hybrid: RRF score
    sim: float | None = None  # cosine similarity to the question (comparable across modes)


# Official PSI experimental tables (rag.extract.table_chunks): per-test tables join the test-sheet pool,
# per-day / summary tables join the document pool.
TABLE_TYPES = ("data_table", "test_table")
TEST_TYPES = ["test_sheet", "test_table"]
DOCS_POOL = lambda m: m["doc_type"] not in TEST_TYPES   # noqa: E731
TESTS_POOL = lambda m: m["doc_type"] in TEST_TYPES      # noqa: E731


class Retriever:
    def __init__(self, model_key: str = config.EMBEDDER, mode: str = config.RETRIEVAL_MODE):
        self.mode, self.model_key = mode, model_key
        self.spec = config.EMBEDDERS[model_key]
        if mode in ("dense", "hybrid"):
            self.model = get_embedder(model_key)
            self.col = get_collection(model_key)
        if mode in ("bm25", "hybrid"):
            from .bm25 import BM25Index
            self.bm25 = BM25Index()
            self.store = {}
            for line in open(config.CHUNKS):
                c = json.loads(line)
                self.store[c["id"]] = (c["text"], c["meta"])

    # --- single methods -------------------------------------------------
    def _dense(self, vec, n, pool, accession):
        clauses = []
        if pool is DOCS_POOL:
            clauses.append({"doc_type": {"$nin": TEST_TYPES}})
        elif pool is TESTS_POOL:
            clauses.append({"doc_type": {"$in": TEST_TYPES}})
        if accession:
            clauses.append({"accessions": {"$contains": accession}})
        where = None if not clauses else clauses[0] if len(clauses) == 1 else {"$and": clauses}
        r = self.col.query(query_embeddings=[vec], n_results=n, where=where,
                           include=["documents", "metadatas", "distances"])
        # Chroma's cosine space returns distance = 1 - cosine similarity.
        return [Hit(i, d, m, 1.0 - dist, 1.0 - dist) for i, d, m, dist in
                zip(r["ids"][0], r["documents"][0], r["metadatas"][0], r["distances"][0])]

    def _bm25(self, question, n, pool, accession):
        out = []
        for cid, s in self.bm25.search(question, n * 20 if (pool or accession) else n):
            text, meta = self.store[cid]
            if pool and not pool(meta):
                continue
            if accession and accession not in meta["accessions"]:
                continue
            out.append(Hit(cid, text, meta, s))
            if len(out) == n:
                break
        return out

    def embed_query(self, question: str):
        if self.spec.get("api"):
            return self.model.encode(question, input_type="query").tolist()
        return self.model.encode(self.spec["query_prompt"] + question, normalize_embeddings=True).tolist()

    # --- public API -----------------------------------------------------
    def _rank_chunks(self, question, k, pool, accession, vec):
        if self.mode == "dense":
            return self._dense(vec, k, pool, accession)
        if self.mode == "bm25":
            return self._bm25(question, k, pool, accession)
        n = max(k, config.HYBRID_CANDIDATES)
        fused: dict[str, Hit] = {}
        for hits in (self._dense(vec, n, pool, accession), self._bm25(question, n, pool, accession)):
            for rank, h in enumerate(hits, 1):
                f = fused.setdefault(h.id, Hit(h.id, h.text, h.meta, 0.0, h.sim))
                f.score += 1.0 / (config.RRF_K + rank)
        return sorted(fused.values(), key=lambda h: h.score, reverse=True)[:k]

    def _fill_sims(self, hits, vec):
        """Cosine similarity for hits that came only from BM25 (from their stored vectors)."""
        missing = [h for h in hits if h.sim is None]
        if missing and vec is not None:
            r = self.col.get(ids=[h.id for h in missing], include=["embeddings"])
            emb = dict(zip(r["ids"], r["embeddings"]))
            for h in missing:
                h.sim = float(sum(a * b for a, b in zip(vec, emb[h.id])))

    def rank(self, question: str, k: int, pool=None, accession: str | None = None, _vec=None,
             merge_pages: bool = False):
        """Top-k for one pool (None = all chunks). With merge_pages, overlapping chunks from the
        same page are merged into one hit, so the k results are k distinct pages."""
        vec = _vec if _vec is not None or self.mode == "bm25" else self.embed_query(question)
        if not merge_pages:
            hits = self._rank_chunks(question, k, pool, accession, vec)
        else:
            hits = self._rank_chunks(question, k * 3, pool, accession, vec)
            pages: dict[str, list[Hit]] = {}
            for h in hits:  # best-first; a page keeps the rank of its best chunk
                if h.id.rsplit(":c", 1)[0] in pages or len(pages) < k:
                    pages.setdefault(h.id.rsplit(":c", 1)[0], []).append(h)
            hits = [_merge(group) for group in pages.values()]
        if self.mode != "bm25":
            self._fill_sims(hits, vec)
        return hits

    def search(self, question: str, accession: str | None = None,
               k_docs: int = config.TOP_K_DOCS, k_tests: int = config.TOP_K_TESTS):
        """Production retrieval: top document pages + top test-sheet pages, merged.
        Test-sheet hits are kept only if their cosine similarity is at least
        TEST_MIN_SIM_RATIO x that of the weakest document hit, so the test-sheet
        slots stay empty rather than padding the context with unrelated tables."""
        vec = self.embed_query(question) if self.mode != "bm25" else None
        hits = self.rank(question, k_docs, DOCS_POOL, accession, _vec=vec, merge_pages=True)
        if k_tests:
            tests = self.rank(question, k_tests, TESTS_POOL, accession, _vec=vec, merge_pages=True)
            doc_sims = [h.sim for h in hits if h.sim is not None]
            if doc_sims:
                floor = min(doc_sims) * config.TEST_MIN_SIM_RATIO
                tests = [t for t in tests if t.sim is not None and t.sim >= floor]
            hits += tests
        return hits


def _merge(group: list[Hit]) -> Hit:
    """Merge chunks of one page into a single hit, in page order, removing the overlap."""
    if len(group) == 1:
        return group[0]
    best = group[0]
    parts = sorted(group, key=lambda h: int(h.id.rsplit(":c", 1)[1]))
    header, _, text = parts[0].text.partition("\n")
    prev_c = int(parts[0].id.rsplit(":c", 1)[1])
    for h in parts[1:]:
        body = h.text.partition("\n")[2]
        c = int(h.id.rsplit(":c", 1)[1])
        if c == prev_c + 1:
            overlap = next((n for n in range(min(len(text), len(body), config.CHUNK_OVERLAP + 100), 20, -1)
                            if text.endswith(body[:n])), 0)
            text += body[overlap:] if overlap else "\n" + body
        else:
            text += "\n[...]\n" + body
        prev_c = c
    sims = [h.sim for h in group if h.sim is not None]
    return Hit(best.id, header + "\n" + text, best.meta, best.score, max(sims) if sims else None)

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--model", default=config.EMBEDDER, choices=config.EMBEDDERS)
    ap.add_argument("--mode", default=config.RETRIEVAL_MODE, choices=["dense", "bm25", "hybrid"])
    a = ap.parse_args()
    r = Retriever(a.model, a.mode)
    for h in r.search(" ".join(a.question) or "flammability of PMMA at elevated oxygen"):
        m = h.meta
        print(f"{h.sim if h.sim is not None else h.score:.3f}  {'/'.join(m['acronyms'])[:18]:18} {m['doc_type']:12} p{m['page']:<4} {m['title'][:70]}")
