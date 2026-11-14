"""Step 2: chunks.jsonl -> embeddings -> ChromaDB (cosine space).

    python -m rag.index                         # bge-base, rebuild from scratch
    python -m rag.index --model qwen3-0.6b --resume
    python -m rag.index --model voyage-4 --resume  # hosted API, needs VOYAGE_API_KEY in .env

--resume skips chunks already in the collection, so an interrupted overnight
run continues where it stopped.
"""
import argparse
import json
import time

import chromadb
from sentence_transformers import SentenceTransformer

from . import config


def get_embedder(model_key: str = config.EMBEDDER):
    spec = config.EMBEDDERS[model_key]
    if spec.get("api") == "voyage":
        from .voyage import VoyageEmbedder
        return VoyageEmbedder(spec["hf"], spec.get("output_dimension"))
    model = SentenceTransformer(spec["hf"], device="cpu")
    model.max_seq_length = spec["max_seq"]
    return model


def get_collection(model_key: str = config.EMBEDDER, create=False, reset=False):
    spec = config.EMBEDDERS[model_key]
    client = chromadb.PersistentClient(path=str(config.CHROMA_DIR))
    if reset:
        try:
            client.delete_collection(spec["collection"])
        except Exception:
            pass
    if create or reset:
        return client.get_or_create_collection(
            spec["collection"], metadata={"hnsw:space": "cosine", "embed_model": spec["hf"]})
    return client.get_collection(spec["collection"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=config.EMBEDDER, choices=config.EMBEDDERS)
    ap.add_argument("--resume", action="store_true", help="keep existing vectors, embed only missing chunks")
    args = ap.parse_args()

    chunks = [json.loads(l) for l in open(config.CHUNKS)]
    col = get_collection(args.model, create=True, reset=not args.resume)
    if args.resume:
        have = set(col.get(include=[])["ids"])
        chunks = [c for c in chunks if c["id"] not in have]
        print(f"resume: {len(have)} already indexed")
    # Embedding similar-length texts together minimises padding (big CPU win).
    chunks.sort(key=lambda c: len(c["text"]))
    where = "Voyage API" if config.EMBEDDERS[args.model].get("api") else "CPU"
    print(f"embedding {len(chunks)} chunks with {config.EMBEDDERS[args.model]['hf']} ({where})", flush=True)
    if not chunks:
        print(f"done: {col.count()} vectors")
        return
    model = get_embedder(args.model)

    t0, step = time.time(), 256
    for i in range(0, len(chunks), step):
        batch = chunks[i:i + step]
        vecs = model.encode([c["text"] for c in batch], batch_size=config.EMBED_BATCH,
                            normalize_embeddings=True, show_progress_bar=False)
        col.add(ids=[c["id"] for c in batch], embeddings=vecs.tolist(),
                documents=[c["text"] for c in batch], metadatas=[c["meta"] for c in batch])
        done = i + len(batch)
        rate = done / (time.time() - t0)
        print(f"  {done}/{len(chunks)}  {rate:.2f} chunks/s  eta {(len(chunks) - done) / rate / 3600:.2f} h", flush=True)
    print(f"done: {col.count()} vectors in collection {config.EMBEDDERS[args.model]['collection']}")


if __name__ == "__main__":
    main()
