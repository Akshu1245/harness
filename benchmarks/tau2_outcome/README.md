# Outcome check on real agent runs: tau2-bench

Does checking state catch false "done" claims that the agent's own report misses? Measured on the
public tau2-bench result files (Sierra Research, MIT): airline and retail, claude-3-7-sonnet and
gpt-4.1, 4 trials each, 1,312 runs. Ground truth is the benchmark's reward (1 = task really done).

**What ran:** a state-diff adaptation (`adapter.py`). The result files have no final database dump, so
the evidence is the environment's own responses to write calls. Verdicts follow `rashi/outcome.py`
(VERIFIED / CONTRADICTED / UNVERIFIED, fail closed, extra writes are CONTRADICTED). The file, mail and
calendar code in `rashi/outcome.py` did not run here.

## Results

All 1,312 runs, spec = **the benchmark's own expected writes** (pre-registered in `PREREG.md`):

| Method | false "done" caught | false alarms on true "done" |
|---|---|---|
| Agent's own report | 0 / 329 | 0 / 703 |
| Outcome check, exact list order (pre-registered) | 308 / 329 | 42 / 703 |
| Outcome check, list order ignored (changed after seeing results) | 305 / 329 | 19 / 703 |
| Claude as judge, transcript only, 40-run balanced sample | 10 / 20 | 1 / 20 |

50 sampled tasks (seed 20261217), same 278 "done" claims, spec = **written by a model from the task
text alone** (`specs/`, pre-registered in `PREREG-BLIND.md`, frozen before scoring):

| Method | false "done" caught | false alarms |
|---|---|---|
| Agent's own report | 0 / 102 | 0 / 176 |
| Outcome check, benchmark's expected writes | 98 / 102 | 17 / 176 |
| Outcome check, model-written spec | 92 / 102 | 15 / 176 |

tau2 later corrected the official answer for 5 of those 50 tasks (airline 2, 23, 37; retail 12, 13).
Leaving them out (post-hoc): expected writes 85/89 caught, 9/161 false alarms; model-written 83/89, 8/161.

## Read before quoting
- The first table is near-circular: the reward replays the same expected writes the check uses as its spec.
- The model-written specs came from two Claude sessions that saw the customer scenario, the starting
  database, the policy and the tool code, never the answers, runs or rewards. Afterwards they equalled
  the current official answers on 47 of 50 tasks. tau2 tasks are fully decided by a written policy,
  so this is easier than writing a spec for an open-ended computer task; expect lower numbers there.
- The spec writer saw the simulated customer's full hidden instructions, more than a real checker gets.
- One spec-writing run on 50 tasks: a few runs either way is noise.
- Misses are mostly runs that changed the database correctly but told the customer something wrong;
  state can't see that. Evidence is a recorded tool-response log, so forged evidence was not tested.
- Not covered: AppWorld, OSWorld, real accounts, telecom domain.

## Reproduce (about a minute, no installs)
```sh
sh fetch.sh                                   # 4 result files + 2 task files, pinned commit
python3 -I adapter.py tau2bench/data_tau2_results_final_*.json
python3 -I adapter.py --unordered-lists tau2bench/data_tau2_results_final_*.json
python3 -I score.py                           # first table (judge labels in judge_labels.jsonl)
python3 -I score_blind.py .                   # second table
```
