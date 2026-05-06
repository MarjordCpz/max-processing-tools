#!/usr/bin/env bash
# ==========================================================================
# monitor.sh - 3ds Max process watchdog
#
# Polls a heartbeat file written by MaxScript. If the heartbeat goes stale
# (no update for STALE_THRESHOLD seconds), kills 3dsmax.exe and logs it.
#
# Usage:
#   bash scripts/monitor.sh <heartbeat_file> [--timeout 600] [--interval 30]
#
# The heartbeat file format (written by MaxScript):
#   timestamp_ms|file_path|status
#
# Environment variables (optional, overridden by CLI flags):
#   MONITOR_TIMEOUT   - Stale threshold in seconds (default: 600)
#   MONITOR_INTERVAL  - Check interval in seconds (default: 30)
# ==========================================================================
set -uo pipefail

HEARTBEAT_FILE="${1:-.heartbeat}"
shift || true

# Parse optional flags
STALE_THRESHOLD="${MONITOR_TIMEOUT:-600}"
CHECK_INTERVAL="${MONITOR_INTERVAL:-30}"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --timeout)  STALE_THRESHOLD="$2"; shift 2 ;;
        --interval) CHECK_INTERVAL="$2"; shift 2 ;;
        *)          echo "[MONITOR] Unknown option: $1" >&2; shift ;;
    esac
done

KILL_LOG="$(dirname "$HEARTBEAT_FILE")/.kill_log"

echo "[MONITOR] Started. Watching: ${HEARTBEAT_FILE}"
echo "[MONITOR] Stale threshold: ${STALE_THRESHOLD}s, check interval: ${CHECK_INTERVAL}s"

while true; do
    # 1. Check if 3dsmax is running
    if ! tasklist //FI "IMAGENAME eq 3dsmax.exe" 2>/dev/null | grep -qi "3dsmax"; then
        echo "[MONITOR] 3dsmax not running. Exiting monitor."
        break
    fi

    # 2. Read heartbeat file
    if [[ -f "$HEARTBEAT_FILE" ]]; then
        IFS='|' read -r hb_timestamp hb_file hb_status < "$HEARTBEAT_FILE" || true

        # Guard against empty or malformed heartbeat file
        if [[ -z "$hb_timestamp" || ! "$hb_timestamp" =~ ^[0-9]+$ ]]; then
            echo "[MONITOR] Malformed heartbeat file. Waiting..."
            sleep "$CHECK_INTERVAL"
            continue
        fi

        # Current time in milliseconds (date +%s gives seconds; %N may not work on MSYS2)
        now_ms=$(( $(date +%s) * 1000 ))
        age_sec=$(( (now_ms - hb_timestamp) / 1000 ))

        echo "[MONITOR] File: $(basename "$hb_file") | Status: $hb_status | Age: ${age_sec}s"

        # 3. Detect stall
        if (( age_sec > STALE_THRESHOLD )); then
            echo "[MONITOR] STALE! No heartbeat for ${age_sec}s (threshold: ${STALE_THRESHOLD}s)"
            echo "[MONITOR] Killing 3dsmax..."
            taskkill //F //IM 3dsmax.exe 2>/dev/null || true
            echo "$(date -Iseconds)|${hb_file}|killed_timeout" >> "${KILL_LOG}"
            echo "[MONITOR] Killed. Stuck on: $hb_file"
            break
        fi
    else
        echo "[MONITOR] No heartbeat file yet. Waiting..."
    fi

    sleep "$CHECK_INTERVAL"
done

echo "[MONITOR] Exited."
