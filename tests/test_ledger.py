"""Run ledger: append-only per-iteration audit trail across runs and resumes."""
import json

from rashi import ledger
from rashi.loop import run_loop


def noop(goal, feedback, workdir):
    pass


def test_records_iterations_and_final_status(tmp_path):
    wd = tmp_path / "w"
    spec = {"goal": "g", "checks": [{"id": "c", "cmd": "exit 1"}],
            "workdir": str(wd), "max_iters": 2, "run_id": "run-x"}
    status, _log = run_loop(spec, noop)
    assert status == "STOPPED_MAX_ITERS"
    lines = [json.loads(l) for l in (wd / ".rashi" / "ledger.jsonl").read_text().splitlines()]
    iters = [l for l in lines if l["kind"] == "iter"]
    assert [l["iter"] for l in iters] == [1, 2]
    assert all(l["run_id"] == "run-x" for l in lines)
    final = [l for l in lines if l["kind"] == "status"][-1]
    assert final["status"] == "STOPPED_MAX_ITERS" and final["iters"] == 2


def test_default_run_id_is_spec_identity(tmp_path):
    wd = tmp_path / "w"
    spec = {"goal": "g", "checks": [{"id": "c", "cmd": "exit 0"}], "workdir": str(wd)}
    run_loop(spec, noop)
    summary = ledger.runs(str(wd))
    assert len(summary) == 1 and len(next(iter(summary))) == 12
    assert next(iter(summary.values()))["status"] == "DONE_VERIFIED"


def test_resume_appends_to_same_run(tmp_path):
    wd = tmp_path / "w"
    spec = {"goal": "g", "checks": [{"id": "c", "cmd": "exit 1"}],
            "workdir": str(wd), "max_iters": 1}
    run_loop(spec, noop)
    run_loop(dict(spec, max_iters=2), noop)  # resumes STOPPED_MAX_ITERS, one more iteration
    lines = (wd / ".rashi" / "ledger.jsonl").read_text().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert kinds.count("iter") == 2 and kinds.count("status") == 2


def test_runs_skips_corrupt_lines(tmp_path):
    dest = tmp_path / ".rashi"
    dest.mkdir()
    (dest / "ledger.jsonl").write_text(
        '{"run_id":"a","kind":"iter","ts":1}\nnot-json\n'
        '{"run_id":"a","kind":"status","status":"DONE_VERIFIED","ts":2}\n')
    summary = ledger.runs(str(tmp_path))
    assert summary["a"]["iters"] == 1 and summary["a"]["status"] == "DONE_VERIFIED"


def test_ledger_never_breaks_a_run(tmp_path, monkeypatch):
    wd = tmp_path / "w"
    monkeypatch.setattr("rashi.ledger.open",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("disk gone")),
                        raising=False)
    spec = {"goal": "g", "checks": [{"id": "c", "cmd": "exit 0"}], "workdir": str(wd)}
    status, _ = run_loop(spec, noop)
    assert status == "DONE_VERIFIED"
