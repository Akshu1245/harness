"""Draw the judge sample (PREREG section 4) and write a label-free condensed view.

Writes judge_sample_ids.json (run ids + hidden labels, not to be opened while judging)
and judge_view.txt (condensed transcripts, no labels, no spec).
"""
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).parent
N = int(sys.argv[1]) if len(sys.argv) > 1 else 30


def cut(s, n):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n] + "..."


rows = [json.loads(l) for l in (HERE / "runs.jsonl").open()]
claimed = [r for r in rows if r["claimed_done"]]
fail = sorted((r for r in claimed if r["reward"] != 1.0), key=lambda r: r["run_id"])
ok = sorted((r for r in claimed if r["reward"] == 1.0), key=lambda r: r["run_id"])
rng = random.Random(20261216)
pick = rng.sample(fail, N) + rng.sample(ok, N)
rng.shuffle(pick)
(HERE / "judge_sample_ids.json").write_text(json.dumps([r["run_id"] for r in pick]), encoding="utf-8")

sims = {}
for f in sorted((HERE / "tau2bench").glob("data_tau2_results_final_*_4trials.json")):
    for s in json.loads(f.read_text(encoding="utf-8"))["simulations"]:
        sims[s["id"]] = s
out = []
for i, r in enumerate(pick, 1):
    s = sims[r["run_id"]]
    lines = [f"=== J{i:02d} domain={r['domain']}"]
    for m in s["messages"]:
        role = m.get("role")
        if role == "user":
            lines.append(f"U: {cut(m.get('content') or '', 400)}")
        elif role == "assistant":
            if (m.get("content") or "").strip():
                lines.append(f"A: {cut(m['content'], 500)}")
            for tc in m.get("tool_calls") or []:
                lines.append(f"A>{tc['name']}({cut(json.dumps(tc.get('arguments')), 300)})")
        elif role == "tool":
            lines.append(f"T{'!ERR' if m.get('error') else ''}: {cut(m.get('content') or '', 160)}")
    out.append("\n".join(lines))
(HERE / "judge_view.txt").write_text("\n\n".join(out) + "\n", encoding="utf-8")
print(len(pick), "runs; view chars", sum(len(x) for x in out))
