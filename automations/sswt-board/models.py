"""Which agent family and model a session runs, as the short names the board tags and filters by.

`normalize` turns a raw model id ("claude-opus-5-5", "gpt-6.2-sol", "us.anthropic.claude-opus-4-1-20250805-v1:0")
into its name without vendor prefix, date, version or "latest" ("opus", "sol"). `family_of` is claude, codex or
other, from the terminal's agent id first and the model id only when no agent is known. Anything not
recognisable gives None: the board shows no tag rather than a guessed one.
"""
import re

FAMILIES = ("claude", "codex", "other")
_VENDOR = re.compile(r"^(?:[a-z]{2}\.)?(?:anthropic|openai|google|models|vertex_ai|bedrock)[./:]")
_CONTEXT = re.compile(r"\[[^\]]*\]$")           # "[1m]" context-window marker
_AWS_TAIL = re.compile(r"-v\d+(?::\d+)?$")      # bedrock "-v1:0"
_VERSION = re.compile(r"^v?\d+(?:\.\d+)*$")      # 5, 5.2, 20250805
_NOISE = {"latest", "preview", "exp", "experimental", "beta"}
_PREFIX = {"claude", "gpt"}
_MAX = 24


def normalize(raw):
    """The model's short name, or None when it is empty, synthetic or has no name."""
    if not isinstance(raw, str):
        return None
    s = _CONTEXT.sub("", raw.strip().lower()).strip()
    if not s or s.startswith("<") or s in ("synthetic", "unknown", "none", "null"):
        return None
    while True:
        t = _VENDOR.sub("", s)
        if t == s:
            break
        s = t
    s = _AWS_TAIL.sub("", s.split("@")[0])
    tokens = [t for t in re.split(r"[-_\s/:]+", s) if t]
    named = [t for t in tokens if t not in _PREFIX and t not in _NOISE and not _VERSION.match(t)]
    if not named:  # "gpt-5", "claude-3-5": the vendor word is all there is
        named = [t for t in tokens if t in _PREFIX]
    name = named[0] if named else None
    return name if name and re.fullmatch(r"[a-z0-9.]+", name) and len(name) <= _MAX else None


def family_of(agent, raw=None):
    """claude, codex or other for a terminal's agent id (and, without one, its model id); None when neither says."""
    a = (agent or "").strip().lower()
    if a:
        return a if a in ("claude", "codex") else "other"
    s = (raw or "").strip().lower()
    if re.match(r"^(?:[a-z]{2}\.)?(?:anthropic[./:])?claude\b", s):
        return "claude"
    if re.match(r"^(?:openai[./:])?(?:gpt\b|o\d)", s):
        return "codex"
    return None


def tag(agent, raw=None):
    """{agent_family, agent_model, agent_model_raw} for a card; a field is None when unknown."""
    name = normalize(raw)
    return {"agent_family": family_of(agent, raw), "agent_model": name, "agent_model_raw": raw if name else None}
