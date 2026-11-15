#!/usr/bin/env bash
# Copy the LFS-tracked RAG snapshot (rag-data/) into data/, where rag/config.py reads it.
# Usage: scripts/setup_rag_data.sh [--force]
# Never run this on the production checkout (~/willowisp-prod): its data/ is a symlink to the live database.
set -euo pipefail
cd "$(dirname "$0")/.."

if ! git lfs version >/dev/null 2>&1; then
  echo "git-lfs is not installed. See docs/RAG_DATA.md, step 1." >&2; exit 1
fi
git lfs pull   # fetch the real files in case the clone skipped them

if head -c 200 rag-data/chunks.jsonl | grep -q "git-lfs.github.com"; then
  echo "rag-data/ still contains LFS pointer files. Run: git lfs pull" >&2; exit 1
fi
if [ -L data ]; then
  echo "data/ is a symlink (live database?). Refusing to touch it." >&2; exit 1
fi
if [ -e data/chroma ] && [ "${1:-}" != "--force" ]; then
  echo "data/chroma already exists. Re-run with --force to overwrite it." >&2; exit 1
fi

mkdir -p data
rm -rf data/chroma data/bm25 data/embeddings
cp -r rag-data/chroma rag-data/bm25 rag-data/embeddings data/
cp rag-data/chunks.jsonl rag-data/investigations.json rag-data/manifest.jsonl rag-data/tests.db data/
echo "Done. data/ is ready. Now create .env with your own keys (docs/RAG_DATA.md, step 3)."
