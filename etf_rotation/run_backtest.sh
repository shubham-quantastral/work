#!/usr/bin/env bash
# Daily cron wrapper for the ETF Ratio Rotation backtest: activates the venv, runs run_backtest.py
# (data read from S3, results uploaded to S3) and writes a dated log under ./logs/.
#
# crontab -e   (server clock in UTC: 18:20 UTC = 23:50 IST, Mon-Fri)
#   20 18 * * 1-5 /data/shubham/logic_15/version-1/run_backtest.sh
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="${VENV:-/data/shubham/.venv}"

cd "$DIR"
mkdir -p logs
LOG="logs/run_backtest_$(date +%Y%m%d_%H%M%S).log"

# Google Chat alert straight from bash (for failures before/outside Python: missing venv, crash, kill)
gchat() {
  local url name
  url=$(grep -E '^GCHAT_WEBHOOK_URL=' .env 2>/dev/null | head -1 | cut -d= -f2- | tr -d '"' || true)
  name=$(grep -E '^RUN_NAME=' .env 2>/dev/null | head -1 | cut -d= -f2- | tr -d '"' || true)
  [ -z "$url" ] && return 0
  local text="*${name:-ETF Rotation}: FAILED* ❌\n$(date '+%d %b %Y %H:%M')\n$1\nLog: $DIR/$LOG"
  curl -s -m 20 -X POST -H 'Content-Type: application/json; charset=UTF-8' \
       --data "{\"text\": \"$text\"}" "$url" >/dev/null || true
}

if [ ! -f "$VENV/bin/activate" ]; then
  echo "venv not found: $VENV"; gchat "venv not found: $VENV"; exit 1
fi
source "$VENV/bin/activate"

# manual run (terminal): show output and also save it; cron: log file only
if [ -t 1 ]; then
  exec > >(tee -a "$LOG") 2>&1
else
  exec >>"$LOG" 2>&1
fi

echo "=== $(date '+%Y-%m-%d %H:%M:%S %Z') start ==="
rc=0
python3 run_backtest.py || rc=$?
# rc 2 = Python caught the error and already sent the alert; anything else non-zero = crash / killed / import error
if [ "$rc" -ne 0 ] && [ "$rc" -ne 2 ]; then
  gchat "run_backtest.py exited with code $rc (crash, import error or killed). Results NOT updated.\nLast log line: $(tail -1 "$LOG" | tr -d '"\\')"
fi
echo "=== $(date '+%Y-%m-%d %H:%M:%S %Z') done (exit $rc) ==="

# keep 60 days of logs
find logs -name 'run_backtest_*.log' -mtime +60 -delete
exit "$rc"
