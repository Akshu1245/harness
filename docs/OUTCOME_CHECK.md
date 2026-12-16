# Outcome check: catching a false "done" on app tasks

`rashi/loop.py` closes coding tasks on check exit codes. App tasks (send an email,
save a file, book a meeting) have no test suite, so an agent's "done" there is a
claim about the world. `rashi/outcome.py` checks the world instead.

## How to use it
1. Before the agent runs, write a spec of what must exist afterwards and take a baseline:
   `rashi outcome snapshot spec.json base.json`
2. Let the agent work.
3. `rashi outcome verify spec.json base.json --claim claim.json` exits 0 only on `DONE_VERIFIED`.

```json
{"root": "/home/me",
 "expect": [
  {"id": "report", "kind": "file", "path": "Documents/q4.json", "json": {"total": 1250}},
  {"id": "mail", "kind": "email_sent", "maildir": "/home/me/Mail", "transport_log": "/var/log/mail-out.jsonl",
   "to": ["boss@acme.test"], "subject": "Q4 report", "body_contains": ["attached"],
   "attachments": [{"name": "report.pdf", "sha256": "..."}]},
  {"id": "meet", "kind": "calendar_event", "calendar_dir": "/home/me/.calendars/work",
   "summary": "Design review", "start": "2026-12-18T10:00:00+05:30", "end": "2026-12-18T11:00:00+05:30",
   "attendees": ["anushree@rashi.test"]}
 ]}
```

Per expectation: `VERIFIED`, `CONTRADICTED` (evidence read, outcome wrong or missing) or
`UNVERIFIED` (evidence unreadable or ambiguous; fails closed). The claim is compared, never trusted.

What each check looks at:
- **file**: exists, regular file (no symlinks), not empty, changed since the baseline, optional sha256, required substrings, required JSON fields.
- **email_sent**: a new message in the Sent Maildir (not one that was there before), exact recipient set (To+Cc+Bcc), subject, required body text, attachments by name and sha256, exact count (catches double sends), no other new sent messages unless `"exclusive": false`. With `transport_log` (a server-side log the agent cannot write), the message must also appear there with the same envelope recipients. A matching message only in Drafts is reported as "written but not sent".
- **calendar_event**: a new or changed VEVENT in a directory of .ics files (vdir layout, as khal/vdirsyncer use), title, start and end compared as real instants across time zones, attendees, not cancelled, exact count.

## Results on the bundled scenarios
`python scripts/outcome_catch_rate.py --why` (scenarios in `tests/outcome_scenarios.py`):
- false "done" claims caught: 28/32 (27 contradicted by evidence, 1 refused because the mail store was unreadable)
- false alarms on true "done": 1/5 (an event written without a time zone is refused as ambiguous)
- honest "it failed" claims are not flagged as false "done"

These scenarios are hand-written mocks by the same author as the checker. This is a
self-test, not a measured rate on real agent runs.

## Results on real agent runs (tau2-bench)
On 1,312 public tau2-bench runs, agents' own reports caught none of 329 false "done" claims. A state
check caught 305/329 (19/703 false alarms) when its spec was the benchmark's own expected writes, and
92/102 (15/176) on a 50-task sample when a model wrote the spec from the task text alone. That run used
a state-diff adaptation, not this module's file/mail/calendar code. Details, limits and a one-minute
reproduction: `benchmarks/tau2_outcome/README.md`.

## What it cannot catch (the 4 misses and beyond)
- **Agent-writable evidence.** Without a transport log, an agent that writes a fake copy into Sent passes. Use evidence the agent's own actions cannot write, such as the mail server's delivery log. A server-side Sent folder is harder to forge than a local Maildir but not impossible (mail APIs can insert messages).
- **Meaning.** `body_contains` matches text, not intent: "the report is not attached" passes a check for "attached".
- **Anything the spec does not name.** A wrong currency field or wrong meeting location passes if the spec leaves it out. The check is only as good as the spec, and the spec must be written before the run, not by the agent.
- **Real accounts.** Only local stores (files, Maildir, .ics). IMAP, Gmail API and Google Calendar adapters are not built. Real stores add sync delay, which would show up as false alarms.
- **Side effects outside the named stores** (a file deleted elsewhere, a message posted in another app).

## Prior art (checked 2026-12-16)
- OSWorld and OSWorld-Verified grade computer-use tasks with getter + evaluator functions on the final machine state. Same idea, built for benchmarks with hand-written per-task evaluators.
- "From Confident Closing to Silent Failure" (arXiv 2606.09863): false success measured against environment state on tau2-bench and AppWorld; 45-48% of failures in single-control tau2 domains, 75.8% in self-assessing AppWorld runs.
- Microsoft Research, "The Art of Building Verifiers for Computer Use Agents" (arXiv 2604.06240): rubric-based trajectory verifiers with very low false-positive rates. Judges screenshots and steps, not app state.
- Sentrial, "How to detect false completion in AI agents": compares the agent's final claim with the original tool receipt. Production-side, receipt-based.
- Also: "A Trust Layer for Agent Evaluation" (arXiv 2610.07274), "Failure-Transparent Agents" (arXiv 2609.35732), "Quantifying Overclaiming Propensity" (arXiv 2609.20812).

Where this module differs: it runs at task time against the user's own app state, takes a
baseline so a pre-existing match does not count, separates "contradicted" from "could not
check", and treats evidence the agent can write as weak. The core idea (judge state, not the
transcript) is established; this is an engineering piece for the harness, not a new method.
