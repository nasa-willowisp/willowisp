"""Voyage AI embeddings over HTTP, with the same .encode() shape as SentenceTransformer.

Used for EMBEDDERS entries with "api": "voyage". Needs VOYAGE_API_KEY (in .env).
Voyage applies its own query/document instructions through input_type, so these
entries have no query_prompt; retrieve.py passes input_type="query" for questions.

API reference: https://docs.voyageai.com/reference/embeddings-api
  per request: at most 1,000 texts and 320K tokens (voyage-4)
"""
import json
import os
import time
import urllib.error
import urllib.request

import numpy as np

URL = "https://api.voyageai.com/v1/embeddings"
BATCH = 128          # texts per request; our chunks are <= ~600 tokens, so far under 320K tokens
MAX_RETRIES = 6


class VoyageEmbedder:
    def __init__(self, model: str, output_dimension: int | None = None):
        self.model = model
        self.output_dimension = output_dimension
        self.key = os.environ.get("VOYAGE_API_KEY", "").strip()
        if not self.key:
            raise RuntimeError("VOYAGE_API_KEY is not set: add VOYAGE_API_KEY=... to .env")
        self.tokens_used = 0

    def _post(self, texts: list[str], input_type: str) -> list[list[float]]:
        body = {"input": texts, "model": self.model, "input_type": input_type, "truncation": True}
        if self.output_dimension:
            body["output_dimension"] = self.output_dimension
        req = urllib.request.Request(URL, data=json.dumps(body).encode(), method="POST", headers={
            "Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        for attempt in range(MAX_RETRIES):
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    out = json.load(r)
                self.tokens_used += out.get("usage", {}).get("total_tokens", 0)
                return [d["embedding"] for d in sorted(out["data"], key=lambda d: d["index"])]
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:300]
                if e.code in (429, 500, 502, 503, 504) and attempt < MAX_RETRIES - 1:
                    wait = float(e.headers.get("retry-after") or 2 ** attempt)
                    print(f"  voyage {e.code}, retrying in {wait:.0f}s", flush=True)
                    time.sleep(wait)
                    continue
                raise RuntimeError(f"Voyage API error {e.code}: {detail}") from None
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt < MAX_RETRIES - 1:
                    time.sleep(2 ** attempt)
                    continue
                raise RuntimeError(f"Could not reach the Voyage API: {e}") from None

    def encode(self, sentences, batch_size=None, normalize_embeddings=True, show_progress_bar=False,
               input_type: str = "document"):
        single = isinstance(sentences, str)
        texts = [sentences] if single else list(sentences)
        vecs = []
        for i in range(0, len(texts), BATCH):
            vecs += self._post(texts[i:i + BATCH], input_type)
        arr = np.asarray(vecs, dtype=np.float32)
        if normalize_embeddings:  # the API docs don't promise unit length; Chroma uses cosine anyway
            arr /= np.linalg.norm(arr, axis=1, keepdims=True).clip(min=1e-12)
        return arr[0] if single else arr
