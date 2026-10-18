"""heartbeat prediction and outcome ledger tooling.

Enforces pre-action falsifiable claims:
  1. Record: before an agent acts, it commits a claim, check command, success regex, and horizon.
  2. Verify: an independent, deliberately dumb verifier runs the check and settles the verdict.

Zero external dependencies (stdlib only).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def record_prediction(
    statement: str,
    source_cmd: str,
    success_regex: str,
    horizon_seconds: int = 3600,
    actor: str = "agent",
    ledger_path: Path | None = None,
) -> dict:
    if ledger_path is None:
        ledger_path = Path(os.environ.get("HEARTBEAT_LEDGER", "ledger.jsonl"))

    if not statement or not statement.strip():
        raise ValueError("Prediction statement cannot be empty")
    if not source_cmd or not source_cmd.strip():
        raise ValueError("source_cmd cannot be empty")
    if not success_regex or not success_regex.strip():
        raise ValueError("success_regex cannot be empty")

    ts = now_utc()
    pred_id = f"pred-{int(time.time())}-{os.getpid()}"
    entry = {
        "id": pred_id,
        "ts": ts,
        "actor": actor,
        "statement": statement.strip(),
        "source_cmd": source_cmd.strip(),
        "success_regex": success_regex.strip(),
        "horizon_seconds": horizon_seconds,
        "settled_at": None,
        "status": "PENDING",
        "output": None,
    }

    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with open(ledger_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    return entry


def verify_prediction(entry: dict) -> dict:
    cmd = entry["source_cmd"]
    regex = entry["success_regex"]

    try:
        proc = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
        combined_output = proc.stdout + proc.stderr
        exit_code = proc.returncode
    except Exception as e:
        combined_output = str(e)
        exit_code = 127

    passed = (exit_code == 0) and (bool(re.search(regex, combined_output)))
    status = "CONFIRMED" if passed else "REFUTED"

    updated = dict(entry)
    updated["settled_at"] = now_utc()
    updated["status"] = status
    updated["exit_code"] = exit_code
    updated["output"] = combined_output[:2000]

    return updated


def settle_all_due(ledger_path: Path | None = None) -> list[dict]:
    if ledger_path is None:
        ledger_path = Path(os.environ.get("HEARTBEAT_LEDGER", "ledger.jsonl"))

    if not ledger_path.exists():
        return []

    lines = ledger_path.read_text(encoding="utf-8").splitlines()
    entries = []
    settled = []

    for line in lines:
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue

        if e.get("status") == "PENDING":
            # Check horizon
            created = datetime.fromisoformat(e["ts"].replace("Z", "+00:00")).timestamp()
            if time.time() >= created + e.get("horizon_seconds", 0):
                e = verify_prediction(e)
                settled.append(e)
        entries.append(e)

    # Rewrite ledger atomically
    tmp = ledger_path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    tmp.replace(ledger_path)

    return settled
