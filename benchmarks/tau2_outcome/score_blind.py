"""Score oracle vs blind specs on the same tau2-bench runs. Usage: python3 -I score_blind.py <this_dir>  (after fetch.sh)"""
import importlib.util
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("adapter", root / "adapter.py")
A = importlib.util.module_from_spec(spec); spec.loader.exec_module(A)
blind = {}
for d in ("airline", "retail"):
    for s in json.loads((root / f"specs/{d}_specs.json").read_text()):
        blind[(d, str(s["task_id"]))] = s
def run(unordered):
    A.UNORDERED = unordered
    rows = []
    for p in sorted((root / "tau2bench").glob("data_tau2_results_final_*.json")):
        d = json.loads(p.read_text()); dom = "airline" if "_airline_" in p.name else "retail"
        tasks = {t["id"]: t for t in d["tasks"]}
        for s in d["simulations"]:
            b = blind.get((dom, str(s["task_id"])))
            if b is None: continue
            c = A.claim_of(s["messages"]); r = (s.get("reward_info") or {}).get("reward")
            o = A.check(tasks[s["task_id"]], s["messages"], dom)["status"]
            if b["status"] != "spec": bs = "UNVERIFIED"
            else:
                fake = {"evaluation_criteria": {"actions": [{"name": w["name"], "arguments": w["arguments"], "action_id": f"b{i}"} for i, w in enumerate(b["expected_writes"])]}}
                bs = A.check(fake, s["messages"], dom)["status"]
            rows.append({"dom": dom, "task": s["task_id"], "file": p.name, "claimed": c["claimed_done"], "ok": r == 1, "oracle": o, "blind": bs})
    return rows
def summ(rows):
    cl = [r for r in rows if r["claimed"]]; bad = [r for r in cl if not r["ok"]]; good = [r for r in cl if r["ok"]]
    f = lambda xs, k: sum(1 for r in xs if r[k] != "DONE_VERIFIED")
    return {"runs": len(rows), "claimed": len(cl), "false_done": len(bad), "true_done": len(good),
            "oracle_caught": f(bad, "oracle"), "oracle_false_alarm": f(good, "oracle"),
            "blind_caught": f(bad, "blind"), "blind_false_alarm": f(good, "blind"),
            "blind_unverified": sum(1 for r in cl if r["blind"] == "UNVERIFIED")}
out = {}
for name, u in (("exact_prereg", False), ("unordered", True)):
    rows = run(u); out[name] = {"all": summ(rows)}
    for dom in ("airline", "retail"): out[name][dom] = summ([r for r in rows if r["dom"] == dom])
    if not u:
        per = {}
        for r in rows:
            if r["claimed"] and r["ok"] and r["blind"] != "DONE_VERIFIED": per.setdefault(f'{r["dom"]}:{r["task"]}', 0); per[f'{r["dom"]}:{r["task"]}'] += 1
        out[name]["false_alarm_tasks"] = per
        miss = {}
        for r in rows:
            if r["claimed"] and not r["ok"] and r["blind"] == "DONE_VERIFIED": miss[f'{r["dom"]}:{r["task"]}'] = miss.get(f'{r["dom"]}:{r["task"]}', 0) + 1
        out[name]["missed_tasks"] = miss
print(json.dumps(out, indent=1))
(root / "blind_results.json").write_text(json.dumps(out, indent=1))
# post-hoc: drop tasks whose official answer changed after these runs were scored
CHANGED = {("airline","2"),("airline","23"),("airline","37"),("retail","12"),("retail","13")}
rows = [r for r in run(False) if (r["dom"], str(r["task"])) not in CHANGED]
out["posthoc_stable_labels_exact"] = {"all": summ(rows), "airline": summ([r for r in rows if r["dom"]=="airline"]), "retail": summ([r for r in rows if r["dom"]=="retail"])}
print(json.dumps(out["posthoc_stable_labels_exact"], indent=1))
(root / "blind_results.json").write_text(json.dumps(out, indent=1))
