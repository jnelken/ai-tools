"""Host snapshots, GitHub facts and local extras for session and worktree cards.

Per host: `paradev snapshot`, `workspaces list` and `projects list`. Per repo: two light
`gh pr list` calls (open PRs with body and checks; every state without them), cached 3 min,
and held off until the quota resets once GitHub reports a rate limit.
Local hosts add host.db (permission prompts, transcript paths), git (dirty, net-new vs
main, post-pr marks) and the transcript tail; remote hosts add a screen read for Decisions.
Every subprocess has a timeout. A failing host or repo becomes a banner, its last good data
is reused and marked stale, and its cards are flagged incomplete so overrides hold.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import decisions
import models
import state

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import sswt_handoff_receipts as H  # noqa: E402

PARADEV = os.environ.get("SSWT_BOARD_PARADEV", "paradev")
HOME = os.path.expanduser("~")
PR_TTL_S = 180
ERROR_BACKOFF_S = 60  # after a failed fetch, don't retry that repo sooner
RATE_FALLBACK_S = 300  # rate-limited but the reset time couldn't be read
TAIL_BYTES = 2 * 1024 * 1024
MAIN_CANDIDATES = ("origin/main", "origin/master", "main", "master")
ROOT_BRANCHES = {"main", "master"}
OPEN_FIELDS = "number,headRefName,state,isDraft,body,autoMergeRequest,reviewDecision,statusCheckRollup,labels,baseRefName,mergedAt,url,title"
ALL_FIELDS = "number,headRefName,state,isDraft,baseRefName,mergedAt,url,title"
_lock = threading.Lock()
_pr_cache = {}      # slug -> (fetched_at, {branch: [pr]}, error)
_retry_at = {}      # slug -> epoch before which a failed fetch is not retried
_rate_until = 0     # epoch before which no GitHub call is made (rate limit hit)
_host_cache = {}    # host id -> last good host data
_tail_cache = {}    # transcript path -> ((mtime, size), facts)
_screen_cache = {}  # terminal id -> ((title, state), parsed)


def run(argv, timeout=20, cwd=None):
    """(rc, stdout, stderr); rc None when it couldn't run or timed out."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=cwd, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout or "", p.stderr or ""
    except FileNotFoundError:
        return None, "", f"{argv[0]} not installed"
    except subprocess.TimeoutExpired:
        return None, "", f"timed out after {timeout}s"
    except OSError as e:
        return None, "", str(e)


def pjson(*args, timeout=20):
    rc, out, err = run([PARADEV, *args, "--json"], timeout=timeout)
    if rc != 0:
        raise RuntimeError((err or out).strip()[:200] or f"exit {rc}")
    return json.loads(out)


class Host:
    def __init__(self, hid, name, local, online):
        self.id, self.name, self.local, self.online = hid, name, local, online

    @property
    def flags(self):
        return ["--local"] if self.local else ["--host", self.id]


def list_hosts():
    rows = pjson("hosts", "list")
    try:
        local_id = pjson("status").get("hostId")
    except (RuntimeError, ValueError):
        local_id = None
    return [Host(r["id"], r.get("name") or r["id"], r.get("online") == "local" or r["id"] == local_id,
                 r.get("online") in ("local", "yes", True)) for r in rows]


# glyph_of: copied from skills/unblock-sessions/unblock.py
def glyph_of(title):
    if not title:
        return None
    first = title.split(" ", 1)[0]
    return first if not first.isascii() else None


# cli_snapshot: copied from apps/agent-count/collector.py (adapted to the Host flags)
def cli_snapshot(host):
    result = pjson("snapshot", *([] if host.local else ["--host", host.id]))
    if not isinstance(result, dict) or not isinstance(result.get("workspaces"), list):
        raise ValueError("Invalid host snapshot")
    return result


def repo_slug(url):
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?/?$", url or "")
    return m.group(1) if m else None


def host_data(host):
    with ThreadPoolExecutor(3) as pool:
        snap = pool.submit(cli_snapshot, host)
        wss = pool.submit(pjson, "workspaces", "list", *host.flags)
        projs = pool.submit(pjson, "projects", "list", *host.flags)
        data = {"snapshot": snap.result(), "workspaces": wss.result(), "projects": projs.result()}
    try:
        data["handoff_receipts"] = H.collect(host, data, pjson, HOME)
    except (OSError, RuntimeError, ValueError):
        data["handoff_receipts"] = {}
    return data


# ── GitHub ───────────────────────────────────────────────────────────────────

# best_pr: copied from skills/reap-adv-roadmap-sswts/scripts/survey.py, ranked open > merged > closed per the spec
def best_pr(prs):
    if not prs:
        return None

    def rank(pr):
        return {"OPEN": 0, "MERGED": 1, "CLOSED": 2}.get((pr.get("state") or "").upper(), 9)

    return sorted(prs, key=rank)[0]


def ci_state(rollup):
    states = set()
    for c in rollup or []:
        if c.get("__typename") == "StatusContext":
            s = (c.get("state") or "").upper()
            states.add("fail" if s in ("FAILURE", "ERROR") else "pending" if s in ("PENDING", "EXPECTED") else "pass")
        elif (c.get("status") or "").upper() != "COMPLETED":
            states.add("pending")
        else:
            bad = (c.get("conclusion") or "").upper() in ("FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE")
            states.add("fail" if bad else "pass")
    for s in ("fail", "pending", "pass"):
        if s in states:
            return s
    return None


def normalize_pr(p):
    return {"number": p.get("number"), "state": p.get("state"), "isDraft": bool(p.get("isDraft")),
            "body": p.get("body") or "", "autoMerge": bool(p.get("autoMergeRequest")),
            "reviewDecision": p.get("reviewDecision"), "labels": [lb.get("name") for lb in p.get("labels") or []],
            "baseRefName": p.get("baseRefName"), "checks": ci_state(p.get("statusCheckRollup")),
            "mergedAt": p.get("mergedAt"), "url": p.get("url"), "title": p.get("title")}


# bulk_prs_by_branch: adapted from skills/reap-adv-roadmap-sswts/scripts/survey.py (split in two: one
# heavy all-state call with bodies and checks returned 502s and took ~17 s on a busy repo)
def bulk_prs_by_branch(slug):
    base = ["gh", "pr", "list", "--repo", slug, "--json"]
    rc1, out1, err1 = run([*base, OPEN_FIELDS, "--state", "open", "--limit", "100"], timeout=30)
    rc2, out2, err2 = run([*base, ALL_FIELDS, "--state", "all", "--limit", "200"], timeout=30)
    if rc1 != 0 or rc2 != 0:
        raise RuntimeError((err1 or err2 or "gh failed").strip()[:200])
    by_num = {p["number"]: p for p in json.loads(out2)}
    by_num.update({p["number"]: p for p in json.loads(out1)})
    out = {}
    for p in by_num.values():
        out.setdefault(p.get("headRefName") or "", []).append(normalize_pr(p))
    return out


def is_rate_limited(err):
    return "rate limit" in (err or "").lower()


def rate_reset_at(now):
    """Epoch the GraphQL quota resets. `gh api rate_limit` doesn't spend quota."""
    rc, out, _ = run(["gh", "api", "rate_limit", "--jq", ".resources.graphql.reset"], timeout=15)
    try:
        return max(int(out.strip()), now)
    except ValueError:
        return now + RATE_FALLBACK_S


def prs_for(slug, now):
    """(branch -> [pr], error). Fresh for PR_TTL_S; on failure the last good data with the error,
    and no retry until ERROR_BACKOFF_S later (or, once rate limited, until the quota resets)."""
    global _rate_until
    with _lock:
        hit = _pr_cache.get(slug)
        blocked = _rate_until > now or _retry_at.get(slug, 0) > now
    if hit and now - hit[0] < PR_TTL_S and not hit[2]:
        return hit[1], None
    if blocked and hit and hit[2]:
        return hit[1], hit[2]
    try:
        data = bulk_prs_by_branch(slug)
        with _lock:
            _pr_cache[slug] = (now, data, None)
            _retry_at.pop(slug, None)
        return data, None
    except (RuntimeError, ValueError) as e:
        limited = is_rate_limited(str(e))
        reset = rate_reset_at(now) if limited else 0
        stale = hit[1] if hit else None
        with _lock:
            _pr_cache[slug] = (hit[0] if hit else 0, stale, str(e))
            if limited:
                _rate_until = max(_rate_until, reset)
            else:
                _retry_at[slug] = now + ERROR_BACKOFF_S
        return stale, str(e)


# ── local extras ─────────────────────────────────────────────────────────────

def bindings():
    """Compatibility entry point; sessions owns the local session joins."""
    import sessions
    return sessions.bindings()


# net_new_vs_main: copied from skills/reap-adv-roadmap-sswts/scripts/survey.py (condensed)
def net_new_vs_main(wt, branch, main_ref):
    rc, out, err = run(["git", "-C", wt, "merge-tree", "--write-tree", "--name-only", main_ref, branch], timeout=15)
    lines = out.splitlines()
    tree = lines[0].strip() if lines else ""
    if rc not in (0, 1) or not tree:
        return "error"
    conflicts = []
    for ln in lines[1:]:
        if not ln.strip():
            break
        conflicts.append(ln.strip())
    excludes = [f":(top,exclude){f}" for f in conflicts]
    rc2, delta, _ = run(["git", "-C", wt, "diff", "--stat", main_ref, tree, "--", ":/", *excludes], timeout=15)
    if rc2 != 0 or (rc != 0 and not conflicts):
        return "error"
    return "net-new" if delta.strip() else "conflicts" if conflicts else "empty"


def git_facts(wt, branch, need_net_new):
    if not wt or not os.path.isdir(wt):
        return {"dirty": None, "net_new": None, "post_pr_marks": False, "missing": True}
    rc, out, _ = run(["git", "-C", wt, "status", "--porcelain"], timeout=10)
    facts = {"dirty": bool(out.strip()) if rc == 0 else None, "net_new": None, "post_pr_marks": False}
    rc, gd, _ = run(["git", "-C", wt, "rev-parse", "--absolute-git-dir"], timeout=5)
    if rc == 0:
        facts["post_pr_marks"] = os.path.exists(os.path.join(gd.strip(), "post-pr-marks"))
    if need_net_new:
        ref = next((r for r in MAIN_CANDIDATES
                    if run(["git", "-C", wt, "rev-parse", "--verify", "-q", r], timeout=5)[0] == 0), None)
        facts["net_new"] = net_new_vs_main(wt, branch, ref) if ref else "error"
    return facts


# ── preview links ────────────────────────────────────────────────────────────
# A deploy-preview URL (Netlify deploy-preview-N--site / branch--site, Vercel) mentioned in ANY turn
# of a session is kept as its own value in the `previews` state file, with the text around it as its
# context, so the card and pane can list every preview long after the turn that mentioned it
# scrolled out of the tail window. Scans are incremental: only bytes past the last offset (less a
# small overlap) are read.
PREVIEW_RE = re.compile(rb"https://(?:[a-z0-9-]*--[a-z0-9-]+\.netlify\.app|[a-z0-9-]+\.vercel\.app)"
                        rb"(?:[/?#][^\s\"'\\<>)\]`*]*)?", re.I)
DEPLOY_N = re.compile(r"deploy-preview-(\d+)--")
PREVIEW_CHUNK = 8 * 1024 * 1024
PREVIEW_OVERLAP = 512
PREVIEW_KEEP = 12
PREVIEW_VERSION = 2      # 1 stored bare URLs; a stored record of another version is rescanned once
PREVIEW_CONTEXT = 140
_previews = None   # {session: {path, offset, ver, urls: [{url, context}]}}, loaded once from the state file
_previews_lock = threading.Lock()
# Where the text around a URL ends: an unescaped quote or \n / \r escape (the transcript is JSONL, so a
# message is one JSON string), or a real newline (PR bodies and other plain text).
_BREAK = re.compile(rb'(?<!\\)"|\\n|\\r|\n')
_PAIR = re.compile(r"\\u(d[89ab][0-9a-f]{2})\\u(d[c-f][0-9a-f]{2})", re.I)
_ESCAPE = re.compile(r"\\(u[0-9a-fA-F]{4}|.)", re.S)
_SIMPLE = {"n": " ", "r": " ", "t": " ", "b": "", "f": ""}


def _unescape(frag):
    """A JSON string body, cut out of a transcript line, as text. A cut that lands inside an escape
    (a lone surrogate half, a trailing backslash) is decoded as far as it goes, never raising."""
    try:
        return json.loads(b'"' + frag + b'"')
    except ValueError:
        pass
    text = _PAIR.sub(lambda m: chr(0x10000 + ((int(m.group(1), 16) - 0xD800) << 10) + (int(m.group(2), 16) - 0xDC00)),
                     frag.decode("utf-8", "replace"))

    def one(m):
        tok = m.group(1)
        if tok[0] == "u" and len(tok) == 5:
            n = int(tok[1:], 16)
            return "\ufffd" if 0xD800 <= n <= 0xDFFF else chr(n)
        return _SIMPLE.get(tok, tok)
    return _ESCAPE.sub(one, text).rstrip("\\")


_MD_LINK = re.compile(r"\[([^\]\n]*)\]\((?:[^)\s]*)\)")
_LEAD = re.compile(r"^\s*(?:[-*+\u2022>]|\d+[.)])\s+")


def clean_context(text, url):
    """The words around a preview URL: a markdown link's label when the URL is one, otherwise the
    line it sits on, without the URL, list markers or markdown, capped at PREVIEW_CONTEXT."""
    label = re.search(r"\[([^\]\n]+)\]\(\s*" + re.escape(url), text)
    if label and re.search(r"[A-Za-z0-9]", label.group(1)) and url not in label.group(1):
        out = label.group(1)
    else:
        out = text.replace(url, " ")
        out = _MD_LINK.sub(lambda m: m.group(1), out)
        out = re.sub(r"https?://\S+", " ", out)
        out = _LEAD.sub("", out)
    out = re.sub(r"[`*_~]+", "", out)
    out = re.sub(r"\(\s*\)|\[\s*\]", " ", out)
    out = " ".join(out.split()).strip(" \t:;,-\u2013\u2014|>(")
    out = out.rstrip(" :;,-\u2013\u2014|(")
    if not re.search(r"[A-Za-z]", out):
        return ""
    return out if len(out) <= PREVIEW_CONTEXT else out[:PREVIEW_CONTEXT - 1].rstrip() + "\u2026"


def _context(data, start, end, url, raw):
    lo, hi = max(0, start - 600), min(len(data), end + 600)
    left = 0
    for m in _BREAK.finditer(data, lo, start):
        left = m.end()
    left = left or lo
    m = _BREAK.search(data, end, hi)
    right = m.start() if m else hi
    frag = data[left:right]
    text = frag.decode("utf-8", "replace") if raw else _unescape(frag)
    return clean_context(text.encode("utf-8", "replace").decode("utf-8"), url)  # a lone surrogate half becomes ?


def preview_matches(data, final=True, raw=False):
    """[(url, context)] for the preview URLs in bytes, in order. `raw` is plain text (a PR body)
    rather than JSONL. A match touching the end of a block may be cut off by it, so it is left for
    the next scan (which starts PREVIEW_OVERLAP bytes back)."""
    out = []
    for m in PREVIEW_RE.finditer(data):
        if m.end() == len(data) and not final:
            continue
        url = m.group(0).decode("ascii", "ignore").rstrip(".,;:!?")
        if url:
            out.append((url, _context(data, m.start(), m.start() + len(url), url, raw)))
    return out


def _merge(entries, url, context):
    """Move `url` to the end (newest last). Its context is the first non-empty one seen."""
    old = next((e for e in entries if e["url"] == url), None)
    if old:
        entries.remove(old)
        context = old.get("context") or context
    entries.append({"url": url, "context": context})


def _entries(urls):
    """Stored urls in either format (v1: bare strings) as [{url, context}]."""
    return [{"url": u, "context": ""} if isinstance(u, str) else {"url": u["url"], "context": u.get("context") or ""}
            for u in urls or [] if isinstance(u, str) or (isinstance(u, dict) and u.get("url"))]


def scan_preview_urls(path, rec=None, chunk=PREVIEW_CHUNK):
    """The record {path, offset, ver, urls: [{url, context}]} for a transcript after scanning what it
    gained since `rec`. A record of another version, another file or a longer offset starts over."""
    size = os.path.getsize(path)
    if not rec or rec.get("path") != path or rec.get("ver") != PREVIEW_VERSION or size < rec.get("offset", 0):
        rec = {"path": path, "offset": 0, "ver": PREVIEW_VERSION, "urls": []}
    if size == rec["offset"]:
        return rec
    urls = _entries(rec["urls"])
    pos = max(0, rec["offset"] - PREVIEW_OVERLAP)
    with open(path, "rb") as f:
        while pos < size:
            f.seek(pos)
            data = f.read(chunk)
            last = pos + len(data) >= size
            for url, ctx in preview_matches(data, final=False):
                _merge(urls, url, ctx)
            if last:
                break
            pos += max(1, len(data) - PREVIEW_OVERLAP)
    return {"path": path, "offset": size, "ver": PREVIEW_VERSION, "urls": urls[-PREVIEW_KEEP:]}


def preview_entries(session, path, chunk=PREVIEW_CHUNK):
    """Stored previews [{url, context}] for a session (newest last), refreshed from its transcript when it grew."""
    global _previews
    if not session or not path:
        return []
    with _previews_lock:
        if _previews is None:
            _previews = state.load("previews")
        rec = _previews.get(session)
    try:
        new = scan_preview_urls(path, rec, chunk)
    except OSError:
        return _entries((rec or {}).get("urls"))
    if new != rec:
        with _previews_lock:
            _previews[session] = new
            state.save("previews", _previews)
    return new["urls"]


def preview_urls(session, path, chunk=PREVIEW_CHUNK):
    return [e["url"] for e in preview_entries(session, path, chunk)]


def fits_pr(url, pr_number):
    """A deploy-preview-N URL only belongs to PR N; a branch deploy or no PR number fits anything."""
    m = DEPLOY_N.search(url)
    return not (m and pr_number is not None and int(m.group(1)) != pr_number)


def list_previews(*groups, pr_number=None):
    """Entries from each group (each newest last), newest first, one per URL (the first non-empty
    context wins), keeping only those that fit the PR."""
    out = []
    for entries in groups:
        for e in reversed(_entries(entries)):
            if not fits_pr(e["url"], pr_number):
                continue
            old = next((x for x in out if x["url"] == e["url"]), None)
            if old:
                old["context"] = old["context"] or e["context"]
            else:
                out.append(dict(e))
    return out


def pick_preview(urls, pr_number=None):
    """The newest URL fit for a card."""
    found = list_previews(urls, pr_number=pr_number)
    return found[0]["url"] if found else None


def body_previews(body):
    """[{url, context}] from a PR body (text, not JSONL), in order."""
    return [{"url": u, "context": c} for u, c in preview_matches((body or "").encode("utf-8", "ignore"), final=True, raw=True)]


def body_preview_urls(body):
    return [e["url"] for e in body_previews(body)]


# tail_entries: copied from automations/reap-sswts/reap.py
def tail_entries(path):
    with open(path, "rb") as f:
        size = os.path.getsize(path)
        if size > TAIL_BYTES:
            f.seek(size - TAIL_BYTES)
            f.readline()
        lines = f.read().decode("utf-8", "replace").splitlines()
    entries = []
    for line in lines:
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return entries, any("ExitPlanMode" in ln or "plan_file_reference" in ln for ln in lines)


def last_model(entries):
    """The raw model id of the newest main-thread assistant entry that names one (a synthetic error entry or a
    subagent's sidechain turn doesn't count), from the entries transcript_facts already parsed."""
    for e in reversed(entries):
        if e.get("type") != "assistant" or e.get("isSidechain"):
            continue
        m = (e.get("message") or {}).get("model")
        if isinstance(m, str) and models.normalize(m):
            return m
    return None


CODEX_SCAN_BYTES = 8 * 1024 * 1024
CODEX_CHUNK = 256 * 1024
_codex_cache = {}   # rollout path -> ((mtime, size), model)
_MODEL_FIELD = re.compile(rb'"model"\s*:\s*"([^"\\]+)"')


def codex_model(path):
    """The model of a Codex rollout's newest turn_context, read backwards in chunks (bounded), cached by mtime and size."""
    try:
        st = os.stat(path)
    except (OSError, TypeError):
        return None
    key = (st.st_mtime, st.st_size)
    hit = _codex_cache.get(path)
    if hit and hit[0] == key:
        return hit[1]
    found, end = None, st.st_size
    try:
        with open(path, "rb") as f:
            while end > 0 and found is None and st.st_size - end < CODEX_SCAN_BYTES:
                start = max(0, end - CODEX_CHUNK)
                f.seek(start)
                data = f.read(end - start)
                for line in reversed(data.split(b"\n")):
                    if b'"turn_context"' in line:
                        m = _MODEL_FIELD.search(line)
                        if m and models.normalize(m.group(1).decode("utf-8", "replace")):
                            found = m.group(1).decode("utf-8", "replace")
                            break
                nl = data.find(b"\n")
                end = start + nl if start and nl > 0 else start  # the cut first line is re-read whole by the next chunk
    except OSError:
        found = None
    _codex_cache[path] = (key, found)
    return found


def transcript_facts(path):
    """{decisions, ask_user, plan, at} from the transcript's last turn, cached by mtime and size."""
    try:
        st = os.stat(path)
    except (OSError, TypeError):
        return None
    key = (st.st_mtime, st.st_size)
    hit = _tail_cache.get(path)
    if hit and hit[0] == key:
        return hit[1]
    entries, plan = tail_entries(path)
    last = None
    for e in entries:
        # A compaction summary is a user-role entry the harness writes, not a prompt from Jake: skip it so
        # a session compacted while idle still shows the question it was waiting on.
        if (e.get("type") in ("user", "assistant") and not e.get("isSidechain") and not e.get("isMeta")
                and not e.get("isCompactSummary")):
            last = e
    facts = {"decisions": None, "tail": None, "sections": [], "ask_user": None, "error": None, "plan": plan, "at": st.st_mtime,
             "model": last_model(entries)}
    if last and last.get("type") == "assistant" and last.get("isApiErrorMessage"):
        # A failed turn ends in a synthetic assistant entry holding the API's error text.
        blocks = [b for b in last.get("message", {}).get("content") or [] if isinstance(b, dict) and b.get("type") == "text"]
        facts["error"] = " ".join(" ".join(b.get("text", "") for b in blocks).split())[:300] or last.get("error") or "API error"
    elif last and last.get("type") == "assistant":
        blocks = [b for b in last.get("message", {}).get("content") or [] if isinstance(b, dict)]
        said = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        facts["decisions"], facts["tail"], facts["sections"] = decisions.parse(said), decisions.tail_section(said), decisions.reply_sections(said)
        ask = next((b for b in blocks if b.get("type") == "tool_use" and b.get("name") == "AskUserQuestion"), None)
        if ask:
            qs = (ask.get("input") or {}).get("questions") or [{}]
            facts["ask_user"] = qs[0].get("question") or "question dialog"
    _tail_cache[path] = (key, facts)
    return facts


def screen_facts(host, ws_id, term, refresh=False):
    """{decisions, tail} from the rendered screen (remote hosts, non-Claude tabs), cached per tab title."""
    key = (term.get("title"), term.get("state"))
    hit = _screen_cache.get(term["id"])
    if hit and hit[0] == key and not refresh:
        return hit[1]
    rc, out, _ = run([PARADEV, "terminals", "read", *host.flags, "--workspace", ws_id, "--terminal", term["id"],
                      "--max-lines", "150", "--json"], timeout=30)
    facts = {"decisions": None, "tail": None, "sections": []}
    if rc == 0:
        try:
            screen = json.loads(out).get("text") or ""
            facts = {"decisions": decisions.parse(screen), "tail": decisions.tail_section(screen),
                     "sections": decisions.reply_sections(screen, screen=True)}
        except ValueError:
            pass
    _screen_cache[term["id"]] = (key, facts)
    return facts


def screen_decisions(host, ws_id, term, refresh=False):
    return screen_facts(host, ws_id, term, refresh)["decisions"]
