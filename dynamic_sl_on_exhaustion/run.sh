#!/bin/bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$PROJECT_ROOT/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/run_$(date +%Y%m%d_%H%M%S).log"

exec > >(tee -a "$LOG_FILE") 2>&1

echo "============================================"
echo "Pipeline started at $(date)"
echo "============================================"

# Step 0: Pull latest code
echo ""
echo "[0/3] Pulling latest code from git..."
cd "$PROJECT_ROOT"
git pull
echo "[0/3] Git pull completed."

PYTHON="$PROJECT_ROOT/venv/bin/python"

# Step 1: Feature calculation
echo ""
echo "[1/3] Running feature calculation..."
cd "$PROJECT_ROOT/calculation"
"$PYTHON" main.py
echo "[1/3] Feature calculation completed."

# Step 2: Backtest
echo ""
echo "[2/3] Running backtest..."
cd "$PROJECT_ROOT/strategy"
"$PYTHON" run_backtest.py
echo "[2/3] Backtest completed."

# Step 3: Report generation
echo ""
echo "[3/3] Generating backtest report..."
cd "$PROJECT_ROOT/strategy"
"$PYTHON" report.py
echo "[3/3] Report saved to strategy/backtest_report.pdf"

echo ""
echo "============================================"
echo "Pipeline finished at $(date)"
echo "============================================"

# Cron setup (runs daily at 8:00 PM IST = 2:30 PM UTC):
# 30 14 * * * /home/ec2-user/dynamic_sl_on_exhaustion/run.sh >> /home/ec2-user/dynamic_sl_on_exhaustion/logs/cron.log 2>&1
