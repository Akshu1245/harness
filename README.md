# Rashi Harness

Experimental multi-model coding harness. Status: **early prototype**. This README lists only what exists in the code today.

## What works now (tested, see `tests/`)
- `rashi/loop.py`: a verified loop. A task is DONE only when its check commands exit 0. The model's own claim of "done" is ignored. Protected files (specs, tests) are hash-checked every iteration and after the checks run; changing them fails the run. State is written to `PROGRESS.json`; an unfinished run can resume only when goal/checks/protected-path identity and protected content match, with retained failure feedback. A regression can restore modified/deleted files and remove additions from a bounded per-step stash. Incomplete recovery stops; rollback rejects symlink paths, but is not race-proof against hostile concurrent processes. Stops on max iterations or time. Every run writes what happened (done/rollback/stall) to `.rashi/memory.jsonl` and the next brainstorm/spec in that workdir reads it back as context. Checks can run sandboxed (bwrap: read-only system, writable workdir, no network) with `sandbox: True` or RASHI_SANDBOX=1.
- `rashi/fleet.py` + `rashi/orchestrate.py` + `rashi/build.py`: detects installed agent CLIs (Codex, Claude Code, OpenCode, Aider, Factory Droid, Gemini), tests readiness and prints fixes, then one press (`build.one_press`) specs, splits, and distributes tasks across ready agents - each task verified by the loop in its own subdirectory. See `docs/ORCHESTRATION.md`.
- `rashi/factory.py` (`rashi factory factory.json DIR`): software-factory mode. A factory.json is the code-defined loop: goal, acceptance checks, protected fixtures, bounds, git mode, optional agent review. Each iteration the coding agent writes, check exit codes decide, the tree is committed to local git, and an optional reviewer agent reads the committed diff and ACCEPTs or REJECTs (a rejection goes back to the coding agent as feedback). DONE_VERIFIED only when every check exits 0 and the reviewer accepts; otherwise an honest FAILED_*/STOPPED_* status. The definition may declare `artifacts`: previewable outputs (an HTML app, a doc) the run must produce; a DONE loop missing one reports FAILED_ARTIFACT_MISSING. `rashi preview DIR` opens the result on 127.0.0.1: a workdir with app.py runs as a real live Streamlit app (Apache-2.0, the same stack E2B's open artifacts clone uses for app output), anything else is served as static files; nothing is uploaded. Local only: no push, no merge, no provider key needed. Tested offline with scripted agents and reviewers; a live factory run with a real coding CLI is still unverified.
- `rashi/rules.py`: the ponytail (smallest complete change) and no-ai-slop rules, always consulted by the planner/coder/reviewer prompts.
- `rashi/llm_agent.py`: edit step through any OpenAI-compatible gateway. Free-tier gateways only by default; a paid model on your own key is an explicit opt-in (`RASHI_ALLOW_PAID=1` / `allow_paid=True`), refused otherwise. Writes are confined to the work directory and cannot touch protected paths. Explabs (Experiential Labs) allowlists only verified-free ids: `ergo-1.0:free` (Amazon Ergo 1.1T MoE, verified live 2026-12-03 with a full loop run: DONE_VERIFIED, cost 0.0) and `gpt-6-luna` (2026-12-02). Default routing (measured 2026-12-03): coding work goes to `ergo-1.0:free` (8/8 hidden multi-file tests, 3-4x faster and fewer tokens than the next free model); open-ended/research work goes to kenari `ernie-5-5-flash-preview:free` (ergo returned zero output at 16384 tokens on open-ended research). Ergo token floors are enforced in code: 900+ for loop edits, 32768 for open-ended calls.
- `rashi/intake.py` (`rashi ask "idea"`): paste an idea refined elsewhere, get ALL clarifying questions in one numbered multiple-choice batch; answer inline (`--answers`) or copy the batch into your own AI and bring answers back.
- `rashi/scrub_env.py`: per-agent credential scrubbing (pattern adapted from Google Harness2's SCRUB_ENV, reimplemented). Every CLI agent and reviewer the harness spawns gets ONLY the key its own model call needs; all other provider keys, cloud tokens and host credentials are stripped from its environment. Default-on in `CliAgent` and the factory reviewer (`scrub=False` opts out for a CLI that needs full inheritance). Covers the "CLI agents are not confined by the check sandbox" side channel.
- `rashi/ledger.py`: append-only run audit trail (design adapted from Harness2's run ledger, reimplemented). Every iteration, rollback and final status lands in `.rashi/ledger.jsonl` under a run id; resumed runs append to the same id. `ledger.runs(DIR)` summarizes what happened across runs. A ledger write failure never fails a run. PROGRESS.json still owns resume; the ledger owns "what actually happened, in order".
- `rashi/probe.py` (`rashi probe SPEC EDITS.json DIR --agent codex`): probe stage adapted from Harness2's Propose-Probe-Compose, with one upgrade - our check exit codes are the ground truth their version lacks. Try candidate harness edits (prompt prefix/suffix variants) on the SAME task, each in an isolated copy of the tree; the winner is the edit that leaves the fewest checks failing. Proposing the edits is the caller's job. Zero spend with a scripted agent or a free model.
- Guard rails adapted from the DeepSeek Harness source (patterns reimplemented, no code copied): repeat/no-progress loop warning, per-check timeouts, 429 retry with backoff, read-before-edit (refuses to clobber a file changed since the model saw it), spill files for oversized check output, and RASHI_RECORD=1 run recording with keyless replay (`rashi/replay.py`).
- Never-lie rule (`rashi/rules.py` NEVER_LIE): no prompt in the harness may claim done/complete unless checks exited 0; partial work is reported as partial. Statuses are `DONE_VERIFIED` only on exit codes, else `INCOMPLETE`/the failure name.
- `rashi/outcome.py` (`rashi outcome snapshot|verify SPEC BASELINE`): outcome check for app tasks with no test suite. The agent's "done" is ignored; the real result is read instead: a file on disk, a sent mail (Sent Maildir plus a server-side transport log), or a calendar event (.ics directory), each compared with a baseline taken before the run. Verdicts VERIFIED / CONTRADICTED / UNVERIFIED; status DONE_VERIFIED only when all are VERIFIED. Local stores only. On 1,312 public tau2-bench agent runs the agents' own reports caught 0 of 329 false "done" claims; a state check caught 305/329 (19/703 false alarms) with the benchmark's own expected states as its spec, and 92/102 (15/176) on a 50-task sample with a spec a model wrote from the task text alone (state-diff adaptation, not the file/mail/calendar code; see `benchmarks/tau2_outcome/`). On its own hand-written scenarios: 28/32 caught, 1/5 false alarms. Try it: `PYTHONPATH=. python examples/outcome-check/demo.py`. Limits in `docs/OUTCOME_CHECK.md`.
- `autonomous_loop_engine.py`: the older two-stage build + cross-review demo. Its approval gate now fails closed (error or missing field = not approved) and empty/refusal output is rejected.
- `rashi_cloud_runner.py`: cloud browser worker. Needs a bearer token, binds to localhost, and only fetches public http(s) URLs.
- `rakshex-core/`: Rust prototype of a daily spend breaker and model catalog. **The breaker is not connected to anything yet** and the websocket telemetry is demo data.

### A real factory run

![War room on a real factory run: the reviewer accepted iteration 1 and the loop ended DONE_VERIFIED](docs/screenshots/factory-warroom.png)

The war room event stream of a real `rashi factory factory.json . --agent codex --reviewer ... --yes` run: definition hash recorded, checks passed, the reviewer accepted the committed diff, status DONE_VERIFIED. The run declared `artifacts: [app.py]`, and [this is that artifact: a real running Streamlit app served by `rashi preview`](docs/screenshots/factory-streamlit-app.png), the artifacts-style live-app output ([static files preview too](docs/screenshots/factory-preview.png)). The coding agent in this capture is a scripted stand-in CLI; a live model-driven factory run is still unverified.

## uloop: the merged OpenLoop control plane (`src/uloop`, CLI `loop`)

OpenLoop (Akshu1245/openloop @ 347649c) now lives here as the `uloop` package. `rashi/loop.py` stays the runtime loop that closes a task on exit codes. `uloop` adds the control plane around it: worktree-per-job with merge-back and conflict reporting, phases, budgets and approvals, git evidence and anti-cheat checks on diffs, secret redaction in verifier output, capability-probed host adapters (Claude Code, Codex, Gemini, OpenCode, Aider and others), and a governed evolution queue (propose, benchmark, promote, roll back). Its docs are in `docs/uloop/`.

Tested: `tests/uloop` runs alongside rashi's suite (728 tests in all, uloop coverage about 75%).

### Running rashi's verified loop from `loop` (`--host rashi`)

`loop start --host rashi` runs `rashi.factory.run_factory` inside uloop's worktree. Put a rashi factory definition at `.loop/rashi-factory.json` (or point `LOOP_RASHI_DEFINITION` at one) and pick the agent CLI with `LOOP_RASHI_AGENT` (any name in `rashi.orchestrate.CLI_TEMPLATES`: codex, claude, claude-safe, opencode, aider, droid, gemini). `claude-safe` runs Claude Code with `--permission-mode acceptEdits`: it may edit files but gets no shell and no permission check is skipped, which is enough because rashi and uloop run the checks themselves. Its prompt goes in on stdin, so it also works through the `claude.cmd` shim npm installs on Windows (a prompt passed as an argument through a `.cmd` shim is refused, because cmd.exe would cut it at the first newline):

```json
{"checks": [{"id": "greet", "cmd": "grep -qx hello greet.txt"}], "git": false, "max_iters": 3}
```

```
LOOP_RASHI_AGENT=codex loop start --goal "create greet.txt containing hello" --host rashi --path .
```

The goal comes from `--goal` when the definition has none, and uloop's prohibited files are added to rashi's protected files. uloop does not take rashi's `DONE_VERIFIED` on trust: it re-runs the definition's checks itself in the worktree and again at final verification, as a required `caller_checks` block, so a run is only complete when those commands exit 0 there. The host is opt-in and is never auto-selected. Tested with fake agent CLIs (honest, says done without doing it, does it wrong); not yet run end to end with a real model. To run it with a real one, on a machine where the CLI is installed and signed in: `python scripts/rashi_host_smoke.py` (Claude Code, `claude-safe`) or `--agent codex`. It builds a throwaway git project, asks for greet.txt containing hello, and prints PASS only when uloop's verification is ok, its own re-run of the check passed in the worktree and final passes, and the file is in the run's worktree. uloop leaves the worktree for you to merge; it does not copy the result into the project.

## Still partial or not built

Full coding-agent sandbox isolation, verified model-role/default selection, real-model DSH/UI
completion, a branded EXE/APK release, phone pairing on the user's hardware, live voice, and a
production backend remain unverified or not built. Repo map, bounded rollback/resume, advisory
council, local memory, public-benchmark adapters and the DSH/MCP tool bridges exist; their limits
are listed below and in `docs/GAPS_FOUND.md`. No whole-product readiness claim.

For the local DSH browser UI with Rashi pre-wired, use the [developer installer](docs/LOCAL_INSTALL.md):
`bash scripts/install_dsh.sh`. It creates no cloud resource and makes no model call.

## Install and run it
```bash
pip install .                    # or: pip install git+https://github.com/Akshu1245/harness
rashi fleet                      # which agent CLIs are ready on this machine
KENARI_API_KEY=... rashi bench   # live benchmark on a free model (free gateways only)
rashi ask "idea"                 # one batch of clarifying questions before a build
rashi warroom /tmp/rashi-bench   # live event-stream UI for a run directory
rashi drift spec.md .              # EGM drift report: spec paths missing from the code (exit 1 on drift)
rashi council "question"          # debate + vote across configured free gateways (advisory)
rashi research "topic"            # most-starred OSS for a topic, GitHub API, keyless (rashi build --research feeds it into the brief)
rashi mcp                         # MCP stdio server: agent CLIs call rashi tools directly (no dependencies)
```
Develop from a clone:
```bash
pip install -r requirements-dev.txt
python -m pytest -q tests        # the test suite
python -m rashi fleet            # which agent CLIs are installed and ready
python -m rashi build "build X" workdir   # one press: spec -> approve -> distribute -> verify
python -m rashi warroom workdir  # live event stream UI on http://127.0.0.1:8765
python -m rashi drift spec.md workdir   # spec-vs-code drift report, no key needed
python -m rashi factory factory.json dir  # code-defined loop: write, check, commit, review, feedback
python -m rashi preview dir        # serve the artifacts a factory run produced, 127.0.0.1 only
```
`build` needs one free provider key in the environment (KENARI_API_KEY first) for spec drafting; the coding is done by the CLI agents `fleet` found ready.

## Outcome check: catch a false "done" on app tasks
An agent saying "done" is a claim. `rashi outcome` checks the result instead: write what must exist
before the run, take a baseline, let the agent work, then verify. The claim never decides.
```bash
rashi outcome snapshot spec.json base.json            # before the agent runs
rashi outcome verify spec.json base.json --claim claim.json   # exit 0 only on DONE_VERIFIED
PYTHONPATH=. python examples/outcome-check/demo.py   # 30-line demo: right file vs wrong total
```
| Measured | false "done" caught | false alarms |
|---|---|---|
| Agent's own report, 1,312 tau2-bench runs | 0 / 329 | 0 / 703 |
| State check, spec = benchmark's expected states | 305 / 329 | 19 / 703 |
| State check, spec written by a model from task text (50-task sample) | 92 / 102 | 15 / 176 |

The tau2 runs used a state-diff adaptation, not the file/mail/calendar code; the first spec is the
benchmark's own answer, so that row is near-circular. Checks: files, a sent mail (Maildir plus a server
transport log), calendar events (.ics). No IMAP or Google adapters yet. Details and reproduction:
`docs/OUTCOME_CHECK.md`, `benchmarks/tau2_outcome/`.

## Keys
Copy `.env.example` to `.env` and fill it. Never commit keys; `tests/test_phase0.py` fails if a known key pattern appears in the tree.

## Models
Model IDs differ per gateway; list them with the gateway's `/v1/models` before use. Some IDs in older scripts (for example `...:free` suffixes) did not match the gateway lists on 2026-11-12. Manual live probes (including the ones that call paid endpoints) live in `probes/`; paid probes refuse to run unless `RASHI_ALLOW_PAID_PROBES=1`.

## Team
Built by the RaksHex team. Names and roles to be confirmed.

## License
MIT. See `LICENSE`.

## Verification limits

The product is partially built. DSH and MCP now have exact-generated-plan approval handshakes, tested with local deterministic agents. DSH uses native one-shot approval; MCP requires client form elicitation and refuses unsupported clients. Neither has a full real-model UI-to-build proof. CLI-agent invocation templates remain unverified against real installations. Council has offline fake-member tests, not a verified 16-model run. Research finds candidates; it does not vet them. Optional bwrap applies to checks only, is not a secrets-isolation boundary, and fails closed when requested but unavailable. Tracing is local JSONL, not hosted telemetry. See docs/GAPS_FOUND.md for current corrections.

## Public benchmark adapter

`rashi public-bench --data /path/to/HumanEval.jsonl.gz --limit 3 --self-test --out calibration.json` runs isolated evaluator calibration, not a model benchmark. `--samples FILE` grades one completion per task; `--generate` explicitly uses the configured free default model and saves samples. Requires Linux bwrap; no unsandboxed fallback. This custom subset is not an official leaderboard score or proof of whole-product readiness. See [the vetted benchmark plan](docs/PUBLIC_BENCHMARKS.md).
