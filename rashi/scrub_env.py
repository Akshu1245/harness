"""Per-agent credential scrubbing (pattern adapted from Google Harness2's SCRUB_ENV,
reimplemented - no Harness2 code copied). An agent process gets ONLY the key its own
model call needs; every other provider key, cloud token and host credential is stripped
from its environment before spawn. Closes the "CLI agents are NOT confined by the
sandbox" side channel: even an unsandboxed agent cannot read keys it was never given.

Default-on for agent spawns (CliAgent, the factory reviewer). Scrubbing never invents
or prints keys; it only removes variables from a copied environment.
"""
import os

# Explicit names that end in something other than the suffixes below.
SCRUB_NAMES = frozenset({
    "GITHUB_TOKEN", "GH_TOKEN",
    "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION",
    "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
    "AWS_BEARER_TOKEN_BEDROCK",
    "GOOGLE_APPLICATION_CREDENTIALS",
})
# Any variable whose name ends in one of these is a credential by convention.
SCRUB_SUFFIXES = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD", "_PRIVATE_KEY")

# CLI command -> the only credential variables that CLI's own model call may need.
CLI_KEEP = {
    "codex": ("OPENAI_API_KEY",),
    "claude": ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_OAUTH_TOKEN"),
    "gemini": ("GOOGLE_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY", "GEMINI_API_KEY"),
    "opencode": (),   # reads its own provider config; nothing is granted by default
    "aider": (),
    "droid": (),
}


def is_credential(name):
    return name in SCRUB_NAMES or any(name.endswith(s) for s in SCRUB_SUFFIXES)


def agent_env(cli=None, keep=(), base=None):
    """A copy of `base` (default os.environ) with every credential removed except the
    ones this agent's own model call needs: `keep` plus the CLI's known credentials."""
    env = dict(base if base is not None else os.environ)
    allowed = set(keep) | set(CLI_KEEP.get(cli or "", ()))
    for name in list(env):
        if is_credential(name) and name not in allowed:
            del env[name]
    return env
