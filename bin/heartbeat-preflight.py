#!/usr/bin/env python3
"""heartbeat per-tick fail-closed preflight check.

Verifies:
  1. Kill switch (~/.heartbeat-stop) is absent.
  2. Git working branch is on expected branch (default: main).
  3. Disk and essential paths are writable.

Exit Codes:
  0: Preflight passed. Safe to advance tick.
  1: Preflight failed. Fail-closed: HALT loop immediately.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

STOP_FILE = Path(os.path.expanduser(os.environ.get("HEARTBEAT_STOP_FILE", "~/.heartbeat-stop")))
EXPECTED_BRANCH = os.environ.get("HEARTBEAT_BRANCH", "main")


def fail(reason: str):
    print(f"PREFLIGHT FAIL: {reason}", file=sys.stderr)
    sys.exit(1)


def main():
    # 1. Kill switch
    if STOP_FILE.exists():
        fail(f"Kill switch active: {STOP_FILE} exists.")

    # 2. Git branch check
    try:
        branch = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        if branch != EXPECTED_BRANCH and branch != "master":
            fail(f"Unexpected git branch '{branch}' (expected '{EXPECTED_BRANCH}'). Halting loop to prevent branch drift.")
    except Exception as e:
        fail(f"Unable to verify git branch: {e}")

    # 3. Path writable check
    try:
        test_file = Path(".preflight-write-test")
        test_file.touch()
        test_file.unlink()
    except Exception as e:
        fail(f"Working directory not writable: {e}")

    print("PREFLIGHT OK")
    sys.exit(0)


if __name__ == "__main__":
    main()
