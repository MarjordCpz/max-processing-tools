---
name: data-pipeline
description: Orchestrate the full 3ds Max data conversion pipeline - download, convert (Max→OBJ→HDF5), monitor, and upload. Trigger when user mentions data conversion, batch processing max files, download-convert-upload, pipeline, HDF5 conversion, or specific part/number ranges.
---

## GOLDEN RULES

> 1. **Stage 2**: ALWAYS `bash scripts/convert_obj.sh --stage 2`. NEVER call python directly.
> 2. **Verify before upload**: ALWAYS run `verify_hdf5.sh` before `upload_hdf5.sh`.
> 3. **Kill 3dsmax**: ALWAYS `bash scripts/pipeline_ctl.sh kill` after Stage 1 completes.
> 4. **Act autonomously**: Run ALL phases without pausing for confirmation. Only stop on errors.
> 5. **source config.sh**: ALWAYS run before using any path variables or scripts.
> 6. **rclone flags**: ALWAYS use `--checkers 16 --transfers 16`.

## Session Resume

If resuming mid-session, figure out where you left off:

1. `source config.sh`
2. Check what local directories exist for the target folder:
   - Nothing local → resume at Phase 0 (OSS check + download)
   - Only `${DOWNLOAD_DIR}/${PART}/${N}/` → resume at Phase 2 (extract)
   - `${RAW_DATA_DIR}/${PART}/${N}/` exists → resume at Phase 3 (stage 1)
   - `${OBJ_DATA_DIR}/${PART}/${N}/` exists → resume at Phase 4 (stage 2)
   - `${HDF5_DATA_DIR}/${PART}/${N}/` exists → resume at Phase 5 (upload)
3. Route to the correct reference file below

## Phase Routing Table

| Phase | What | Reference File |
|-------|------|----------------|
| 0-2 | OSS check + Download + Extract | `references/phase-download-extract.md` |
| 3 | Stage 1: Max → OBJ (fragile) | `references/phase-stage1-conversion.md` |
| 4-6 | Stage 2 + Verify + Upload + Clean | `references/phase-stage2-upload.md` |
| batch | Multiple folders | `references/phase-batch-processing.md` |
| — | Disk guard | `references/disk-guard.md` |
| — | Error recovery | `references/error-recovery.md` |

All reference paths are relative to `.claude/skills/data-pipeline/`.

## Parse User Request

Extract from user message:
- **PART**: partition name (e.g. `part1` or `part2`)
- **N**: number like `11`, range `101-110`, or list `101,103`
- **Skip**: which phases to skip (e.g. "just stage 2", "upload only")

## Pipeline Facts

- All stages are idempotent (per-file skip logic) — safe to re-run
- Stage 1 is fragile — always monitor. Stage 2 is stable.
- Replace PART and N with actual values in all commands and cron prompts
- Each number uses 1-10 GB. Process one at a time unless batching.
