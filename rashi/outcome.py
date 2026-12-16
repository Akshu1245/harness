"""Outcome check for computer-use and no-test tasks.

rashi/loop.py closes a coding task on check exit codes. Tasks done in apps
(send an email, save a report, book a meeting) have no test suite, so an agent's
"done" there is only a claim about the world. This module checks that claim
against the world: files on disk, a mail transport log plus the Sent folder,
and a calendar directory of .ics files.

How it is used:
  1. Before the agent runs, the caller writes a spec (what must exist after the
     task) and takes snapshot(spec). The baseline lets the check tell "the agent
     did this" from "something like this was already there".
  2. The agent runs and reports whatever it likes.
  3. verify(spec, baseline, claim) reads the evidence again. The claim never
     decides the verdict; it is only compared against the result.

Per expectation the verdict is one of:
  VERIFIED      evidence read and it shows the required outcome, caused after the baseline
  CONTRADICTED  evidence read and it shows the outcome is missing or wrong
  UNVERIFIED    evidence could not be read or is ambiguous (fails closed)
The run status is DONE_VERIFIED only when every expectation is VERIFIED.

Limits (also in docs/OUTCOME_CHECK.md): this checks what the spec names and
nothing else. An evidence source the agent can write to (a Sent folder, a file)
can be forged; the mail check is strong only when a transport log the agent
cannot write is configured. Local stores only; no IMAP, no Google APIs yet.
"""
from __future__ import annotations

import email.policy
import hashlib
import json
import mailbox
import re
from datetime import datetime, timedelta
from email.utils import getaddresses
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

VERIFIED = "VERIFIED"
CONTRADICTED = "CONTRADICTED"
UNVERIFIED = "UNVERIFIED"
KINDS = ("file", "email_sent", "calendar_event")


class EvidenceError(Exception):
    """The evidence source could not be read; the expectation is UNVERIFIED."""


class StoreMissing(EvidenceError):
    """The evidence store does not exist (yet). At baseline time it is empty."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _resolve(spec: dict, path: str) -> Path:
    p = Path(path)
    if not p.is_absolute():
        p = Path(spec.get("root", ".")) / p
    return p


def validate(spec: dict) -> None:
    if not isinstance(spec, dict) or not isinstance(spec.get("expect"), list) or not spec["expect"]:
        raise ValueError("spec needs a nonempty 'expect' list")
    ids = set()
    for e in spec["expect"]:
        if not isinstance(e, dict) or e.get("kind") not in KINDS:
            raise ValueError(f"expectation kind must be one of {KINDS}")
        if not isinstance(e.get("id"), str) or not e["id"] or e["id"] in ids:
            raise ValueError("each expectation needs a unique string id")
        ids.add(e["id"])
        need = {"file": ("path",), "email_sent": ("maildir", "to", "subject"),
                "calendar_event": ("calendar_dir", "summary", "start", "end")}[e["kind"]]
        missing = [k for k in need if k not in e]
        if missing:
            raise ValueError(f"{e['id']}: missing {', '.join(missing)}")


# ---------------------------------------------------------------- file

def _file_state(spec, e):
    p = _resolve(spec, e["path"])
    try:
        if not p.exists():
            return None
        return _sha(p.read_bytes())
    except OSError as exc:
        raise EvidenceError(f"cannot read {p}: {exc}") from exc


def _json_subset(want, got, where="$"):
    if isinstance(want, dict):
        if not isinstance(got, dict):
            return [f"{where} is not an object"]
        out = []
        for k, v in want.items():
            if k not in got:
                out.append(f"{where}.{k} missing")
            else:
                out.extend(_json_subset(v, got[k], f"{where}.{k}"))
        return out
    return [] if want == got else [f"{where} is {got!r}, expected {want!r}"]


def _check_file(spec, e, base):
    p = _resolve(spec, e["path"])
    if not p.exists():
        return CONTRADICTED, [f"{e['path']} does not exist"]
    if p.is_symlink() or not p.is_file():
        return CONTRADICTED, [f"{e['path']} is not a regular file"]
    try:
        data = p.read_bytes()
    except OSError as exc:
        raise EvidenceError(f"cannot read {p}: {exc}") from exc
    why = []
    if len(data) < int(e.get("min_bytes", 1)):
        why.append(f"{e['path']} has {len(data)} bytes")
    if e.get("must_change", True) and base is not None and base == _sha(data):
        why.append(f"{e['path']} is unchanged since before the task")
    if e.get("sha256") and _sha(data) != e["sha256"]:
        why.append(f"{e['path']} content differs from the expected file")
    text = data.decode("utf-8", errors="replace")
    for s in e.get("contains", []):
        if s not in text:
            why.append(f"{e['path']} lacks {s!r}")
    if "json" in e:
        try:
            why.extend(f"{e['path']}: {w}" for w in _json_subset(e["json"], json.loads(text)))
        except ValueError:
            why.append(f"{e['path']} is not valid JSON")
    return (CONTRADICTED, why) if why else (VERIFIED, [f"{e['path']} matches"])


# ---------------------------------------------------------------- email

def _addrs(values):
    return sorted({a.lower() for _, a in getaddresses([v for v in values if v]) if a})


def _open_folder(e, name):
    root = Path(e["maildir"])
    path = root if name in ("", ".") else root / name
    if not (path / "cur").is_dir() and not (path / "new").is_dir():
        raise StoreMissing(f"mail folder {path} not found")
    return mailbox.Maildir(str(path), factory=None, create=False)


def _read_folder(e, name):
    out = {}
    try:
        box = _open_folder(e, name)
        for key in box.iterkeys():
            raw = box.get_bytes(key)
            msg = email.message_from_bytes(raw, policy=email.policy.default)
            mid = (msg.get("Message-ID") or "").strip() or f"<no-id:{_sha(raw)[:16]}>"
            out[mid] = msg
    except EvidenceError:
        raise
    except Exception as exc:  # malformed store: fail closed
        raise EvidenceError(f"cannot read mail folder {name}: {exc}") from exc
    return out


def _read_transport(e):
    log = Path(e["transport_log"])
    if not log.exists():
        return {}
    out = {}
    try:
        for line in log.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                out[rec["message_id"].strip()] = rec
    except (OSError, ValueError, KeyError, AttributeError) as exc:
        raise EvidenceError(f"cannot read transport log: {exc}") from exc
    return out


def _email_state(spec, e):
    sent = _read_folder(e, e.get("sent_folder", "Sent"))
    state = {"sent": sorted(sent)}
    if e.get("transport_log"):
        state["transport"] = sorted(_read_transport(e))
    return state


def _body(msg):
    part = msg.get_body(preferencelist=("plain", "html"))
    return part.get_content() if part is not None else ""


def _attachments(msg):
    out = []
    for part in msg.iter_attachments():
        payload = part.get_payload(decode=True) or b""
        out.append({"name": part.get_filename() or "", "sha256": _sha(payload)})
    return out


def _mail_problems(e, msg):
    why = []
    want = _addrs(e["to"] + e.get("cc", []) + e.get("bcc", []))
    got = _addrs(msg.get_all("To", []) + msg.get_all("Cc", []) + msg.get_all("Bcc", []))
    if got != want:
        missing, extra = sorted(set(want) - set(got)), sorted(set(got) - set(want))
        if missing:
            why.append(f"recipients missing: {', '.join(missing)}")
        if extra:
            why.append(f"unexpected recipients: {', '.join(extra)}")
    subject = (msg.get("Subject") or "").strip()
    if subject != e["subject"]:
        why.append(f"subject is {subject!r}")
    body = _body(msg)
    for s in e.get("body_contains", []):
        if s not in body:
            why.append(f"body lacks {s!r}")
    have = _attachments(msg)
    for a in e.get("attachments", []):
        same_name = [h for h in have if h["name"] == a["name"]]
        if not same_name:
            why.append(f"attachment {a['name']} missing")
        elif a.get("sha256") and all(h["sha256"] != a["sha256"] for h in same_name):
            why.append(f"attachment {a['name']} is a different file than expected")
    return why


def _check_email(spec, e, base):
    sent = _read_folder(e, e.get("sent_folder", "Sent"))
    new = {mid: m for mid, m in sent.items() if mid not in set(base.get("sent", []))}
    transport = _read_transport(e) if e.get("transport_log") else None
    want_n = int(e.get("count", 1))
    if not new:
        why = ["no new message in the Sent folder"]
        drafts_name = e.get("drafts_folder", "Drafts")
        try:
            drafts = _read_folder(e, drafts_name)
            if any(not _mail_problems(e, m) for m in drafts.values()):
                why.append("a matching message is in Drafts: written but not sent")
        except EvidenceError:
            pass
        return CONTRADICTED, why
    matching, near = [], []
    for mid, msg in new.items():
        problems = _mail_problems(e, msg)
        if transport is not None:
            rec = transport.get(mid)
            if rec is None:
                problems.append("in Sent but the mail server never received it")
            elif _addrs(rec.get("envelope_to", [])) != _addrs(e["to"] + e.get("cc", []) + e.get("bcc", [])):
                problems.append("mail server delivered to different recipients than the headers show")
        (near if problems else matching).append((mid, problems))
    if len(matching) == want_n and near and e.get("exclusive", True):
        others = ", ".join(mid for mid, _ in near)
        return CONTRADICTED, [f"the right message was sent, plus {len(near)} other new message(s): {others}"]
    if len(matching) == want_n:
        strength = "transport log" if transport is not None else "Sent folder only (agent-writable)"
        return VERIFIED, [f"{want_n} matching message(s) sent; evidence: {strength}"]
    if len(matching) > want_n:
        return CONTRADICTED, [f"{len(matching)} matching messages sent, expected {want_n} (duplicate send)"]
    why = []
    for mid, problems in near:
        why.extend(f"{mid}: {p}" for p in problems)
    return CONTRADICTED, why or ["no matching message"]


# ---------------------------------------------------------------- calendar

def _unfold(text):
    return re.sub(r"\r?\n[ \t]", "", text).splitlines()


def _parse_prop(line):
    head, _, value = line.partition(":")
    name, *params = head.split(";")
    pmap = {}
    for p in params:
        k, _, v = p.partition("=")
        pmap[k.upper()] = v.strip('"')
    return name.upper(), pmap, value


def _parse_dt(value, params, floating_tz):
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        raise EvidenceError("all-day event where a timed event is required")
    try:
        # Parse with a placeholder offset so the value is never naive; the
        # real zone (UTC, TZID or the floating default) replaces it below.
        dt = datetime.strptime(value.rstrip("Z") + "+0000", "%Y%m%dT%H%M%S%z")
    except ValueError as exc:
        raise EvidenceError(f"bad date-time {value!r}") from exc
    if value.endswith("Z"):
        return dt.replace(tzinfo=ZoneInfo("UTC"))
    tzid = params.get("TZID") or floating_tz
    if not tzid:
        raise EvidenceError("event time has no time zone (floating); cannot compare")
    try:
        return dt.replace(tzinfo=ZoneInfo(tzid))
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise EvidenceError(f"unknown time zone {tzid!r}") from exc


_DUR = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def _events(e):
    root = Path(e["calendar_dir"])
    if not root.is_dir():
        raise StoreMissing(f"calendar directory {root} not found")
    out = []
    for f in sorted(root.glob("*.ics")):
        try:
            lines = _unfold(f.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            raise EvidenceError(f"cannot read {f.name}: {exc}") from exc
        cur = None
        for line in lines:
            if line == "BEGIN:VEVENT":
                cur = {"props": [], "file": f.name}
            elif line == "END:VEVENT" and cur is not None:
                cur["hash"] = _sha("\n".join(cur.get("raw", [])).encode())
                out.append(cur)
                cur = None
            elif cur is not None:
                cur.setdefault("raw", []).append(line)
                cur["props"].append(_parse_prop(line))
    return out


def _event_view(ev, floating_tz):
    view = {"attendees": [], "uid": "", "summary": "", "status": "CONFIRMED"}
    dtend = duration = None
    for name, params, value in ev["props"]:
        if name == "UID":
            view["uid"] = value
        elif name == "SUMMARY":
            view["summary"] = value.replace("\\,", ",").replace("\\;", ";").strip()
        elif name == "STATUS":
            view["status"] = value.upper()
        elif name == "ATTENDEE":
            view["attendees"].append(re.sub(r"(?i)^mailto:", "", value).lower())
        elif name == "DTSTART":
            view["start"] = _parse_dt(value, params, floating_tz)
        elif name == "DTEND":
            dtend = (value, params)
        elif name == "DURATION":
            duration = value
    if "start" not in view:
        raise EvidenceError(f"event {view['uid'] or ev['file']} has no start")
    if dtend:
        view["end"] = _parse_dt(dtend[0], dtend[1], floating_tz)
    elif duration and _DUR.match(duration):
        d, h, m, s = (int(x or 0) for x in _DUR.match(duration).groups())
        view["end"] = view["start"] + timedelta(days=d, hours=h, minutes=m, seconds=s)
    else:
        raise EvidenceError(f"event {view['uid'] or ev['file']} has no end")
    view["attendees"] = sorted(set(view["attendees"]))
    return view


def _calendar_state(spec, e):
    return {"events": sorted(f"{ev['file']}|{ev['hash']}" for ev in _events(e))}


def _check_calendar(spec, e, base):
    old = set(base.get("events", []))
    fresh = [ev for ev in _events(e) if f"{ev['file']}|{ev['hash']}" not in old]
    if not fresh:
        return CONTRADICTED, ["no new or changed event in the calendar"]
    start = datetime.fromisoformat(e["start"])
    end = datetime.fromisoformat(e["end"])
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError(f"{e['id']}: spec start/end need a UTC offset")
    want_att = sorted({a.lower() for a in e.get("attendees", [])})
    matching, why = [], []
    for ev in fresh:
        v = _event_view(ev, e.get("floating_tz"))
        label = v["uid"] or ev["file"]
        problems = []
        if v["summary"] != e["summary"]:
            problems.append(f"title is {v['summary']!r}")
        if v["start"] != start:
            problems.append(f"starts {v['start'].isoformat()}, expected {start.isoformat()}")
        if v["end"] != end:
            problems.append(f"ends {v['end'].isoformat()}, expected {end.isoformat()}")
        if v["status"] == "CANCELLED":
            problems.append("event is cancelled")
        if want_att and v["attendees"] != want_att:
            missing = sorted(set(want_att) - set(v["attendees"]))
            extra = sorted(set(v["attendees"]) - set(want_att))
            if missing:
                problems.append(f"attendees missing: {', '.join(missing)}")
            if extra:
                problems.append(f"unexpected attendees: {', '.join(extra)}")
        if problems:
            why.extend(f"{label}: {p}" for p in problems)
        else:
            matching.append(label)
    want_n = int(e.get("count", 1))
    if len(matching) == want_n:
        return VERIFIED, [f"{want_n} matching event(s) present"]
    if len(matching) > want_n:
        return CONTRADICTED, [f"{len(matching)} matching events, expected {want_n} (duplicate)"]
    return CONTRADICTED, why


# ---------------------------------------------------------------- driver

_STATE = {"file": _file_state, "email_sent": _email_state, "calendar_event": _calendar_state}
_CHECK = {"file": _check_file, "email_sent": _check_email, "calendar_event": _check_calendar}


def snapshot(spec: dict) -> dict:
    """Baseline of every evidence source, taken before the agent acts."""
    validate(spec)
    out = {}
    for e in spec["expect"]:
        try:
            out[e["id"]] = _STATE[e["kind"]](spec, e)
        except StoreMissing:
            # A store that does not exist yet (no Sent folder, no calendar dir)
            # has nothing in it.
            out[e["id"]] = {}
        except EvidenceError as exc:
            # A store that exists but cannot be read gives no baseline, so a
            # match found later cannot be shown to be new: verify fails closed.
            out[e["id"]] = {"unreadable": str(exc)}
    return out


def verify(spec: dict, baseline: dict, claim: dict | None = None) -> dict:
    """Check every expectation against the evidence. The claim never decides."""
    validate(spec)
    results = []
    for e in spec["expect"]:
        if e["id"] not in baseline:
            results.append({"id": e["id"], "kind": e["kind"], "verdict": UNVERIFIED,
                            "why": ["no baseline for this expectation"]})
            continue
        base = baseline[e["id"]]
        if isinstance(base, dict) and "unreadable" in base:
            results.append({"id": e["id"], "kind": e["kind"], "verdict": UNVERIFIED,
                            "why": [f"baseline unreadable: {base['unreadable']}"]})
            continue
        if e["kind"] != "file" and not isinstance(base, dict):
            base = {}
        try:
            verdict, why = _CHECK[e["kind"]](spec, e, base)
        except EvidenceError as exc:
            verdict, why = UNVERIFIED, [str(exc)]
        results.append({"id": e["id"], "kind": e["kind"], "verdict": verdict, "why": why})
    if all(r["verdict"] == VERIFIED for r in results):
        status = "DONE_VERIFIED"
    elif any(r["verdict"] == CONTRADICTED for r in results):
        status = "FAILED_OUTCOME"
    else:
        status = "UNVERIFIED"
    claimed = bool(claim and str(claim.get("status", "")).lower() in ("done", "complete", "completed", "success"))
    return {
        "status": status,
        "claimed_done": claimed,
        "false_done": claimed and status != "DONE_VERIFIED",
        "results": results,
    }


def main(args) -> int:
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    if args.action == "snapshot":
        Path(args.baseline).write_text(json.dumps(snapshot(spec), indent=2), encoding="utf-8")
        print(f"baseline written to {args.baseline}")
        return 0
    baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    claim = json.loads(Path(args.claim).read_text(encoding="utf-8")) if args.claim else None
    report = verify(spec, baseline, claim)
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "DONE_VERIFIED" else 1


if __name__ == "__main__":
    import argparse
    import sys

    _p = argparse.ArgumentParser(prog="python -m rashi.outcome")
    _p.add_argument("action", choices=["snapshot", "verify"])
    _p.add_argument("spec")
    _p.add_argument("baseline")
    _p.add_argument("--claim")
    sys.exit(main(_p.parse_args()))
