#!/usr/bin/env bash
# ==========================================================================
# cleanup.sh - Clean up all local data for a processed folder
#
# Removes Downloads, RawData, ObjData, and Hdf5Data for a given part/N.
# Run ONLY after upload has been verified.
#
# Usage:
#   bash .claude/skills/data-pipeline/scripts/cleanup.sh <part> <N>
#   bash .claude/skills/data-pipeline/scripts/cleanup.sh part1 61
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

echo "[cleanup] Cleaning local data for ${PART}/${N}..."

for dir in "${DOWNLOAD_DIR}/${PART}/${N}" "${RAW_DATA_DIR}/${PART}/${N}" "${OBJ_DATA_DIR}/${PART}/${N}" "${HDF5_DATA_DIR}/${PART}/${N}"; do
    if [[ -d "$dir" ]]; then
        rm -rf "$dir"
        echo "[cleanup] Removed: $dir"
    fi
done

free_gb=$(df -BG /f 2>/dev/null | tail -1 | awk '{print $4}' | tr -d 'G' || echo "?")
echo "[cleanup] Done. F: free space: ${free_gb} GB"
