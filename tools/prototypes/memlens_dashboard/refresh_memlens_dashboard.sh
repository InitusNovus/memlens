#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${1:-$(pwd)/memlens_dashboard.html}"
python3 "$SCRIPT_DIR/update_memlens_dashboard.py" --latest -o "$OUT"
python3 "$SCRIPT_DIR/update_memlens_dashboard.py" --verify "$OUT"
