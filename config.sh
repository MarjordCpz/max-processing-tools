#!/usr/bin/env bash
# ============================================================
# config.sh - Centralized configuration for all pipeline scripts
# Edit this file to match your local paths and remote storage.
# ============================================================

# Local paths (use forward slashes — works in both Git Bash and native Windows tools)
DOWNLOAD_DIR="/path/to/your/data/Downloads"
RAW_DATA_DIR="/path/to/your/data/RawData"
USD_DATA_DIR="/path/to/your/data/UsdData"

# OBJ pipeline paths
OBJ_DATA_DIR="/path/to/your/data/ObjData"
HDF5_DATA_DIR="/path/to/your/data/Hdf5Data"

# rclone remote (run `rclone config` to set up)
RCLONE_REMOTE="your-remote"          # rclone remote name for source data
RAW_BUCKET="YourRawBucket"           # bucket containing raw .max archives
USD_BUCKET="YourUsdBucket"           # bucket for USD output
BUCKET_PREFIX="your-dataset"         # prefix path inside the bucket (e.g. dataset/part1)

# Upload targets
UPLOAD_REMOTE="your-upload-remote"               # rclone remote for upload destination
UPLOAD_BUCKET="your-bucket/your-prefix/data"     # bucket + path prefix for uploads
UPLOAD_HDF5_PREFIX="YourDataset_HDF5"            # HDF5 upload path suffix
UPLOAD_USD_PREFIX="YourDataset/scenes_raw"        # USD upload path suffix

# Python (conda env with h5py, numpy, pandas)
PYTHON_CMD="conda run -n hypersim-env python"

# Monitoring (watchdog kills 3dsmax if heartbeat stales beyond timeout)
MONITOR_TIMEOUT=600       # Max heartbeat age in seconds before killing 3dsmax (10 min)
MONITOR_INTERVAL=30       # Seconds between watchdog checks

# Tools
BZ_EXE="bz.exe"
MAXSCRIPT_PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/max2usd.ms"
OBJ_MAXSCRIPT_PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/max2obj.ms"
MAX_EXE="3dsmax"

# Disk guard thresholds (GB) — adjust for your available storage
DISK_MIN_DOWNLOAD=15
DISK_MIN_STAGE1=10
DISK_MIN_STAGE2=5
DISK_CLEANUP_LOG="${DOWNLOAD_DIR%/*}/disk_cleanup.log"
