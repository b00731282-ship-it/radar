#!/bin/zsh
# Daily Voodoo Radar run (launchd, 08:00 local time; see launchd/com.voodoo-radar.daily.plist).
# Fetch → enrich (cached; only new or changed items are billed) → sections → digest → review sheet → checks.
# The API key is read from .env by pipeline/common.py; it is never printed. Log: data/logs/run-YYYY-MM-DD.log
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p data/logs
LOG="data/logs/run-$(date +%Y-%m-%d).log"
PY="caffeinate -i .venv/bin/python -u"   # -u: log survives a kill; caffeinate: no idle sleep mid-run
{
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') daily run"
  ${=PY} pipeline/run.py --top 10 || echo "!! run.py failed: $?"
  ${=PY} pipeline/trend.py        || echo "!! trend.py failed: $?"
  ${=PY} review/make_top10.py     || echo "!! make_top10.py failed: $?"
  ${=PY} tests/check_stability.py || echo "!! check_stability.py failed: $?"
  ${=PY} tests/check_recall.py    || echo "!! check_recall.py failed: $?"
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') done"
} >> "$LOG" 2>&1
