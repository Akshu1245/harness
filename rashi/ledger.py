"""Run ledger: an append-only, per-iteration audit trail (design adapted from Google
Harness2's runmark/ledger idea, reimplemented - no Harness2 code copied).

PROGRESS.json answers "where do I resume"; the ledger answers "what actually happened,
across every run and resume, in order". One JSON object per line in .rashi/ledger.jsonl;
records are never rewritten. Resumed runs append to the same run_id, so a run's full
history survives any number of interruptions. Zero model calls, zero spend.
"""
import json
import time
from pathlib import Path

LEDGER_NAME = "ledger.jsonl"


def _path(workdir):
    return Path(workdir) / ".rashi" / LEDGER_NAME


def record(workdir, run_id, kind, **fields):
    """Append one event. Never raises: the ledger is an audit trail, not a gate -
    a disk error must not fail a run whose checks already spoke."""
    try:
        dest = _path(workdir)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "a") as f:
            f.write(json.dumps({"ts": time.time(), "run_id": run_id, "kind": kind,
                                **fields}) + "\n")
    except OSError:
        pass


def runs(workdir):
    """{run_id: summary} in first-seen order. Summary: started/ended timestamps, number
    of iterations recorded, and the final status if one was recorded. Corrupt lines are
    skipped (same honesty rule as memory.py)."""
    out = {}
    dest = _path(workdir)
    if not dest.is_file():
        return out
    for line in dest.read_text().splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict) or "run_id" not in rec:
            continue
        rid = rec["run_id"]
        summary = out.setdefault(rid, {"run_id": rid, "started": rec.get("ts"),
                                       "ended": rec.get("ts"), "iters": 0, "status": None})
        summary["ended"] = rec.get("ts")
        if rec.get("kind") == "iter":
            summary["iters"] += 1
        if rec.get("kind") == "status":
            summary["status"] = rec.get("status")
    return out
