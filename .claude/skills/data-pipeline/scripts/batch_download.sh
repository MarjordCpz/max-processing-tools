#!/usr/bin/env bash
# ==========================================================================
# batch_download.sh - Batch download & extract, then process sequentially
#
# Downloads multiple folders from ceph upfront, extracts all archives,
# then processes each folder one at a time (stage1 → stage2 → upload → cleanup).
#
# Usage:
#   bash .claude/skills/data-pipeline/scripts/batch_download.sh <part> <n1,n2,n3,...>
#   bash .claude/skills/data-pipeline/scripts/batch_download.sh part1 5,8,12,16,20
#   bash .claude/skills/data-pipeline/scripts/batch_download.sh part2 1,4,8,11,12
#
# Batch size recommendation: 5 folders (~90 GB avg, safe with 700+ GB free)
# ==========================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../../../.." && pwd)"
source "${PROJECT_ROOT}/config.sh"

OSS_HDF5_BASE="${UPLOAD_REMOTE}:${UPLOAD_BUCKET}/${UPLOAD_HDF5_PREFIX}"

# --- Args ---
if [[ $# -ne 2 ]]; then
    echo "Usage: bash $0 <part> <n1,n2,...>"
    echo "  e.g. bash $0 part1 5,8,12,16,20"
    exit 1
fi

PART="$1"
IFS=',' read -ra NUMBERS <<< "$2"

echo "========================================"
echo "Batch pipeline: ${PART} / ${NUMBERS[*]}"
echo "Batch size: ${#NUMBERS[@]} folders"
echo "========================================"

# --- Helpers ---
free_gb() {
    df -BG /f | tail -1 | awk '{print $4}' | tr -d 'G'
}

check_oss_done() {
    local part=$1 n=$2
    local count
    count=$(rclone lsd "${OSS_HDF5_BASE}/${part}/${n}/${n}/" 2>/dev/null | wc -l)
    count=$(echo "$count" | tr -d ' ')
    [[ "$count" -gt 0 ]]
}

# ==========================================================================
# Phase -1: Filter out already-done folders
# ==========================================================================
echo ""
echo "[Phase -1] Checking OSS for already-completed folders..."
TODO=()
for N in "${NUMBERS[@]}"; do
    if check_oss_done "${PART}" "${N}"; then
        echo "  SKIP ${PART}/${N} — already on OSS"
    else
        TODO+=("${N}")
    fi
done

if [[ ${#TODO[@]} -eq 0 ]]; then
    echo "All folders already done. Nothing to do."
    exit 0
fi

echo "Folders to process: ${TODO[*]} (${#TODO[@]} total)"
echo "F: free space: $(free_gb) GB"

# ==========================================================================
# Phase 1: Batch download all folders
# ==========================================================================
echo ""
echo "========================================"
echo "[Phase 1] Batch download (${#TODO[@]} folders)"
echo "========================================"

DOWNLOADED=()
for N in "${TODO[@]}"; do
    local_dl="${DOWNLOAD_DIR}/${PART}/${N}"

    # Skip if already downloaded
    existing=$(ls "${local_dl}/"*.{zip,rar,7z,tgz} 2>/dev/null | wc -l || true)
    existing=$(echo "$existing" | tr -d '[:space:]')
    if [[ "$existing" -gt 0 ]]; then
        echo "  ${PART}/${N}: already downloaded (${existing} archives)"
        DOWNLOADED+=("${N}")
        continue
    fi

    echo "  Downloading ${PART}/${N}..."
    rclone copy "ceph:${RAW_BUCKET}/${BUCKET_PREFIX}/${PART}/${N}" \
        "${local_dl}" \
        --checkers 16 --transfers 16 --progress

    # Verify something was downloaded
    dl_count=$(ls "${local_dl}/"*.{zip,rar,7z,tgz} 2>/dev/null | wc -l || true)
    dl_count=$(echo "$dl_count" | tr -d '[:space:]')
    if [[ "$dl_count" -eq 0 ]]; then
        echo "  WARN: ${PART}/${N} — no archives found after download, skipping"
    else
        echo "  ${PART}/${N}: downloaded ${dl_count} archives"
        DOWNLOADED+=("${N}")
    fi
done

echo ""
echo "Download complete. ${#DOWNLOADED[@]}/${#TODO[@]} folders ready."
echo "F: free space: $(free_gb) GB"

# ==========================================================================
# Phase 2: Batch extract all folders
# ==========================================================================
echo ""
echo "========================================"
echo "[Phase 2] Batch extract (${#DOWNLOADED[@]} folders)"
echo "========================================"

EXTRACTED=()
for N in "${DOWNLOADED[@]}"; do
    local_dl="${DOWNLOAD_DIR}/${PART}/${N}"
    local_raw="${RAW_DATA_DIR}/${PART}/${N}"

    # Skip if already extracted
    max_count=$(find "${local_raw}" -name "*.max" 2>/dev/null | wc -l || echo 0)
    max_count=$(echo "$max_count" | tr -d '[:space:]')
    if [[ "$max_count" -gt 0 ]]; then
        echo "  ${PART}/${N}: already extracted (${max_count} .max files)"
        EXTRACTED+=("${N}")
        continue
    fi

    mkdir -p "${local_raw}"

    shopt -s nullglob
    archives=( "${local_dl}/"*.zip "${local_dl}/"*.rar "${local_dl}/"*.7z "${local_dl}/"*.tgz )
    shopt -u nullglob

    if [[ ${#archives[@]} -eq 0 ]]; then
        echo "  ${PART}/${N}: no archives to extract"
        continue
    fi

    echo "  Extracting ${PART}/${N} (${#archives[@]} archives)..."
    for archive in "${archives[@]}"; do
        archive_name="$(basename "$archive")"
        sub_dir="${local_raw}/${archive_name%.*}"
        mkdir -p "${sub_dir}"
        echo "    Extracting: ${archive_name} -> ${sub_dir}"
        win_archive="$(cygpath -w "$archive")"
        win_sub_dir="$(cygpath -w "${sub_dir}")"
        "${BZ_EXE}" x -o:"${win_sub_dir}" -y "${win_archive}" || echo "    WARN: failed ${archive_name}"
    done

    max_count=$(find "${local_raw}" -name "*.max" 2>/dev/null | wc -l || echo 0)
    max_count=$(echo "$max_count" | tr -d '[:space:]')
    if [[ "$max_count" -eq 0 ]]; then
        echo "  WARN: ${PART}/${N} — 0 .max files after extraction"
    else
        echo "  ${PART}/${N}: ${max_count} .max files"
        EXTRACTED+=("${N}")
    fi
done

echo ""
echo "Extraction complete. ${#EXTRACTED[@]} folders ready for processing."
echo "F: free space: $(free_gb) GB"

# ==========================================================================
# Phase 3-5: Sequential per-folder processing
# ==========================================================================
echo ""
echo "========================================"
echo "[Phase 3-5] Sequential processing"
echo "========================================"

DONE_COUNT=0
FAIL_COUNT=0

for N in "${EXTRACTED[@]}"; do
    echo ""
    echo "----------------------------------------"
    echo "Processing ${PART}/${N} ($(( DONE_COUNT + FAIL_COUNT + 1 ))/${#EXTRACTED[@]})"
    echo "----------------------------------------"

    local_raw="${RAW_DATA_DIR}/${PART}/${N}"
    local_obj="${OBJ_DATA_DIR}/${PART}/${N}"
    local_hdf5="${HDF5_DATA_DIR}/${PART}/${N}"
    local_dl="${DOWNLOAD_DIR}/${PART}/${N}"

    # --- Stage 1: Max → OBJ ---
    echo "[${PART}/${N}] Stage 1: Max → OBJ"
    free_now=$(free_gb)
    if [[ "$free_now" -lt "$DISK_MIN_STAGE1" ]]; then
        echo "  SKIP: only ${free_now}GB free (need ${DISK_MIN_STAGE1}GB)"
        FAIL_COUNT=$((FAIL_COUNT + 1))
        continue
    fi

    bash "${PROJECT_ROOT}/scripts/convert_obj.sh" --stage 1 "${local_raw}" "${local_obj}"
    # Kill lingering 3dsmax
    bash "${PROJECT_ROOT}/scripts/pipeline_ctl.sh" kill 2>/dev/null || true

    # --- Stage 2: OBJ → HDF5 ---
    echo "[${PART}/${N}] Stage 2: OBJ → HDF5"
    free_now=$(free_gb)
    if [[ "$free_now" -lt "$DISK_MIN_STAGE2" ]]; then
        echo "  SKIP: only ${free_now}GB free (need ${DISK_MIN_STAGE2}GB)"
        FAIL_COUNT=$((FAIL_COUNT + 1))
        continue
    fi

    bash "${PROJECT_ROOT}/scripts/convert_obj.sh" --stage 2 "${local_obj}" "${local_hdf5}"

    # --- Verify HDF5 output structure ---
    echo "[${PART}/${N}] Verifying HDF5 output..."
    if ! bash "${SCRIPT_DIR}/verify_hdf5.sh" "${PART}" "${N}"; then
        echo "[${PART}/${N}] ERROR: HDF5 verification failed! Skipping upload."
        FAIL_COUNT=$((FAIL_COUNT + 1))
        continue
    fi

    # --- Clean OBJ ---
    echo "[${PART}/${N}] Cleaning OBJ intermediates..."
    rm -rf "${local_obj}"

    # --- Upload HDF5 (with verification) ---
    echo "[${PART}/${N}] Uploading HDF5..."
    if ! bash "${SCRIPT_DIR}/upload_hdf5.sh" "${PART}" "${N}"; then
        echo "[${PART}/${N}] ERROR: Upload verification failed!"
        FAIL_COUNT=$((FAIL_COUNT + 1))
        continue
    fi

    # --- Clean all local data for this folder ---
    echo "[${PART}/${N}] Cleaning local data..."
    bash "${SCRIPT_DIR}/cleanup.sh" "${PART}" "${N}"

    DONE_COUNT=$((DONE_COUNT + 1))
    echo "[${PART}/${N}] DONE"
    echo "F: free space: $(free_gb) GB"
done

# ==========================================================================
# Summary
# ==========================================================================
echo ""
echo "========================================"
echo "Batch complete: ${PART}"
echo "  Done:    ${DONE_COUNT}/${#EXTRACTED[@]}"
echo "  Failed:  ${FAIL_COUNT}/${#EXTRACTED[@]}"
echo "  Skipped: $(( ${#NUMBERS[@]} - ${#TODO[@]} )) (already on OSS)"
echo "  F: free: $(free_gb) GB"
echo "========================================"
