# Pre-registration: blind specs (written 2026-12-16, before any spec or score exists)

Question: how much of the oracle-spec catch rate (308/329 exact, 305/329 order-insensitive) survives
when the expected writes are written by a model from the task text alone?

Sample: 25 airline + 25 retail tasks, drawn with random.Random(20261217) from the tau2-bench task files.
Runs scored: every run of those 50 tasks in the 4 public result files (claude-3-7-sonnet, gpt-4.1 x airline, retail).

Spec writer sees only: data/<domain>_tasks_blind.json (task id + user_scenario), data/<domain>_db.json
(initial DB, the pre-action snapshot), data/<domain>_policy.md and the tool source. It never sees
evaluation_criteria, any result file, any trajectory or any reward. Specs are frozen (sha256 recorded)
before scoring.

Spec per task: expected_writes (a list of {name, arguments}, empty = no state change), or cannot_spec.

Scoring: the same comparator as adapter.py (exact, full arguments; every expected write must be in the
successful-write diff; any extra write = CONTRADICTED). cannot_spec = UNVERIFIED. Also reported with the
order-insensitive list rule, as for the oracle run.

Reported on the same runs, side by side: self-report, oracle spec, blind spec.
Metrics: false "done" caught = claimed done, reward < 1, status != DONE_VERIFIED.
False alarm = claimed done, reward == 1, status != DONE_VERIFIED. Also counts of UNVERIFIED.
No changes to the comparator after specs are scored. Any later change is reported as post-hoc.
