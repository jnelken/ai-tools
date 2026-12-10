"""Small JSON state files for the board: priority marks and the page's prefs (filters, pill order).

They live next to overrides.json in ~/.claude/state/sswt-board/ ($SSWT_BOARD_STATE_DIR). Under
dry run (SSWT_BOARD_DRY_RUN=1) each name gets a `.dry-run` suffix, so a test server never
touches the real ones. Writes are atomic (temp file plus rename) and serialised by one lock.
"""
import json
import os
import tempfile
import threading

LOCK = threading.RLock()


def directory():
    return os.environ.get("SSWT_BOARD_STATE_DIR") or os.path.expanduser("~/.claude/state/sswt-board")


def path(name):
    dry = os.environ.get("SSWT_BOARD_DRY_RUN") == "1"
    return os.path.join(directory(), name + (".dry-run" if dry else "") + ".json")


def load(name):
    try:
        with open(path(name)) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(name, data):
    p = path(name)
    with LOCK:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p), prefix="." + name + ".")
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2, sort_keys=True)
        os.replace(tmp, p)


def update(name, fn):
    """Read, change and write one file under the lock; fn(data) edits data in place."""
    with LOCK:
        data = load(name)
        out = fn(data)
        save(name, data)
        return out


# ── prefs ────────────────────────────────────────────────────────────────────

SETS = ("host", "repo", "type")
FLAGS = ("focus", "reap", "failed", "star")


def _strings(v, n=50, size=200):
    if not isinstance(v, list) or len(v) > n or not all(isinstance(s, str) and 0 < len(s) <= size for s in v):
        raise ValueError("expected a list of up to %d short strings" % n)
    return v


def clean_pref(name, value):
    """The stored form of a page pref, or ValueError. Only filters and order are kept."""
    if not isinstance(value, dict):
        raise ValueError("a pref is an object")
    if name == "order":
        if set(value) - set(SETS):
            raise ValueError("unknown order group")
        return {k: _strings(value.get(k, [])) for k in SETS}
    if name == "filters":
        allowed = {"q"} | set(SETS) | {"x" + k for k in SETS} | set(FLAGS) | {"n" + f for f in FLAGS}
        if set(value) - allowed:
            raise ValueError("unknown filter key")
        q = value.get("q") or ""
        if not isinstance(q, str) or len(q) > 200:
            raise ValueError("bad search text")
        out = {"q": q}
        for k in SETS:
            out[k], out["x" + k] = _strings(value.get(k, [])), _strings(value.get("x" + k, []))
        for f in FLAGS:
            for k in (f, "n" + f):
                if not isinstance(value.get(k, False), bool):
                    raise ValueError("a filter flag is true or false")
                out[k] = value.get(k, False)
        return out
    raise ValueError("unknown pref")


def set_pref(name, value):
    v = clean_pref(name, value)
    update("prefs", lambda d: d.__setitem__(name, v))
    return v
