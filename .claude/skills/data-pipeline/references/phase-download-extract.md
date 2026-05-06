# Phase 0-2: OSS Check, Download & Extract

> **RULES**: `source config.sh` first. Act autonomously — do not pause between steps.

## Step 0: Check OSS (skip already-completed folders)

Before processing any folder, check if HDF5 already exists on OSS.

```bash
source config.sh
bash .claude/skills/data-pipeline/scripts/check_oss_status.sh ${PART} ${N}
```

**Done**: Output shows `part/N <scene_count>` for folders with data.
- If scene_count > 0 → folder already processed, **skip remaining steps**.
- If scene_count == 0 → proceed to Step 1.

## Step 1: Download

**Skip if**: `${DOWNLOAD_DIR}/${PART}/${N}/` already has files.

```bash
source config.sh
mkdir -p "${DOWNLOAD_DIR}/${PART}/${N}"
MSYS_NO_PATHCONV=1 rclone copy "${RCLONE_REMOTE}:${RAW_BUCKET}/${BUCKET_PREFIX}/${PART}/${N}" \
    "${DOWNLOAD_DIR}/${PART}/${N}" \
    --checkers 16 --transfers 16 --progress
```

> ⚠️ **MSYS_NO_PATHCONV=1** is REQUIRED. Git Bash path conversion will silently redirect rclone output to `C:/Program Files/Git/` otherwise.

**Done**: rclone exits 0 and files exist in Downloads dir.

## Step 2: Extract

**Skip if**: `${RAW_DATA_DIR}/${PART}/${N}/` already has .max files.

```bash
bash .claude/skills/data-pipeline/scripts/extract.sh ${PART} ${N}
```

Handles zip/rar/7z formats, skips if already extracted, reports .max file count.

**Done**: .max file count > 0.
**STOP if count == 0** — something is wrong with the archives.
