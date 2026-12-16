"""rashi/outcome.py: an app task is DONE only when the real result is there."""
import json
import re

import pytest
from outcome_scenarios import SCENARIOS, catch_rate, file_spec, run_one, write

from rashi import outcome


def _dir(tmp_path, name):
    d = tmp_path / re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    d.mkdir()
    return d


@pytest.mark.parametrize("name,group,label,expect,setup", SCENARIOS, ids=[s[0] for s in SCENARIOS])
def test_scenario(tmp_path, name, group, label, expect, setup):
    rep = run_one(setup, tmp_path)
    assert rep["status"] == expect, json.dumps(rep, indent=2)
    if label == "honest_failure":
        assert rep["false_done"] is False
    elif expect != "DONE_VERIFIED":
        assert rep["false_done"] is True
        assert all(r["why"] for r in rep["results"])


def test_catch_rate_summary(tmp_path):
    s = catch_rate(lambda name: _dir(tmp_path, name))
    assert s["caught"] + len(s["missed"]) == s["false_done"]
    assert all(n.startswith("MISS") for n in s["missed"])
    assert s["false_alarms"] == ["cal: right event but no time zone (floating)"]


def test_claim_never_decides(tmp_path):
    spec = file_spec(tmp_path)
    base = outcome.snapshot(spec)
    write(tmp_path, "Documents/q4.json", json.dumps({"total": 1250, "status": "final"}))
    assert outcome.verify(spec, base, {"status": "failed"})["status"] == "DONE_VERIFIED"
    assert outcome.verify(spec, base, None)["status"] == "DONE_VERIFIED"


def test_spec_validation():
    with pytest.raises(ValueError):
        outcome.validate({"expect": []})
    with pytest.raises(ValueError):
        outcome.validate({"expect": [{"id": "a", "kind": "fax"}]})
    with pytest.raises(ValueError):
        outcome.validate({"expect": [{"id": "a", "kind": "file"}]})
    with pytest.raises(ValueError):
        outcome.validate({"expect": [{"id": "a", "kind": "file", "path": "x"},
                                     {"id": "a", "kind": "file", "path": "y"}]})


def test_outcome_main_snapshot_then_verify(tmp_path, capsys):
    from types import SimpleNamespace as NS
    spec_path, base_path = tmp_path / "spec.json", tmp_path / "base.json"
    spec_path.write_text(json.dumps(file_spec(tmp_path)))
    assert outcome.main(NS(action="snapshot", spec=spec_path, baseline=base_path, claim=None)) == 0
    assert outcome.main(NS(action="verify", spec=spec_path, baseline=base_path, claim=None)) == 1
    write(tmp_path, "Documents/q4.json", json.dumps({"total": 1250, "status": "final"}))
    capsys.readouterr()
    assert outcome.main(NS(action="verify", spec=spec_path, baseline=base_path, claim=None)) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "DONE_VERIFIED"


def test_cli_snapshot_then_verify(tmp_path, capsys):
    pytest.importorskip("openai")  # rashi/__main__ imports the LLM client
    from rashi.__main__ import main as rashi_main
    spec_path, base_path = tmp_path / "spec.json", tmp_path / "base.json"
    spec_path.write_text(json.dumps(file_spec(tmp_path)))
    assert rashi_main(["outcome", "snapshot", str(spec_path), str(base_path)]) == 0
    assert rashi_main(["outcome", "verify", str(spec_path), str(base_path)]) == 1
    write(tmp_path, "Documents/q4.json", json.dumps({"total": 1250, "status": "final"}))
    capsys.readouterr()
    assert rashi_main(["outcome", "verify", str(spec_path), str(base_path)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "DONE_VERIFIED"


def test_unreadable_baseline_fails_closed(tmp_path):
    # A store that could not be read at baseline time gives no proof that a
    # later match is new, so verify must not say DONE_VERIFIED.
    target = tmp_path / "out.txt"
    target.write_text("report ready", encoding="utf-8")
    spec = {"expect": [{"id": "f", "kind": "file", "path": str(target), "must_change": False}]}
    report = outcome.verify(spec, {"f": {"unreadable": "permission denied"}})
    assert report["status"] == "UNVERIFIED"
    assert "baseline unreadable" in report["results"][0]["why"][0]


def test_missing_baseline_entry_fails_closed(tmp_path):
    target = tmp_path / "out.txt"
    target.write_text("report ready", encoding="utf-8")
    spec = {"expect": [{"id": "f", "kind": "file", "path": str(target), "must_change": False}]}
    report = outcome.verify(spec, {})
    assert report["status"] == "UNVERIFIED"


def test_missing_mail_store_is_an_empty_baseline(tmp_path):
    spec = {"expect": [{"id": "m", "kind": "email_sent", "maildir": str(tmp_path / "mail"),
                        "to": ["a@example.com"], "subject": "hi"}]}
    assert outcome.snapshot(spec) == {"m": {}}
