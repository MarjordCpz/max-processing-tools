#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../config.sh"

# --- Parse flags ---
clean_usd=true
clean_raw=true

for arg in "$@"; do
    case "$arg" in
        --usd-only) clean_raw=false ;;
        --raw-only) clean_usd=false ;;
        *)
            echo "Usage: clean.sh [--usd-only | --raw-only]" >&2
            exit 1
            ;;
    esac
done

# --- Input ---
read -rp "Enter the start number: " start
read -rp "Enter the end number: " end

if ! [[ "$start" =~ ^[0-9]+$ ]] || ! [[ "$end" =~ ^[0-9]+$ ]]; then
    echo "Error: start and end must be integers." >&2
    exit 1
fi

# --- Show what will be deleted ---
echo ""
echo "The following LOCAL directories will be deleted:"
for (( i=start; i<=end; i++ )); do
    if $clean_usd; then
        echo "  ${USD_DATA_DIR}/${i}_usd"
    fi
    if $clean_raw; then
        echo "  ${RAW_DATA_DIR}/${i}"
        echo "  ${DOWNLOAD_DIR}/${i}"
    fi
done

echo ""
read -rp "Are you sure? (Y/N): " confirm
if ! [[ "$confirm" =~ ^[Yy]$ ]]; then
    echo "Aborted."
    exit 0
fi

# --- Clean ---
for (( i=start; i<=end; i++ )); do
    if $clean_usd; then
        dir="${USD_DATA_DIR}/${i}_usd"
        if [[ -d "$dir" ]]; then
            echo "Cleaning USD output ${i}_usd..."
            rclone purge "$dir" --checkers 16 --transfers 16
        fi
    fi

    if $clean_raw; then
        dir="${RAW_DATA_DIR}/${i}"
        if [[ -d "$dir" ]]; then
            echo "Cleaning raw data ${i}..."
            rclone purge "$dir" --checkers 16 --transfers 16
        fi

        dir="${DOWNLOAD_DIR}/${i}"
        if [[ -d "$dir" ]]; then
            echo "Cleaning downloads ${i}..."
            rclone purge "$dir" --checkers 16 --transfers 16
        fi
    fi
done

echo "Clean complete!"
