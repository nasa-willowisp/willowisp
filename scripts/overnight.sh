#!/usr/bin/env bash
# Overnight embedding-model experiment. Progress: data/overnight.log
#  1. finish the bge-base index (baseline)
#  2. build BM25, evaluate bge-base dense / bm25 / hybrid  -> data/eval/report_baseline.md
#  3. benchmark candidate models on this CPU               -> data/bench.json
#  4. pick the best candidate that fits the time budget, embed into its own collection (resumable)
#  5. evaluate everything                                   -> data/eval/report.md
set -u -o pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
BUDGET_HOURS=13
log() { echo "[$(date '+%F %T')] $*"; }

log "1/5 waiting for bge-base index"
until grep -q "^done:" data/index.log 2>/dev/null; do
  if ! pgrep -f "rag.index" >/dev/null; then
    log "bge-base indexer not running and not finished -> resuming it"
    $PY -m rag.index --model bge-base --resume 2>&1 | grep -v -i -E "warn|Loading weights" >> data/index.log
  fi
  sleep 30
done
log "bge-base index complete: $(grep '^done:' data/index.log)"

log "2/5 BM25 + baseline evaluation"
$PY -m rag.bm25
$PY -m rag.evaluate bge-base && cp data/eval/report.md data/eval/report_baseline.md

log "3/5 benchmarking candidates"
$PY -m rag.bench qwen3-0.6b arctic-l-v2 bge-large 2>&1 | grep -v -i -E "warn|Loading weights"

MODEL=$($PY - <<EOF
import json
b = json.load(open("data/bench.json"))
for key in ["qwen3-0.6b", "arctic-l-v2", "bge-large"]:
    if key in b and b[key]["est_hours_full"] <= $BUDGET_HOURS:
        print(key); break
EOF
)
if [ -z "$MODEL" ]; then
  log "no candidate fits the ${BUDGET_HOURS}h budget; stopping after baseline"; exit 0
fi
log "4/5 embedding with $MODEL (budget ${BUDGET_HOURS}h)"
for attempt in 1 2 3; do
  $PY -m rag.index --model "$MODEL" --resume 2>&1 | grep -v -i -E "warn|Loading weights" && break
  log "indexer exited abnormally (attempt $attempt), retrying in 60s"; sleep 60
done

log "5/5 final evaluation"
$PY -m rag.evaluate
log "ALL DONE - see data/eval/report.md"
