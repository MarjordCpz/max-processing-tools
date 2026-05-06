#!/usr/bin/env bash
# ==========================================================================
# verify_hdf5.sh - Verify Stage 2 HDF5 output structure
#
# Checks that output is flat (0001/, 0002/, ...) and NOT nested (N/0001/).
# MUST run after Stage 2 and BEFORE upload.
#
# Usage:
#   bash .claude/skills/data-pipeline/scripts/verify_hdf5.sh <part> <N>
#   bash .claude/skills/data-pipeline/scripts/verify_hdf5.sh part1 61
#
# Exit codes:
#   0 = OK (flat structure)
#   1 = ERROR (nested or empty)
# ==========================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../../../.." && pwd)"
source "${PROJECT_ROOT}/config.sh"

if [[ $# -ne 2 ]]; then
    echo "Usage: bash $0 <part> <N>"
    exit 1
fi

PART="$1"
N="$2"
LOCAL_HDF5="${HDF5_DATA_DIR}/${PART}/${N}"

echo "[verify] Checking HDF5 output: ${LOCAL_HDF5}"

# Check directory exists
if [[ ! -d "${LOCAL_HDF5}" ]]; then
    echo "[verify] ERROR: Directory does not exist: ${LOCAL_HDF5}"
    exit 1
fi

# Check for nested directory (the bug: N/N/0001 instead of N/0001)
if [[ -d "${LOCAL_HDF5}/${N}" ]]; then
    echo "[verify] ERROR: Nested directory detected: ${LOCAL_HDF5}/${N}/"
    echo "[verify] This is the path-nesting bug. Fix before uploading!"
    echo "[verify] Fix: mv ${LOCAL_HDF5}/${N}/* ${LOCAL_HDF5}/ && rmdir ${LOCAL_HDF5}/${N}"
    exit 1
fi

# Count HDF5 files
hdf5_count=$(find "${LOCAL_HDF5}" -name "*.hdf5" | wc -l)
hdf5_count=$(echo "$hdf5_count" | tr -d '[:space:]')
if [[ "$hdf5_count" -eq 0 ]]; then
    echo "[verify] ERROR: No .hdf5 files found"
    exit 1
fi

# Count subdirectories (should be numbered scene dirs)
dir_count=$(ls -d "${LOCAL_HDF5}/"*/ 2>/dev/null | wc -l)
dir_count=$(echo "$dir_count" | tr -d '[:space:]')

# Check report
report="${LOCAL_HDF5}/conversion_report.csv"
if [[ -f "$report" ]]; then
    total=$(tail -n +2 "$report" | wc -l)
    ok=$(grep -c ",success$" "$report" || true)
    err=$((total - ok))
    echo "[verify] Report: ${ok} success, ${err} errors (${total} total)"
else
    echo "[verify] WARN: No conversion_report.csv found"
fi

echo "[verify] OK: ${dir_count} scene dirs, ${hdf5_count} HDF5 files, structure is flat"
exit 0
