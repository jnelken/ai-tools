"""flush.py against a fake gh, a fake security, a local Slack stub and a fake HOME.

    python3 -m pytest automations/pr-review-batch/tests
    python3 -m unittest discover -s automations/pr-review-batch/tests
"""

import datetime as dt
import glob
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FLUSH = os.path.join(HERE, "..", "flush.py")
REPO = "acme/app"
A = f"https://github.com/{REPO}/pull/1"
B = f"https://github.com/{REPO}/pull/2"
C = f"https://github.com/{REPO}/pull/3"
# 2026-01-01T10:00:00Z, a :00 boundary.
T0 = dt.datetime(2026, 1, 1, 10, 0, tzinfo=dt.timezone.utc).timestamp()

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
d = os.environ["FAKE_DIR"]
home = os.environ["HOME"]
state = os.path.join(home, ".claude", "state")
a = sys.argv[1:]
prs_path = os.path.join(d, "prs.json")
prs = json.load(open(prs_path))

def event(s):
    open(os.path.join(d, "events"), "a").write(s + "\n")

def posted_has(url):
    p = os.path.join(state, "pr-review-posted.jsonl")
    return os.path.exists(p) and url in open(p).read()

if a[:2] == ["auth", "status"]:
    sys.exit(0)
if a[:2] == ["api", "graphql"]:
    fields = dict(x.split("=", 1) for i, x in enumerate(a) if i and a[i-1] in ("-f", "-F"))
    n = int(fields["n"])
    event(f"api graphql {n}")
    url = f"https://github.com/{fields['o']}/{fields['r']}/pull/{n}"
    pr = prs.get(url, {})
    if os.path.exists(os.path.join(d, "graphql_fails")) or pr.get("graphql_fails"):
        sys.exit("fake gh: graphql network boom")
    if os.path.exists(os.path.join(d, "graphql_schema_error")):
        sys.exit("Field 'stack' doesn't exist on type 'PullRequest'")
    if os.path.exists(os.path.join(d, "graphql_bad_json")):
        print("bad JSON")
        sys.exit(0)
    if os.path.exists(os.path.join(d, "graphql_errors")):
        print(json.dumps({"errors": [{"message": "backend unavailable"}]}))
        sys.exit(0)
    if "graphql_payload" in pr:
        print(json.dumps(pr["graphql_payload"]))
        sys.exit(0)
    stack = pr.get("stack")
    entry = None
    if stack:
        entry = {"position": stack["position"]}
        nodes = [{"position": p["stack"]["position"],
                  "pullRequest": {"number": int(u.rsplit("/", 1)[1]), "state": p["state"],
                                  "headRefName": p.get("headRefName", "branch")}}
                 for u, p in prs.items() if p.get("stack", {}).get("number") == stack["number"]
                 and u.startswith(f"https://github.com/{fields['o']}/{fields['r']}/pull/")]
        stack = {"number": stack["number"], "size": len(nodes), "entries": {"nodes": nodes}}
    out = {"stackEntry": entry, "stack": stack}
    print(json.dumps({"data": {"repository": {"pullRequest": out}}}))
    sys.exit(0)
if a[:2] == ["stack", "unstack"]:
    repo = os.environ.get("GH_REPO")
    event(f"unstack {a[2]} repo={repo}")
    if os.path.exists(os.path.join(d, "unstack_fails")):
        sys.exit("fake gh: unstack boom")
    for u, p in prs.items():
        if (p.get("stack", {}).get("number") == int(a[2]) and p["state"] == "OPEN"
                and u.startswith(f"https://github.com/{repo}/pull/")):
            del p["stack"]
    json.dump(prs, open(prs_path, "w"))
    sys.exit(0)
if a[:1] == ["api"]:
    event("api")
    print("main")
    sys.exit(0)
url = a[2] if len(a) > 2 else None
pr = prs.get(url)
if a[:2] == ["pr", "checks"]:
    event("checks " + url)
    checks = pr.get("checks", [{"name": "ci", "bucket": "pass"}])
    if checks == "none":
        sys.exit("no checks reported on the 'x' branch")
    if checks == "error":
        sys.exit("fake gh: checks boom")
    print(json.dumps(checks))
    buckets = {c["bucket"] for c in checks}
    sys.exit(1 if buckets & {"fail", "cancel"} else 8 if "pending" in buckets else 0)
if a[:2] == ["pr", "list"] and "--search" not in a:
    if os.path.exists(os.path.join(d, "list_fails")):
        sys.exit("fake gh: list boom")
    repo, base = a[a.index("--repo") + 1], a[a.index("--base") + 1]
    state = a[a.index("--state") + 1].upper()
    event(f"list {repo} base={base} {state}")
    print(json.dumps([{"number": int(u.rsplit("/", 1)[1]), "url": u, "title": p.get("title", ""),
                       "headRefName": p.get("headRefName", ""), "body": p.get("body", ""),
                       "reviewDecision": p.get("reviewDecision", "")}
                      for u, p in prs.items()
                      if f"github.com/{repo}/" in u and p["state"] == state and p["baseRefName"] == base]))
    sys.exit(0)
if a[:2] == ["pr", "list"]:
    if os.path.exists(os.path.join(d, "list_fails")):
        sys.exit("fake gh: list boom")
    repo = a[a.index("--repo") + 1]
    term = a[a.index("--search") + 1].split()[0]
    event(f"list {repo} {term}")
    # Loose like GitHub search: a substring hit, so CON-44 also finds CON-441.
    print(json.dumps([{"number": int(u.rsplit("/", 1)[1]), "title": p["title"], "url": u, "body": p["body"]}
                      for u, p in prs.items()
                      if f"github.com/{repo}/" in u and p["state"] == "OPEN"
                      and p["baseRefName"] == "main" and term in p.get("title", "")]))
    sys.exit(0)
if a[:2] == ["pr", "view"] and "url,number,title" in a:
    print(json.dumps({"url": url, "number": int(url.rsplit("/", 1)[1]), "title": pr["title"]}))
    sys.exit(0)
if a[:2] == ["pr", "view"] and "url,number,body" in a:
    print(json.dumps({"url": url, "number": int(url.rsplit("/", 1)[1]), "body": pr["body"]}))
    sys.exit(0)
if a[:2] == ["pr", "view"] and "body" in a:
    if pr.get("fail"):
        sys.exit("fake gh: boom")
    print(pr["body"])
elif a[:2] == ["pr", "view"]:
    event("view " + url)
    once = os.path.join(d, "on_first_view")
    if os.path.exists(once):
        hook = json.load(open(once))
        os.unlink(once)
        if hook.get("live"):
            open(os.path.join(state, "pr-review-queue.jsonl"), "a").write(hook["live"])
        if hook.get("claimed"):
            import glob
            f = sorted(glob.glob(os.path.join(state, "pr-review-queue.jsonl.flushing.*")))[-1]
            open(f, "a").write(hook["claimed"])
    if pr is None or pr.get("fail"):
        sys.exit("fake gh: boom")
    if pr.get("weird"):
        print("[]")
        sys.exit(0)
    out = {k: pr[k] for k in ("state", "baseRefName", "headRefOid", "isDraft")}
    out["headRefName"] = pr.get("headRefName", "branch-" + url.rsplit("/", 1)[1])
    out["autoMergeRequest"] = pr.get("autoMergeRequest")
    if "title" in pr:
        out["title"] = pr["title"]
    print(json.dumps(out))
elif a[:2] == ["pr", "edit"]:
    if os.path.exists(os.path.join(d, "badge_fails")):
        sys.exit("fake gh: badge failed")
    body = open(a[a.index("--body-file") + 1]).read()
    pr["body"] = body
    event(f"badge {url} posted={posted_has(url)}")
elif a[:2] == ["pr", "ready"]:
    if os.path.exists(os.path.join(d, "ready_fails")):
        sys.exit("fake gh: undraft failed")
    pr["isDraft"] = False
    event(f"ready {url}")
elif a[:2] == ["pr", "merge"]:
    event(f"merge {url} {' '.join(a[3:])}")
    if pr.get("stack"):
        sys.exit("Auto-merge is not supported for stacked pull requests.")
    if os.path.exists(os.path.join(d, "merge_fails")):
        sys.exit("fake gh: merge boom")
    pr["autoMergeRequest"] = {"mergeMethod": a[-1][2:].upper()}
else:
    sys.exit(f"fake gh: unexpected {a}")
json.dump(prs, open(prs_path, "w"))
'''

FAKE_SECURITY = "#!/bin/sh\necho xoxp-test\n"
FAKE_MERGE_BATCH = r'''#!/usr/bin/env python3
import json, os, sys
d = os.environ["FAKE_DIR"]
a = sys.argv[1:]
assert len(a) == 4 and a[0] == "enqueue" and a[2] == "--expected-head"
with open(os.path.join(d, "events"), "a") as f:
    f.write("enqueue " + a[1] + " " + a[3] + "\n")
prs = json.load(open(os.path.join(d, "prs.json")))
pr = prs[a[1]]
if os.path.exists(os.path.join(d, "enqueue_fails")) or pr["headRefOid"] != a[3] or pr["isDraft"]:
    sys.exit(1)
'''


class Slack(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        srv = self.server
        srv.counter += 1
        ts = f"1000.{srv.counter:06d}"
        srv.requests.append({"auth": self.headers["Authorization"], **body, "ts": ts})
        with open(os.path.join(srv.fake, "events"), "a") as f:
            f.write(f"post {body['text']}\n")
        ok = body["text"] not in srv.fail_texts
        out = json.dumps({"ok": ok, **({"ts": ts} if ok else {"error": "rate_limited"})}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


class Harness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.home = os.path.join(t, "home")
        self.fake = os.path.join(t, "fake")
        self.bin = os.path.join(t, "bin")
        self.state = os.path.join(self.home, ".claude", "state")
        for p in (self.fake, self.bin, self.state):
            os.makedirs(p)
        for name, body in (("gh", FAKE_GH), ("security", FAKE_SECURITY)):
            path = os.path.join(self.bin, name)
            with open(path, "w") as f:
                f.write(body)
            os.chmod(path, 0o755)
        self.queue = os.path.join(self.state, "pr-review-queue.jsonl")
        self.posted = os.path.join(self.state, "pr-review-posted.jsonl")
        self.handoff = os.path.join(self.state, "pr-review-merge-handoff.jsonl")
        self.stack_holds = os.path.join(self.state, "pr-review-stack-holds.jsonl")
        self.flush_path = FLUSH
        self.config = os.path.join(self.state, "pr-review-batch.json")
        self.prs = {}
        for url, n in ((A, 1), (B, 2), (C, 3)):
            self.prs[url] = {"state": "OPEN", "baseRefName": "main", "headRefOid": f"sha{n}",
                             "isDraft": True, "body": f"## Summary\nPR {n}"}

        self.srv = http.server.HTTPServer(("127.0.0.1", 0), Slack)
        self.srv.requests, self.srv.fake, self.srv.fail_texts = [], self.fake, set()
        self.srv.counter = 0
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    # -- helpers --

    def entry(self, url, queued_min=0, **kw):
        n = int(url.rsplit("/", 1)[1])
        e = {"url": url, "repo": REPO, "pr": n, "text": f"<{url}|[api] PR {n}>",
             "headSha": f"sha{n}", "autoMerge": None, "queuedAt": iso(T0 - 600 + queued_min * 60)}
        e.update(kw)
        return e

    def enqueue(self, *entries, path=None):
        with open(path or self.queue, "a") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")

    def flush(self, *args, now=T0 + 60, expect=0):
        with open(os.path.join(self.fake, "prs.json"), "w") as f:
            json.dump(self.prs, f)
        env = {
            "HOME": self.home, "FAKE_DIR": self.fake, "PATH": f"{self.bin}:/usr/bin:/bin",
            "USER": "tester", "PR_REVIEW_BATCH_NOW": str(now),
            "PR_REVIEW_BATCH_SLACK_API": f"http://127.0.0.1:{self.srv.server_port}",
        }
        res = subprocess.run([sys.executable, "-I", self.flush_path, *args], env=env, capture_output=True, text=True)
        self.assertEqual(res.returncode, expect, res.stdout + res.stderr)
        with open(os.path.join(self.fake, "prs.json")) as f:
            self.prs = json.load(f)
        self.out = res.stdout
        return res.stdout

    def fake_merge_runner(self):
        root = os.path.join(self.tmp.name, "automations")
        review = os.path.join(root, "pr-review-batch")
        merge = os.path.join(root, "internal-tools-merge-batch")
        os.makedirs(review)
        os.makedirs(merge)
        self.flush_path = os.path.join(review, "flush.py")
        shutil.copyfile(FLUSH, self.flush_path)
        with open(os.path.join(merge, "merge_batch.py"), "w") as f:
            f.write(FAKE_MERGE_BATCH)

    def last_flush(self, when):
        with open(self.config, "w") as f:
            json.dump({"lastFlushAt": iso(when)}, f)

    def lines(self, path):
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [json.loads(x) for x in f if x.strip()]

    def events(self):
        p = os.path.join(self.fake, "events")
        return open(p).read().splitlines() if os.path.exists(p) else []

    def posted_texts(self):
        return [r["text"] for r in self.srv.requests]

    def threads(self):
        """[(text, parent text or None)] in post order: where each message went."""
        by_ts = {r["ts"]: r["text"] for r in self.srv.requests}
        return [(r["text"], by_ts.get(r.get("thread_ts"))) for r in self.srv.requests]

class FlushTest(Harness):
    def test_boundary_tick_prunes_holds_for_finished_prs_only(self):
        holds = os.path.join(self.state, "pr-review-holds.jsonl")
        self.prs[A]["state"] = "MERGED"
        self.prs[B]["state"] = "CLOSED"
        keep = [{"repo": REPO, "pr": 3, "reason": "parked"}, {"repo": REPO, "pr": 9, "reason": "gh fails"}]
        with open(holds, "w") as f:
            for n, why in ((1, "merged"), (2, "closed")):
                f.write(json.dumps({"repo": REPO, "pr": n, "reason": why}) + "\n")
            f.write(json.dumps(keep[0]) + "\n" + json.dumps(keep[1]) + "\n" + "not json\n")
            f.write(json.dumps({"repo": REPO, "pr": 4, "reason": "no trailing newline"}))
        self.last_flush(T0 - 1800)
        self.flush()
        with open(holds) as f:
            left = f.read().splitlines()
        self.assertEqual(json.loads(left[0]), keep[0])
        self.assertEqual(json.loads(left[1]), keep[1])
        self.assertEqual(left[2], "not json")
        self.assertEqual(len(left), 4)  # the 4th is PR 4, whose gh lookup fails (not in prs.json)

    def test_mid_window_tick_leaves_holds_alone(self):
        holds = os.path.join(self.state, "pr-review-holds.jsonl")
        self.prs[A]["state"] = "MERGED"
        with open(holds, "w") as f:
            f.write(json.dumps({"repo": REPO, "pr": 1, "reason": "merged"}) + "\n")
        self.last_flush(T0)
        self.flush(now=T0 + 600)
        self.assertEqual(len(self.lines(holds)), 1)

    # -- happy path / order --

    def test_posts_badges_undrafts_automerges_in_order(self):
        self.last_flush(T0 - 60)
        self.enqueue(self.entry(A, autoMerge="squash"))
        self.flush()
        self.assertEqual(self.posted_texts(), [f"<{A}|[api] PR 1>"])
        req = self.srv.requests[0]
        self.assertEqual(req["channel"], "C0APAAD3PP0")
        self.assertFalse(req["unfurl_links"])
        self.assertFalse(req["unfurl_media"])
        self.assertEqual(req["auth"], "Bearer xoxp-test")
        ev = [e for e in self.events() if not e.startswith(("view", "api"))]
        self.assertEqual(ev, [f"post <{A}|[api] PR 1>", f"badge {A} posted=True", f"ready {A}", f"merge {A} --auto --squash"])
        self.assertTrue(self.prs[A]["body"].endswith("\n\n---\n📣 **Posted to Slack**\n"))
        posted = self.lines(self.posted)
        self.assertEqual([(p["url"], p["repo"], p["pr"]) for p in posted], [(A, REPO, 1)])
        self.assertTrue(posted[0]["postedAt"].endswith("Z"))
        self.assertEqual(self.lines(self.queue), [])
        self.assertEqual(glob.glob(self.queue + ".flushing.*"), [])
        self.assertIn(f"posted {REPO}#1: badge=appended draft=cleared automerge=squash", self.out)

    def trunk_entry(self, head, **kw):
        self.prs[A]["headRefName"] = head
        return self.entry(A, autoMerge="squash", **kw)

    def assert_withheld(self):
        self.assertEqual(self.posted_texts(), [self.entry(A)["text"]])
        self.assertIn(f"badge {A} posted=True", self.events())
        self.assertIn(f"ready {A}", self.events())
        self.assertFalse([e for e in self.events() if e.startswith("merge ")])
        self.assertEqual(self.lines(self.posted)[0]["autoMergeWithheld"], "trunk PR: ask Jake")
        self.assertIn("automerge=withheld (trunk PR: ask Jake)", self.out)

    def test_feature_trunk_pr_posts_but_withholds_auto_merge(self):
        self.last_flush(T0 - 60)
        self.enqueue(self.trunk_entry("feature/x"))
        self.flush()
        self.assert_withheld()

    def test_deferral_bundle_pr_withholds_auto_merge(self):
        self.last_flush(T0 - 60)
        self.prs[A]["body"] = "## Summary\nb\n<!-- pr-review-deferred -->"
        self.enqueue(self.trunk_entry("bundle-branch", defer=True, releaseAt=iso(T0 - 600)))
        self.flush()
        self.assert_withheld()

    def test_ordinary_pr_still_auto_merges_and_records_nothing_withheld(self):
        self.last_flush(T0 - 60)
        self.enqueue(self.trunk_entry("fix-branch"))
        self.flush()
        self.assertIn(f"merge {A} --auto --squash", self.events())
        self.assertNotIn("autoMergeWithheld", self.lines(self.posted)[0])

    def test_posts_in_queued_order_one_message_each(self):
        self.last_flush(T0 - 60)
        self.enqueue(self.entry(B, queued_min=2), self.entry(A, queued_min=1), self.entry(C, queued_min=3))
        self.flush()
        self.assertEqual(self.posted_texts(), [f"<{u}|[api] PR {n}>" for u, n in ((A, 1), (B, 2), (C, 3))])

    def test_badge_is_idempotent_and_no_merge_when_null(self):
        self.last_flush(T0 - 60)
        self.prs[A]["body"] = "## Summary\nx\n\n---\n📣 **Posted to Slack**\n"
        self.prs[A]["isDraft"] = False
        self.enqueue(self.entry(A))
        self.flush()
        self.assertEqual(self.prs[A]["body"], "## Summary\nx\n\n---\n📣 **Posted to Slack**\n")
        ev = self.events()
        self.assertFalse(any(e.startswith(("badge", "ready", "merge")) for e in ev), ev)
        self.assertIn("badge=already draft=not draft automerge=off", self.out)

    def test_last_entry_per_url_wins(self):
        self.last_flush(T0 - 60)
        self.prs[A]["headRefOid"] = "sha1-new"
        self.enqueue(self.entry(A, queued_min=1), self.entry(A, queued_min=2, headSha="sha1-new", text="new"))
        self.flush()
        self.assertEqual(self.posted_texts(), ["new"])

    def test_newer_queued_at_beats_later_requeued_line(self):
        self.last_flush(T0 - 60)
        self.prs[A]["headRefOid"] = "sha1-new"
        self.enqueue(self.entry(A, queued_min=5, headSha="sha1-new", text="new"),
                     self.entry(A, queued_min=1, text="stale requeue"))
        self.flush()
        self.assertEqual(self.posted_texts(), ["new"])

    # -- drops --

    def assert_dropped(self, reason):
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual(self.lines(self.queue), [])
        self.assertIn(f"dropped {REPO}#1: {reason}", self.out)

    def test_drop_not_open(self):
        self.last_flush(T0 - 60)
        self.prs[A]["state"] = "MERGED"
        self.enqueue(self.entry(A))
        self.flush()
        self.assert_dropped("PR is MERGED")

    def test_drop_base_not_default(self):
        self.last_flush(T0 - 60)
        self.prs[A]["baseRefName"] = "feature/x"
        self.enqueue(self.entry(A))
        self.flush()
        self.assert_dropped("base feature/x is not the default branch main")

    def test_drop_internal_tools_without_explicit_reviewed_handoff(self):
        self.last_flush(T0 - 60)
        self.enqueue(self.entry(A, repo="Concentro-Inc/internal-tools"))
        self.flush()
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual(self.lines(self.queue), [])
        self.assertIn("dropped Concentro-Inc/internal-tools#1: internal-tools entry lacks", self.out)

    def internal_entry(self):
        url = "https://github.com/Concentro-Inc/internal-tools/pull/101"
        sha = "a" * 40
        self.prs[url] = {"state": "OPEN", "baseRefName": "main", "headRefOid": sha,
                         "isDraft": True, "body": "## Summary\nFix"}
        entry = self.entry(url, repo="Concentro-Inc/internal-tools", headSha=sha,
                           text=f"<{url}|[tools] Fix>", internalToolsMergeQueue=True)
        return url, sha, entry

    def test_internal_tools_rejects_unsafe_or_mismatched_handoff(self):
        url, sha, entry = self.internal_entry()
        for changes in ({"autoMerge": "squash"}, {"pr": 102}, {"headSha": sha[:9]}):
            with self.subTest(changes=changes):
                self.last_flush(T0 - 60)
                self.enqueue(dict(entry, **changes))
                self.flush()
                self.assertEqual(self.posted_texts(), [])
                self.assertEqual(self.lines(self.queue), [])
                self.assertIn("internal-tools entry lacks a valid reviewed-head merge handoff", self.out)

    def test_internal_tools_posts_before_queuing_reviewed_head(self):
        self.fake_merge_runner()
        url, sha, entry = self.internal_entry()
        self.last_flush(T0 - 60)
        self.enqueue(entry)
        self.flush()
        self.assertEqual(self.posted_texts(), [entry["text"]])
        events = [e for e in self.events() if not e.startswith(("view", "api", "checks"))]
        self.assertEqual(events, [f"post {entry['text']}", f"badge {url} posted=True",
                                  f"ready {url}", f"enqueue {url} {sha}"])
        self.assertEqual(self.lines(self.handoff), [{"url": url, "headSha": sha, "state": "queued"}])
        self.assertFalse(self.prs[url]["isDraft"])
        self.assertFalse(any(e.startswith("merge ") for e in events))

    def test_internal_tools_handoff_retries_without_reposting(self):
        self.fake_merge_runner()
        url, sha, entry = self.internal_entry()
        failure = os.path.join(self.fake, "enqueue_fails")
        open(failure, "w").close()
        self.last_flush(T0 - 60)
        self.enqueue(entry)
        self.flush()
        self.assertEqual(self.posted_texts(), [entry["text"]])
        self.assertEqual(self.lines(self.handoff), [])
        os.unlink(failure)
        self.flush("--dry-run", now=T0 + 600)
        self.assertEqual(sum(e.startswith("enqueue ") for e in self.events()), 1)
        self.assertEqual(self.lines(self.handoff), [])
        self.flush(now=T0 + 600)  # no review window or queued Slack message
        self.assertEqual(self.posted_texts(), [entry["text"]])
        self.assertEqual(self.lines(self.handoff), [{"url": url, "headSha": sha, "state": "queued"}])
        self.assertEqual(sum(e.startswith("enqueue ") for e in self.events()), 2)
        self.flush(now=T0 + 660)
        self.assertEqual(sum(e.startswith("enqueue ") for e in self.events()), 2)

    def test_internal_tools_moved_head_is_never_handed_to_merge_queue(self):
        self.fake_merge_runner()
        url, sha, entry = self.internal_entry()
        failure = os.path.join(self.fake, "enqueue_fails")
        open(failure, "w").close()
        self.last_flush(T0 - 60)
        self.enqueue(entry)
        self.flush()
        os.unlink(failure)
        self.prs[url]["headRefOid"] = "b" * 40
        self.flush(now=T0 + 600)
        self.assertEqual(self.posted_texts(), [entry["text"]])
        self.assertEqual(sum(e.startswith("enqueue ") for e in self.events()), 1)
        self.assertEqual(self.lines(self.handoff)[0]["state"], "dropped")

    def check_internal_retry_failed_step(self, failed_step):
        self.fake_merge_runner()
        url, sha, entry = self.internal_entry()
        failure = os.path.join(self.fake, failed_step)
        open(failure, "w").close()
        self.last_flush(T0 - 60)
        self.enqueue(entry)
        self.flush()
        self.assertTrue(self.prs[url]["isDraft"])
        self.assertFalse(any(e.startswith("enqueue ") for e in self.events()))
        os.unlink(failure)
        self.flush(now=T0 + 600)
        self.assertEqual(self.posted_texts().count(entry["text"]), 1)
        self.assertEqual(self.lines(self.handoff), [{"url": url, "headSha": sha, "state": "queued"}])

    def test_internal_tools_retries_badge_before_enqueue(self):
        self.check_internal_retry_failed_step("badge_fails")

    def test_internal_tools_retries_undraft_before_enqueue(self):
        self.check_internal_retry_failed_step("ready_fails")

    def test_internal_tools_handoff_waits_for_checks_to_recover(self):
        self.fake_merge_runner()
        url, sha, entry = self.internal_entry()
        failure = os.path.join(self.fake, "enqueue_fails")
        open(failure, "w").close()
        self.last_flush(T0 - 60)
        self.enqueue(entry)
        self.flush()
        os.unlink(failure)
        self.prs[url]["checks"] = [{"name": "ci", "bucket": "fail"}]
        self.flush(now=T0 + 600)
        self.assertEqual(sum(e.startswith("enqueue ") for e in self.events()), 1)
        self.assertEqual(self.lines(self.handoff), [])
        self.prs[url]["checks"] = [{"name": "ci", "bucket": "pass"}]
        self.flush(now=T0 + 660)
        self.assertEqual(self.lines(self.handoff), [{"url": url, "headSha": sha, "state": "queued"}])
        self.assertEqual(self.posted_texts(), [entry["text"]])

    def test_internal_tools_failed_post_never_enqueues_or_undrafts(self):
        self.fake_merge_runner()
        url, _, entry = self.internal_entry()
        self.srv.fail_texts.add(entry["text"])
        self.last_flush(T0 - 60)
        self.enqueue(entry)
        self.flush()
        self.assertTrue(self.prs[url]["isDraft"])
        self.assertEqual(self.lines(self.handoff), [])
        self.assertEqual(self.lines(self.posted), [])
        self.assertFalse(any(e.startswith("enqueue ") for e in self.events()))
        self.assertEqual(len(self.lines(self.queue)), 1)

    def test_internal_tools_never_hands_off_an_override_channel(self):
        self.fake_merge_runner()
        url, _, entry = self.internal_entry()
        self.last_flush(T0 - 60)
        self.enqueue(entry)
        self.flush("--channel", "D_TEST")
        self.assertEqual(self.posted_texts(), [])
        self.assertTrue(self.prs[url]["isDraft"])
        self.assertEqual(self.lines(self.posted), [])
        self.assertEqual(len(self.lines(self.queue)), 1)

    def test_drop_already_posted(self):
        self.last_flush(T0 - 60)
        self.enqueue(self.entry(A))
        self.enqueue({"url": A, "repo": REPO, "pr": 1, "postedAt": "2026-01-01T00:00:00Z"}, path=self.posted)
        self.flush()
        self.assert_dropped("already in pr-review-posted.jsonl")

    def test_drop_head_moved(self):
        self.last_flush(T0 - 60)
        self.prs[A]["headRefOid"] = "other"
        self.enqueue(self.entry(A))
        self.flush()
        self.assert_dropped("head moved sha1 -> other")

    # -- requeues --

    def test_failed_post_is_requeued_others_proceed(self):
        self.last_flush(T0 - 60)
        self.srv.fail_texts.add(f"<{A}|[api] PR 1>")
        self.enqueue(self.entry(A), self.entry(B, queued_min=1))
        self.flush()
        self.assertEqual([e["url"] for e in self.lines(self.queue)], [A])
        self.assertEqual([p["url"] for p in self.lines(self.posted)], [B])
        self.assertTrue(self.prs[A]["isDraft"])
        self.assertNotIn("Posted to Slack", self.prs[A]["body"])
        self.assertIn("requeued acme/app#1: post failed (slack: rate_limited)", self.out)

    def test_gh_error_requeues_not_drops(self):
        self.last_flush(T0 - 60)
        self.prs[A]["fail"] = True
        self.enqueue(self.entry(A))
        self.flush()
        self.assertEqual([e["url"] for e in self.lines(self.queue)], [A])

    def test_malformed_line_is_dropped_rest_posts(self):
        self.last_flush(T0 - 60)
        bad = self.entry(A)
        del bad["repo"]
        self.enqueue(bad, self.entry(B, queued_min=1))
        self.flush()
        self.assertEqual(self.posted_texts(), [f"<{B}|[api] PR 2>"])
        self.assertEqual(self.lines(self.queue), [])
        self.assertIn("dropped malformed queue line (missing repo)", self.out)

    def test_unexpected_error_requeues_entry_and_batch_continues(self):
        self.last_flush(T0 - 60)
        self.prs[A]["weird"] = True
        self.enqueue(self.entry(A), self.entry(B, queued_min=1))
        self.flush()
        self.assertEqual(self.posted_texts(), [f"<{B}|[api] PR 2>"])
        self.assertEqual([e["url"] for e in self.lines(self.queue)], [A])
        self.assertIn(f"requeued {REPO}#1: unexpected error", self.out)

    # -- claim / crash safety --

    def test_concurrent_append_after_claim_stays_queued(self):
        self.last_flush(T0 - 60)
        self.enqueue(self.entry(A))
        hook = {"live": json.dumps(self.entry(B, queued_min=9)) + "\n"}
        with open(os.path.join(self.fake, "on_first_view"), "w") as f:
            json.dump(hook, f)
        self.flush()
        self.assertEqual(self.posted_texts(), [f"<{A}|[api] PR 1>"])
        self.assertEqual([e["url"] for e in self.lines(self.queue)], [B])

    def test_late_write_into_claimed_file_is_moved_back(self):
        self.last_flush(T0 - 60)
        self.enqueue(self.entry(A))
        hook = {"claimed": json.dumps(self.entry(B, queued_min=9)) + "\n"}
        with open(os.path.join(self.fake, "on_first_view"), "w") as f:
            json.dump(hook, f)
        self.flush()
        self.assertEqual([e["url"] for e in self.lines(self.queue)], [B])
        self.assertEqual(glob.glob(self.queue + ".flushing.*"), [])

    def test_leftover_flushing_file_is_recovered(self):
        self.last_flush(T0 - 60)
        self.enqueue(self.entry(A), path=self.queue + ".flushing.123")
        self.enqueue(self.entry(B, queued_min=1))
        self.flush()
        self.assertEqual(self.posted_texts(), [f"<{A}|[api] PR 1>", f"<{B}|[api] PR 2>"])
        self.assertEqual(glob.glob(self.queue + ".flushing.*"), [])

    def test_leftover_alone_is_flushed(self):
        self.last_flush(T0 - 60)
        self.enqueue(self.entry(A), path=self.queue + ".flushing.123")
        self.flush()
        self.assertEqual(self.posted_texts(), [f"<{A}|[api] PR 1>"])

    # -- flags --

    def test_only_posts_one_and_keeps_rest(self):
        self.last_flush(T0 + 30)  # same window: a plain tick would not flush
        self.enqueue(self.entry(A), self.entry(B, queued_min=1))
        self.flush("--only", B)
        self.assertEqual(self.posted_texts(), [f"<{B}|[api] PR 2>"])
        self.assertEqual([e["url"] for e in self.lines(self.queue)], [A])
        self.assertEqual(json.load(open(self.config))["lastFlushAt"], iso(T0 + 30))

    def test_only_exits_nonzero_when_not_posted(self):
        self.enqueue(self.entry(A))
        self.flush("--only", B, expect=1)
        self.assertIn("not in the queue", self.out)
        self.srv.fail_texts.add(f"<{A}|[api] PR 1>")
        self.flush("--only", A, expect=1)
        self.assertEqual([e["url"] for e in self.lines(self.queue)], [A])

    def test_channel_flag_and_env(self):
        self.last_flush(T0 - 60)
        self.enqueue(self.entry(A))
        self.flush("--channel", "D123")
        self.assertEqual(self.srv.requests[0]["channel"], "D123")
        self.assertIn("channel override", self.out)

    def test_dry_run_writes_nothing(self):
        self.last_flush(T0 - 60)
        self.enqueue(self.entry(A))
        before = open(self.config).read()
        out = self.flush("--dry-run")
        self.assertIn("preflight: gh=", out)
        self.assertIn("token=ok", out)
        self.assertIn(f"DRY would post {REPO}#1", out)
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual([e["url"] for e in self.lines(self.queue)], [A])
        self.assertEqual(open(self.config).read(), before)
        self.assertEqual(glob.glob(self.queue + ".flushing.*"), [])

    def test_dry_run_empty_queue_still_preflights(self):
        self.assertIn("preflight:", self.flush("--dry-run"))

    # -- window --

    def test_empty_queue_is_silent(self):
        self.last_flush(T0 - 60)
        self.assertEqual(self.flush(), "")
        self.assertEqual(self.events(), [])

    def test_no_boundary_is_silent_and_calls_no_gh(self):
        self.last_flush(T0 + 60)
        self.enqueue(self.entry(A))
        self.assertEqual(self.flush(now=T0 + 25 * 60), "")
        self.assertEqual(self.events(), [])
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual(json.load(open(self.config))["lastFlushAt"], iso(T0 + 60))

    def test_boundary_flushes_and_records(self):
        self.last_flush(T0 + 25 * 60)  # 10:25
        self.enqueue(self.entry(A))
        self.flush(now=T0 + 31 * 60)   # 10:31 crosses 10:30
        self.assertEqual(len(self.posted_texts()), 1)
        self.assertEqual(json.load(open(self.config))["lastFlushAt"], iso(T0 + 31 * 60))

    # -- grace period after a boundary --

    def grace_config(self, **kw):
        with open(self.config, "w") as f:
            json.dump({"lastFlushAt": iso(T0 + 60), **kw}, f)

    def test_grace_flushes_entry_queued_just_after_boundary(self):
        self.last_flush(T0 + 60)  # the :00 boundary tick already ran
        self.enqueue(self.entry(A, queuedAt=iso(T0 + 2 * 60)))
        self.flush(now=T0 + 7 * 60)  # the next 5-minute tick
        self.assertEqual(len(self.posted_texts()), 1)
        self.assertIn("grace:", self.out)
        # A grace flush leaves the window state alone.
        self.assertEqual(json.load(open(self.config))["lastFlushAt"], iso(T0 + 60))

    def test_grace_ignores_entry_queued_before_the_boundary(self):
        self.last_flush(T0 + 60)
        self.enqueue(self.entry(A, queuedAt=iso(T0 - 60)))
        self.assertEqual(self.flush(now=T0 + 7 * 60), "")
        self.assertEqual(self.posted_texts(), [])

    def test_grace_ignores_entry_queued_after_the_grace_period(self):
        self.last_flush(T0 + 60)
        self.enqueue(self.entry(A, queuedAt=iso(T0 + 6 * 60)))
        self.assertEqual(self.flush(now=T0 + 8 * 60), "")
        self.assertEqual(self.posted_texts(), [])

    def test_grace_stops_retrying_after_one_tick_of_slack(self):
        self.last_flush(T0 + 60)
        self.enqueue(self.entry(A, queuedAt=iso(T0 + 2 * 60)))
        self.assertEqual(self.flush(now=T0 + 11 * 60), "")  # past 5 min grace + 5 min tick
        self.assertEqual(self.posted_texts(), [])

    def test_grace_zero_disables_it(self):
        self.grace_config(graceMin=0)
        self.enqueue(self.entry(A, queuedAt=iso(T0 + 2 * 60)))
        self.assertEqual(self.flush(now=T0 + 7 * 60), "")
        self.assertEqual(self.posted_texts(), [])

    def test_grace_custom_length(self):
        self.grace_config(graceMin=10)
        self.enqueue(self.entry(A, queuedAt=iso(T0 + 8 * 60)))
        self.flush(now=T0 + 12 * 60)
        self.assertEqual(len(self.posted_texts()), 1)

    def test_grace_never_releases_a_deferred_entry(self):
        self.last_flush(T0 + 60)
        self.enqueue(self.entry(A, queuedAt=iso(T0 + 2 * 60), defer=True, releaseAt=iso(T0 + 600 * 60)))
        self.assertEqual(self.flush(now=T0 + 7 * 60), "")
        self.assertEqual(self.events(), [])
        self.assertEqual(self.posted_texts(), [])

    def test_grace_without_state_waits_for_boundary(self):
        self.enqueue(self.entry(A, queuedAt=iso(T0 + 2 * 60)))
        self.flush(now=T0 + 7 * 60)  # first tick ever: just start counting windows
        self.assertEqual(self.posted_texts(), [])

    def test_empty_boundary_tick_still_records(self):
        # An empty :00 tick must advance lastFlushAt, or an entry queued at :10
        # would flush on the :15 tick instead of waiting for :30.
        self.last_flush(T0 - 60)
        self.flush(now=T0 + 60)
        self.enqueue(self.entry(A))
        self.flush(now=T0 + 15 * 60)
        self.assertEqual(self.posted_texts(), [])
        self.flush(now=T0 + 30 * 60 + 5)
        self.assertEqual(len(self.posted_texts()), 1)

    def test_first_tick_without_state_waits_for_boundary(self):
        self.enqueue(self.entry(A))
        self.flush(now=T0 + 7 * 60)
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual(json.load(open(self.config))["lastFlushAt"], iso(T0 + 7 * 60))
        self.flush(now=T0 + 31 * 60)
        self.assertEqual(len(self.posted_texts()), 1)

    def test_custom_window(self):
        with open(self.config, "w") as f:
            json.dump({"windowMin": 60, "lastFlushAt": iso(T0 + 60)}, f)
        self.enqueue(self.entry(A))
        self.flush(now=T0 + 31 * 60)
        self.assertEqual(self.posted_texts(), [])
        self.flush(now=T0 + 61 * 60)
        self.assertEqual(len(self.posted_texts()), 1)
        self.assertEqual(json.load(open(self.config))["windowMin"], 60)

    def test_window_zero_flushes_every_tick(self):
        with open(self.config, "w") as f:
            json.dump({"windowMin": 0, "lastFlushAt": iso(T0 + 60)}, f)
        self.enqueue(self.entry(A))
        self.flush(now=T0 + 2 * 60)
        self.assertEqual(len(self.posted_texts()), 1)
        self.enqueue(self.entry(B))
        self.flush(now=T0 + 3 * 60)
        self.assertEqual(len(self.posted_texts()), 2)

    def test_window_zero_without_state(self):
        with open(self.config, "w") as f:
            json.dump({"windowMin": 0}, f)
        self.enqueue(self.entry(A))
        self.flush(now=T0 + 7 * 60)
        self.assertEqual(len(self.posted_texts()), 1)

    def test_force_ignores_window(self):
        self.last_flush(T0 + 60)
        self.enqueue(self.entry(A))
        self.flush("--force", now=T0 + 2 * 60)
        self.assertEqual(len(self.posted_texts()), 1)


API = "https://github.com/Concentro-Inc/api/pull/1770"
UI = "https://github.com/Concentro-Inc/woodrow/pull/1968"
PLAT = "https://github.com/Concentro-Inc/folio-platform/pull/50"
MARKER = "<!-- pr-review-queued -->"
BADGE = "📣 **Posted to Slack**"
TAGS = {"api": "api", "woodrow": "ui", "folio-platform": "platform"}


class SiblingTest(Harness):
    def setUp(self):
        super().setUp()
        self.add(API, "Let admins archive rules (CON-4458)")
        self.add(UI, "Show edit and archive (CON-4458)")
        self.last_flush(T0 - 60)

    def add(self, url, title, body="## Summary\nx", **kw):
        n = int(url.rsplit("/", 1)[1])
        self.prs[url] = {"state": "OPEN", "baseRefName": "main", "headRefOid": f"sha{n}",
                         "isDraft": False, "title": title, "body": body, **kw}

    def centry(self, url, queued_min=0, **kw):
        repo = "/".join(url.split("/")[3:5])
        n = int(url.rsplit("/", 1)[1])
        e = {"url": url, "repo": repo, "pr": n, "headSha": f"sha{n}", "autoMerge": None,
             "text": f"<{url}|[{TAGS[repo.split('/')[1]]}] {self.prs[url]['title']}>",
             "queuedAt": iso(T0 - 600 + queued_min * 60)}
        e.update(kw)
        return e

    def set_config(self, **kw):
        cfg = json.load(open(self.config)) if os.path.exists(self.config) else {}
        cfg.update(kw)
        with open(self.config, "w") as f:
            json.dump(cfg, f)

    def text(self, url):
        return self.centry(url)["text"]

    def queued_urls(self):
        return [e["url"] for e in self.lines(self.queue)]

    # -- matching --

    def test_ticket_must_match_exactly(self):
        self.prs.pop(UI)
        self.add(API, "Narrow fix (CON-44)")
        self.add(UI, "Unrelated (CON-441)")
        self.enqueue(self.centry(API))
        self.flush()
        self.assertIn("list Concentro-Inc/woodrow CON-44", self.events())
        self.assertEqual(self.posted_texts(), [self.text(API)])
        self.assertNotIn("held", self.out)

    def test_closed_sibling_is_ignored(self):
        self.prs[UI]["state"] = "MERGED"
        self.enqueue(self.centry(API))
        self.flush()
        self.assertEqual(self.posted_texts(), [self.text(API)])

    def test_no_siblings_posts_exactly_as_before(self):
        self.prs.pop(UI)
        self.enqueue(self.centry(API))
        self.flush()
        self.assertEqual(self.posted_texts(), [self.text(API)])
        self.assertEqual(self.queued_urls(), [])
        self.assertNotIn("paired", self.out)
        self.assertIn("posted Concentro-Inc/api#1770: badge=appended", self.out)

    def test_out_of_scope_repo_never_looks_up_siblings(self):
        self.enqueue(self.entry(A, text=f"<{A}|[api] Thing (CON-4458)>"))
        self.flush()
        self.assertFalse(any(e.startswith("list") for e in self.events()))
        self.assertEqual(self.posted_texts(), [f"<{A}|[api] Thing (CON-4458)>"])

    # -- hold --

    def test_holds_while_sibling_in_progress(self):
        self.enqueue(self.centry(API))
        self.flush()
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual(self.queued_urls(), [API])
        self.assertIn("Concentro-Inc/api#1770 held for sibling woodrow#1968", self.out)
        self.assertNotIn(BADGE, self.prs[API]["body"])

    def test_releases_when_sibling_is_queued_elsewhere(self):
        self.prs[UI]["body"] += f"\n\n{MARKER}\n"  # queued on the other machine
        self.enqueue(self.centry(API))
        self.flush()
        self.assertEqual(self.posted_texts(),
                         [self.text(API)])
        self.assertIn("paired Concentro-Inc/api#1770 with woodrow#1968 queued", self.out)

    def test_releases_when_sibling_already_posted(self):
        self.prs[API]["body"] += f"\n\n---\n{BADGE}\n"
        self.enqueue(self.centry(UI))
        self.flush()
        self.assertEqual(self.threads(), [(self.text(UI), None)])  # api has no recorded ts: can't thread

    def test_dependent_replies_in_the_thread_of_a_sibling_posted_earlier(self):
        self.prs[API]["body"] += f"\n\n---\n{BADGE}\n"
        with open(self.posted, "w") as f:
            f.write(json.dumps({"url": API, "repo": "Concentro-Inc/api", "pr": 1770, "slackTs": "555.001"}) + "\n")
        self.enqueue(self.centry(UI))
        self.flush()
        self.assertEqual(self.srv.requests[0]["thread_ts"], "555.001")
        self.assertEqual(self.posted_texts(), [self.text(UI)])
        rec = self.lines(self.posted)[-1]
        self.assertEqual((rec["threadTs"], bool(rec["slackTs"])), ("555.001", True))

    def test_badge_wins_over_stale_marker(self):
        self.prs[API]["body"] += f"\n\n{MARKER}\n\n---\n{BADGE}\n"
        self.enqueue(self.centry(UI))
        self.flush()
        self.assertIn("with api#1770 posted", self.out)

    def test_both_queued_here_post_together_api_first(self):
        self.enqueue(self.centry(UI, queued_min=1), self.centry(API, queued_min=2))
        self.flush()
        self.assertEqual(self.threads(), [(self.text(API), None), (self.text(UI), self.text(API))])
        recs = self.lines(self.posted)
        self.assertEqual(recs[1]["threadTs"], recs[0]["slackTs"])
        self.assertEqual(self.queued_urls(), [])

    def test_hold_expires_after_sibling_hold_min(self):
        self.set_config(windowMin=0, siblingHoldMin=30)
        self.enqueue(self.centry(API))  # queued 09:50
        self.flush(now=T0 + 15 * 60)  # 10:15: 25 min in
        self.assertEqual(self.posted_texts(), [])
        self.assertIn("(until ", self.out)
        self.flush(now=T0 + 21 * 60)  # 10:21: 31 min in
        self.assertEqual(self.posted_texts(),
                         [self.text(API)])
        self.assertIn("woodrow#1968 in progress (hold expired)", self.out)

    def test_unparseable_queued_at_does_not_hold(self):
        self.enqueue(self.centry(API, queuedAt="soon"))
        self.flush()
        self.assertEqual(len(self.posted_texts()), 1)

    def test_window_zero_holds_on_ticks_then_releases(self):
        self.set_config(windowMin=0)
        self.enqueue(self.centry(API))
        self.flush(now=T0 + 5 * 60)
        self.assertEqual(self.posted_texts(), [])
        self.prs[UI]["body"] += f"\n\n{MARKER}\n"
        self.flush(now=T0 + 10 * 60)
        self.assertEqual(len(self.posted_texts()), 1)
        self.assertEqual(self.queued_urls(), [])

    def test_force_keeps_the_hold(self):
        self.last_flush(T0 + 30)
        self.enqueue(self.centry(API))
        self.flush("--force")
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual(self.queued_urls(), [API])

    def test_only_skips_the_hold(self):
        self.last_flush(T0 + 30)
        self.enqueue(self.centry(API))
        self.flush("--only", API)
        self.assertEqual(self.posted_texts(),
                         [self.text(API)])
        self.assertIn("(--only, no hold)", self.out)

    def test_only_sees_sibling_queued_on_this_machine(self):
        self.last_flush(T0 + 30)
        self.enqueue(self.centry(API), self.centry(UI))
        self.flush("--only", UI)
        self.assertIn("with api#1770 queued", self.out)
        self.assertEqual(self.queued_urls(), [API])

    def test_lookup_failure_requeues_then_posts_alone_after_expiry(self):
        open(os.path.join(self.fake, "list_fails"), "w").close()
        self.set_config(windowMin=0, siblingHoldMin=30)
        self.enqueue(self.centry(API))
        self.flush(now=T0 + 5 * 60)
        self.assertIn("requeued Concentro-Inc/api#1770: sibling lookup failed", self.out)
        self.assertEqual(self.queued_urls(), [API])
        self.flush(now=T0 + 25 * 60)
        self.assertEqual(self.posted_texts(), [self.text(API)])
        self.assertIn("without a sibling line", self.out)

    # -- message text --

    def test_folio_platform_pair_posts_api_as_root(self):
        self.prs.pop(UI)
        self.add(PLAT, "Platform side (CON-4458)", body=f"x\n\n{MARKER}\n")
        self.enqueue(self.centry(API))
        self.flush()
        self.assertEqual(self.threads(), [(self.text(API), None)])  # api merges first: it is the root

    def test_three_repos_thread_in_merge_order_under_the_first(self):
        self.add(PLAT, "Platform side (CON-4458)")
        self.enqueue(self.centry(API), self.centry(UI, queued_min=1), self.centry(PLAT, queued_min=2))
        self.flush()
        self.assertEqual(self.threads(), [
            (self.text(API), None), (self.text(UI), self.text(API)), (self.text(PLAT), self.text(API)),
        ])
        self.assertTrue(all(t.count("github.com") == 1 for t in self.posted_texts()))

    def test_two_prs_in_sibling_repo_never_share_a_message(self):
        ui2 = "https://github.com/Concentro-Inc/woodrow/pull/1969"
        self.add(ui2, "More UI (CON-4458)", body=MARKER)
        self.prs[UI]["body"] = MARKER
        self.enqueue(self.centry(API))
        self.flush()
        self.assertEqual(self.threads(), [(self.text(API), None)])

    # -- marker --

    def test_badge_removes_queued_marker(self):
        self.prs.pop(UI)
        self.prs[API]["body"] = f"## Summary\nx\n\n{MARKER}\n"
        self.enqueue(self.centry(API))
        self.flush()
        self.assertEqual(self.prs[API]["body"], f"## Summary\nx\n\n---\n{BADGE}\n")

    def test_marker_removed_even_when_already_badged(self):
        self.prs.pop(UI)
        self.prs[API]["body"] = f"x\n\n---\n{BADGE}\n{MARKER}\n"
        self.enqueue(self.centry(API))
        self.flush()
        self.assertEqual(self.prs[API]["body"], f"x\n\n---\n{BADGE}\n")
        self.assertIn("badge=already, marker removed", self.out)

    # -- read-only modes --

    def test_dry_run_shows_hold_without_writing(self):
        self.enqueue(self.centry(API))
        self.flush("--dry-run")
        self.assertIn("DRY would hold Concentro-Inc/api#1770: held for sibling woodrow#1968", self.out)
        self.assertNotIn("DRY would post", self.out)
        self.assertEqual(self.posted_texts(), [])
        self.assertFalse(any(e.startswith(("badge", "ready", "merge")) for e in self.events()))
        self.assertEqual(self.queued_urls(), [API])

    def test_dry_run_prints_paired_text(self):
        self.prs[UI]["body"] = MARKER
        self.enqueue(self.centry(API))
        self.flush("--dry-run")
        self.assertIn(repr(self.text(API)), self.out)
        self.assertNotIn("UI follow-up", self.out)

    def test_sibling_hold_starts_at_release(self):
        # Queued 10h before release; the 60-minute sibling hold runs from the release, not queuedAt.
        self.enqueue(self.centry(API, defer=True, releaseAt=iso(T0 - 60),
                                 queuedAt=iso(T0 - 36000)))
        self.flush()
        self.assertEqual(self.posted_texts(), [])
        self.assertIn("held for sibling woodrow#1968", self.out)

    def test_siblings_flag_reports_and_writes_nothing(self):
        out = self.flush("--siblings", UI)
        self.assertIn("sibling api#1770 in progress " + API, out)
        self.assertIn(self.text(UI), out)
        self.assertIn(f"placement: reply in the thread of api #1770 ({API})", out)
        self.assertFalse(os.path.exists(self.queue))
        self.assertFalse(any(e.startswith(("badge", "ready", "merge")) for e in self.events()))


DEFER = "<!-- pr-review-deferred -->"
SUB = lambda n: f"https://github.com/{REPO}/pull/{n}"


def utc(y, mo, d, h, mi=0):
    return iso(dt.datetime(y, mo, d, h, mi, tzinfo=dt.timezone.utc).timestamp())


IT = "https://github.com/Concentro-Inc/internal-tools/pull"
M = f"{IT}/9"


class PostMergedTest(Harness):
    """--post-merged: the record of an internal-tools PR that merge_batch.py already landed."""

    def setUp(self):
        super().setUp()
        self.prs[M] = {"state": "MERGED", "baseRefName": "main", "headRefOid": "s9", "isDraft": False,
                       "title": "Fix the thing (CON-1)", "body": "## Summary\nx"}

    def post_merged(self, *args, url=M, expect=0):
        return self.flush("--post-merged", url, *args, expect=expect)

    def test_posts_the_merged_pr_once_with_its_note_in_the_thread_and_records_it(self):
        self.post_merged("--note", "Merged in rollup <x|#8>")
        self.assertEqual(self.threads(), [(f"<{M}|[tools] Fix the thing (CON-1)>", None),
                                          ("Merged in rollup <x|#8>", f"<{M}|[tools] Fix the thing (CON-1)>")])
        self.assertEqual(self.srv.requests[0]["channel"], "C0APAAD3PP0")
        [rec] = self.lines(self.posted)
        self.assertEqual((rec["url"], rec["pr"], rec["mergedPost"]), (M, 9, True))
        self.assertNotIn("internalToolsMergeQueue", rec)
        self.assertEqual([e for e in self.events() if e.split()[0] in ("badge", "ready", "merge")], [])
        self.assertEqual(self.lines(self.queue), [])
        self.assertEqual(self.lines(self.handoff), [])
        self.post_merged()
        self.assertEqual(len(self.srv.requests), 2)  # already posted: exit 0, nothing new
        self.assertIn("already in pr-review-posted.jsonl", self.out)

    def test_without_a_note_the_message_is_one_line(self):
        self.post_merged()
        self.assertEqual(self.posted_texts(), [f"<{M}|[tools] Fix the thing (CON-1)>"])

    def test_an_open_pr_is_retried_later(self):
        self.prs[M]["state"] = "OPEN"
        self.post_merged(expect=1)
        self.assertEqual(self.srv.requests, [])
        self.assertEqual(self.lines(self.posted), [])

    def test_a_closed_pr_posts_only_when_merge_batch_says_it_landed(self):
        self.prs[M]["state"] = "CLOSED"
        self.post_merged(expect=1)
        self.assertEqual(self.srv.requests, [])
        self.post_merged("--landed")
        self.assertEqual(len(self.srv.requests), 1)

    def test_a_slack_failure_leaves_no_record_so_the_retry_can_post(self):
        self.srv.fail_texts = {f"<{M}|[tools] Fix the thing (CON-1)>"}
        self.post_merged(expect=1)
        self.assertEqual(self.lines(self.posted), [])
        self.srv.fail_texts = set()
        self.post_merged()
        self.assertEqual(len(self.lines(self.posted)), 1)

    def test_other_repos_and_other_bases_are_refused_for_good(self):
        self.post_merged(url=A, expect=2)
        self.prs[M]["baseRefName"] = "feature/x"
        self.post_merged(expect=2)
        self.assertEqual(self.srv.requests, [])


class ReleaseAtTest(Harness):
    """--release-at: the next weekday 16:00 America/New_York, as UTC."""

    def release(self, when):
        return self.flush("--release-at", when).strip()

    def test_before_four_pm_is_today(self):
        # Thu 2026-01-01 10:00 EST
        self.assertEqual(self.release(utc(2026, 1, 1, 15)), "2026-01-01T21:00:00Z")

    def test_after_four_pm_is_tomorrow(self):
        # Thu 17:00 EST, and exactly 16:00, both wait for Friday.
        self.assertEqual(self.release(utc(2026, 1, 1, 22)), "2026-01-02T21:00:00Z")
        self.assertEqual(self.release(utc(2026, 1, 1, 21)), "2026-01-02T21:00:00Z")

    def test_local_evening_after_utc_midnight(self):
        # Thu 23:30 EST is already Friday in UTC; the release is still Friday 16:00 EST.
        self.assertEqual(self.release(utc(2026, 1, 2, 4, 30)), "2026-01-02T21:00:00Z")

    def test_friday_evening_and_weekend_go_to_monday(self):
        self.assertEqual(self.release(utc(2026, 1, 2, 23)), "2026-01-05T21:00:00Z")  # Fri 18:00 EST
        self.assertEqual(self.release(utc(2026, 1, 3, 17)), "2026-01-05T21:00:00Z")  # Sat noon
        self.assertEqual(self.release(utc(2026, 1, 4, 17)), "2026-01-05T21:00:00Z")  # Sun noon

    def test_dst_ends_over_the_weekend(self):
        # Fri 2026-10-30 18:00 EDT -> Mon 2026-11-02 16:00 EST (UTC-5).
        self.assertEqual(self.release(utc(2026, 10, 30, 22)), "2026-11-02T21:00:00Z")
        # Fri 2026-10-30 10:00 EDT -> same day 16:00 EDT (UTC-4).
        self.assertEqual(self.release(utc(2026, 10, 30, 14)), "2026-10-30T20:00:00Z")

    def test_dst_starts_over_the_weekend(self):
        # Fri 2026-03-06 18:00 EST -> Mon 2026-03-09 16:00 EDT (UTC-4).
        self.assertEqual(self.release(utc(2026, 3, 6, 23)), "2026-03-09T20:00:00Z")

    def test_settings_and_bad_settings(self):
        with open(self.config, "w") as f:
            json.dump({"deferReleaseAt": "09:30", "deferTz": "Europe/London"}, f)
        self.assertEqual(self.release(utc(2026, 1, 1, 10)), "2026-01-02T09:30:00Z")
        with open(self.config, "w") as f:
            json.dump({"deferReleaseAt": "25:99", "deferTz": "Nowhere/Land"}, f)
        self.assertEqual(self.release(utc(2026, 1, 1, 15)), "2026-01-01T21:00:00Z")

    def test_defaults_to_now(self):
        # T0 + 60 is Thu 2026-01-01 05:01 EST.
        self.assertEqual(self.flush("--release-at").strip(), "2026-01-01T21:00:00Z")


class DeferTest(Harness):
    def setUp(self):
        super().setUp()
        self.last_flush(T0 - 60)
        self.prs[A].update(headRefName="docs-bundle", body=f"## Summary\nPR 1\n\n{MARKER}\n{DEFER}\n")

    def deferred(self, url=A, release_min=-1, **kw):
        """A deferred entry whose release is release_min minutes from T0."""
        return self.entry(url, defer=True, releaseAt=iso(T0 + release_min * 60), **kw)

    def sub(self, n, state="MERGED"):
        self.prs[SUB(n)] = {"state": state, "baseRefName": "docs-bundle", "headRefOid": f"sha{n}",
                            "isDraft": False, "body": "x", "title": f"sub {n}"}

    # -- holding --

    def test_holds_before_release_without_calling_gh(self):
        e = self.deferred(release_min=60)
        self.enqueue(e)
        self.flush()
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual(self.lines(self.queue), [e])
        self.assertEqual([x for x in self.events() if not x.startswith("api")], [])
        self.assertIn(f"{REPO}#1 deferred until Thu 2026-01-01 06:00 EST", self.out)

    def test_missing_release_at_derives_from_queued_at(self):
        e = self.entry(A, defer=True)  # queued Thu 04:50 EST -> releases Thu 16:00 EST
        self.enqueue(e)
        self.flush()
        self.assertEqual(self.posted_texts(), [])
        self.assertIn("deferred until Thu 2026-01-01 16:00 EST", self.out)

    def test_force_keeps_the_release_hold(self):
        self.enqueue(self.deferred(release_min=60))
        self.flush("--force")
        self.assertEqual(self.posted_texts(), [])
        self.assertIn("deferred until", self.out)

    # -- release --

    def test_releases_with_green_checks_and_strips_markers(self):
        self.prs[A]["headRefOid"] = "moved-by-subprs"
        self.enqueue(self.deferred(autoMerge="squash"))
        self.flush()
        self.assertEqual(self.posted_texts(), [f"<{A}|[api] PR 1>"])
        self.assertIn(f"checks {A}", self.events())
        body = self.prs[A]["body"]
        self.assertNotIn(DEFER, body)
        self.assertNotIn(MARKER, body)
        self.assertTrue(body.endswith("PR 1\n\n---\n📣 **Posted to Slack**\n"), body)
        self.assertIn(f"posted {REPO}#1: badge=appended draft=cleared automerge=withheld (trunk PR: ask Jake)", self.out)
        self.assertEqual(self.lines(self.queue), [])

    def test_skipped_checks_and_no_checks_count_as_green(self):
        self.prs[A]["checks"] = [{"name": "ci", "bucket": "pass"}, {"name": "netlify", "bucket": "skipping"}]
        self.prs[B]["checks"] = "none"
        self.enqueue(self.deferred(), self.deferred(B, queued_min=1))
        self.flush()
        self.assertEqual(self.posted_texts(), [f"<{A}|[api] PR 1>", f"<{B}|[api] PR 2>"])

    def test_pending_checks_hold_to_next_tick(self):
        self.prs[A]["checks"] = [{"name": "ci", "bucket": "pass"}, {"name": "e2e", "bucket": "pending"}]
        e = self.deferred()
        self.enqueue(e)
        self.flush()
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual(self.lines(self.queue), [e])
        self.assertIn(f"{REPO}#1 deferred bundle held at release: checks pending (e2e) on sha1", self.out)
        self.assertNotIn("!!!", self.out)
        self.prs[A]["checks"] = [{"name": "ci", "bucket": "pass"}, {"name": "e2e", "bucket": "pass"}]
        self.flush(now=T0 + 1860)
        self.assertEqual(self.posted_texts(), [f"<{A}|[api] PR 1>"])

    def test_failing_checks_hold_and_log_loudly(self):
        self.prs[A]["checks"] = [{"name": "lint", "bucket": "fail"}, {"name": "unit", "bucket": "cancel"},
                                 {"name": "e2e", "bucket": "pending"}]
        e = self.deferred()
        self.enqueue(e)
        self.flush()
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual(self.lines(self.queue), [e])
        self.assertIn(f"!!! {REPO}#1 deferred bundle held at release: CHECKS FAILING (lint, unit) on sha1", self.out)

    def test_checks_error_requeues(self):
        self.prs[A]["checks"] = "error"
        self.enqueue(self.deferred())
        self.flush()
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual(len(self.lines(self.queue)), 1)
        self.assertIn(f"requeued {REPO}#1: gh pr checks: fake gh: checks boom", self.out)

    def test_moved_head_drops_normal_entry_but_not_deferred(self):
        self.prs[A]["headRefOid"] = "moved"
        self.prs[B]["headRefOid"] = "moved"
        self.enqueue(self.deferred(), self.entry(B, queued_min=1))
        self.flush()
        self.assertEqual(self.posted_texts(), [f"<{A}|[api] PR 1>"])
        self.assertIn(f"dropped {REPO}#2: head moved sha2 -> moved", self.out)

    def test_closed_bundle_is_still_dropped_at_release(self):
        self.prs[A]["state"] = "CLOSED"
        self.enqueue(self.deferred())
        self.flush()
        self.assertEqual(self.posted_texts(), [])
        self.assertIn(f"dropped {REPO}#1: PR is CLOSED", self.out)

    # -- message --

    def test_also_includes_lists_merged_sub_prs(self):
        self.sub(5)
        self.sub(4)
        self.sub(6, state="OPEN")  # not merged in yet: not included
        self.enqueue(self.deferred())
        self.flush()
        self.assertEqual(self.threads(), [
            (f"<{A}|[api] PR 1>", None),
            (f"Includes <{SUB(4)}|#4>", f"<{A}|[api] PR 1>"),
            (f"Includes <{SUB(5)}|#5>", f"<{A}|[api] PR 1>"),
        ])
        self.assertIn(f"list {REPO} base=docs-bundle MERGED", self.events())

    def test_sub_pr_lookup_failure_requeues(self):
        open(os.path.join(self.fake, "list_fails"), "w").close()
        self.enqueue(self.deferred())
        self.flush()
        self.assertEqual(self.posted_texts(), [])
        self.assertIn(f"requeued {REPO}#1: sub-PR lookup failed", self.out)

    def test_marker_removed_when_already_badged(self):
        self.prs[A]["body"] = f"## Summary\nx\n{DEFER}\n\n---\n📣 **Posted to Slack**\n"
        self.enqueue(self.deferred())
        self.flush()
        self.assertEqual(self.prs[A]["body"], "## Summary\nx\n\n---\n📣 **Posted to Slack**\n")
        self.assertIn("badge=already, marker removed", self.out)

    # -- --only / --now and non-deferred entries --

    def test_only_skips_release_hold_but_not_checks(self):
        self.prs[A]["checks"] = [{"name": "ci", "bucket": "pending"}]
        self.enqueue(self.deferred(release_min=600))
        self.flush("--only", A, expect=1)
        self.assertEqual(self.posted_texts(), [])
        self.assertIn("checks pending", self.out)
        self.prs[A]["checks"] = [{"name": "ci", "bucket": "pass"}]
        self.flush("--only", A)
        self.assertEqual(self.posted_texts(), [f"<{A}|[api] PR 1>"])

    def test_now_entry_without_defer_posts_immediately(self):
        # /post-pr --now never sets defer: --only posts it at once, with no checks call.
        self.enqueue(self.entry(B))
        self.flush("--only", B)
        self.assertEqual(self.posted_texts(), [f"<{B}|[api] PR 2>"])
        self.assertFalse(any(x.startswith(("checks", "list")) for x in self.events()))

    def test_non_deferred_entry_is_unchanged(self):
        # Merged sub-PRs and a Stacked follow-ups section don't touch a normal entry's message.
        self.prs[B].update(headRefName="docs-bundle",
                           body="## Summary\nx\n\n## Stacked follow-ups\n- #4: sub, merges into this PR")
        self.sub(4)
        self.enqueue(self.entry(B, autoMerge="squash"))
        self.flush()
        self.assertEqual(self.posted_texts(), [f"<{B}|[api] PR 2>"])
        ev = [x for x in self.events() if not x.startswith(("view", "api"))]
        self.assertEqual(ev, [f"post <{B}|[api] PR 2>", f"badge {B} posted=True", f"ready {B}",
                              f"merge {B} --auto --squash"])

    def test_dry_run_shows_hold_and_release(self):
        self.enqueue(self.deferred(release_min=60), self.deferred(B, queued_min=1))
        self.prs[B]["headRefOid"] = "moved"
        self.flush("--dry-run")
        self.assertIn(f"DRY would hold {REPO}#1: deferred until", self.out)
        self.assertIn(f"DRY would post {REPO}#2", self.out)
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual(len(self.lines(self.queue)), 2)

    # -- --defer-plan --

    def plan(self, url):
        return json.loads(self.flush("--defer-plan", url))

    def test_defer_plan_finds_oldest_open_unposted_unapproved_bundle(self):
        self.prs[A]["body"] = f"x\n{DEFER}"
        self.prs[B]["body"] = f"x\n{DEFER}\n\n---\n📣 **Posted to Slack**\n"  # posted: not a bundle
        self.prs[C]["body"] = "x"
        self.prs[SUB(7)] = dict(self.prs[C], body=f"x\n{DEFER}", headRefName="older-but-approved",
                                reviewDecision="APPROVED")
        p = self.plan(C)
        self.assertEqual(p["bundle"], {"number": 1, "url": A, "title": "", "head": "docs-bundle"})
        self.assertFalse(p["self"])
        self.assertEqual(p["releaseAt"], "2026-01-01T21:00:00Z")
        self.assertEqual(p["releaseLocal"], "Thu 2026-01-01 16:00 EST")
        self.assertFalse(os.path.exists(self.queue))

    def test_defer_plan_none_and_self(self):
        self.prs[A]["body"] = "x"
        self.assertIsNone(self.plan(B)["bundle"])
        # A PR that already carries the marker is the bundle; a re-run keeps its queued release.
        self.prs[A]["body"] = f"x\n{DEFER}"
        self.enqueue(self.deferred(release_min=-120))
        p = self.plan(A)
        self.assertTrue(p["self"])
        self.assertIsNone(p["bundle"])
        self.assertEqual(p["releaseAt"], iso(T0 - 7200))


class StackTest(Harness):
    def stack(self, *urls):
        for position, url in enumerate(urls):
            self.prs[url]["stack"] = {"number": 77, "position": position}

    def sequel(self):
        self.stack(B, A)
        self.prs[B]["headRefName"] = "feature-parent-branch"
        self.prs[A]["baseRefName"] = "feature-parent-branch"
        return self.entry(A, autoMerge="squash")

    def post_sequel(self):
        entry = self.sequel()
        self.enqueue(entry)
        self.flush("--force")
        return entry

    def seed_hold(self, url=A, parent=2, method="squash"):
        self.enqueue({"url": url, "repo": REPO, "pr": int(url.rsplit("/", 1)[1]),
                      "stackHold": {"parent": parent, "autoMerge": method}}, path=self.posted)
        self.last_flush(T0)

    def flag(self, name):
        path = os.path.join(self.fake, name)
        open(path, "w").close()
        return path

    def merge_events(self):
        return [e for e in self.events() if e.startswith(("merge ", "unstack "))]

    def test_sequel_posts_badges_undrafts_and_durably_holds_auto_merge(self):
        self.post_sequel()
        self.assertEqual(self.posted_texts(), [self.entry(A)["text"]])
        self.assertIn(f"badge {A} posted=True", self.events())
        self.assertFalse(self.prs[A]["isDraft"])
        self.assertEqual(self.merge_events(), [])
        self.assertEqual(len(self.lines(self.posted)), 1)
        self.assertEqual(self.lines(self.posted)[0]["stackHold"], {"parent": 2, "autoMerge": "squash"})
        self.assertEqual(self.lines(self.queue), [])
        self.assertIn("badge=appended draft=cleared automerge=held (stacked on #2)", self.out)

    def test_bundle_sub_pr_in_native_stack_is_dropped_not_posted(self):
        entry = self.sequel()
        self.prs[B]["body"] = "## Summary\nbundle\n<!-- pr-review-deferred -->"
        self.enqueue(entry)
        self.flush("--force")
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual(self.lines(self.queue), [])
        self.assertIn("deferral bundle", self.out)

    def test_posted_bundle_without_marker_still_blocks_sub_pr_posting(self):
        entry = self.sequel()
        self.enqueue({"url": B, "repo": REPO, "pr": 2, "postedAt": iso(T0), "defer": True}, path=self.posted)
        self.enqueue(entry)
        self.flush("--force")
        self.assertEqual(self.posted_texts(), [])
        self.assertIn("deferral bundle", self.out)

    def test_bundle_body_lookup_failure_requeues(self):
        entry = self.sequel()
        self.prs[B]["fail"] = True
        self.enqueue(entry)
        self.flush("--force")
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual([e["url"] for e in self.lines(self.queue)], [A])

    def test_reenqueued_sequel_after_restart_does_not_post_twice(self):
        entry = self.post_sequel()
        self.enqueue(entry)
        self.flush("--force")
        self.assertIn("already in pr-review-posted.jsonl", self.out)
        self.assertEqual(len(self.posted_texts()), 1)
        self.assertEqual(len(self.lines(self.posted)), 1)
        self.assertEqual(self.lines(self.queue), [])
        self.assertEqual(self.merge_events(), [])

    def test_open_parent_hold_logs_once_on_ticks_without_boundary(self):
        self.sequel()
        self.seed_hold()
        self.flush(now=T0 + 600)
        self.assertIn("stack hold held acme/app#1: stacked on #2", self.out)
        self.assertEqual(len(self.lines(self.stack_holds)), 1)
        self.flush(now=T0 + 900)
        self.assertNotIn("stack hold held", self.out)
        self.assertEqual(len(self.lines(self.stack_holds)), 1)
        self.assertEqual(self.merge_events(), [])

    def test_parent_merged_unstacks_in_repo_before_auto_merge_exactly_once(self):
        self.post_sequel()
        self.last_flush(T0)
        self.prs[B]["state"] = "MERGED"
        self.prs[A]["baseRefName"] = "main"
        self.flush(now=T0 + 600)
        expected = ["unstack 77 repo=acme/app", f"merge {A} --auto --squash"]
        self.assertEqual(self.merge_events(), expected)
        self.assertEqual(self.lines(self.stack_holds)[-1], {"url": A, "state": "done"})
        self.assertIn("stack hold released: acme/app#1 automerge=squash", self.out)
        self.assertNotIn("stack", self.prs[A])
        self.assertIn("stack", self.prs[B])  # merged members remain stacked
        self.flush(now=T0 + 900)
        self.assertEqual(self.merge_events(), expected)
        self.assertEqual(len(self.posted_texts()), 1)

    def test_crash_after_enabling_auto_merge_records_done_without_merge(self):
        self.sequel()
        self.seed_hold()
        self.prs[A]["autoMergeRequest"] = {"mergeMethod": "SQUASH"}
        self.flush(now=T0 + 600)
        self.assertEqual(self.lines(self.stack_holds), [
            {"url": A, "state": "done", "reason": "auto-merge already on"}])
        self.assertEqual(self.merge_events(), [])
        self.assertNotIn("api graphql 1", self.events())

    def test_bottom_layer_posts_but_open_layers_above_prevent_unstack_and_merge(self):
        self.stack(A, B)
        self.enqueue(self.entry(A, autoMerge="squash"))
        self.flush("--force")
        self.assertEqual(len(self.posted_texts()), 1)
        self.assertEqual(self.merge_events(), [])
        self.assertEqual(self.lines(self.posted)[0]["stackHold"], {"parent": None, "autoMerge": "squash"})
        self.assertIn("automerge=held (layers above still open", self.out)
        self.assertIn("merge with gh stack merge", self.lines(self.stack_holds)[0]["reason"])

    def test_unstack_failure_retries_next_tick_without_merging(self):
        self.stack(A)
        self.seed_hold(parent=None)
        flag = self.flag("unstack_fails")
        self.flush(now=T0 + 600)
        self.assertEqual(self.merge_events(), ["unstack 77 repo=acme/app"])
        self.assertEqual(self.lines(self.stack_holds), [])
        self.assertIn("stack hold pending", self.out)
        os.unlink(flag)
        self.flush(now=T0 + 900)
        self.assertEqual(self.merge_events(), ["unstack 77 repo=acme/app", "unstack 77 repo=acme/app",
                                                f"merge {A} --auto --squash"])
        self.assertEqual(self.lines(self.stack_holds)[-1]["state"], "done")

    def test_merge_failure_after_unstack_retries_plain_merge(self):
        self.stack(A)
        self.seed_hold(parent=None, method="merge")
        flag = self.flag("merge_fails")
        self.flush(now=T0 + 600)
        self.assertEqual(self.merge_events(), ["unstack 77 repo=acme/app", f"merge {A} --auto --merge"])
        self.assertEqual(self.lines(self.stack_holds), [])
        os.unlink(flag)
        self.flush(now=T0 + 900)
        expected = ["unstack 77 repo=acme/app", f"merge {A} --auto --merge", f"merge {A} --auto --merge"]
        self.assertEqual(self.merge_events(), expected)
        self.assertEqual(self.lines(self.stack_holds)[-1]["state"], "done")
        self.flush(now=T0 + 1200)
        self.assertEqual(self.merge_events(), expected)

    def test_non_native_stack_drops_even_when_base_is_an_open_pr_branch(self):
        entry = self.sequel()
        del self.prs[A]["stack"]
        self.enqueue(entry)
        self.flush("--force")
        self.assertIn("base feature-parent-branch is not the default branch main (not in a native stack", self.out)
        self.assertEqual(self.lines(self.queue), [])
        self.assertEqual(self.posted_texts(), [])

    def test_feature_trunk_drops_with_exact_reason_without_graphql(self):
        self.stack(B, A)
        self.prs[A]["baseRefName"] = "feature/x"
        self.enqueue(self.entry(A, autoMerge="squash"))
        self.flush("--force")
        self.assertTrue(self.out.rstrip().endswith("dropped acme/app#1: base feature/x is not the default branch main"))
        self.assertFalse(any(e.startswith("api graphql") for e in self.events()))
        self.assertEqual(self.posted_texts(), [])

    def test_non_default_graphql_transient_failure_requeues(self):
        entry = self.sequel()
        self.flag("graphql_fails")
        self.enqueue(entry)
        self.flush("--force")
        self.assertEqual(self.lines(self.queue), [entry])
        self.assertEqual(self.posted_texts(), [])
        self.assertIn("requeued acme/app#1: gh stack lookup", self.out)

    def test_non_default_graphql_schema_error_drops_as_nonmember(self):
        self.enqueue(self.sequel())
        self.flag("graphql_schema_error")
        self.flush("--force")
        self.assertIn("not in a native stack", self.out)
        self.assertEqual(self.lines(self.queue), [])
        self.assertEqual(self.posted_texts(), [])

    def test_schema_error_in_graphql_json_is_also_nonmember(self):
        self.enqueue(self.sequel())
        self.prs[A]["graphql_payload"] = {
            "data": {"repository": {"pullRequest": None}},
            "errors": [{"message": "Field 'stack' doesn't exist on type 'PullRequest'"}]}
        self.flush("--force")
        self.assertIn("not in a native stack", self.out)
        self.assertEqual(self.lines(self.queue), [])
        self.assertEqual(self.posted_texts(), [])

    def test_schema_error_words_in_branch_names_do_not_hide_membership(self):
        entry = self.sequel()
        self.prs[B]["headRefName"] = "undefinedField"
        self.prs[A]["baseRefName"] = "undefinedField"
        self.enqueue(entry)
        self.flush("--force")
        self.assertEqual(len(self.posted_texts()), 1)
        self.assertEqual(self.lines(self.posted)[0]["stackHold"]["parent"], 2)
        self.assertEqual(self.merge_events(), [])

    def test_missing_stack_entry_is_nonmember(self):
        self.enqueue(self.sequel())
        self.prs[A]["graphql_payload"] = {"data": {"repository": {"pullRequest": {"stack": {"number": 77}}}}}
        self.flush("--force")
        self.assertIn("not in a native stack", self.out)
        self.assertEqual(self.lines(self.queue), [])
        self.assertEqual(self.posted_texts(), [])

    def test_incomplete_stack_entries_never_allow_unstack(self):
        self.seed_hold(parent=None)
        self.prs[A]["graphql_payload"] = {"data": {"repository": {"pullRequest": {
            "stackEntry": {"position": 0}, "stack": {"number": 77, "size": 2, "entries": {"nodes": [
                {"position": 0, "pullRequest": {"number": 1, "state": "OPEN", "headRefName": "a"}}
            ]}}}}}}
        self.flush(now=T0 + 600)
        self.assertIn("stack hold pending", self.out)
        self.assertEqual(self.merge_events(), [])
        self.assertEqual(self.lines(self.stack_holds), [])

    def test_ordinary_pr_graphql_failure_falls_back_to_plain_auto_merge(self):
        self.flag("graphql_fails")
        self.enqueue(self.entry(A, autoMerge="squash"))
        self.flush("--force")
        self.assertEqual(len(self.posted_texts()), 1)
        self.assertEqual(self.merge_events(), [f"merge {A} --auto --squash"])
        self.assertNotIn("stackHold", self.lines(self.posted)[0])
        self.assertIn("trying plain auto-merge", self.out)

    def test_sole_open_stack_member_already_on_main_is_unstacked_after_post(self):
        self.stack(A)
        self.enqueue(self.entry(A, autoMerge="squash"))
        self.flush("--force")
        self.assertEqual(self.merge_events(), ["unstack 77 repo=acme/app", f"merge {A} --auto --squash"])
        self.assertEqual(self.lines(self.stack_holds), [{"url": A, "state": "done"}])
        self.assertLess(self.events().index(f"ready {A}"), self.events().index("unstack 77 repo=acme/app"))

    def test_sequel_without_auto_merge_posts_without_durable_hold(self):
        self.enqueue(dict(self.sequel(), autoMerge=None))
        self.flush("--force")
        self.assertEqual(len(self.posted_texts()), 1)
        self.assertNotIn("stackHold", self.lines(self.posted)[0])
        self.assertEqual(self.lines(self.stack_holds), [])
        self.assertEqual(self.merge_events(), [])

    def test_hold_waits_for_base_retarget_and_logs_changed_reasons(self):
        self.sequel()
        self.seed_hold()
        self.flush(now=T0 + 600)
        self.prs[B]["state"] = "MERGED"
        self.flush(now=T0 + 900)
        self.assertIn("base not retargeted yet", self.out)
        self.flush(now=T0 + 1200)
        self.assertNotIn("stack hold held", self.out)
        self.assertEqual(self.merge_events(), [])
        self.assertEqual([r["reason"] for r in self.lines(self.stack_holds)],
                         ["stacked on #2", "base not retargeted yet"])

    def test_nearest_open_parent_ignores_merged_entries(self):
        self.stack(B, C, A)
        self.prs[C]["state"] = "MERGED"
        self.prs[A]["baseRefName"] = "parent"
        self.enqueue(self.entry(A, autoMerge="squash"))
        self.flush("--force")
        self.assertEqual(self.lines(self.posted)[0]["stackHold"]["parent"], 2)
        self.assertEqual(self.merge_events(), [])

    def test_reconcile_transient_graphql_failures_keep_hold_and_retry(self):
        self.stack(A)
        self.seed_hold(parent=None)
        for failure in ("graphql_fails", "graphql_bad_json", "graphql_errors"):
            with self.subTest(failure=failure):
                flag = self.flag(failure)
                self.flush(now=T0 + 600)
                self.assertIn("stack hold pending", self.out)
                self.assertEqual(self.merge_events(), [])
                self.assertEqual(self.lines(self.stack_holds), [])
                os.unlink(flag)
        self.flush(now=T0 + 900)
        self.assertEqual(self.lines(self.stack_holds)[-1]["state"], "done")

    def test_reconcile_schema_error_releases_as_nonmember(self):
        self.seed_hold()
        self.flag("graphql_schema_error")
        self.flush(now=T0 + 600)
        self.assertEqual(self.merge_events(), [f"merge {A} --auto --squash"])
        self.assertEqual(self.lines(self.stack_holds)[-1]["state"], "done")

    def test_bad_pr_does_not_stop_other_stack_holds(self):
        self.seed_hold(A)
        self.seed_hold(B)
        self.prs[A]["weird"] = True
        self.flush(now=T0 + 600)
        self.assertIn("stack hold pending acme/app#1", self.out)
        self.assertEqual(self.merge_events(), [f"merge {B} --auto --squash"])
        self.assertEqual(self.lines(self.stack_holds), [{"url": B, "state": "done"}])

    def test_reconcile_view_failure_is_pending_until_recovered(self):
        self.seed_hold()
        self.prs[A]["fail"] = True
        self.flush(now=T0 + 600)
        self.assertIn("stack hold pending acme/app#1: gh pr view", self.out)
        self.assertEqual(self.lines(self.stack_holds), [])
        self.prs[A]["fail"] = False
        self.flush(now=T0 + 900)
        self.assertEqual(self.lines(self.stack_holds)[-1]["state"], "done")

    def test_closed_or_merged_hold_is_dropped(self):
        self.seed_hold(A)
        self.seed_hold(B)
        self.prs[A]["state"] = "CLOSED"
        self.prs[B]["state"] = "MERGED"
        self.flush(now=T0 + 600)
        self.assertEqual(self.lines(self.stack_holds), [
            {"url": A, "state": "dropped", "reason": "PR is CLOSED"},
            {"url": B, "state": "dropped", "reason": "PR is MERGED"}])
        self.assertEqual(self.merge_events(), [])

    def test_only_reconciles_selected_hold(self):
        self.seed_hold(A)
        self.seed_hold(B)
        self.flush("--only", A, expect=1)
        self.assertEqual(self.merge_events(), [f"merge {A} --auto --squash"])
        self.assertEqual(self.lines(self.stack_holds), [{"url": A, "state": "done"}])

    def test_dry_run_shows_sequel_held_and_leaves_existing_holds_untouched(self):
        entry = self.sequel()
        self.enqueue(entry)
        self.seed_hold(B)
        self.flush("--dry-run")
        self.assertIn("DRY would post acme/app#1", self.out)
        self.assertIn("automerge=held (stacked on #2)", self.out)
        self.assertEqual(self.lines(self.queue), [entry])
        self.assertEqual(len(self.lines(self.posted)), 1)
        self.assertEqual(self.lines(self.stack_holds), [])
        self.assertEqual(self.merge_events(), [])

    def test_sequel_with_moved_head_still_drops(self):
        self.enqueue(self.sequel())
        self.prs[A]["headRefOid"] = "moved"
        self.flush("--force")
        self.assertIn("head moved", self.out)
        self.assertEqual(self.posted_texts(), [])
        self.assertEqual(self.lines(self.queue), [])


def iso(epoch):
    return dt.datetime.fromtimestamp(epoch, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


if __name__ == "__main__":
    unittest.main()
