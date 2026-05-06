# Batch Processing — Multiple Folders

> **RULES**: Disk guard before each phase. Act autonomously.

## Which Mode to Use

| Condition | Mode |
|-----------|------|
| Plenty of free disk space | Mode 1 (batch download) |
| Tight on disk or one-off | Mode 2 (single folder) |

## Mode 1: Batch Download (preferred)

Downloads multiple folders upfront, then processes each sequentially. Saves rclone overhead.

**Batch size**: 5 folders recommended.

### Flow

```
Step 1: OSS check all folders in batch → remove already-done from list
Step 2: Download ALL remaining folders
        bash .claude/skills/data-pipeline/scripts/batch_download.sh ${PART} ${N1},${N2},${N3},${N4},${N5}
Step 3: Extract ALL downloaded folders

For each folder in batch:
    disk_guard $DISK_MIN_STAGE1 → Phase 3 (Stage 1 + monitor + kill)
    disk_guard $DISK_MIN_STAGE2 → Phase 4-6 (Stage 2 + verify + upload + clean)

Report batch summary
```

**Why batch**: rclone has per-invocation overhead. Downloading multiple folders at once is faster. Processing remains sequential because Stage 1 (3ds Max) can only run one instance.

## Mode 2: Single Folder (fallback)

Process one number at a time through all phases. Use when disk is tight.

### Flow

```
For each N:
    Step 0: OSS check → if done, skip
    disk_guard $DISK_MIN_DOWNLOAD → Phase 0-2 (download + extract)
    disk_guard $DISK_MIN_STAGE1  → Phase 3 (Stage 1 + monitor + kill)
    disk_guard $DISK_MIN_STAGE2  → Phase 4-6 (Stage 2 + verify + upload + clean)
    Report progress
```

## Disk Guard Integration

Before each phase, check available disk space (see `references/disk-guard.md`):

```bash
source config.sh
free_gb=$(df -BG "${HDF5_DATA_DIR%%:*}" 2>/dev/null | tail -1 | awk '{print $4}' | tr -d 'G')
```

If insufficient space after auto-cleanup → skip that folder, continue to next.
