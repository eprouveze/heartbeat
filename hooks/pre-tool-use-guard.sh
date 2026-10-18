#!/usr/bin/env bash
# Claude Code PreToolUse hook — deterministic hard envelope guardrail.
# Blocks irreversible commands at the shell boundary before they execute.
set -euo pipefail

TOOL_NAME="${1:-}"
TOOL_INPUT="${2:-}"

# Only inspect Bash commands
if [ "$TOOL_NAME" != "Bash" ]; then
  exit 0
fi

# 1. Force push prevention
if echo "$TOOL_INPUT" | grep -Eq 'git[[:space:]]+push[[:space:]]+.*(-f|--force)'; then
  echo "BLOCKED BY HARD ENVELOPE: Force pushes ('git push -f') are strictly forbidden." >&2
  exit 1
fi

# 2. Hard reset prevention
if echo "$TOOL_INPUT" | grep -Eq 'git[[:space:]]+reset[[:space:]]+--hard'; then
  echo "BLOCKED BY HARD ENVELOPE: 'git reset --hard' destroys working history and is forbidden." >&2
  exit 1
fi

# 3. Dangerous deletion prevention
if echo "$TOOL_INPUT" | grep -Eq 'rm[[:space:]]+(-rf|-fr|-r|-f)[[:space:]]+(/|\$HOME|~|\.\.)'; then
  echo "BLOCKED BY HARD ENVELOPE: Broad recursive deletion is strictly forbidden." >&2
  exit 1
fi

# 4. Production drop table prevention
if echo "$TOOL_INPUT" | grep -Eiq 'DROP[[:space:]]+TABLE|DROP[[:space:]]+DATABASE'; then
  echo "BLOCKED BY HARD ENVELOPE: DROP TABLE/DATABASE requires manual operator execution." >&2
  exit 1
fi

exit 0
