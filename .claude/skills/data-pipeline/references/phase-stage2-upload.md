# Phase 4-6: Stage 2, Verify, Upload & Clean

> **RULES**: ALWAYS `bash scripts/convert_obj.sh --stage 2`. NEVER call python directly. ALWAYS verify before upload.

## Step 1: Stage 2 — OBJ → HDF5

This stage is **stable and fast**. Run synchronously (NOT in background).

```bash
source config.sh
mkdir -p "${HDF5_DATA_DIR}/${PART}/${N}"
bash scripts/convert_obj.sh --stage 2 "${OBJ_DATA_DIR}/${PART}/${N}" "${HDF5_DATA_DIR}/${PART}/${N}"
```

**Done**: Script exits 0 and HDF5 dirs exist in `${HDF5_DATA_DIR}/${PART}/${N}/`.

## Step 2: Verify HDF5 — MANDATORY

```bash
bash .claude/skills/data-pipeline/scripts/verify_hdf5.sh ${PART} ${N}
```

Checks: output exists, no nested directory bug, HDF5 files present, reports success/error counts.

**Done**: Verification passes (exit 0).
**If FAILS → STOP. Do NOT continue to upload. Fix the issue first.**

## Step 3: Clean OBJ intermediates

Only if Step 2 passed.

```bash
source config.sh
rm -rf "${OBJ_DATA_DIR}/${PART}/${N}"
```

**Done**: `${OBJ_DATA_DIR}/${PART}/${N}` removed.

## Step 4: Upload HDF5 — with auto-verification

```bash
bash .claude/skills/data-pipeline/scripts/upload_hdf5.sh ${PART} ${N}
```

The script: pre-checks with verify_hdf5.sh, uploads with `--checkers 16 --transfers 16`, verifies file count (local vs OSS), retries once on mismatch, checks for nested dirs on OSS.

**Done**: Script exits 0.
**If non-zero → STOP. Do NOT proceed to cleanup.**

## Step 5: Cleanup local data

Only after upload verified (Step 4 exit 0).

```bash
bash .claude/skills/data-pipeline/scripts/cleanup.sh ${PART} ${N}
```

Removes Downloads, RawData, ObjData, and Hdf5Data for the folder.

**Done**: All 4 local dirs removed for `${PART}/${N}`.

## Step 6: Report

Output summary:

```
Pipeline Complete: ${PART}/${N}
================================
Stage 1: OK=XX, Fail=X
Stage 2: OK=XX, Fail=X
Verified: YES | Uploaded: YES | Cleaned: YES
```

**Done**: Summary printed.
