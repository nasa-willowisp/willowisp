#!/usr/bin/env bash
# Run the whole web app on this laptop for prototyping, answering through the local `claude` CLI
# (Sonnet, medium effort) instead of the Anthropic API. data/ is optional (scripts/setup_rag_data.sh fills it from the rag-data branch): without it the app starts,
# answers get no document excerpts, and the database pages are empty.
#
#   scripts/local.sh                       # http://127.0.0.1:8020, claude CLI, sonnet, medium
#   WILLOWISP_CLI=codex scripts/local.sh   # codex CLI instead (its default model)
#   PORT=8030 scripts/local.sh
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -x .venv/bin/python ]; then
  uv venv -q --python 3.12 .venv
  uv pip install -q --python .venv/bin/python -r requirements.txt
fi
export WILLOWISP_LLM=cli
export WILLOWISP_CLI="${WILLOWISP_CLI:-claude}"
export WILLOWISP_CLI_EFFORT="${WILLOWISP_CLI_EFFORT:-medium}"
# Query embeddings need VOYAGE_API_KEY (.env or shell); without it fall back to keyword-only retrieval.
if [ -z "${VOYAGE_API_KEY:-}" ] && ! grep -qs "^[[:space:]]*\(export \)\?VOYAGE_API_KEY=." .env; then
  export WILLOWISP_RETRIEVAL="${WILLOWISP_RETRIEVAL:-bm25}"
fi
exec .venv/bin/python -m rag.server --host 127.0.0.1 --port "${PORT:-8020}"
