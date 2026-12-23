#!/usr/bin/env bash
# Session hooks for the process groups that Shipinetics starts (scripts/procs.py): the app
# instances of shipinetics-instance, and the verify runs.
#   SessionEnd     stops every group that this session started and that still
#                  runs: npm and its node server, a test runner and its workers. The work goes
#                  on in the background, because Claude Code gives SessionEnd hooks 1.5 seconds.
#   SessionStart   says when app instances that another session started still run in this
#                  checkout. It stops nothing: another session can still use them.
# The event comes from the hook input (hook_event_name, or hookEventName in Antigravity).
# Runs in every project. Switch it off with "hooks_off = instances", or
# SHIPINETICS_HOOKS_OFF=instances.

set -uo pipefail

input="$(cat)"
# shellcheck source=lib.sh
. "$(dirname "$0")/lib.sh"
harness="$(sy_hook_harness "$input")"
cwd="$(sy_hook_cwd "$input")"
root="$(sy_root "$cwd" 2>/dev/null)" || root=""
sy_hook_off instances "$root" && exit 0
command -v python3 >/dev/null 2>&1 || exit 0
sid="$(sy_json_field "$input" session_id)"
procs="$(dirname "$0")/procs.py"
event="$(sy_json_field "$input" hook_event_name)"
[ -n "$event" ] || event="$(sy_json_field "$input" hookEventName)"
case "$event" in
  SessionEnd)
    [ -n "$sid" ] || exit 0
    python3 -I "$procs" instance stop --session "$sid" --detach >/dev/null 2>&1
    ;;
  SessionStart)
    [ -n "$cwd" ] && [ -d "$cwd" ] || exit 0
    # Windows Python needs the native form (C:\x).
    case "${OSTYPE:-}" in msys*|cygwin*|win*) command -v cygpath >/dev/null 2>&1 && cwd="$(cygpath -w "$cwd")" ;; esac
    msg="$(python3 -I "$procs" notice --cwd "$cwd" --session "$sid" 2>/dev/null)"
    [ -n "$msg" ] && sy_hook_session_start_reply "$harness" "$msg" "$msg"
    ;;
esac
exit 0
