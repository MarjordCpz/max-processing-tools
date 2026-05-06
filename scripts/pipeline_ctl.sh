#!/usr/bin/env bash
# ==========================================================================
# pipeline_ctl.sh - Agent-friendly pipeline control interface
#
# Provides structured JSON output for AI agents (Codex, Claude Code, etc.)
# to monitor and control the 3ds Max conversion pipeline.
#
# Usage:
#   bash scripts/pipeline_ctl.sh status  [--heartbeat <path>] [--report <path>]
#   bash scripts/pipeline_ctl.sh kill
#   bash scripts/pipeline_ctl.sh resume  [--pipeline obj|usd] [--stage 1|2] [extra args...]
#   bash scripts/pipeline_ctl.sh report  [--report <path>]
#
# All output is JSON (one object per command).
# ==========================================================================
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/../config.sh"

ACTION="${1:-status}"
shift || true

# --- Option defaults ---
HEARTBEAT_FILE=""
REPORT_FILE=""
STAGE="1"
PIPELINE="obj"   # "obj" (convert_obj.sh) or "usd" (convert.sh)

# --- Parse options ---
while [[ $# -gt 0 ]]; do
    case "$1" in
        --heartbeat) HEARTBEAT_FILE="$2"; shift 2 ;;
        --report)    REPORT_FILE="$2"; shift 2 ;;
        --stage)     STAGE="$2"; shift 2 ;;
        --pipeline)  PIPELINE="$2"; shift 2 ;;
        --json)      shift ;; # JSON is always the output; flag accepted for clarity
        *)           break ;;
    esac
done

# --- Auto-detect heartbeat file ---
if [[ -z "$HEARTBEAT_FILE" ]]; then
    for candidate in \
        "${OBJ_DATA_DIR}/.heartbeat" \
        "${USD_DATA_DIR}/.heartbeat" \
        ".heartbeat"; do
        if [[ -f "$candidate" ]]; then
            HEARTBEAT_FILE="$candidate"
            break
        fi
    done
fi

# --- Auto-detect report file ---
if [[ -z "$REPORT_FILE" ]]; then
    for candidate in \
        "${OBJ_DATA_DIR}/stage1_report.csv" \
        "${USD_DATA_DIR}/stage1_report.csv" \
        "stage1_report.csv"; do
        if [[ -f "$candidate" ]]; then
            REPORT_FILE="$candidate"
            break
        fi
    done
fi

# --- Helper: escape string for JSON value ---
json_escape() {
    local s="$1"
    s="${s//\\/\\\\}"
    s="${s//\"/\\\"}"
    s="${s//$'\n'/\\n}"
    s="${s//$'\r'/}"
    printf '%s' "$s"
}

# ==========================================================================
# Commands
# ==========================================================================
case "$ACTION" in

    # ------------------------------------------------------------------
    # status - Current pipeline state
    # ------------------------------------------------------------------
    status)
        # Check if 3dsmax is running
        process_alive=false
        if tasklist //FI "IMAGENAME eq 3dsmax.exe" 2>/dev/null | grep -qi "3dsmax"; then
            process_alive=true
        fi

        # Read heartbeat
        current_file=""
        heartbeat_age_sec=0
        heartbeat_status=""
        is_stuck=false

        if [[ -n "$HEARTBEAT_FILE" && -f "$HEARTBEAT_FILE" ]]; then
            IFS='|' read -r hb_ts hb_file hb_status < "$HEARTBEAT_FILE"
            hb_ts="${hb_ts%%[^0-9]*}"  # strip trailing 'L' or other non-digits
            current_file="$(json_escape "$hb_file")"
            heartbeat_status="$hb_status"
            now_ms=$(( $(date +%s) * 1000 ))
            heartbeat_age_sec=$(( (now_ms - hb_ts) / 1000 ))
            threshold="${MONITOR_TIMEOUT:-600}"
            if (( heartbeat_age_sec > threshold )); then
                is_stuck=true
            fi
        fi

        # Count from report CSV
        total=0; success=0; failed=0; skipped=0
        if [[ -n "$REPORT_FILE" && -f "$REPORT_FILE" ]]; then
            total=$(tail -n +2 "$REPORT_FILE" | wc -l | tr -d ' ')
            success=$(tail -n +2 "$REPORT_FILE" | grep -c ",success," || true)
            failed=$(tail -n +2 "$REPORT_FILE" | grep -c ",error," || true)
            skipped=$(tail -n +2 "$REPORT_FILE" | grep -c ",skip" || true)
        fi

        cat <<EOF
{
  "process_alive": $process_alive,
  "current_file": "$current_file",
  "heartbeat_status": "$heartbeat_status",
  "heartbeat_age_sec": $heartbeat_age_sec,
  "is_stuck": $is_stuck,
  "total_processed": $total,
  "success": $success,
  "failed": $failed,
  "skipped": $skipped,
  "heartbeat_file": "$(json_escape "${HEARTBEAT_FILE:-}")",
  "report_file": "$(json_escape "${REPORT_FILE:-}")"
}
EOF
        ;;

    # ------------------------------------------------------------------
    # kill - Force-kill stuck 3dsmax process
    # ------------------------------------------------------------------
    kill)
        if taskkill //F //IM 3dsmax.exe 2>/dev/null; then
            echo '{"action": "kill", "result": "killed"}'
        else
            echo '{"action": "kill", "result": "not_running"}'
        fi
        ;;

    # ------------------------------------------------------------------
    # resume - Restart pipeline from where it left off
    # ------------------------------------------------------------------
    resume)
        echo '{"action": "resume", "pipeline": "'"$PIPELINE"'", "stage": "'"$STAGE"'"}'
        # Per-file skip logic in MaxScript ensures already-done files are skipped
        if [[ "$PIPELINE" == "usd" ]]; then
            bash "${SCRIPT_DIR}/convert.sh" "$@"
        else
            bash "${SCRIPT_DIR}/convert_obj.sh" --stage "$STAGE" "$@"
        fi
        ;;

    # ------------------------------------------------------------------
    # report - Summarize the stage1_report.csv
    # ------------------------------------------------------------------
    report)
        if [[ -z "$REPORT_FILE" || ! -f "$REPORT_FILE" ]]; then
            echo '{"error": "No report file found. Specify --report <path> or ensure a report exists."}'
            exit 1
        fi

        total=$(tail -n +2 "$REPORT_FILE" | wc -l | tr -d ' ')
        success=$(tail -n +2 "$REPORT_FILE" | grep -c ",success," || true)
        failed=$(tail -n +2 "$REPORT_FILE" | grep -c ",error," || true)
        skipped=$(tail -n +2 "$REPORT_FILE" | grep -c ",skip" || true)

        # Count timeout kills from kill_log
        kill_log="$(dirname "$REPORT_FILE")/.kill_log"
        timeout_kills=0
        if [[ -f "$kill_log" ]]; then
            timeout_kills=$(wc -l < "$kill_log" | tr -d ' ')
        fi

        # Build error file list (capped at 50 entries)
        error_json="["
        first=true
        error_count=0
        while IFS=',' read -r efile _ estatus _ emsg; do
            [[ "$estatus" == "error" ]] || continue
            (( error_count >= 50 )) && break
            $first || error_json+=","
            error_json+="\"$(json_escape "$efile")\""
            first=false
            (( error_count++ )) || true
        done < <(tail -n +2 "$REPORT_FILE")
        error_json+="]"

        cat <<EOF
{
  "report_file": "$(json_escape "$REPORT_FILE")",
  "total": $total,
  "success": $success,
  "failed": $failed,
  "skipped": $skipped,
  "timeout_kills": $timeout_kills,
  "error_files": $error_json
}
EOF
        ;;

    # ------------------------------------------------------------------
    # Unknown command
    # ------------------------------------------------------------------
    *)
        echo '{"error": "Unknown action: '"$(json_escape "$ACTION")"'", "valid_actions": ["status", "kill", "resume", "report"]}'
        exit 1
        ;;
esac
