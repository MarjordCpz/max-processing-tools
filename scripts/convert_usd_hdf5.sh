#!/usr/bin/env bash
# convert_usd_hdf5.sh - Wrapper for USD → HDF5 conversion
# Usage: bash scripts/convert_usd_hdf5.sh <usd_dir> <hdf5_dir>
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$(dirname "$SCRIPT_DIR")/config.sh"

if [[ $# -lt 2 ]]; then
    echo "Usage: $0 <usd_batch_dir> <hdf5_output_dir>"
    exit 1
fi

$PYTHON_CMD "$SCRIPT_DIR/usd_to_hdf5.py" \
    --batch_dir "$1" \
    --hdf5_dir "$2" \
    --coord_transform auto \
    --vertex-dtype float32
