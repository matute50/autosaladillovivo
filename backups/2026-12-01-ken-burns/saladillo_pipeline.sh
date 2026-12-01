#!/usr/bin/env bash
# Saladillo Vivo pipeline runner
# Runs the complete automation pipeline once and exits with appropriate status.

set -uo pipefail

PROJECT_DIR="/home/matias/saladillo-vivo-pro"
PYTHON="/home/matias/.hermes/installs/52069e6876f25e06/environments/c9cba4994ddc46bc90a187b26c568c67/venv/bin/python3"

# Change to project directory
cd "$PROJECT_DIR" || { echo "Failed to cd to $PROJECT_DIR"; exit 1; }

# Ensure required Python packages are available; fallback to system python if needed
if ! "$PYTHON" -c "import requests, gtts, edge_tts" 2>/dev/null; then
    for cand in python3.14 python3.13 python3.12 python3; do
        if command -v "$cand" >/dev/null 2>&1 && "$cand" -c "import requests, gtts, edge_tts" 2>/dev/null; then
            PYTHON="$cand"
            break
        fi
    done
fi

# Run the pipeline once
"$PYTHON" complete_automation.py --once >> /tmp/saladillo_pipeline.log 2>&1
EXIT_CODE=$?

# Propagate exit code
exit $EXIT_CODE