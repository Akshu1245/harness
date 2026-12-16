"""Host adapter that runs a uloop task through rashi's verified factory loop.

This is the seam between the two halves of the merged repo: uloop is the
control plane (phases, worktrees, budgets, evidence) and rashi is the runtime
loop whose DONE is decided by check exit codes, never by model text.

The adapter is opt-in (``--host rashi``) and is never picked by auto-detection,
because it needs a caller-owned definition of the checks:

* ``LOOP_RASHI_DEFINITION`` or ``<project>/.loop/rashi-factory.json``: a rashi
  factory definition (checks, protected, bounds, review, git, artifacts). Its
  ``goal`` is optional; the uloop task's goal is used when it is missing.
* ``LOOP_RASHI_AGENT``: the coding agent CLI rashi drives (one of
  ``rashi.orchestrate.CLI_TEMPLATES``: codex, claude, claude-safe, opencode,
  aider, droid, gemini). ``claude-safe`` edits files without skipping
  Claude Code's permission checks.

Without both, ``detect`` reports the host unavailable and uloop falls back to
prompt-file mode, the same honest fallback every other host uses.

``claimed_complete`` is True only when rashi returns ``DONE_VERIFIED``. Any
other rashi status (FAILED_*, STOPPED_*) is reported as the reason, so uloop
never records a model's "done" that the checks did not confirm.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from uloop.hosts.base import HostAdapter
from uloop.hosts.util import which
from uloop.models import (
    DetectionResult,
    HostCapabilities,
    HostEvidence,
    HostResult,
    HostTask,
    PreparedHostTask,
)

AgentCallable = Callable[[str, str, str], None]

DEFINITION_ENV = "LOOP_RASHI_DEFINITION"
AGENT_ENV = "LOOP_RASHI_AGENT"
DEFAULT_DEFINITION = Path(".loop") / "rashi-factory.json"


def _rashi_modules() -> tuple[Any, Any] | None:
    """Import rashi lazily: it ships in the same wheel, but a broken import must
    make this host unavailable rather than break every other host."""
    try:
        from rashi import factory, orchestrate
    except Exception:  # noqa: BLE001 - any import failure means "host unavailable"
        return None
    return factory, orchestrate


def definition_path_for(project_root: Path) -> Path:
    env_def = os.environ.get(DEFINITION_ENV)
    return Path(env_def) if env_def else Path(project_root) / DEFAULT_DEFINITION


def caller_checks_for(project_root: Path) -> list[dict[str, str]]:
    """The definition's checks, for uloop to re-run itself during verification.

    Returns [] when there is no readable definition; the host is then
    unavailable anyway, so there is nothing to re-check."""
    path = definition_path_for(project_root)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    checks = raw.get("checks") if isinstance(raw, dict) else None
    if not isinstance(checks, list):
        return []
    return [
        {"id": str(c.get("id") or f"check{i}"), "cmd": str(c["cmd"])}
        for i, c in enumerate(checks)
        if isinstance(c, dict) and isinstance(c.get("cmd"), str) and c["cmd"].strip()
    ]


def _goal_text(task: HostTask) -> str:
    parts = [task.goal_summary.strip(), task.bounded_task.strip()]
    if task.success_criteria:
        parts.append("Success criteria:\n" + "\n".join(f"- {c}" for c in task.success_criteria))
    return "\n\n".join(p for p in parts if p)


class RashiFactoryAdapter(HostAdapter):
    host_id = "rashi"
    display_name = "Rashi verified factory loop"

    def __init__(
        self,
        project_root: Path,
        agent: AgentCallable | None = None,
        agent_cli: str | None = None,
        definition_path: Path | None = None,
    ) -> None:
        self.project_root = Path(project_root)
        # An injected callable (tests, embedding) takes precedence over a CLI name.
        self._agent = agent
        self.agent_cli = agent_cli if agent_cli is not None else os.environ.get(AGENT_ENV)
        self.definition_path = (
            Path(definition_path)
            if definition_path is not None
            else definition_path_for(self.project_root)
        )
        self._last: dict[str, dict[str, Any]] = {}

    # -- detection -------------------------------------------------------

    def _problems(self) -> list[str]:
        problems: list[str] = []
        mods = _rashi_modules()
        if mods is None:
            return ["rashi package is not importable"]
        _, orchestrate = mods
        if not self.definition_path.is_file():
            problems.append(f"no factory definition at {self.definition_path}")
        if self._agent is None:
            if not self.agent_cli:
                problems.append(f"{AGENT_ENV} is not set")
            elif self.agent_cli not in orchestrate.CLI_TEMPLATES:
                known = ", ".join(sorted(orchestrate.CLI_TEMPLATES))
                problems.append(f"{AGENT_ENV}={self.agent_cli} is not one of: {known}")
            elif which(orchestrate.CLI_TEMPLATES[self.agent_cli][0]) is None:
                problems.append(f"{self.agent_cli} is not on PATH")
        return problems

    async def detect(self) -> DetectionResult:
        problems = self._problems()
        return DetectionResult(
            host_id=self.host_id,
            available=not problems,
            binary=self.agent_cli,
            version="rashi-factory",
            model="inherited",
            notes=[
                "DONE is decided by the definition's check exit codes, never by model text.",
                "Opt-in only: select with --host rashi.",
            ],
            error="; ".join(problems) or None,
        )

    async def capabilities(self) -> HostCapabilities:
        ready = not self._problems()
        return HostCapabilities(
            non_interactive=ready,
            headless_cli=ready,
            prompt_file=True,
            session_resume=False,
        )

    # -- execution -------------------------------------------------------

    def _definition(self, task: HostTask, workdir: str) -> dict[str, Any]:
        factory, _ = _rashi_modules()  # type: ignore[misc]
        raw = json.loads(self.definition_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise factory.FactoryError("factory definition must be a JSON object")
        if not str(raw.get("goal") or "").strip():
            raw["goal"] = _goal_text(task)
        # uloop's prohibited files are protected fixtures in rashi's terms.
        protected = list(raw.get("protected", []))
        for rel in task.prohibited_files:
            if rel not in protected:
                protected.append(rel)
        raw["protected"] = protected
        run_dir = self.project_root / ".loop" / "runs" / task.run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        path = run_dir / "rashi-factory.json"
        path.write_text(json.dumps(raw, indent=1), encoding="utf-8")
        return factory.load(path, workdir)

    async def prepare(self, task: HostTask) -> PreparedHostTask:
        cwd = str(task.worktree_path or self.project_root)
        return PreparedHostTask(
            task=task,
            command=[
                "rashi",
                "factory",
                "<definition>",
                cwd,
                "--agent",
                self.agent_cli or "<injected>",
            ],
            cwd=cwd,
            mode="native",
            session_id=f"rashi_{task.run_id}",
        )

    def _make_agent(self) -> Any:
        if self._agent is not None:
            return self._agent
        _, orchestrate = _rashi_modules()  # type: ignore[misc]
        return orchestrate.CliAgent.for_cli(self.agent_cli)

    async def execute(self, task: PreparedHostTask) -> HostResult:
        problems = self._problems()
        if problems:
            return HostResult(
                ok=False,
                session_id=task.session_id,
                claimed_complete=False,
                attempted=False,
                executed=False,
                reason="rashi_host_unavailable",
                error="; ".join(problems),
            )
        factory, _ = _rashi_modules()  # type: ignore[misc]
        cwd = task.cwd or str(self.project_root)
        try:
            defn = self._definition(task.task, cwd)
        except (factory.FactoryError, OSError, ValueError) as ex:
            return HostResult(
                ok=False,
                session_id=task.session_id,
                claimed_complete=False,
                attempted=False,
                executed=False,
                reason="rashi_definition_rejected",
                error=str(ex),
            )
        started = time.monotonic()
        result = await asyncio.to_thread(factory.run_factory, defn, cwd, self._make_agent())
        duration = time.monotonic() - started
        status = str(result.get("status", "UNKNOWN"))
        verified = status == "DONE_VERIFIED"
        if task.session_id:
            self._last[task.session_id] = result
        return HostResult(
            ok=verified,
            session_id=task.session_id,
            exit_code=0 if verified else 1,
            stdout=json.dumps(result, indent=1, default=str),
            claimed_complete=verified,
            attempted=True,
            executed=True,
            cost_source="unavailable",
            artifacts=list(result.get("artifacts") or []),
            command=task.command,
            duration_seconds=round(duration, 3),
            reason=None if verified else f"rashi_{status.lower()}",
            error=None if verified else f"rashi factory ended {status}",
        )

    async def resume(self, session_id: str, task: HostTask) -> HostResult:
        # rashi resumes from PROGRESS.json in the workdir when the goal matches.
        return await self.execute(await self.prepare(task))

    async def cancel(self, session_id: str) -> None:
        # The factory runs in a worker thread bounded by the definition's
        # max_iters/max_seconds; there is no process handle to kill here.
        return None

    async def collect_evidence(self, session_id: str) -> HostEvidence:
        result = self._last.get(session_id, {})
        return HostEvidence(session_id=session_id, logs=["rashi-factory"], raw=result)
