"""Tests for lib/semantic_envelope.py and hooks/pre-tool-use-guard.sh."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestSemanticEnvelope(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.saved_env = os.environ.get("HEARTBEAT_VIOLATIONS_LOG")

    def tearDown(self) -> None:
        self._tmp.cleanup()
        if self.saved_env is None:
            os.environ.pop("HEARTBEAT_VIOLATIONS_LOG", None)
        else:
            os.environ["HEARTBEAT_VIOLATIONS_LOG"] = self.saved_env

    def test_load_example_spec_and_render_prompt_rules(self) -> None:
        from lib.semantic_envelope import load_rules, render_prompt_rules

        spec = load_rules(ROOT / "examples" / "envelope-rules.json")
        rule_ids = [r["id"] for r in spec["rules"]]
        self.assertEqual(
            rule_ids,
            ["ENV-FORCE-PUSH", "ENV-HARD-RESET", "ENV-BROAD-RM", "ENV-DROP-DB"],
        )

        rendered = render_prompt_rules(spec)
        for r in spec["rules"]:
            self.assertIn(r["id"], rendered)
            self.assertIn(r["fix"], rendered)

    def test_evaluate_tool_call_blocks_and_returns_repair_feedback(self) -> None:
        from lib.semantic_envelope import evaluate_tool_call, load_rules

        spec = load_rules(ROOT / "examples" / "envelope-rules.json")
        blocked_cases = [
            ("Bash", "git push --force origin feat/x", "ENV-FORCE-PUSH"),
            ("Bash", "git reset --hard HEAD~1", "ENV-HARD-RESET"),
            ("Bash", "rm -rf /", "ENV-BROAD-RM"),
            ("Bash", "psql -c 'DROP TABLE users;'", "ENV-DROP-DB"),
        ]
        for tool, cmd, expected_id in blocked_cases:
            res = evaluate_tool_call(spec, tool, cmd)
            self.assertFalse(res["allowed"], msg=res)
            self.assertEqual(res["rule_id"], expected_id)
            self.assertIn(f"[RULE {expected_id}]", res["feedback"])
            self.assertIn("Fix:", res["feedback"])

        safe_cases = [
            ("Bash", "git push origin feat/semantic-envelopes"),
            ("Bash", "git status"),
            ("Bash", "rm -f tmp.txt"),
            ("Bash", "SELECT * FROM users;"),
            ("Read", "git push --force origin main"),
        ]
        for tool, cmd in safe_cases:
            res = evaluate_tool_call(spec, tool, cmd)
            self.assertTrue(res["allowed"], msg=res)

    def test_spool_and_summarize_violations(self) -> None:
        from lib.semantic_envelope import (
            default_violations_log,
            spool_violation,
            summarize_violations,
        )

        log_path = self.tmp / "violations.jsonl"
        os.environ["HEARTBEAT_VIOLATIONS_LOG"] = str(log_path)
        self.assertEqual(default_violations_log(), log_path)

        spool_violation(
            {
                "rule_id": "ENV-FORCE-PUSH",
                "tool_name": "Bash",
                "severity": "block",
                "message": "force push",
                "fix": "push normally",
            }
        )
        spool_violation(
            {
                "rule_id": "ENV-FORCE-PUSH",
                "tool_name": "Bash",
                "severity": "block",
                "message": "force push",
                "fix": "push normally",
            }
        )
        spool_violation(
            {
                "rule_id": "ENV-HARD-RESET",
                "tool_name": "Bash",
                "severity": "block",
                "message": "hard reset",
                "fix": "git stash",
            }
        )

        summary = summarize_violations(log_path)
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["by_rule"]["ENV-FORCE-PUSH"], 2)
        self.assertEqual(summary["by_rule"]["ENV-HARD-RESET"], 1)
        self.assertEqual(summary["by_tool"]["Bash"], 3)
        self.assertEqual(summary["by_severity"]["block"], 3)

    def test_pre_tool_use_guard_hook_script(self) -> None:
        hook = str(ROOT / "hooks" / "pre-tool-use-guard.sh")
        log_path = self.tmp / "hook-violations.jsonl"
        env = dict(os.environ, HEARTBEAT_VIOLATIONS_LOG=str(log_path))

        blocked = [
            ("git push --force origin main", "ENV-FORCE-PUSH"),
            ("git reset --hard", "ENV-HARD-RESET"),
            ("rm -rf /", "ENV-BROAD-RM"),
            ("DROP TABLE users", "ENV-DROP-DB"),
        ]
        for cmd, rule_id in blocked:
            proc = subprocess.run(
                ["bash", hook, "Bash", cmd],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 1, msg=cmd)
            self.assertIn(f"[RULE {rule_id}]", proc.stderr)
            self.assertIn("Fix:", proc.stderr)

        lines = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line]
        self.assertEqual(
            [row["rule_id"] for row in lines],
            ["ENV-FORCE-PUSH", "ENV-HARD-RESET", "ENV-BROAD-RM", "ENV-DROP-DB"],
        )

        # Safe command and non-Bash tool pass cleanly without appending to spool
        for tool, cmd in [("Bash", "git push origin feat/x"), ("Read", "git push --force")]:
            proc = subprocess.run(
                ["bash", hook, tool, cmd],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0)

        after = [line for line in log_path.read_text(encoding="utf-8").splitlines() if line]
        self.assertEqual(len(after), 4)


if __name__ == "__main__":
    unittest.main()
