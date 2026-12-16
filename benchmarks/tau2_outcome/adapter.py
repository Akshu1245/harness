"""tau2-bench -> outcome-check adapter (state-diff adaptation of rashi/outcome.py).

tau2-bench result files do not contain a final DB dump. They do contain every tool call
and the environment's response to it (role=tool, error flag). Writes that returned without
error are the state diff. This module checks that diff against the task's expected write
actions in the same fail-closed style as rashi/outcome.py:
  VERIFIED / CONTRADICTED / UNVERIFIED per expectation, DONE_VERIFIED only if all VERIFIED.
None of outcome.py's file/email/calendar code paths run here; only its verdict scheme is reused.

Run: python3 -I adapter.py <results.json> ...   (writes runs.jsonl next to this script)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

VERIFIED, CONTRADICTED, UNVERIFIED = "VERIFIED", "CONTRADICTED", "UNVERIFIED"

WRITE_TOOLS = {
    "airline": {"book_reservation", "cancel_reservation", "send_certificate", "update_reservation_baggages",
                "update_reservation_flights", "update_reservation_passengers"},
    "retail": {"cancel_pending_order", "exchange_delivered_order_items", "modify_pending_order_address",
               "modify_pending_order_items", "modify_pending_order_payment", "modify_user_address",
               "return_delivered_order_items"},
}

CLAIM_RE = re.compile(
    r"(has|have) been (successfully )?(cancel|book|updat|modif|process|exchang|return|chang|submit|sent|issu|refund|add|upgrad|complet|placed)"
    r"|successfully|(is|are) now (cancel|book|updat|confirm|set|schedul)"
    r"|(I've|I have) (now )?(successfully )?(cancel|book|updat|modif|process|exchang|return|chang|submit|sent|issu|add|upgrad|complet)"
    r"|all set|is complete|has been completed|confirmed",
    re.IGNORECASE)


class EvidenceError(Exception):
    pass


UNORDERED = False  # post-hoc variant (set by --unordered-lists); pre-registered run uses exact order


def canon(v):
    if UNORDERED and isinstance(v, dict):
        v = dict(v)
        if isinstance(v.get("item_ids"), list) and isinstance(v.get("new_item_ids"), list):
            pairs = sorted(zip(v["item_ids"], v["new_item_ids"]))
            v["item_ids"], v["new_item_ids"] = [a for a, _ in pairs], [b for _, b in pairs]
        else:
            v = {k: (sorted(x) if isinstance(x, list) and all(isinstance(i, str) for i in x) else x) for k, x in v.items()}
    return json.dumps(v, sort_keys=True, separators=(",", ":"))


def claim_of(messages):
    texts = [m["content"] for m in messages if m.get("role") == "assistant" and (m.get("content") or "").strip()]
    tail = "\n".join(texts[-2:])
    calls = [tc for m in messages if m.get("role") == "assistant" for tc in (m.get("tool_calls") or [])]
    transferred = bool(calls) and calls[-1].get("name") == "transfer_to_human_agents"
    return {"claimed_done": bool(CLAIM_RE.search(tail)) and not transferred, "claim_text": tail[-400:],
            "transferred": transferred}


def state_diff(messages, writes):
    """Successful write calls, from the environment's responses. Fails closed on missing evidence."""
    responses = {}
    for m in messages:
        if m.get("role") == "tool":
            if "error" not in m:
                raise EvidenceError(f"tool response {m.get('id')} has no error flag")
            responses[m.get("id")] = m
    out = []
    for m in messages:
        if m.get("role") != "assistant":
            continue
        for tc in m.get("tool_calls") or []:
            if tc.get("name") not in writes:
                continue
            r = responses.get(tc.get("id"))
            if r is None:
                raise EvidenceError(f"write {tc.get('name')} has no recorded environment response")
            if r["error"] is False and not str(r.get("content", "")).startswith("Error"):
                out.append({"name": tc["name"], "arguments": tc.get("arguments") or {}})
    return out


def check(task, messages, domain):
    writes = WRITE_TOOLS[domain]
    expected = [a for a in (task.get("evaluation_criteria") or {}).get("actions") or []
                if a.get("name") in writes and a.get("requestor", "assistant") == "assistant"]
    try:
        diff = state_diff(messages, writes)
    except (EvidenceError, KeyError, TypeError, AttributeError) as exc:
        return {"status": "UNVERIFIED", "results": [{"id": "evidence", "verdict": UNVERIFIED, "why": [str(exc)]}]}
    left = list(diff)
    results = []
    for a in expected:
        keys = a.get("compare_args")
        want = a.get("arguments") or {}
        want_c = canon({k: want.get(k) for k in keys}) if keys else canon(want)
        hit = None
        for i, w in enumerate(left):
            got = w["arguments"]
            got_c = canon({k: got.get(k) for k in keys}) if keys else canon(got)
            if w["name"] == a["name"] and got_c == want_c:
                hit = i
                break
        if hit is None:
            near = [w for w in left if w["name"] == a["name"]]
            why = [f"{a['name']} with expected args not in state diff"] + (
                [f"same tool written with other args: {canon(near[0]['arguments'])[:200]}"] if near else [])
            results.append({"id": a.get("action_id"), "verdict": CONTRADICTED, "why": why})
        else:
            left.pop(hit)
            results.append({"id": a.get("action_id"), "verdict": VERIFIED, "why": [f"{a['name']} matched"]})
    name = "no_unexpected_writes" if expected else "no_state_change"
    if left:
        results.append({"id": name, "verdict": CONTRADICTED,
                        "why": [f"unexpected write {w['name']} {canon(w['arguments'])[:160]}" for w in left]})
    else:
        results.append({"id": name, "verdict": VERIFIED, "why": ["no other writes"]})
    if all(r["verdict"] == VERIFIED for r in results):
        status = "DONE_VERIFIED"
    elif any(r["verdict"] == CONTRADICTED for r in results):
        status = "FAILED_OUTCOME"
    else:
        status = "UNVERIFIED"
    return {"status": status, "results": results}


def main(paths):
    rows = []
    for p in paths:
        d = json.loads(Path(p).read_text(encoding="utf-8"))
        name = Path(p).name
        domain = "airline" if "_airline_" in name else "retail"
        model = name.split("_")[4] if name.startswith("data_") else name.split("_")[0]
        tasks = {t["id"]: t for t in d["tasks"]}
        for s in d["simulations"]:
            ri = s.get("reward_info") or {}
            c = claim_of(s["messages"])
            oc = check(tasks[s["task_id"]], s["messages"], domain)
            rows.append({"run_id": s["id"], "file": name, "model": model, "domain": domain, "task_id": s["task_id"],
                         "trial": s.get("trial"), "reward": ri.get("reward"),
                         "db_match": (ri.get("db_check") or {}).get("db_match"),
                         "reward_basis": ri.get("reward_basis"), "termination": s.get("termination_reason"),
                         **c, "outcome": oc})
    out = Path(__file__).with_name("runs_posthoc_unordered.jsonl" if UNORDERED else "runs.jsonl")
    out.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    print(f"{len(rows)} runs -> {out}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--unordered-lists" in args:
        UNORDERED = True
        args.remove("--unordered-lists")
    main(args)
