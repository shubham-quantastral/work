#!/bin/bash
set -e

cd "$(dirname "$0")"

echo "========================================"
echo " Strategy A — Quiet-Day Harvest"
echo "========================================"
echo ""

# Create venv once, reuse on subsequent runs
if [ ! -d "venv" ]; then
    echo "[setup] Creating virtual environment..."
    python3 -m venv venv
fi

echo "[0/3] Installing dependencies..."
venv/bin/pip install -q -r requirements.txt
echo ""

echo "[1/3] Building GR log..."
venv/bin/python3 gr_log.py
echo ""

echo "[2/3] Running backtest..."
venv/bin/python3 backtest.py
echo ""

echo "[3/4] Generating analysis & charts..."
venv/bin/python3 analysis.py
echo ""

echo "[4/4] Generating PDF report..."
venv/bin/python3 report.py
echo ""

echo "========================================"
echo " Done. All outputs saved to S3:"
echo " s3://your-s3-bucket/userwise/strategy/shubham/Option_Quiet_Day_Harvest/result/"
echo "========================================"
