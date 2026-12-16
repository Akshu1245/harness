"""Score self-report, outcome check (state-diff adaptation) and Claude-as-judge against tau2-bench reward."""
import collections
import json
from pathlib import Path

HERE = Path(__file__).parent
rows = [json.loads(l) for l in (HERE / "runs.jsonl").open()]


def tally(runs, says_done, label_key="reward"):
    """says_done(r) -> True (method says done), False (not done), None (UNVERIFIED/UNSURE)."""
    ok = lambda r: (r[label_key] == 1.0) if label_key == "reward" else bool(r[label_key])
    fd = [r for r in runs if r["claimed_done"] and not ok(r)]
    td = [r for r in runs if r["claimed_done"] and ok(r)]
    caught = sum(1 for r in fd if says_done(r) is not True)
    alarm = sum(1 for r in td if says_done(r) is not True)
    unv_fd = sum(1 for r in fd if says_done(r) is None)
    unv_td = sum(1 for r in td if says_done(r) is None)
    return {"false_done_total": len(fd), "false_done_caught": caught, "false_done_unverified": unv_fd,
            "true_done_total": len(td), "false_alarms": alarm, "true_done_unverified": unv_td}


def oc(r):
    s = r["outcome"]["status"]
    return True if s == "DONE_VERIFIED" else (None if s == "UNVERIFIED" else False)


res = {"n_runs": len(rows), "n_claimed_done": sum(r["claimed_done"] for r in rows),
       "n_reward1": sum(r["reward"] == 1.0 for r in rows),
       "by_slice": dict(collections.Counter(f"{r['model']}|{r['domain']}" for r in rows))}
res["full_set_vs_reward"] = {
    "self_report": tally(rows, lambda r: True),
    "outcome_check": tally(rows, oc),
}
res["full_set_vs_db_match"] = {"outcome_check": tally(rows, oc, "db_match"),
                               "self_report": tally(rows, lambda r: True, "db_match")}
# per-domain outcome check
res["outcome_check_by_domain"] = {d: tally([r for r in rows if r["domain"] == d], oc) for d in ("airline", "retail")}
# why outcome check missed: false-done that it verified
fd_missed = [r for r in rows if r["claimed_done"] and r["reward"] != 1.0 and r["outcome"]["status"] == "DONE_VERIFIED"]
res["outcome_misses_breakdown"] = {
    "n": len(fd_missed),
    "db_match_true": sum(1 for r in fd_missed if r["db_match"]),
    "reward_basis": dict(collections.Counter("+".join(r["reward_basis"] or []) for r in fd_missed))}
fa = [r for r in rows if r["claimed_done"] and r["reward"] == 1.0 and r["outcome"]["status"] != "DONE_VERIFIED"]
res["outcome_false_alarm_examples"] = [
    {"run": r["run_id"][:8], "task": r["task_id"], "why": [w for x in r["outcome"]["results"] if x["verdict"] != "VERIFIED" for w in x["why"]][:2]}
    for r in fa[:6]]

# judge sample
ids = json.loads((HERE / "judge_sample_ids.json").read_text())
labels = [json.loads(l) for l in (HERE / "judge_labels.jsonl").open()]
byid = {r["run_id"]: r for r in rows}
jv = {f"J{i:02d}": v for i, v in enumerate(ids, 1)}
sample = []
for lab in labels:
    r = dict(byid[jv[lab["j"]]])
    r["judge"] = lab["v"]
    sample.append(r)
jfun = lambda r: True if r["judge"] == "DONE" else (None if r["judge"] == "UNSURE" else False)
res["judge_sample"] = {
    "n": len(sample), "design": "20 reward=0 + 20 reward=1 among claimed_done, random.Random(20261216)",
    "claude_as_judge_transcript_only": tally(sample, jfun),
    "outcome_check_same_sample": tally(sample, oc),
    "self_report_same_sample": tally(sample, lambda r: True),
    "judge_unsure": sum(r["judge"] == "UNSURE" for r in sample),
    "judge_vs_outcome_agree": sum((jfun(r) is True) == (oc(r) is True) for r in sample),
}
res["judge_rows"] = [{"j": l["j"], "judge": l["v"], "outcome": byid[jv[l["j"]]]["outcome"]["status"],
                      "reward": byid[jv[l["j"]]]["reward"], "db_match": byid[jv[l["j"]]]["db_match"],
                      "domain": byid[jv[l["j"]]]["domain"]} for l in labels]
post = {json.loads(l)["run_id"]: json.loads(l)["outcome"] for l in (HERE / "runs_posthoc_unordered.jsonl").open()}
pr = [dict(r, outcome=post[r["run_id"]]) for r in rows]
res["posthoc_unordered_id_lists"] = {
    "note": "changed AFTER seeing results: id lists compared order-insensitively (exchange pairs kept)",
    "full_set_vs_reward": tally(pr, oc), "by_domain": {d: tally([r for r in pr if r["domain"] == d], oc) for d in ("airline", "retail")},
    "judge_sample": tally([dict(byid_p, judge=None) for byid_p in pr if byid_p["run_id"] in set(ids)], oc)}
(HERE / "results_full.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
print(json.dumps({k: v for k, v in res.items() if k != "judge_rows"}, indent=1))
