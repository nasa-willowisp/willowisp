"""Measure embedding speed per model on this CPU and estimate full-index time.

    python -m rag.bench qwen3-0.6b arctic-l-v2      -> data/bench.json
"""
import json
import random
import sys
import time

from . import config
from .index import get_embedder


def main(keys):
    chunks = [json.loads(l)["text"] for l in open(config.CHUNKS)]
    random.seed(0)
    sample = sorted(random.sample(chunks, 96), key=len)  # sorted like the real run
    results = {}
    if config.DATA.joinpath("bench.json").exists():
        results = json.loads(config.DATA.joinpath("bench.json").read_text())
    for key in keys:
        print(f"[{key}] loading {config.EMBEDDERS[key]['hf']} ...", flush=True)
        model = get_embedder(key)
        model.encode(sample[:8], batch_size=config.EMBED_BATCH)  # warm-up
        t = time.time()
        model.encode(sample, batch_size=config.EMBED_BATCH, normalize_embeddings=True)
        rate = len(sample) / (time.time() - t)
        params = sum(p.numel() for p in model.parameters())
        results[key] = {"chunks_per_s": round(rate, 3), "params_m": round(params / 1e6),
                        "est_hours_full": round(len(chunks) / rate / 3600, 2)}
        print(f"[{key}] {params / 1e6:.0f}M params  {rate:.2f} chunks/s  "
              f"-> ~{results[key]['est_hours_full']} h for {len(chunks)} chunks", flush=True)
        del model
        config.DATA.joinpath("bench.json").write_text(json.dumps(results, indent=1))
    return results


if __name__ == "__main__":
    main(sys.argv[1:] or ["qwen3-0.6b", "arctic-l-v2"])
