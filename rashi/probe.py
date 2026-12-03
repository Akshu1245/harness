"""Probe stage (design adapted from Google Harness2's Propose-Probe-Compose, reimplemented -
no Harness2 code copied): try candidate harness edits on the SAME task and let the task's
own checks decide. Their version probes without ground truth; ours uses the check exit
codes, which ARE ground truth - a candidate wins only by leaving fewer checks failing.

An "edit" is a change to the prompt component of the harness: text prepended/appended to
the goal the agent sees (system-prompt-style guidance, extra rules, tool notes). Each
candidate runs the full verified loop on its own isolated copy of the starting tree.
Proposing edits is the caller's job (a human list, or a model in a later iteration);
this module probes and composes. Zero spend with a scripted agent or free-model key.
"""
import json
import shutil
from pathlib import Path

from .loop import run_loop

# Loop bookkeeping is per-run state, not part of the tree a probe should inherit.
IGNORE = shutil.ignore_patterns(".rashi", ".spill", "events.jsonl", "PROGRESS.json",
                                ".replay.jsonl", "__pycache__", ".git")


def wrap_agent(agent, edit):
    """Apply one edit to any agent callable: the edited goal text is what the agent sees."""
    prefix = edit.get("prompt_prefix", "")
    suffix = edit.get("prompt_suffix", "")

    def wrapped(goal, feedback, workdir):
        agent(prefix + goal + suffix, feedback, workdir)
    return wrapped


def _validate(edits):
    if (not isinstance(edits, list) or not edits or
            any(not isinstance(e, dict) or not isinstance(e.get("name"), str)
                or not e["name"].strip() for e in edits)):
        raise ValueError("edits must be a non-empty list of dicts with a name")
    names = [e["name"] for e in edits]
    if len(set(names)) != len(names):
        raise ValueError("edit names must be unique")
    for n in names:
        if n in (".", "..") or "/" in n or "\\" in n:
            raise ValueError(f"unsafe edit name: {n!r}")


def run_probe(spec, agent, edits, root):
    """Run every candidate edit against the same task. Returns {"winner", "results"} ranked
    by final failed-check count, then iterations used. Winner None when nothing passed.
    Each result: {name, status, failed, iters, workdir}. Writes probe_results.json to root."""
    _validate(edits)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    src = Path(spec.get("workdir", "."))
    results = []
    for edit in edits:
        dest = root / edit["name"]
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest, ignore=IGNORE)
        candidate = dict(spec, workdir=str(dest), resume=False,
                         run_id=f"probe-{edit['name']}")
        status, log = run_loop(candidate, wrap_agent(agent, edit))
        failed = len(log[-1]["failed"]) if log else len(spec.get("checks", []))
        results.append({"name": edit["name"], "status": status, "failed": failed,
                        "iters": len(log), "workdir": str(dest)})
    ranked = sorted(results, key=lambda r: (r["failed"], r["iters"]))
    winner = next((r["name"] for r in ranked if r["status"] == "DONE_VERIFIED"), None)
    payload = {"winner": winner, "results": ranked}
    (root / "probe_results.json").write_text(json.dumps(payload, indent=1))
    return payload
