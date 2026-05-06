# Disk Space Guard & Auto-Cleanup

> **RULES**: Check data drive free space before EACH phase. Auto-clean completed data first. Skip number if still insufficient.

## Space Check

```bash
source config.sh
# Get the drive letter from DOWNLOAD_DIR (e.g. "D" from "D:/YourData/Downloads")
DATA_DRIVE=$(echo "${DOWNLOAD_DIR}" | cut -c1 | tr '[:upper:]' '[:lower:]')
free_gb=$(df -BG "/${DATA_DRIVE}" 2>/dev/null | tail -1 | awk '{print $4}' | tr -d 'G')
```

## Thresholds (from config.sh)

| Phase | Variable | Default | Why |
|-------|----------|---------|-----|
| Download + Extract | `DISK_MIN_DOWNLOAD` | 15 GB | ~10 GB compressed + extraction |
| Stage 1 (Max→OBJ) | `DISK_MIN_STAGE1` | 10 GB | OBJ output for one number |
| Stage 2 (OBJ→HDF5) | `DISK_MIN_STAGE2` | 5 GB | HDF5 is much smaller than OBJ |

## disk_guard Function

```bash
source config.sh

DATA_DRIVE=$(echo "${DOWNLOAD_DIR}" | cut -c1 | tr '[:upper:]' '[:lower:]')

# $1 = required_gb (e.g. $DISK_MIN_DOWNLOAD)
# $2 = PART (e.g. part1)
# $3 = N (current number being processed)
disk_guard() {
    local required_gb=$1
    local part=$2
    local current_n=$3
    local free_gb

    free_gb=$(df -BG "/${DATA_DRIVE}" 2>/dev/null | tail -1 | awk '{print $4}' | tr -d 'G')

    if [ "$free_gb" -ge "$required_gb" ]; then
        echo "Disk OK: ${free_gb}GB free (need ${required_gb}GB)"
        return 0
    fi

    echo "Disk low: ${free_gb}GB free, need ${required_gb}GB — starting cleanup..."
    disk_cleanup "$part" "$current_n"

    free_gb=$(df -BG "/${DATA_DRIVE}" 2>/dev/null | tail -1 | awk '{print $4}' | tr -d 'G')
    if [ "$free_gb" -ge "$required_gb" ]; then
        echo "Disk OK after cleanup: ${free_gb}GB free"
        return 0
    fi

    local ts=$(date '+%Y-%m-%d %H:%M:%S')
    echo "[${ts}] DISK_FULL: ${part}/${current_n} — need ${required_gb}GB, only ${free_gb}GB free after cleanup — SKIPPED" \
        >> "${DISK_CLEANUP_LOG}"
    echo "DISK_FULL: cannot free enough space. Skipping ${part}/${current_n}."
    return 1
}
```

## disk_cleanup Function

Scans completed numbers and deletes their local data (only if already uploaded to OSS):

```bash
disk_cleanup() {
    local part=$1
    local current_n=$2

    for dir in "${DOWNLOAD_DIR}/${part}/"/*/; do
        [ -d "$dir" ] || continue
        local n=$(basename "$dir")
        [ "$n" = "$current_n" ] && continue

        local remote_count
        remote_count=$(rclone ls "${UPLOAD_REMOTE}:${UPLOAD_BUCKET}/${UPLOAD_HDF5_PREFIX}/${part}/${n}/" 2>/dev/null | wc -l)

        if [ "$remote_count" -gt 0 ]; then
            local before_gb=$(df -BG "/${DATA_DRIVE}" 2>/dev/null | tail -1 | awk '{print $4}' | tr -d 'G')
            rm -rf "${DOWNLOAD_DIR}/${part}/${n}"
            rm -rf "${RAW_DATA_DIR}/${part}/${n}"
            rm -rf "${OBJ_DATA_DIR}/${part}/${n}"
            rm -rf "${HDF5_DATA_DIR}/${part}/${n}"
            local after_gb=$(df -BG "/${DATA_DRIVE}" 2>/dev/null | tail -1 | awk '{print $4}' | tr -d 'G')
            local freed=$((after_gb - before_gb))
            local ts=$(date '+%Y-%m-%d %H:%M:%S')
            echo "[${ts}] CLEANUP: ${part}/${n} — freed ~${freed}GB" >> "${DISK_CLEANUP_LOG}"
        fi
    done
}
```

## Log Format

All actions go to `${DISK_CLEANUP_LOG}`:

```
[2026-03-18 14:30:00] CLEANUP: part1/5 — freed ~3GB
[2026-03-18 14:30:05] DISK_FULL: part1/101 — need 15GB, only 8GB free after cleanup — SKIPPED
```

If `disk_guard` returns non-zero, skip the folder and continue to next.
