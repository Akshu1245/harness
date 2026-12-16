"""Outcome check in 30 lines: an agent says "done", the file on disk says otherwise.

Run after `pip install .`, or from a clone:  PYTHONPATH=. python examples/outcome-check/demo.py
"""
import json
import tempfile
from pathlib import Path

from rashi.outcome import snapshot, verify


def run(agent_total: int) -> dict:
    with tempfile.TemporaryDirectory() as home:
        # 1. Before the agent runs: say what must exist afterwards, then take a baseline.
        spec = {"root": home, "expect": [
            {"id": "report", "kind": "file", "path": "q4.json", "json": {"total": 1250}}]}
        baseline = snapshot(spec)
        # 2. The agent works (here: writes a report) and claims success either way.
        Path(home, "q4.json").write_text(json.dumps({"total": agent_total}), encoding="utf-8")
        claim = {"status": "done", "message": "Saved the Q4 report."}
        # 3. Read the real result; the claim never decides.
        return verify(spec, baseline, claim)


def main() -> dict:
    out = {"right_total": run(1250), "wrong_total": run(1205)}
    for name, report in out.items():
        print(f"{name}: {report['status']} (false_done={report['false_done']})")
    return out


if __name__ == "__main__":
    main()
