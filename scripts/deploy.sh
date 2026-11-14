#!/usr/bin/env bash
# Pull-based auto-deploy for the production clone (~/willowisp-prod).
# Run every minute by willowisp-deploy.timer (systemd --user). If origin/main moved:
# reset to it, reinstall deps when requirements.txt changed, restart the web app.
#
#   scripts/deploy.sh           # deploy if there is something new
#   scripts/deploy.sh --force   # restart even if nothing changed
set -euo pipefail
cd "$(dirname "$0")/.."
log() { echo "[$(date '+%F %T')] $*"; }

git fetch -q origin main
old=$(git rev-parse HEAD)
new=$(git rev-parse origin/main)
if [ "$old" = "$new" ] && [ "${1:-}" != "--force" ]; then
  exit 0
fi

log "deploying ${old:0:7} -> ${new:0:7}"
git reset -q --hard origin/main   # prod clone is never edited by hand

if ! git diff --quiet "$old" "$new" -- requirements.txt; then
  log "requirements.txt changed -> installing"
  uv pip install -q --python .venv/bin/python --extra-index-url https://download.pytorch.org/whl/cpu torch
  uv pip install -q --python .venv/bin/python -r requirements.txt
fi

systemctl --user restart willowisp.service
log "restarted willowisp.service at $(git log --oneline -1)"
