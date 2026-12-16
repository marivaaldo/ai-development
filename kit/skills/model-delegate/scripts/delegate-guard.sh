#!/usr/bin/env sh
# Harness-neutral pre-tool guard for the model-delegate skill.
#
# Blocks an unbounded read of a large text file and tells the agent to delegate
# the read to the worker model (or to read a line range). Works as a pre-tool
# hook in any harness that runs a command, passes the tool call as JSON on
# stdin, and treats exit code 2 (or a JSON deny) as "block".
#
# Usage (as a hook command):
#   delegate-guard.sh [--style exit2|json-deny]
#
#   --style exit2      (default) reason on stderr, exit 2. Claude Code, Gemini CLI, Windsurf/Devin.
#   --style json-deny  deny JSON on stdout, exit 0. Codex.
#
# Environment:
#   MODEL_DELEGATE_GUARD=off        disable the guard (always allow)
#   MODEL_DELEGATE_MIN_LINES=350    line threshold
#   MODEL_DELEGATE_MIN_BYTES=40000  size threshold (catches minified single-line files)
#
# Input is read tolerantly: the file path, shell command, and range arguments
# are looked up under the key names used by each supported harness.
#
# Calls made by a subagent (the hook input carries a non-empty agent_id, as in
# Claude Code) are always allowed: the guard protects the main context, and the
# worker must be able to read the files delegated to it. A headless worker has
# no such marker, so launch it with MODEL_DELEGATE_GUARD=off.
#
# This is a token-saving heuristic, NOT a security control. It only inspects
# plain `cat`-style commands and fails open on anything it cannot parse.
# Requires jq or python3 to parse the hook input; allows (with a warning) if
# neither is installed.

set -u

[ "${MODEL_DELEGATE_GUARD:-on}" = "off" ] && exit 0

MIN_LINES="${MODEL_DELEGATE_MIN_LINES:-350}"
MIN_BYTES="${MODEL_DELEGATE_MIN_BYTES:-40000}"
STYLE="exit2"

while [ $# -gt 0 ]; do
  case "$1" in
    --style) STYLE="${2:-exit2}"; shift 2 ;;
    *) shift ;;
  esac
done

INPUT="$(cat)"
[ -n "$INPUT" ] || exit 0

# ── input parsing ─────────────────────────────────────────────────────────────

# extract <agent|file|cmd|bounded>: print one normalized field from the hook JSON.
extract() {
  kind="$1"
  if command -v jq >/dev/null 2>&1; then
    case "$kind" in
      agent)
        prog='if (.agent_id? // "") != "" then "1" else "0" end' ;;
      file)
        prog='[.tool_input.file_path?, .tool_input.absolute_path?, .tool_input.path?, .tool_info.file_path?]
              | map(select(type=="string")) | (.[0] // "")' ;;
      cmd)
        prog='[.tool_input.command?, .tool_input.cmd?, .tool_info.command_line?]
              | map(select(type=="string")) | (.[0] // "")' ;;
      bounded)
        prog='(.tool_input? // {}) as $t
              | if ($t|type) != "object" then "0"
                elif (($t.limit? // null) | type) == "number" and $t.limit > $max then "0"
                elif ([$t.offset?, $t.limit?, $t.start_line?, $t.end_line?, $t.line_start?, $t.line_end?]
                      | map(select(. != null)) | length) > 0 then "1"
                else "0" end' ;;
    esac
    printf '%s' "$INPUT" | jq -r --argjson max "$MIN_LINES" "$prog" 2>/dev/null
  elif command -v python3 >/dev/null 2>&1; then
    printf '%s' "$INPUT" | python3 -I -c '
import json, sys
kind, mx = sys.argv[1], int(sys.argv[2])
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(0)
ti = d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
tf = d.get("tool_info") if isinstance(d.get("tool_info"), dict) else {}
def first(*vals):
    for v in vals:
        if isinstance(v, str):
            return v
    return ""
if kind == "agent":
    print("1" if d.get("agent_id") else "0")
elif kind == "file":
    print(first(ti.get("file_path"), ti.get("absolute_path"), ti.get("path"), tf.get("file_path")))
elif kind == "cmd":
    print(first(ti.get("command"), ti.get("cmd"), tf.get("command_line")))
else:
    lim = ti.get("limit")
    if isinstance(lim, (int, float)) and not isinstance(lim, bool) and lim > mx:
        print("0")
    else:
        keys = ("offset", "limit", "start_line", "end_line", "line_start", "line_end")
        print("1" if any(ti.get(k) is not None for k in keys) else "0")
' "$kind" "$MIN_LINES" 2>/dev/null
  else
    return 1
  fi
}

if ! command -v jq >/dev/null 2>&1 && ! command -v python3 >/dev/null 2>&1; then
  echo "model-delegate guard: jq or python3 is required to parse hook input; allowing." >&2
  exit 0
fi

# ── decision ──────────────────────────────────────────────────────────────────

# is_large <file>: succeeds and sets REASON_LINES when the file is a large text file.
is_large() {
  f="$1"
  [ -f "$f" ] && [ -r "$f" ] || return 1
  grep -Iq . "$f" 2>/dev/null || return 1        # binary or empty: never block
  lines="$(wc -l < "$f" 2>/dev/null | tr -d ' ')"
  bytes="$(wc -c < "$f" 2>/dev/null | tr -d ' ')"
  [ "${lines:-0}" -gt "$MIN_LINES" ] 2>/dev/null && { REASON_LINES="$lines lines"; return 0; }
  [ "${bytes:-0}" -gt "$MIN_BYTES" ] 2>/dev/null && { REASON_LINES="$bytes bytes"; return 0; }
  return 1
}

block() {
  f="$1"; size="$2"
  msg="Blocked by model-delegate: $f is large ($size; limit $MIN_LINES lines). To understand it, delegate the read to the worker model (see the model-delegate skill). To edit it, read only the line range you need (offset/limit or sed -n 'A,Bp'). Do not retry the same full read."
  if [ "$STYLE" = "json-deny" ]; then
    esc="$(printf '%s' "$msg" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g')"
    printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}\n' "$esc"
    exit 0
  fi
  printf '%s\n' "$msg" >&2
  exit 2
}

# Subagent (worker) calls are never blocked.
[ "$(extract agent)" = "1" ] && exit 0

FILE="$(extract file)"
CMD="$(extract cmd)"
BOUNDED="$(extract bounded)"

# Direct file-read tool call.
if [ -n "$FILE" ] && [ "$BOUNDED" != "1" ]; then
  if is_large "$FILE"; then
    block "$FILE" "$REASON_LINES"
  fi
  exit 0
fi

# Shell command: only plain `cat`-style reads are inspected.
if [ -n "$CMD" ]; then
  NL="$(printf '\n_')"; NL="${NL%_}"
  # Drop harmless fd redirections so `cat f 2>&1` is still seen as a plain read.
  plain="$(printf '%s' "$CMD" | sed -e 's/[0-9]*>&[0-9-]//g' -e 's#[0-9]*> */dev/null##g')"
  case "$plain" in
    *'|'*|*'&'*|*';'*|*'>'*|*'<'*|*'$('*|*'`'*|*"$NL"*) exit 0 ;;  # compound: fail open
  esac
  set -f
  # shellcheck disable=SC2086
  set -- $plain
  set +f
  [ $# -ge 2 ] || exit 0
  case "$(basename "$1")" in
    cat|bat|batcat|less|more|nl) ;;
    *) exit 0 ;;
  esac
  shift
  for arg in "$@"; do
    case "$arg" in -*) continue ;; esac
    if is_large "$arg"; then
      block "$arg" "$REASON_LINES"
    fi
  done
fi

exit 0
