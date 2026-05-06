#!/usr/bin/env bash
# ==========================================================================
# upload_hdf5.sh - Upload HDF5 to OSS and verify
#
# Uploads local HDF5 data to Aliyun OSS, then verifies file counts match
# and no nested directories exist.
#
# Usage:
#   bash .claude/skills/data-pipeline/scripts/upload_hdf5.sh <part> <N>
#   bash .claude/skills/data-pipeline/scripts/upload_hdf5.sh part1 61
#
# Exit codes:
#   0 = Upload + verification OK
#   1 = Verification failed (count mismatch or nested dir)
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
OSS_TARGET="${UPLOAD_REMOTE}:${UPLOAD_BUCKET}/${UPLOAD_HDF5_PREFIX}/${PART}/${N}/"

echo "[upload] Source: ${LOCAL_HDF5}"
echo "[upload] Target: ${OSS_TARGET}"

# Pre-upload: run verify_hdf5.sh
bash "${SCRIPT_DIR}/verify_hdf5.sh" "${PART}" "${N}"
if [[ $? -ne 0 ]]; then
    echo "[upload] ERROR: Pre-upload verification failed. Aborting upload."
    exit 1
fi

# Upload
echo "[upload] Uploading..."
rclone copy "${LOCAL_HDF5}" "${OSS_TARGET}" --checkers 16 --transfers 16 --progress

# Post-upload verification
echo "[upload] Verifying upload..."
local_count=$(find "${LOCAL_HDF5}" -type f | wc -l)
local_count=$(echo "$local_count" | tr -d '[:space:]')
oss_count=$(rclone ls "${OSS_TARGET}" 2>/dev/null | wc -l)
oss_count=$(echo "$oss_count" | tr -d '[:space:]')

echo "[upload] Local files: ${local_count}, OSS files: ${oss_count}"

if [[ "$local_count" -ne "$oss_count" ]]; then
    echo "[upload] WARN: Count mismatch! Retrying upload..."
    rclone copy "${LOCAL_HDF5}" "${OSS_TARGET}" --checkers 16 --transfers 16
    oss_count=$(rclone ls "${OSS_TARGET}" 2>/dev/null | wc -l)
    oss_count=$(echo "$oss_count" | tr -d '[:space:]')
    echo "[upload] After retry — Local: ${local_count}, OSS: ${oss_count}"
    if [[ "$local_count" -ne "$oss_count" ]]; then
        echo "[upload] ERROR: Still mismatched after retry!"
        exit 1
    fi
fi

# Check no nested N/ directory on OSS
nested=$(rclone lsd "${OSS_TARGET}" 2>/dev/null | awk '{print $NF}' | grep -x "${N}" || true)
if [[ -n "$nested" ]]; then
    echo "[upload] ERROR: Nested directory '${N}' found on OSS!"
    echo "[upload] Fix: rclone copy ${OSS_TARGET}${N}/ ${OSS_TARGET} && rclone purge ${OSS_TARGET}${N}/"
    exit 1
fi

echo "[upload] OK: ${oss_count} files uploaded and verified"
