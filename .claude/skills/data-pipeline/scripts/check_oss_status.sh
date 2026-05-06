#!/usr/bin/env bash
# Check remote OSS for already-uploaded HDF5 scene folders.
# Usage:
#   bash .claude/skills/data-pipeline/scripts/check_oss_status.sh <part> <N>         # single folder
#   bash .claude/skills/data-pipeline/scripts/check_oss_status.sh <part> <N1,N2,N3>  # comma-separated list
#   bash .claude/skills/data-pipeline/scripts/check_oss_status.sh <part> <N1-N2>     # range
#
# Output per folder: part/N <scene_count>
# Exit 0 if any folder has scenes, 1 if none found.

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# Navigate up from .claude/skills/data-pipeline/scripts/ to project root
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../../../.." && pwd)"
source "${PROJECT_ROOT}/config.sh"

OSS_HDF5_BASE="${UPLOAD_REMOTE}:${UPLOAD_BUCKET}/${UPLOAD_HDF5_PREFIX}"

check_folder() {
    local part=$1 n=$2
    # Scene subfolders live at: {part}/{N}/{N}/0001, 0002, ...
    local count
    count=$(rclone lsd "${OSS_HDF5_BASE}/${part}/${n}/${n}/" 2>/dev/null | wc -l)
    count=$(echo "$count" | tr -d ' ')
    if [ "$count" -gt 0 ]; then
        echo "${part}/${n} ${count}"
    fi
}

expand_numbers() {
    local spec=$1
    if [[ "$spec" == *-* ]]; then
        local start=${spec%-*} end=${spec#*-}
        seq "$start" "$end"
    elif [[ "$spec" == *,* ]]; then
        echo "$spec" | tr ',' '\n'
    else
        echo "$spec"
    fi
}

if [ $# -lt 2 ]; then
    echo "Usage: bash $0 {part} {N|N-M|N,M,...}"
    exit 2
fi

part=$1
found=0
numbers=$(expand_numbers "$2")
for n in $numbers; do
    check_folder "$part" "$n" && found=1
done

exit $((1 - found))
