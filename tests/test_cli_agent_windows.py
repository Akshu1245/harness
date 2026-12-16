"""CliAgent: prompt on stdin for placeholder-free templates (claude-safe), and Windows
launching (npm .cmd shims are resolved, and an argument cmd.exe would cut or
reinterpret is refused instead of running a damaged command)."""
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

from rashi import orchestrate, scrub_env
from rashi.orchestrate import CLI_TEMPLATES, CliAgent


class _Proc:
    returncode = 0
    stdout = stderr = ""


@pytest.fixture
def captured(monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"], seen["kw"] = argv, kw
        return _Proc()

    monkeypatch.setattr("rashi.orchestrate.subprocess.run", fake_run)
    return seen


def test_claude_safe_keeps_permission_checks():
    argv = CLI_TEMPLATES["claude-safe"]
    assert argv[:2] == ["claude", "-p"]
    assert "--permission-mode" in argv and "acceptEdits" in argv
    assert "--dangerously-skip-permissions" not in argv
    assert not any("{prompt}" in a for a in argv)


def test_placeholder_free_template_sends_prompt_on_stdin(captured, tmp_path):
    CliAgent.for_cli("claude-safe")("make x", "C1 failed", str(tmp_path))
    assert captured["argv"] == CLI_TEMPLATES["claude-safe"]
    prompt = captured["kw"]["input"]
    assert "make x" in prompt and "C1 failed" in prompt


def test_placeholder_template_keeps_prompt_in_argv(captured, tmp_path):
    CliAgent.for_cli("codex")("make x", "", str(tmp_path))
    assert captured["kw"]["input"] is None
    assert any("make x" in a for a in captured["argv"])


def test_windows_resolves_cmd_shim_for_stdin_template(monkeypatch, captured, tmp_path):
    monkeypatch.setattr(orchestrate, "os", types.SimpleNamespace(name="nt"))
    monkeypatch.setattr(orchestrate.shutil, "which", lambda name: rf"C:\npm\{name}.cmd")
    CliAgent.for_cli("claude-safe")("line one", "line two\nwith & and %PATH%", str(tmp_path))
    assert captured["argv"][0] == r"C:\npm\claude.cmd"
    assert captured["argv"][1:] == CLI_TEMPLATES["claude-safe"][1:]
    assert "%PATH%" in captured["kw"]["input"]  # untouched, never seen by cmd.exe


def test_windows_refuses_prompt_argv_through_cmd_shim(monkeypatch, captured, tmp_path):
    monkeypatch.setattr(orchestrate, "os", types.SimpleNamespace(name="nt"))
    monkeypatch.setattr(orchestrate.shutil, "which", lambda name: rf"C:\npm\{name}.cmd")
    with pytest.raises(RuntimeError, match="claude-safe"):
        CliAgent.for_cli("codex")("goal", "", str(tmp_path))  # prompt holds a newline
    assert "argv" not in captured  # nothing was launched


def test_windows_native_exe_passes_prompt_argv(monkeypatch, captured, tmp_path):
    monkeypatch.setattr(orchestrate, "os", types.SimpleNamespace(name="nt"))
    monkeypatch.setattr(orchestrate.shutil, "which", lambda name: rf"C:\bin\{name}.exe")
    CliAgent.for_cli("codex")("goal", "", str(tmp_path))
    assert captured["argv"][0] == r"C:\bin\codex.exe"


def test_windows_unresolved_name_is_left_as_is(monkeypatch):
    monkeypatch.setattr(orchestrate.shutil, "which", lambda name: None)
    assert orchestrate._windows_argv(["claude", "-p"]) == ["claude", "-p"]


def test_posix_argv_is_not_rewritten(monkeypatch, captured, tmp_path):
    monkeypatch.setattr(orchestrate, "os", types.SimpleNamespace(name="posix"))
    monkeypatch.setattr(orchestrate.shutil, "which", lambda name: "/elsewhere/" + name)
    CliAgent.for_cli("claude-safe")("g", "", str(tmp_path))
    assert captured["argv"][0] == "claude"


def test_claude_keeps_its_own_oauth_token():
    base = {"CLAUDE_CODE_OAUTH_TOKEN": "t", "OPENAI_API_KEY": "o"}
    assert scrub_env.agent_env(cli="claude", base=base) == {"CLAUDE_CODE_OAUTH_TOKEN": "t"}
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in scrub_env.agent_env(cli="codex", base=base)


@pytest.mark.skipif(os.name == "nt", reason="the stand-in agent is a POSIX shell script")
@pytest.mark.parametrize("mode, want", [("honest", 0), ("liar", 1)])
def test_smoke_script_end_to_end_with_stand_in_claude(tmp_path, mode, want):
    """scripts/rashi_host_smoke.py with a stand-in `claude` that reads its prompt
    on stdin: an honest one passes, one that only says done fails."""
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "claude"
    act = "printf 'hello\\n' > greet.txt" if mode == "honest" else "true"
    stub.write_text("#!/bin/sh\nprompt=$(cat)\n"
                    'case "$prompt" in *greet.txt*) ;; *) exit 9;; esac\n'
                    f"{act}\necho done\n")
    stub.chmod(0o755)
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, PATH=f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}",
               TMPDIR=str(tmp_path))
    env["PYTHONPATH"] = os.pathsep.join([str(root), str(root / "src"), env.get("PYTHONPATH", "")])
    p = subprocess.run([sys.executable, str(root / "scripts" / "rashi_host_smoke.py")],
                       env=env, capture_output=True, text=True, timeout=600, check=False)
    assert p.returncode == want, p.stdout[-2000:] + p.stderr[-2000:]
    assert ("PASS" in p.stdout) is (want == 0)
