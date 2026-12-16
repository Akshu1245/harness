"""Edit step backed by an OpenAI-compatible gateway. Free-tier only by design."""
import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path

from openai import OpenAI

from .loop import emit

# Providers allowed for automatic use. Paid gateway (Coarena) is deliberately absent, and so are
# Respan, Experiential Labs and APInex: verified live on 2026-11-30, all three ended free
# inference (credits / purchase / $5 top-up now required) even though their keys still work.
FREE_BASE_URLS = {
    "explabs": "https://api.experientiallabs.ai/v1",  # free again 2026-12-03 (ergo-1.0:free, gpt-6-luna)
    "kenari": "https://kenari.id/v1",
    "amd": "https://api.tokenlab.amd.com/v1",   # AMD Token Lab: free 10-point lab, ends 2026-12-13
    "freeai": "https://api.free.ai/v1",          # open API; set FREEAI_API_KEY=none to enable
    "openrouter": "https://openrouter.ai/api/v1",
}
# Providers that also sell paid models: only these model ids are allowed (free ones).
# amd and freeai serve only free models by design (amd until 2026-12-13), so any id passes.
FREE_ONLY_MODELS = {"kenari": lambda m: m.endswith(":free") or m == "kenari-free",
                    "openrouter": lambda m: m.endswith(":free"),
                    # explabs turned credit-gated for most models 2026-11-30; only these are
                    # verified cost 0.0 live (ergo-1.0:free on 2026-12-03, gpt-6-luna on 2026-12-02)
                    "explabs": lambda m: m.endswith(":free") or m == "gpt-6-luna",
                    "amd": lambda m: True,
                    "freeai": lambda m: True}

# Measured token floors (2026-12-03 live runs): ergo reasons before replying, so a small
# cap returns empty. 40 tokens -> nothing; 900+ works on simple tasks; open-ended research
# needed 32768 (16384 returned ZERO output). make_agent raises max_tokens to the floor.
MODEL_TOKEN_FLOORS = {"ergo-1.0:free": 900}
# Open-ended one-shot calls (ask/build spec drafting, council): much larger budget.
# Measured 2026-12-03: ergo returned ZERO output at 16384 on an open-ended research prompt.
OPEN_ENDED_TOKEN_FLOORS = {"ergo-1.0:free": 32768}
class SpendGate:
    """Daily call cap at the provider call path, persisted in one JSON file. Every allowed model is
    free by construction (FREE_BASE_URLS + FREE_ONLY_MODELS), so this guards free-tier rate limits
    and refuses to run up calls if a provider silently turns a model paid. Same semantics as the
    rakshex-core Rust breaker (per-day counter, reset at 00:00 UTC, deny over cap); the Rust
    prototype stays unconnected - this is the Python gate on the actual call path.
    shortcut: counts calls, not tokens/rupees (free APIs return no reliable cost field);
    upgrade: parse provider cost headers when one exists."""
    def __init__(self, path, per_day=50):
        self.path, self.per_day = Path(path), per_day

    def check(self, provider):
        day = time.strftime("%Y-%m-%d", time.gmtime())
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            data = {}
        if data.get("day") != day:
            data = {"day": day, "calls": {}}
        n = data.get("calls", {}).get(provider, 0)
        if n >= self.per_day:
            raise RuntimeError(f"daily free-call cap reached for {provider} ({self.per_day}/day)")
        data.setdefault("calls", {})[provider] = n + 1
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent))  # atomic write: a crash mid-write
        with os.fdopen(fd, "w") as f:                         # must never corrupt the counter
            f.write(json.dumps(data))
        os.replace(tmp, self.path)


FILE_RE = re.compile(r"FILE:\s*(\S+)\s*\n```[a-zA-Z0-9]*\n(.*?)```", re.DOTALL)
from .rules import NEVER_LIE

SYSTEM = ("You are a careful engineer. " + NEVER_LIE + " Reply ONLY with files to write, each as:\n"
          "FILE: relative/path.py\n```python\n<full file content>\n```\n"
          "No explanations. Never edit test files. If checks failed, fix the cause.")


def parse_files(text):
    return [(m.group(1), m.group(2)) for m in FILE_RE.finditer(text or "")]


def safe_write(workdir, rel, content, protected=()):
    root = Path(workdir).resolve()
    target = (root / rel).resolve()
    if root not in target.parents and target != root:
        raise ValueError(f"path escapes workdir: {rel}")
    for p in protected:
        pp = (root / p).resolve()
        if target == pp or pp in target.parents:
            raise ValueError(f"protected path: {rel}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)


def make_agent(provider, model, api_key, protected=(), max_tokens=1500, client=None, calls_per_day=50,
               allow_paid=False):
    """Paid models are an explicit opt-in (his 2026-11-13 voice note: free gateways OR his own
    paid multi-provider keys, both as options). Default stays free-only; allow_paid=True /
    RASHI_ALLOW_PAID=1 is the user's own choice to spend."""
    if provider not in FREE_BASE_URLS:
        raise ValueError(f"provider not allowed: {provider}")
    check = FREE_ONLY_MODELS.get(provider)
    if check and not check(model) and not allow_paid:
        raise ValueError(f"paid model refused on {provider}: {model} "
                         "(opt in with allow_paid=True or RASHI_ALLOW_PAID=1 - that spends real money)")
    max_tokens = max(max_tokens, MODEL_TOKEN_FLOORS.get(model, 0))
    client = client or OpenAI(base_url=FREE_BASE_URLS[provider], api_key=api_key, timeout=90)

    def agent(goal, feedback, workdir):
        SpendGate(Path(workdir) / ".spend.json", calls_per_day).check(provider)
        ctx = ""
        for fp in sorted(Path(workdir).glob("*.py")):
            if len(ctx) >= 24000:  # total cap: truncation mid-file produces broken edits
                break
            try:
                ctx += f"\n--- {fp.name} ---\n{fp.read_text(errors='replace')[:3000]}"
            except OSError:
                continue
        read_digests = {}
        for fp in sorted(Path(workdir).glob("*.py")):
            try:
                read_digests[fp.name] = hashlib.sha256(fp.read_bytes()).hexdigest()
            except OSError:
                continue
        prompt = f"Goal: {goal}\nCurrent files:{ctx}\n"
        if feedback:
            prompt += f"\nFailing checks output:\n{feedback}\n"
        delay = 5  # 429 backoff (pattern from dsh llm-retry): free tiers rate-limit per minute
        for attempt in range(3):
            try:
                r = client.chat.completions.create(model=model, max_tokens=max_tokens,
                    messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}])
                break
            except Exception as ex:
                limited = "ratelimit" in type(ex).__name__.lower() or getattr(ex, "status_code", None) == 429
                if not limited or attempt == 2:
                    raise
                emit(workdir, "warn", what="rate limited, backing off", attempt=attempt + 1, wait_s=delay)
                time.sleep(delay)
                delay *= 2
        u = getattr(r, "usage", None)  # cost is data: every call's tokens land in events.jsonl
        if u is not None:
            emit(workdir, "llm_call", provider=provider, model=model,
                 prompt_tokens=getattr(u, "prompt_tokens", None),
                 completion_tokens=getattr(u, "completion_tokens", None))
        text = r.choices[0].message.content or ""
        if os.environ.get("RASHI_RECORD") == "1":  # keyless replay fixtures (dsh llm-replay pattern)
            with open(Path(workdir) / ".replay.jsonl", "a") as f:
                f.write(json.dumps({"goal": goal, "feedback": feedback, "response": text}) + "\n")
        files = parse_files(text)
        if not files:
            raise ValueError("model returned no parsable FILE blocks")
        # Read-before-edit (pattern from dsh fs-observation-policy): refuse to overwrite a file
        # that changed since the model was shown it - re-read instead of clobbering.
        for rel, content in files:
            cur = Path(workdir) / rel
            if rel in read_digests and cur.exists() and \
                    hashlib.sha256(cur.read_bytes()).hexdigest() != read_digests[rel]:
                raise ValueError(f"{rel} changed since the model read it; re-read before editing")
            safe_write(workdir, rel, content, protected)
    return agent
