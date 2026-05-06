# Error Recovery Cheatsheet

> **RULES**: All stages are idempotent — safe to re-run. Always use `pipeline_ctl.sh kill` to kill 3dsmax.

## Recovery Table

| Problem | Detection | Fix |
|---------|-----------|-----|
| 3ds Max crashed | `process_alive=false`, unprocessed files remain | `bash scripts/pipeline_ctl.sh resume --pipeline obj --stage 1 "${LOCAL_RAW}" "${LOCAL_OBJ}"` |
| 3ds Max hung | `is_stuck=true` (heartbeat stale >10 min) | `bash scripts/pipeline_ctl.sh kill` then resume |
| Download failed | rclone error | Re-run rclone copy (idempotent) |
| Upload failed | rclone error or non-zero exit | Re-run upload_hdf5.sh (idempotent) |
| Extraction failed | max_count == 0 | Check archive format, try manual extraction |
| Stage 2 errors | error_count > 0 in report | Check OBJ files, re-run stage 2 |

## Known Issues

- **bz.exe may fail on .zip** — use `unzip` for .zip files if bz.exe fails (extract.sh attempts bz.exe then falls back)
- **3ds Max lingers after Stage 1** — always kill with `bash scripts/pipeline_ctl.sh kill`
- **Stage 1 speed varies** — small scenes ~40s/file, large scenes ~20min/file
- **rclone operations are idempotent** — safe to re-run on any failure
- **Windows paths in Git Bash** — always use `cygpath -w` when passing paths to Windows tools; set `MSYS_NO_PATHCONV=1` for rclone
