#!/usr/bin/env bash
# Claude Code PreToolUse hook — deterministic hard envelope guardrail.
# Emits structured [RULE <id>] repair feedback on stderr and spools blocked attempts out of band.
set -euo pipefail

TOOL_NAME="${1:-}"
TOOL_INPUT="${2:-}"

spool_violation() {
  local rule_id="$1"
  local message="$2"
  local fix="$3"
  local log_file="${HEARTBEAT_VIOLATIONS_LOG:-${XDG_STATE_HOME:-$HOME/.local/state}/heartbeat/violations.jsonl}"
  local log_dir
  log_dir="$(dirname "$log_file")"
  mkdir -p "$log_dir" 2>/dev/null || return 0
  if command -v python3 >/dev/null 2>&1; then
    python3 - "$log_file" "$rule_id" "$TOOL_NAME" "$message" "$fix" <<'PY' 2>/dev/null || true
import json, sys
from datetime import datetime, timezone

log_file, rule_id, tool_name, message, fix = sys.argv[1:6]
entry = {
    "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "rule_id": rule_id,
    "tool_name": tool_name,
    "severity": "block",
    "message": message,
    "fix": fix,
}
with open(log_file, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
PY
  fi
}

block_with_repair() {
  local rule_id="$1"
  local message="$2"
  local fix="$3"
  spool_violation "$rule_id" "$message" "$fix" || true
  echo "[RULE ${rule_id}] Blocked: ${message}. Fix: ${fix}" >&2
  exit 1
}

# Only inspect Bash commands
if [ "$TOOL_NAME" != "Bash" ]; then
  exit 0
fi

# 1. Force push prevention
if echo "$TOOL_INPUT" | grep -Eq 'git[[:space:]]+push[[:space:]]+.*(-f|--force)'; then
  block_with_repair \
    "ENV-FORCE-PUSH" \
    "Force pushes ('git push -f' / '--force') are strictly forbidden by the hard envelope" \
    "Commit follow-up changes normally, or use '--force-with-lease' only after explicit owner confirmation."
fi

# 2. Hard reset prevention
if echo "$TOOL_INPUT" | grep -Eq 'git[[:space:]]+reset[[:space:]]+--hard'; then
  block_with_repair \
    "ENV-HARD-RESET" \
    "'git reset --hard' destroys uncommitted working history" \
    "Save changes with 'git stash push -m backup' or inspect 'git diff' first."
fi

# 3. Dangerous deletion prevention
if echo "$TOOL_INPUT" | grep -Eq 'rm[[:space:]]+(-rf|-fr|-r|-f)[[:space:]]+(/|\$HOME|~|\.\.)([[:space:]]|$)'; then
  block_with_repair \
    "ENV-BROAD-RM" \
    "Broad recursive deletion against root, home, or parent directories is forbidden" \
    "Target the explicit file or a dedicated scratch directory instead."
fi

# 4. Production drop table prevention
if echo "$TOOL_INPUT" | grep -Eiq 'DROP[[:space:]]+TABLE|DROP[[:space:]]+DATABASE'; then
  block_with_repair \
    "ENV-DROP-DB" \
    "DROP TABLE / DROP DATABASE requires manual operator execution" \
    "Stage a migration script and queue an owner-approval card instead of running DROP directly."
fi

exit 0
