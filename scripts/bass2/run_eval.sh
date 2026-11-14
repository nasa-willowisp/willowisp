#!/usr/bin/env bash
# Run the four extraction configurations on all 11 Appendix A pages, score them, rebuild the DB.
# Log: data/extract/bass2/eval_run.log
set -u -o pipefail
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
for cfg in "claude-sonnet-5-5 image" "claude-sonnet-5-5 image+text" "claude-opus-5-5 image" "claude-opus-5-5 image+text"; do
  set -- $cfg
  echo "[$(date '+%F %T')] extracting with $1 / $2"
  $PY scripts/bass2/extract_api.py --model "$1" --variant "$2" --workers 4 || echo "run failed: $cfg"
done
echo "[$(date '+%F %T')] scoring"
$PY scripts/bass2/score.py
$PY -m rag.testdb
echo "[$(date '+%F %T')] ALL DONE - see data/extract/bass2/eval_report.md"
