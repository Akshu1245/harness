"""One real end-to-end run of `loop start --host rashi` with a real coding agent CLI.

Run it on a machine where the agent CLI is installed and signed in (Windows, macOS
or Linux). It makes a throwaway git project in a temp folder, asks the agent to
create greet.txt containing "hello", and prints what uloop and rashi decided:

    python scripts/rashi_host_smoke.py                 # Claude Code, edits only
    python scripts/rashi_host_smoke.py --agent codex   # any rashi CLI template

The default agent is `claude-safe`: Claude Code with `--permission-mode
acceptEdits`, so it may edit files in the temp project but is not given shell
access and no permission check is skipped. The checks are run by rashi and again
by uloop, never by the agent.

A pass means all three agree: uloop's verification is ok, its own re-run of the
check passed (the `caller_checks` block, which only passes after rashi returned
DONE_VERIFIED and the file exists), and greet.txt is in the run's worktree
(uloop works in a per-run git worktree and leaves merging it to you). Anything else is printed as a failure with the reason. One run costs
one or a few agent calls on your own subscription or key.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

GOAL = "Create a file named greet.txt whose whole content is the single word hello."


def _check_cmd() -> str:
    # Cross-platform: uloop runs caller checks with `cmd /c` on Windows and `sh -c`
    # elsewhere, rashi with the platform shell. Only double quotes survive cmd.exe.
    py = sys.executable
    py = f'"{py}"' if " " in py else py
    return (f"{py} -c \"import pathlib,sys; p=pathlib.Path('greet.txt'); "
            f"sys.exit(0 if p.is_file() and p.read_text().strip()=='hello' else 1)\"")


def _git(project: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=project, check=True, capture_output=True, text=True)


def make_project(project: Path) -> None:
    project.mkdir(parents=True, exist_ok=True)
    _git(project, "init", "-q")
    _git(project, "config", "user.email", "smoke@example.invalid")
    _git(project, "config", "user.name", "rashi smoke")
    (project / "README.md").write_text("rashi host smoke test\n", encoding="utf-8")
    _git(project, "add", "README.md")
    _git(project, "commit", "-q", "-m", "init")
    loop_dir = project / ".loop"
    loop_dir.mkdir(exist_ok=True)
    definition = {"checks": [{"id": "greet", "cmd": _check_cmd()}], "git": False, "max_iters": 3}
    (loop_dir / "rashi-factory.json").write_text(json.dumps(definition, indent=2), encoding="utf-8")


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def verdicts(project: Path, run_id: str) -> tuple[dict, dict | None]:
    """uloop's verification of the run ({ok, checks, failures, ...}) and the check
    blocks of its final pass (None when the run stopped before that pass)."""
    base = project / ".loop" / "evidence" / run_id
    final = base / "final" / "verification.json"
    return _read_json(base / "verification.json"), (_read_json(final) if final.exists() else None)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--agent", default="claude-safe",
                    help="a rashi.orchestrate.CLI_TEMPLATES name (default: claude-safe)")
    ap.add_argument("--keep", action="store_true", help="keep the temp project for inspection")
    args = ap.parse_args(argv)

    from rashi.orchestrate import CLI_TEMPLATES
    if args.agent not in CLI_TEMPLATES:
        print(f"unknown agent {args.agent}; one of: {', '.join(sorted(CLI_TEMPLATES))}")
        return 2
    exe = CLI_TEMPLATES[args.agent][0]
    if shutil.which(exe) is None:
        print(f"{exe} is not on PATH; install and sign in to it first")
        return 2

    tmp = Path(tempfile.mkdtemp(prefix="rashi-smoke-"))
    project = tmp / "project"
    try:
        make_project(project)
        env = dict(os.environ, LOOP_RASHI_AGENT=args.agent)
        cmd = [sys.executable, "-m", "uloop", "--json", "start", "--goal", GOAL,
               "--host", "rashi", "--path", str(project)]
        print(f"running {args.agent} in {project} (this calls the real model)...")
        p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=1800, check=False)
        try:
            # stdout also carries log lines; the result is the last JSON object
            # printed from the start of a line.
            lines = p.stdout.splitlines()
            start = max((i for i, ln in enumerate(lines) if ln.startswith("{")), default=None)
            payload = json.loads("\n".join(lines[start:])) if start is not None else {}
        except ValueError:
            payload = {}
        run_id = str(payload.get("run_id") or "")
        verification, final_checks = verdicts(project, run_id) if run_id else ({}, None)
        caller = (verification.get("checks") or {}).get("caller_checks") or {}
        final_caller = (final_checks or {}).get("caller_checks") or {}
        # uloop works in a per-run git worktree and leaves merging it to you.
        greet = project / ".loop" / "worktrees" / run_id / "greet.txt"
        landed = bool(run_id) and greet.is_file() and greet.read_text(encoding="utf-8").strip() == "hello"

        print(f"loop exit code: {p.returncode}")
        print(f"run status:     {payload.get('status')} (phase {payload.get('phase')})")
        print(f"uloop re-check: passed={caller.get('passed')} executed={caller.get('executed')}"
              f" (final pass: {final_caller.get('passed') if final_checks is not None else 'not reached'})")
        print(f"verification:   ok={verification.get('ok')} failures={verification.get('failures')}")
        print(f"greet.txt in the run's worktree: {landed}")
        ok = (caller.get("passed") is True and final_caller.get("passed") is True
              and verification.get("ok") is True and landed)
        if not ok:
            tail = (p.stderr or p.stdout or "")[-1500:]
            print("\nFAIL. Last loop output:\n" + tail)
            print(f"\nProject kept for inspection: {project}")
            args.keep = True
            return 1
        print("\nPASS: the agent's work was confirmed by rashi's checks and by uloop's own re-run.")
        return 0
    finally:
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
