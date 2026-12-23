#!/usr/bin/env bash
# Rich & Quiet — Strategy B
# Usage:
#   ./run.sh                          # full backtest using config.py dates
#   ./run.sh 2024-01-01 2024-06-30   # override start and end date

set -euo pipefail
cd "$(dirname "$0")"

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

python3 main.py "$@"
