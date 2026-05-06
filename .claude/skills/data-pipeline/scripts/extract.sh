#!/usr/bin/env bash
# ==========================================================================
# extract.sh - Extract archives (zip/rar/7z) to RawData
#
# Usage:
#   bash .claude/skills/data-pipeline/scripts/extract.sh <part> <N>
#   bash .claude/skills/data-pipeline/scripts/extract.sh part1 61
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

LOCAL_DL="${DOWNLOAD_DIR}/${PART}/${N}"
LOCAL_RAW="${RAW_DATA_DIR}/${PART}/${N}"

# Skip if already extracted
max_count=$(find "${LOCAL_RAW}" -iname "*.max" 2>/dev/null | wc -l)
max_count=$(echo "$max_count" | tr -d '[:space:]')
if [[ "$max_count" -gt 0 ]]; then
    echo "[extract] ${PART}/${N}: already extracted (${max_count} .max files)"
    exit 0
fi

mkdir -p "${LOCAL_RAW}"

count=0
for f in "${LOCAL_DL}/"*.zip "${LOCAL_DL}/"*.rar "${LOCAL_DL}/"*.7z; do
    [ -f "$f" ] || continue

    # Each archive extracts into its own subdirectory (named after the archive, minus extension)
    archive_name="$(basename "$f")"
    sub_dir="${LOCAL_RAW}/${archive_name%.*}"
    mkdir -p "${sub_dir}"

    echo "[extract] Extracting: ${archive_name} -> ${sub_dir}"
    win_archive="$(cygpath -w "$f")"
    win_sub_dir="$(cygpath -w "${sub_dir}")"
    MSYS_NO_PATHCONV=1 "${BZ_EXE}" x -o:"${win_sub_dir}" -y "${win_archive}" || echo "  WARN: failed ${archive_name}"
    count=$((count + 1))
done

max_count=$(find "${LOCAL_RAW}" -iname "*.max" 2>/dev/null | wc -l)
max_count=$(echo "$max_count" | tr -d '[:space:]')
echo "[extract] Extracted ${count} archives → ${max_count} .max files"

if [[ "$max_count" -eq 0 ]]; then
    echo "[extract] ERROR: 0 .max files after extraction!"
    exit 1
fi
