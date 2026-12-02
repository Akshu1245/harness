"""Credential scrubbing: an agent process gets only the key its own model call needs."""
import os

from rashi import scrub_env
from rashi.orchestrate import CliAgent

BASE = {
    "PATH": "/usr/bin",
    "KENARI_API_KEY": "k1",
    "OPENROUTER_API_KEY": "k2",
    "OPENAI_API_KEY": "k3",
    "ANTHROPIC_API_KEY": "k4",
    "GITHUB_TOKEN": "t1",
    "AWS_SECRET_ACCESS_KEY": "a1",
    "MY_DB_PASSWORD": "p1",
    "EDITOR": "vim",
}


def test_scrub_strips_all_credentials_by_default():
    env = scrub_env.agent_env(base=BASE)
    assert env == {"PATH": "/usr/bin", "EDITOR": "vim"}


def test_scrub_keeps_only_the_clis_own_key():
    env = scrub_env.agent_env(cli="codex", base=BASE)
    assert env.get("OPENAI_API_KEY") == "k3"
    assert "ANTHROPIC_API_KEY" not in env and "KENARI_API_KEY" not in env
    assert "GITHUB_TOKEN" not in env


def test_suffix_patterns_catch_unknown_providers():
    env = scrub_env.agent_env(base={"SOME_NEW_PROVIDER_API_KEY": "x", "HOME": "/h"})
    assert "SOME_NEW_PROVIDER_API_KEY" not in env and env.get("HOME") == "/h"


def test_explicit_keep_wins():
    env = scrub_env.agent_env(keep=("KENARI_API_KEY",), base=BASE)
    assert env.get("KENARI_API_KEY") == "k1" and "OPENAI_API_KEY" not in env


def test_cliagents_env_is_scrubbed(tmp_path, monkeypatch):
    monkeypatch.setenv("KENARI_API_KEY", "k-live")
    monkeypatch.setenv("OPENAI_API_KEY", "o-live")
    captured = {}

    class FakeProc:
        returncode = 0
        stdout = stderr = ""

    def fake_run(argv, **kw):
        captured.update(kw)
        return FakeProc()

    monkeypatch.setattr("rashi.orchestrate.subprocess.run", fake_run)
    CliAgent(["codex", "run", "{prompt}"])("goal", "", str(tmp_path))
    env = captured["env"]
    assert env.get("OPENAI_API_KEY") == "o-live"      # codex's own key survives
    assert "KENARI_API_KEY" not in env                 # everything else is stripped


def test_cliagents_scrub_off_inherits(monkeypatch, tmp_path):
    monkeypatch.setenv("KENARI_API_KEY", "k-live")
    agent = CliAgent(["codex"], scrub=False)
    assert agent.env is None  # subprocess inherits the full environment
