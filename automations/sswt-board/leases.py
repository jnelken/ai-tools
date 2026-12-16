"""Lease issues across this Mac's primary checkouts: the board's global "N lease issues" chip.

A lease (`- Lease: <session> | <provider> | <host> | expected <time>` under an item in a primary
checkout's `.in-progress/`) belongs to a session, not to any one sswt, so it is shown once, in the
header, and never on a card's reap gate. This module is read-only: it asks advance-roadmap's
`inprogress.lease_status` what each lease's owner is doing and edits nothing under `.in-progress/`.

Issues are leases whose owner is `dead` (the session is verifiably gone: a stale lease) or `unknown`
(another host or a non-Claude provider, so it cannot be checked from here). `live` leases are healthy
work in progress: they are only counted (`live`), not listed.

The roots are the project paths of this Mac's hosts that the board already collects, plus any in
`$SSWT_BOARD_LEASE_ROOTS` (colon-separated; for tests and dry runs). The result is cached for TTL_S
so the board's 15 s refresh doesn't re-read the files every cycle. A checkout that can't be read is
skipped and counted in `errors`; nothing here may take the board down.
"""
import importlib.util
import os
import threading
import time

import collect as C

TTL_S = 60
MAX_ISSUES = 50
PS_TIMEOUT_S = 5
HERE = os.path.dirname(os.path.realpath(__file__))
LIB_CANDIDATES = (
    os.environ.get("SSWT_BOARD_INPROGRESS_LIB"),
    os.path.join(HERE, "..", "advance-roadmap", "lib"),
    os.path.join(C.HOME, ".claude/automations/advance-roadmap/lib"),
)
ISSUE_STATES = ("dead", "unknown")
_lock = threading.Lock()
_cache = {"at": 0.0, "roots": None, "data": None}
_module = {}


def inprogress():
    """advance-roadmap's inprogress.py, loaded by path (it isn't on sys.path and a name clash with
    the board's own modules is avoided). None when it can't be found or loaded."""
    if "mod" in _module:
        return _module["mod"]
    mod = None
    for lib in LIB_CANDIDATES:
        path = os.path.join(lib, "inprogress.py") if lib else None
        if not path or not os.path.isfile(path):
            continue
        try:
            spec = importlib.util.spec_from_file_location("sswt_board_inprogress", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            break
        except Exception:  # noqa: BLE001  a broken module must not take the board down
            mod = None
    _module["mod"] = mod
    return mod


def roots_of(datas, extra=None):
    """Primary-checkout paths to check: each local host's project paths that exist, deduplicated by
    real path, in a stable order. `datas` is an iterable of (is_local, host data) pairs."""
    found = {}
    for is_local, data in datas:
        if not is_local:
            continue
        for proj in (data or {}).get("projects") or []:
            add(found, proj.get("path"))
    for path in (extra if extra is not None else (os.environ.get("SSWT_BOARD_LEASE_ROOTS") or "").split(":")):
        add(found, path)
    return sorted(found.values())


def add(found, path):
    if not isinstance(path, str) or not path.strip():
        return
    try:
        real = os.path.realpath(path)
    except (OSError, ValueError):
        return
    if os.path.isdir(real):
        found.setdefault(real, real)


def default_state():
    """`inprogress.session_state` with `ps` read once per collection instead of once per lease."""
    mod = inprogress()
    cache = {}

    def state(session, host, provider):
        if "ps" not in cache and host == mod.local_host():
            rc, out, _ = C.run(["ps", "-axo", "command"], timeout=PS_TIMEOUT_S)
            cache["ps"] = out if rc == 0 else ""
        return mod.session_state(session, host, provider, ps_output=cache.get("ps", ""))
    return state


def item_text(line):
    """The item's first line without its checkbox marker (inprogress cuts it at 80 characters)."""
    text = (line or "").strip()
    cut = len(line or "") >= 80
    for marker in ("- [ ] ", "- [x] ", "- "):
        if text.startswith(marker):
            text = text[len(marker):].strip()
            break
    return text + "\u2026" if cut else text


def collect(roots, state=None, lease_status=None):
    """{"issues": [...], "live": n, "checked": n, "errors": n} for these primary checkouts.

    `state` and `lease_status` are injectable for tests; the defaults are inprogress.session_state
    (with one cached `ps`) and inprogress.lease_status. Each issue: repo, root, item, session,
    provider, host, expected (the lease's UTC `YYYY-MM-DDTHH:MMZ`), state (`dead` | `unknown`)."""
    out = {"issues": [], "live": 0, "checked": 0, "errors": 0}
    if lease_status is None:
        mod = inprogress()
        if mod is None:
            out["errors"] = 1
            out["error"] = "advance-roadmap inprogress.py not found"
            return out
        lease_status = mod.lease_status
        state = state or default_state()
    for root in roots:
        try:
            rows = lease_status(root, state=state) if state else lease_status(root)
        except Exception:  # noqa: BLE001  odd files, symlinks, a non-git folder: skip this checkout
            out["errors"] += 1
            continue
        out["checked"] += 1
        for row in rows or []:
            try:
                item, session, provider, host, expected, st = row
            except (TypeError, ValueError):
                out["errors"] += 1
                continue
            if st not in ISSUE_STATES:
                out["live"] += 1
                continue
            out["issues"].append({"repo": os.path.basename(root.rstrip("/")) or root, "root": root, "item": item_text(item),
                                  "session": session, "provider": provider, "host": host, "expected": expected, "state": st})
    out["issues"].sort(key=lambda i: (ISSUE_STATES.index(i["state"]), i["expected"], i["repo"], i["item"]))
    out["total"] = len(out["issues"])
    del out["issues"][MAX_ISSUES:]
    return out


def cached(roots, now=None, collector=collect):
    """collect(roots), reused for TTL_S while the roots stay the same. Never raises."""
    now = time.time() if now is None else now
    key = list(roots)
    with _lock:
        if _cache["data"] is not None and _cache["roots"] == key and now - _cache["at"] < TTL_S:
            return _cache["data"]
    try:
        data = collector(key)
    except Exception as e:  # noqa: BLE001
        data = {"issues": [], "live": 0, "checked": 0, "errors": 1, "total": 0, "error": str(e)[:200]}
    with _lock:
        _cache.update(at=now, roots=key, data=data)
    return data
