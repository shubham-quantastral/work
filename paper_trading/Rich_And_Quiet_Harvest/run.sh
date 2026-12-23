#!/usr/bin/env bash
# Rich & Quiet — Strategy B, live paper trading.
# Usage:
#   ./run.sh                  # bootstrap history if missing, then run today's live loop
#   ./run.sh --bootstrap-only # only (re)run the daily-history backfill/catch-up, then exit
#   ./run.sh --skip-bootstrap # skip the bootstrap check and go straight to the live loop
#
# Prerequisite: the main execution system (ws://HOST:PORT/quotes, see config.py)
# must already be running -- this script only starts the strategy process that
# talks to it, not the quotes server itself.

set -euo pipefail
cd "$(dirname "$0")"

MODE="${1:-run}"
case "$MODE" in
    --bootstrap-only) BOOTSTRAP_ONLY=1; SKIP_BOOTSTRAP=0 ;;
    --skip-bootstrap)  BOOTSTRAP_ONLY=0; SKIP_BOOTSTRAP=1 ;;
    run|"")            BOOTSTRAP_ONLY=0; SKIP_BOOTSTRAP=0 ;;
    *) echo "Unknown option: $MODE (expected --bootstrap-only or --skip-bootstrap)"; exit 1 ;;
esac

# Load .env into environment
if [[ -f .env ]]; then
    set -a
    # shellcheck disable=SC1091
    source .env
    set +a
fi

# Create virtualenv if missing, then activate
if [[ ! -d .venv ]]; then
    echo "Creating virtual environment..."
    python3 -m venv .venv
fi
source .venv/bin/activate

# Install / upgrade dependencies quietly
pip install -q -r requirements.txt

echo ""
echo "Python : $(python3 --version)"
echo "Working: $(pwd)"
echo ""

if [[ "$SKIP_BOOTSTRAP" -eq 0 ]]; then
    if [[ "$BOOTSTRAP_ONLY" -eq 1 || ! -f paper_trades/daily_history.csv ]]; then
        echo "[run.sh] daily_history.csv missing or --bootstrap-only requested -- running bootstrap_history.py"
        python3 bootstrap_history.py
        echo ""
    fi
fi

if [[ "$BOOTSTRAP_ONLY" -eq 1 ]]; then
    exit 0
fi

python3 strategy_rich_and_quiet.py
