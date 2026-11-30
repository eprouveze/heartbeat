"""Semantic envelope spec loader, gate evaluator, and out-of-band violation spool.

Implements "One Spec = Context + Gate + Eval" with zero external dependencies:
  - Context: render compact rule summaries for system prompts (`render_prompt_rules`)
  - Gate: evaluate a tool call deterministically with structured repair feedback (`evaluate_tool_call`)
  - Eval: spool blocked attempts to XDG local state (`spool_violation`) and summarize (`summarize_violations`)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def default_violations_log() -> Path:
    """Resolve the out-of-band XDG JSONL violation spool path (never repo-tracked)."""
    override = os.environ.get("HEARTBEAT_VIOLATIONS_LOG", "").strip()
    if override:
        return Path(override).expanduser()
    xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg_state).expanduser() if xdg_state else (Path.home() / ".local" / "state")
    return base / "heartbeat" / "violations.jsonl"


def load_rules(path: Path | str | None = None) -> dict[str, Any]:
    """Load and validate a declarative semantic-envelope rules JSON file."""
    if path is None:
        env_path = os.environ.get("HEARTBEAT_ENVELOPE_RULES", "").strip()
        path = Path(env_path).expanduser() if env_path else (
            Path(__file__).resolve().parent.parent / "examples" / "envelope-rules.json"
        )
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise ValueError("Envelope spec must be a JSON object containing a 'rules' list")
    return data


def format_repair_feedback(rule_id: str, message: str, fix: str) -> str:
    """Render deterministic repair feedback so an agent can self-correct."""
    return f"[RULE {rule_id}] Blocked: {message}. Fix: {fix}"


def render_prompt_rules(spec: dict[str, Any]) -> str:
    """Render compact prompt instructions directly from the active rule spec."""
    name = spec.get("envelope_name", "semantic-envelope")
    lines = [f"## Semantic Envelope ({name})", ""]
    for rule in spec.get("rules", []):
        rid = str(rule.get("id", "UNKNOWN"))
        tool = str(rule.get("tool", "*"))
        msg = str(rule.get("message", ""))
        fix = str(rule.get("fix", ""))
        lines.append(f"- `{rid}` (`{tool}`): {msg}. Fix: {fix}")
    return "\n".join(lines) + "\n"


def _posix_to_python_regex(pattern: str) -> str:
    # Support POSIX ERE classes written in JSON specs alongside standard regexes.
    return pattern.replace("[[:space:]]", r"\s")


def evaluate_tool_call(spec: dict[str, Any], tool_name: str, tool_input: str) -> dict[str, Any]:
    """Evaluate a candidate tool invocation against declarative rules."""
    text = tool_input or ""
    for rule in spec.get("rules", []):
        expected_tool = str(rule.get("tool", "*"))
        if expected_tool not in ("*", tool_name):
            continue
        flags = re.IGNORECASE if rule.get("ignore_case") else 0
        pattern = _posix_to_python_regex(str(rule.get("pattern", "")))
        if not pattern:
            continue
        if re.search(pattern, text, flags=flags):
            rid = str(rule.get("id", "ENV-UNKNOWN"))
            msg = str(rule.get("message", "Blocked by semantic envelope"))
            fix = str(rule.get("fix", "Adjust the command and retry."))
            return {
                "allowed": False,
                "rule_id": rid,
                "tool_name": tool_name,
                "severity": str(rule.get("severity", "block")),
                "observed": text[:200],
                "expected": str(rule.get("expected", "")),
                "message": msg,
                "fix": fix,
                "feedback": format_repair_feedback(rid, msg, fix),
            }
    return {
        "allowed": True,
        "rule_id": None,
        "tool_name": tool_name,
    }


def spool_violation(record: dict[str, Any], log_path: Path | str | None = None) -> Path:
    """Append one guardrail violation JSONL record to out-of-band XDG state."""
    target = Path(log_path).expanduser() if log_path is not None else default_violations_log()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"ts": record.get("ts") or _now_utc(), **record}
    with open(target, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
    return target


def summarize_violations(log_path: Path | str | None = None) -> dict[str, Any]:
    """Aggregate violation counts by rule_id, tool_name, and severity."""
    target = Path(log_path).expanduser() if log_path is not None else default_violations_log()
    by_rule: dict[str, int] = {}
    by_tool: dict[str, int] = {}
    by_severity: dict[str, int] = {}
    total = 0

    if not target.is_file():
        return {"total": 0, "by_rule": by_rule, "by_tool": by_tool, "by_severity": by_severity}

    for line in target.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        total += 1
        rid = str(row.get("rule_id") or "unknown")
        tool = str(row.get("tool_name") or "unknown")
        sev = str(row.get("severity") or "block")
        by_rule[rid] = by_rule.get(rid, 0) + 1
        by_tool[tool] = by_tool.get(tool, 0) + 1
        by_severity[sev] = by_severity.get(sev, 0) + 1

    return {
        "total": total,
        "by_rule": by_rule,
        "by_tool": by_tool,
        "by_severity": by_severity,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Heartbeat semantic envelope toolkit")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_render = sub.add_parser("render", help="Render prompt rules from a JSON spec")
    p_render.add_argument("--rules", default=None, help="Path to envelope-rules.json")

    p_check = sub.add_parser("check", help="Evaluate one tool call against a JSON spec")
    p_check.add_argument("--rules", default=None, help="Path to envelope-rules.json")
    p_check.add_argument("--tool", required=True, help="Tool name (e.g. Bash)")
    p_check.add_argument("--input", required=True, help="Tool input string")
    p_check.add_argument("--spool", action="store_true", help="Spool violations out of band")

    p_sum = sub.add_parser("summary", help="Summarize spooled violations")
    p_sum.add_argument("--log", default=None, help="Path to violations.jsonl")

    args = parser.parse_args(argv)
    if args.cmd == "render":
        sys.stdout.write(render_prompt_rules(load_rules(args.rules)))
        return 0
    if args.cmd == "check":
        res = evaluate_tool_call(load_rules(args.rules), args.tool, args.input)
        if not res["allowed"]:
            if args.spool:
                spool_violation(
                    {
                        "rule_id": res["rule_id"],
                        "tool_name": res["tool_name"],
                        "severity": res["severity"],
                        "message": res["message"],
                        "fix": res["fix"],
                    }
                )
            print(res["feedback"], file=sys.stderr)
            return 1
        return 0
    if args.cmd == "summary":
        print(json.dumps(summarize_violations(args.log), indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
