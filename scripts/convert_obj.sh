#!/usr/bin/env bash
# ==========================================================================
# convert_obj.sh - Pipeline: .max -> .obj (3ds Max) -> .hdf5 (Python)
#
# Usage:
#   # Both stages (backward compatible)
#   bash scripts/convert_obj.sh <input_dir> <output_dir>
#
#   # Stage 1 only: max -> obj (3ds Max, may crash)
#   bash scripts/convert_obj.sh --stage 1 <input_dir> <obj_output_dir>
#
#   # Stage 2 only: obj -> hdf5 (Python, stable)
#   bash scripts/convert_obj.sh --stage 2 <obj_dir> <hdf5_dir>
#
# Stage 1 launches a watchdog monitor that auto-kills 3dsmax if it stalls.
# Per-file skip logic means you can safely resume after a crash or kill.
# ==========================================================================
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../config.sh"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# --- Parse --stage flag ---
STAGE="both"
if [[ "${1:-}" == "--stage" ]]; then
    if [[ -z "${2:-}" ]]; then
        echo "Error: --stage requires a value (1, 2, or both)" >&2
        exit 1
    fi
    STAGE="$2"
    shift 2
fi

# --- Validate stage value ---
case "${STAGE}" in
    1|2|both) ;;
    *)
        echo "Error: --stage must be 1, 2, or both (got: ${STAGE})" >&2
        exit 1
        ;;
esac

# --- Parse positional arguments ---
if [[ $# -eq 0 ]]; then
    # Batch mode (no args): use config defaults
    MODE="batch"
    INPUT_DIR="${RAW_DATA_DIR}"
    OBJ_DIR="${OBJ_DATA_DIR}"
    HDF5_DIR="${HDF5_DATA_DIR}"
elif [[ $# -eq 2 ]]; then
    MODE="direct"
    INPUT_DIR="$1"
    OBJ_DIR="$2"
    if [[ "${STAGE}" == "2" ]]; then
        # Stage 2: args are <obj_dir> <hdf5_dir>
        OBJ_DIR="$1"
        HDF5_DIR="$2"
    else
        # Stage 1 or both: args are <input_dir> <output_dir>
        HDF5_DIR="${HDF5_DATA_DIR}"
    fi
else
    echo "Usage:" >&2
    echo "  bash scripts/convert_obj.sh [--stage 1|2] <input_dir> <output_dir>" >&2
    echo "" >&2
    echo "  --stage 1: max -> obj only (3ds Max)" >&2
    echo "  --stage 2: obj -> hdf5 only (Python), args become <obj_dir> <hdf5_dir>" >&2
    echo "  no --stage: both stages (backward compatible)" >&2
    exit 1
fi

# ==========================================================================
# Stage 1: 3ds Max export .max -> .obj
# ==========================================================================
run_stage1() {
    echo "============================================"
    echo "[Stage 1] 3ds Max: .max -> .obj"
    echo "============================================"

    # Determine heartbeat and report paths
    local heartbeat_file report_file

    if [[ "${MODE}" == "batch" ]]; then
        export MAX2OBJ_MODE="batch"
        export MAX2OBJ_RAW_DATA_DIR="${RAW_DATA_DIR}"
        export MAX2OBJ_OBJ_DATA_DIR="${OBJ_DATA_DIR}"
        heartbeat_file="${OBJ_DATA_DIR}/.heartbeat"
        report_file="${OBJ_DATA_DIR}/stage1_report.csv"
    else
        export MAX2OBJ_MODE="direct"
        export MAX2OBJ_INPUT_DIR="$(cygpath -w "${INPUT_DIR}")"
        export MAX2OBJ_OUTPUT_DIR="$(cygpath -w "${OBJ_DIR}")"
        heartbeat_file="${OBJ_DIR}/.heartbeat"
        report_file="${OBJ_DIR}/stage1_report.csv"
    fi

    # Export monitoring paths for MaxScript to pick up
    export MAX2OBJ_HEARTBEAT_FILE="$(cygpath -w "${heartbeat_file}")"
    export MAX2OBJ_REPORT_FILE="$(cygpath -w "${report_file}")"

    # Ensure output directory exists (for heartbeat file)
    mkdir -p "$(dirname "${heartbeat_file}")"

    # Start watchdog monitor in background
    local monitor_pid=""
    bash "${SCRIPT_DIR}/monitor.sh" "${heartbeat_file}" \
        --timeout "${MONITOR_TIMEOUT}" \
        --interval "${MONITOR_INTERVAL}" &
    monitor_pid=$!
    echo "[Stage 1] Monitor started (PID: ${monitor_pid})"

    local maxscript_win
    maxscript_win="$(cygpath -w "${OBJ_MAXSCRIPT_PATH}")"
    echo "[Stage 1] Launching: ${MAX_EXE} -silent -mi -u MAXScript ${maxscript_win}"

    local max_exit=0
    "${MAX_EXE}" -silent -mi -u MAXScript "${maxscript_win}" || max_exit=$?

    # Stop monitor
    kill $monitor_pid 2>/dev/null || true
    wait $monitor_pid 2>/dev/null || true
    echo "[Stage 1] Monitor stopped."

    # Report results
    if [[ $max_exit -ne 0 ]]; then
        echo "[Stage 1] WARNING: 3dsmax exited with code ${max_exit}"
        local kill_log
        kill_log="$(dirname "${heartbeat_file}")/.kill_log"
        if [[ -f "$kill_log" ]]; then
            echo "[Stage 1] Kill log (process was terminated by monitor):"
            cat "$kill_log"
        fi
        echo "[Stage 1] To resume: bash scripts/convert_obj.sh --stage 1 ..."
    fi

    echo "[Stage 1] Report: ${report_file}"
    echo "[Stage 1] Done. OBJ output: ${OBJ_DIR}"
}

# ==========================================================================
# Stage 2: Python convert .obj -> .hdf5
# ==========================================================================
run_stage2() {
    echo "============================================"
    echo "[Stage 2] Python: .obj -> .hdf5"
    echo "============================================"

    local report_path="${HDF5_DIR}/conversion_report.csv"
    echo "[Stage 2] OBJ input:  ${OBJ_DIR}"
    echo "[Stage 2] HDF5 output: ${HDF5_DIR}"
    echo "[Stage 2] Report:      ${report_path}"

    PYTHONIOENCODING=utf-8 ${PYTHON_CMD} "${SCRIPT_DIR}/obj_to_hdf5.py" \
        --batch_dir "${OBJ_DIR}" \
        --hdf5_dir "${HDF5_DIR}" \
        --report "${report_path}" \
        --coord_transform y_up_to_z_up

    echo "[Stage 2] Done. HDF5 output: ${HDF5_DIR}"
}

# ==========================================================================
# Execute requested stage(s)
# ==========================================================================
case "${STAGE}" in
    1)
        run_stage1
        ;;
    2)
        run_stage2
        ;;
    both)
        run_stage1
        echo ""
        run_stage2
        ;;
esac

echo ""
echo "Pipeline complete (stage=${STAGE})."
