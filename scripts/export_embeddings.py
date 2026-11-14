"""Export one model's vectors from Chroma to a standalone file, as a backup that doesn't need Chroma.

    .venv/bin/python scripts/export_embeddings.py voyage-4
    -> data/embeddings/voyage-4.npz   (ids: chunk ids, vectors: float32 [n, dim], model, collection)

Reload into a fresh collection with chunks.jsonl texts/metadata if Chroma is ever lost:
    z = np.load("data/embeddings/voyage-4.npz"); ids, vecs = z["ids"], z["vectors"]
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rag import config  # noqa: E402
from rag.index import get_collection  # noqa: E402


def main(key: str):
    col = get_collection(key)
    ids, vecs, page = [], [], 2000
    total = col.count()
    for off in range(0, total, page):
        r = col.get(include=["embeddings"], limit=page, offset=off)
        ids += r["ids"]
        vecs += list(r["embeddings"])
    arr = np.asarray(vecs, dtype=np.float32)
    out = config.DATA / "embeddings" / f"{key}.npz"
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, ids=np.asarray(ids), vectors=arr,
                        model=config.EMBEDDERS[key]["hf"], collection=config.EMBEDDERS[key]["collection"])
    print(f"{len(ids)} vectors x {arr.shape[1]} dims -> {out.relative_to(config.ROOT)} "
          f"({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else config.EMBEDDER)
