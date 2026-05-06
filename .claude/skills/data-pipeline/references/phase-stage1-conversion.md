# Phase 3: Stage 1 — Max → OBJ

> **RULES**: Kill 3dsmax after completion (`bash scripts/pipeline_ctl.sh kill`). Always monitor with CronCreate. This stage is fragile.

## Step 1: Count expected files

```bash
source config.sh
ls "${RAW_DATA_DIR}/${PART}/${N}/"*.max 2>/dev/null | wc -l
```

**Save this number as EXPECTED_TOTAL** — you need it to detect completion.

**Done**: You have a number > 0. If 0, go back to Phase 2.

## Step 2: Launch Stage 1 (background)

```bash
source config.sh
LOCAL_RAW="${RAW_DATA_DIR}/${PART}/${N}"
LOCAL_OBJ="${OBJ_DATA_DIR}/${PART}/${N}"
mkdir -p "${LOCAL_OBJ}"
bash scripts/convert_obj.sh --stage 1 "${LOCAL_RAW}" "${LOCAL_OBJ}" &
echo "Stage 1 launched. PID: $!"
```

Run with `run_in_background: true`. Do NOT wait for it.

**Done**: Command launched, PID printed.

## Step 3: Set up monitoring cron

Wait ~5 minutes before first check (3ds Max takes 1-3 min to start).

Create a CronCreate job:
- **cron**: `*/3 * * * *`
- **prompt**: (copy EXACTLY, replacing PART and N with hardcoded values)

```
source config.sh

Run this exact command and parse the JSON output:
bash scripts/pipeline_ctl.sh status \
  --heartbeat "${OBJ_DATA_DIR}/${PART}/${N}/.heartbeat" \
  --report "${OBJ_DATA_DIR}/${PART}/${N}/stage1_report.csv"

Decision tree based on JSON output:
1. If "heartbeat_file" is empty or file doesn't exist yet:
   - Run: tasklist | grep -i 3dsmax
   - If 3dsmax.exe is in the list → normal startup, do nothing
   - If NOT in list → crashed before heartbeat, need to resume (go to action R)

2. If "is_stuck": true → 3ds Max is hung
   - Run: bash scripts/pipeline_ctl.sh kill
   - Then go to action R

3. If "process_alive": false AND "total_processed" < EXPECTED_TOTAL:
   - 3ds Max crashed mid-way, go to action R

4. If "process_alive": false AND "total_processed" >= EXPECTED_TOTAL:
   - Stage 1 is DONE → go to Step 4

5. If "process_alive": true AND "is_stuck": false:
   - Still running normally, do nothing
   - Report brief status: "Stage 1: X/EXPECTED_TOTAL processed, currently on: [current_file]"

Action R (Resume):
bash scripts/pipeline_ctl.sh resume --pipeline obj --stage 1 \
  "${RAW_DATA_DIR}/${PART}/${N}" "${OBJ_DATA_DIR}/${PART}/${N}"
Run as background command. Per-file skip logic skips already-converted files.
```

**Done**: CronCreate returns job ID.

## Step 4: When complete (detected by cron or manually)

Do ALL of these in order:

1. CronDelete the monitoring job
2. Kill 3dsmax:
```bash
bash scripts/pipeline_ctl.sh kill
```
3. Get final report:
```bash
source config.sh
bash scripts/pipeline_ctl.sh report --report "${OBJ_DATA_DIR}/${PART}/${N}/stage1_report.csv"
```
4. Report results, then **immediately proceed to Phase 4** — do NOT pause.

**Done**: 3dsmax killed, report shows total_processed >= EXPECTED_TOTAL.

## Heartbeat Decision Tree Summary

| Condition | Action |
|-----------|--------|
| No heartbeat + 3dsmax running | Normal startup, wait |
| No heartbeat + no 3dsmax | Crashed before start → Resume |
| `is_stuck: true` | Hung → Kill + Resume |
| `process_alive: false` + incomplete | Crashed mid-way → Resume |
| `process_alive: false` + complete | Done → CronDelete + Kill + Phase 4 |
| `process_alive: true` + not stuck | Running normally, report status |
