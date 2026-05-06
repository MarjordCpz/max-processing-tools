#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../config.sh"

# --- Input ---
read -rp "Enter the start number: " start
read -rp "Enter the end number: " end

if ! [[ "$start" =~ ^[0-9]+$ ]] || ! [[ "$end" =~ ^[0-9]+$ ]]; then
    echo "Error: start and end must be integers." >&2
    exit 1
fi

# --- Upload ---
for (( i=start; i<=end; i++ )); do
    echo "Uploading ${i}_usd ..."
    rclone copy "${USD_DATA_DIR}/${i}_usd" "${RCLONE_REMOTE}:${USD_BUCKET}/${BUCKET_PREFIX}/${i}_usd" --checkers 16 --transfers 16
    echo "Done uploading ${i}_usd."
done

echo "All files uploaded successfully!"
