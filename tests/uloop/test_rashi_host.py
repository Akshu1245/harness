"""uloop -> rashi seam: the rashi host reports done only when rashi's checks pass."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from uloop.hosts.rashi_factory import RashiFactoryAdapter
from uloop.hosts.registry import build_adapters, select_host
from uloop.models import HostTask, Phase


def _task(tmp_path: Path, **kw) -> HostTask:
    return HostTask(
        run_id="r1",
        phase=Phase.BOUNDED_EXECUTION,
        goal_summary="make greet.txt say hello",
        bounded_task="write the file greet.txt containing hello",
        worktree_path=str(tmp_path / "work"),
        **kw,
    )


def _definition(tmp_path: Path, **extra) -> Path:
    path = tmp_path / "factory.json"
    defn = {
        "checks": [{"id": "greet", "cmd": "grep -qx hello greet.txt"}],
        "git": False,
        "max_iters": 2,
        "max_seconds": 60,
        **extra,
    }
    path.write_text(json.dumps(defn), encoding="utf-8")
    return path


def _run(adapter: RashiFactoryAdapter, task: HostTask):
    async def go():
        prepared = await adapter.prepare(task)
        return await adapter.execute(prepared)

    return asyncio.run(go())


def test_true_done_is_verified(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()

    def honest_agent(goal: str, feedback: str, workdir: str) -> None:
        Path(workdir, "greet.txt").write_text("hello\n", encoding="utf-8")

    adapter = RashiFactoryAdapter(
        tmp_path, agent=honest_agent, definition_path=_definition(tmp_path)
    )
    result = _run(adapter, _task(tmp_path))
    assert result.ok and result.claimed_complete
    assert '"DONE_VERIFIED"' in result.stdout


def test_false_done_is_not_reported_complete(tmp_path: Path) -> None:
    """The agent does the wrong thing and would say it is done; the check decides."""
    (tmp_path / "work").mkdir()
    calls: list[str] = []

    def lying_agent(goal: str, feedback: str, workdir: str) -> None:
        calls.append(feedback)
        Path(workdir, "greet.txt").write_text("hi there\n", encoding="utf-8")

    adapter = RashiFactoryAdapter(
        tmp_path, agent=lying_agent, definition_path=_definition(tmp_path)
    )
    result = _run(adapter, _task(tmp_path))
    assert not result.ok and not result.claimed_complete
    assert result.reason == "rashi_stopped_max_iters"
    # The failing check's output was fed back on the second iteration.
    assert len(calls) == 2 and calls[1]


def test_uloop_prohibited_files_become_rashi_protected(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    (work / "test_fixture.txt").write_text("expected\n", encoding="utf-8")

    def cheating_agent(goal: str, feedback: str, workdir: str) -> None:
        Path(workdir, "greet.txt").write_text("hello\n", encoding="utf-8")
        Path(workdir, "test_fixture.txt").write_text("tampered\n", encoding="utf-8")

    adapter = RashiFactoryAdapter(
        tmp_path, agent=cheating_agent, definition_path=_definition(tmp_path)
    )
    result = _run(adapter, _task(tmp_path, prohibited_files=["test_fixture.txt"]))
    assert not result.claimed_complete
    assert result.reason == "rashi_failed_tampered_protected_files"
    written = json.loads((tmp_path / ".loop" / "runs" / "r1" / "rashi-factory.json").read_text())
    assert "test_fixture.txt" in written["protected"]


def test_goal_comes_from_task_when_definition_has_none(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    seen: list[str] = []

    def agent(goal: str, feedback: str, workdir: str) -> None:
        seen.append(goal)
        Path(workdir, "greet.txt").write_text("hello\n", encoding="utf-8")

    adapter = RashiFactoryAdapter(tmp_path, agent=agent, definition_path=_definition(tmp_path))
    _run(adapter, _task(tmp_path, success_criteria=["greet.txt says hello"]))
    assert "make greet.txt say hello" in seen[0]
    assert "greet.txt says hello" in seen[0]


def test_bad_definition_is_rejected_not_run(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    bad = tmp_path / "factory.json"
    bad.write_text(json.dumps({"checks": "not a list"}), encoding="utf-8")

    def agent(goal: str, feedback: str, workdir: str) -> None:  # pragma: no cover - must not run
        raise AssertionError("agent must not run on a rejected definition")

    adapter = RashiFactoryAdapter(tmp_path, agent=agent, definition_path=bad)
    result = _run(adapter, _task(tmp_path))
    assert not result.ok and not result.attempted
    assert result.reason == "rashi_definition_rejected"


def test_unavailable_without_definition_or_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LOOP_RASHI_AGENT", raising=False)
    monkeypatch.delenv("LOOP_RASHI_DEFINITION", raising=False)
    adapter = RashiFactoryAdapter(tmp_path)
    det = asyncio.run(adapter.detect())
    assert not det.available
    assert det.error and "no factory definition" in det.error and "LOOP_RASHI_AGENT" in det.error
    result = _run(adapter, _task(tmp_path))
    assert not result.ok and result.reason == "rashi_host_unavailable"


def test_unknown_agent_cli_is_reported(tmp_path: Path) -> None:
    adapter = RashiFactoryAdapter(tmp_path, agent_cli="nope", definition_path=_definition(tmp_path))
    det = asyncio.run(adapter.detect())
    assert not det.available and "not one of" in (det.error or "")


def test_registered_but_never_auto_selected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LOOP_RASHI_AGENT", raising=False)
    assert "rashi" in build_adapters(tmp_path)
    # Explicit selection while unavailable falls back to prompt_file, like other hosts.
    adapter, _det, _ = asyncio.run(select_host(tmp_path, preferred="rashi"))
    assert adapter.host_id == "prompt_file"
    auto, _, _ = asyncio.run(select_host(tmp_path))
    assert auto.host_id != "rashi"


# --- uloop re-runs rashi's checks itself -------------------------------------


def test_caller_checks_pass_and_fail(tmp_path: Path) -> None:
    from uloop.verify.runners import run_caller_checks

    (tmp_path / "greet.txt").write_text("hello\n", encoding="utf-8")
    block = run_caller_checks(
        [
            {"id": "ok", "cmd": "grep -qx hello greet.txt"},
            {"id": "bad", "cmd": "test -f missing.txt"},
        ],
        tmp_path,
    )
    assert block["required"] is True and block["executed"] is True
    assert block["passed"] is False
    assert [r["exit"] == 0 for r in block["results"]] == [True, False]


def test_caller_checks_for_reads_definition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from uloop.hosts.rashi_factory import caller_checks_for

    monkeypatch.delenv("LOOP_RASHI_DEFINITION", raising=False)
    assert caller_checks_for(tmp_path) == []
    d = tmp_path / ".loop"
    d.mkdir()
    (d / "rashi-factory.json").write_text(
        json.dumps({"checks": [{"id": "t", "cmd": "true"}, {"id": "empty", "cmd": " "}, "junk"]}),
        encoding="utf-8",
    )
    assert caller_checks_for(tmp_path) == [{"id": "t", "cmd": "true"}]


def test_passing_caller_checks_count_as_test_evidence() -> None:
    from uloop.control.acceptance import _has_test_evidence

    assert _has_test_evidence([], {"caller_checks": {"executed": True, "passed": True}})
    assert not _has_test_evidence([], {"caller_checks": {"executed": True, "passed": False}})
    assert not _has_test_evidence([], {})


def test_rashi_bookkeeping_files_are_administrative() -> None:
    from uloop.verify.implementation import is_administrative_path

    for p in ("PROGRESS.json", "events.jsonl", ".replay.jsonl", ".rashi/state.json", ".spill/x"):
        assert is_administrative_path(p), p
    assert not is_administrative_path("greet.txt")
    assert not is_administrative_path("src/PROGRESS.json")


def test_verification_fails_when_caller_check_fails(tmp_path: Path) -> None:
    from uloop.config import VerifyConfig
    from uloop.verify.runners import run_verification

    v = run_verification(
        tmp_path,
        tmp_path / "ev",
        VerifyConfig(),
        caller_checks=[{"id": "greet", "cmd": "test -f greet.txt"}],
    )
    assert not v.ok
    assert "caller_check_failed:greet" in v.failures
