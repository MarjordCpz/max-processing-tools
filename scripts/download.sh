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

read -rp "Delete compressed files after extraction? (Y/N): " delete_files

# --- Download + Extract ---
for (( i=start; i<=end; i++ )); do
    echo "================================================================"
    echo "Downloading ${BUCKET_PREFIX}/${i} ..."
    rclone copy "${RCLONE_REMOTE}:${RAW_BUCKET}/${BUCKET_PREFIX}/${i}" "${DOWNLOAD_DIR}/${i}" --checkers 16 --transfers 16
    echo "Done downloading ${i}."

    input_folder="${DOWNLOAD_DIR}/${i}/"
    output_folder="${RAW_DATA_DIR}/${i}"
    mkdir -p "${output_folder}"

    echo "Extracting files in folder ${i}..."
    shopt -s nullglob
    archives=( "${input_folder}"*.zip "${input_folder}"*.rar "${input_folder}"*.7z "${input_folder}"*.tgz )
    shopt -u nullglob

    for archive in "${archives[@]}"; do
        archive_name="$(basename "${archive%.*}")"
        echo "Extracting ${archive} to ${output_folder}/${archive_name}"
        MSYS_NO_PATHCONV=1 "${BZ_EXE}" x -o:"${output_folder}/${archive_name}" "${archive}"

        if [[ "${delete_files}" =~ ^[Yy]$ ]]; then
            rm -f "${archive}"
            echo "Deleted ${archive}"
        fi
    done

    echo "Done extracting files in folder ${i}."
    echo "================================================================"
done

echo "All files downloaded and extracted successfully!"
