#!/usr/bin/env python3
"""CLI helper to record or settle falsifiable predictions before and after agent actions.

Usage:
  # Record a bet before acting:
  python3 bin/heartbeat-predict.py record \
    --statement "Tests will pass on main after auth refactor" \
    --cmd "npm test" \
    --regex "All [0-9]+ tests passed" \
    --horizon 600

  # Settle due predictions:
  python3 bin/heartbeat-predict.py settle
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Add repo root to path
sys.path.insert(0, str(Path(__file__).parent.parent))
from lib.ledger import record_prediction, settle_all_due


def main():
    parser = argparse.ArgumentParser(description="Heartbeat prediction ledger CLI")
    subparsers = parser.add_subparsers(dest="action", required=True)

    # Record
    rec = subparsers.add_parser("record", help="Commit a prediction before acting")
    rec.add_argument("--statement", required=True, help="What claim is being made")
    rec.add_argument("--cmd", required=True, help="Shell command to test claim")
    rec.add_argument("--regex", required=True, help="Regex that must match in output")
    rec.add_argument("--horizon", type=int, default=3600, help="Horizon in seconds")
    rec.add_argument("--actor", default="agent", help="Actor name")

    # Settle
    subparsers.add_parser("settle", help="Settle all due predictions")

    args = parser.parse_args()

    if args.action == "record":
        entry = record_prediction(
            statement=args.statement,
            source_cmd=args.cmd,
            success_regex=args.regex,
            horizon_seconds=args.horizon,
            actor=args.actor,
        )
        print(f"Recorded prediction: {entry['id']} ({entry['statement']})")
    elif args.action == "settle":
        settled = settle_all_due()
        print(f"Settled {len(settled)} prediction(s).")
        for s in settled:
            print(f"  [{s['status']}] {s['id']}: {s['statement']}")


if __name__ == "__main__":
    main()
