"""Probe stage: candidate harness edits on the same task, checks as ground truth."""
import json

import pytest

from rashi import probe


def obedient(goal, feedback, workdir):
    """Scripted agent: writes the answer file only when the harness edit tells it to."""
    if "WRITE_THE_FILE" in goal:
        with open(f"{workdir}/answer.txt", "w") as f:
            f.write("42")


def make_spec(tmp_path):
    wd = tmp_path / "base"
    wd.mkdir(exist_ok=True)
    (wd / "seed.txt").write_text("seed")
    return {"goal": "produce answer.txt containing 42",
            "checks": [{"id": "answer", "cmd": "grep -q 42 answer.txt"}],
            "workdir": str(wd), "max_iters": 2}


EDITS = [
    {"name": "plain"},
    {"name": "guided", "prompt_suffix": "\nRule: WRITE_THE_FILE first, then anything else."},
]


def test_checks_pick_the_winning_edit(tmp_path):
    result = probe.run_probe(make_spec(tmp_path), obedient, EDITS, tmp_path / "out")
    assert result["winner"] == "guided"
    by_name = {r["name"]: r for r in result["results"]}
    assert by_name["guided"]["status"] == "DONE_VERIFIED"
    assert by_name["plain"]["failed"] == 1
    on_disk = json.loads((tmp_path / "out" / "probe_results.json").read_text())
    assert on_disk["winner"] == "guided"


def test_each_candidate_gets_an_isolated_copy(tmp_path):
    result = probe.run_probe(make_spec(tmp_path), obedient, EDITS, tmp_path / "out")
    guided_wd = tmp_path / "out" / "guided"
    plain_wd = tmp_path / "out" / "plain"
    assert (guided_wd / "answer.txt").read_text() == "42"
    assert not (plain_wd / "answer.txt").exists()
    assert (guided_wd / "seed.txt").read_text() == "seed"  # starting tree copied
    assert not (tmp_path / "base" / "answer.txt").exists()  # base tree untouched


def test_no_winner_when_everything_fails(tmp_path):
    result = probe.run_probe(make_spec(tmp_path), lambda g, f, w: None,
                             [{"name": "a"}, {"name": "b"}], tmp_path / "out")
    assert result["winner"] is None
    assert all(r["failed"] == 1 for r in result["results"])


def test_rejects_bad_edits(tmp_path):
    with pytest.raises(ValueError):
        probe.run_probe(make_spec(tmp_path), obedient, [], tmp_path / "out")
    with pytest.raises(ValueError):
        probe.run_probe(make_spec(tmp_path), obedient,
                        [{"name": "x"}, {"name": "x"}], tmp_path / "out")
    with pytest.raises(ValueError):
        probe.run_probe(make_spec(tmp_path), obedient,
                        [{"name": "../escape"}], tmp_path / "out")


def test_wrap_agent_combines_prefix_and_suffix():
    seen = []
    probe.wrap_agent(lambda g, f, w: seen.append(g),
                     {"name": "e", "prompt_prefix": "A>", "prompt_suffix": "<Z"})("GOAL", "", ".")
    assert seen == ["A>GOAL<Z"]
