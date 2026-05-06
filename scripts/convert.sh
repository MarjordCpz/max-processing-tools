#!/usr/bin/env bash
# ==========================================================================
# convert.sh - Pipeline: .max -> .usd (3ds Max + Omniverse Connector)
#
# Usage:
#   bash scripts/convert.sh                          # batch mode
#   bash scripts/convert.sh <input_dir> <output_dir> # direct mode
#
# Launches a watchdog monitor that auto-kills 3dsmax if it stalls.
# Per-file skip logic means you can safely resume after a crash or kill.
# ==========================================================================
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../config.sh"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ $# -eq 0 ]]; then
    # Batch mode: process all folders under RAW_DATA_DIR
    export MAX2USD_MODE="batch"
    export MAX2USD_RAW_DATA_DIR="${RAW_DATA_DIR}"
    export MAX2USD_USD_DATA_DIR="${USD_DATA_DIR}"
    HEARTBEAT_FILE="${USD_DATA_DIR}/.heartbeat"
    REPORT_FILE="${USD_DATA_DIR}/stage1_report.csv"
elif [[ $# -eq 2 ]]; then
    # Direct mode: convert a specific input folder to a specific output folder
    export MAX2USD_MODE="direct"
    export MAX2USD_INPUT_DIR="$(cygpath -w "$1")"
    export MAX2USD_OUTPUT_DIR="$(cygpath -w "$2")"
    HEARTBEAT_FILE="$2/.heartbeat"
    REPORT_FILE="$2/stage1_report.csv"
else
    echo "Usage:" >&2
    echo "  bash scripts/convert.sh                        # batch mode" >&2
    echo "  bash scripts/convert.sh <input_dir> <output_dir>  # direct mode" >&2
    exit 1
fi

# Export monitoring paths for MaxScript to pick up
export MAX2USD_HEARTBEAT_FILE="$(cygpath -w "${HEARTBEAT_FILE}")"
export MAX2USD_REPORT_FILE="$(cygpath -w "${REPORT_FILE}")"

# Ensure output directory exists (for heartbeat file)
mkdir -p "$(dirname "${HEARTBEAT_FILE}")"

# Start watchdog monitor in background
bash "${SCRIPT_DIR}/monitor.sh" "${HEARTBEAT_FILE}" \
    --timeout "${MONITOR_TIMEOUT}" \
    --interval "${MONITOR_INTERVAL}" &
MONITOR_PID=$!
echo "[convert.sh] Monitor started (PID: ${MONITOR_PID})"

# 3dsmax.exe needs a native Windows path for the MAXScript file
maxscript_win="$(cygpath -w "${MAXSCRIPT_PATH}")"
echo "[convert.sh] Launching: ${MAX_EXE} -silent -mi -u MAXScript ${maxscript_win}"

max_exit=0
"${MAX_EXE}" -silent -mi -u MAXScript "${maxscript_win}" || max_exit=$?

# Stop monitor
kill $MONITOR_PID 2>/dev/null || true
wait $MONITOR_PID 2>/dev/null || true
echo "[convert.sh] Monitor stopped."

# Report results
if [[ $max_exit -ne 0 ]]; then
    echo "[convert.sh] WARNING: 3dsmax exited with code ${max_exit}"
    kill_log="$(dirname "${HEARTBEAT_FILE}")/.kill_log"
    if [[ -f "$kill_log" ]]; then
        echo "[convert.sh] Kill log (process was terminated by monitor):"
        cat "$kill_log"
    fi
    echo "[convert.sh] To resume, re-run this script (per-file skip will skip completed files)."
fi

echo "[convert.sh] Report: ${REPORT_FILE}"
echo "[convert.sh] Done."
