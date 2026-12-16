"""Run the outcome-check scenarios and print the catch rate.

    python scripts/outcome_catch_rate.py [--json out.json] [--why]

The scenarios are hand-written mocks (tests/outcome_scenarios.py), so this is a
self-test of the checker against cases its author chose, not a measured rate
on real agent runs.
"""
import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from outcome_scenarios import SCENARIOS, catch_rate, run_one


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--why", action="store_true", help="print the checker's reasons per scenario")
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        def fresh(name):
            d = Path(tmp) / re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            d.mkdir()
            return d
        s = catch_rate(fresh)
        for r in s["rows"]:
            flag = "" if r["status"] == r["expected"] else "  <-- UNEXPECTED"
            print(f"{r['label']:15} {r['status']:15} {r['name']}{flag}")
            if args.why:
                setup = next(x[4] for x in SCENARIOS if x[0] == r["name"])
                rep = run_one(setup, fresh(r["name"] + " why"))
                for res in rep["results"]:
                    for w in res["why"]:
                        print(f"{'':32}- {w}")
    print(f"\nfalse 'done' claims caught: {s['caught']}/{s['false_done']}")
    print(f"missed: {s['missed']}")
    print(f"false alarms on true 'done': {len(s['false_alarms'])}/{s['true_done']} {s['false_alarms']}")
    if args.json:
        Path(args.json).write_text(json.dumps(s, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
