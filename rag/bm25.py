"""Keyword (BM25) index over the same chunks, for hybrid retrieval.

Embeddings are weak on exact technical tokens (PMMA, n-heptane, FLEX-2, CFI-G,
test IDs like 21088M1); BM25 matches them exactly.

    python -m rag.bm25          # build data/bm25/ from chunks.jsonl (seconds)
"""
import json
import re

import bm25s

from . import config

# Keep hyphenated/dotted technical tokens whole: n-heptane, flex-2, cfi-g, 0.6
_TOKEN = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")
_STOP = set(bm25s.stopwords.STOPWORDS_EN)


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


def build():
    chunks = [json.loads(l) for l in open(config.CHUNKS)]
    retriever = bm25s.BM25()
    retriever.index([tokenize(c["text"]) for c in chunks], show_progress=False)
    config.BM25_DIR.mkdir(parents=True, exist_ok=True)
    retriever.save(str(config.BM25_DIR))
    (config.BM25_DIR / "ids.json").write_text(json.dumps([c["id"] for c in chunks]))
    print(f"BM25 index: {len(chunks)} chunks -> {config.BM25_DIR.relative_to(config.ROOT)}")


class BM25Index:
    def __init__(self):
        self.retriever = bm25s.BM25.load(str(config.BM25_DIR))
        self.ids = json.loads((config.BM25_DIR / "ids.json").read_text())

    def search(self, query: str, n: int):
        toks = tokenize(query)
        if not toks:
            return []
        n = min(n, len(self.ids))
        idx, scores = self.retriever.retrieve([toks], k=n, show_progress=False)
        return [(self.ids[i], float(s)) for i, s in zip(idx[0], scores[0]) if s > 0]


if __name__ == "__main__":
    build()
