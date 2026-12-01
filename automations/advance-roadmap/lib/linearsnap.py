#!/usr/bin/env python3
"""Snapshot the Dev team's active Linear issues for the read-only planning pass.

Linear is reached only through the `linear` CLI, which authenticates with the API
key it keeps in the macOS keychain (service `linear-cli`). The planning pass runs
in Codex's read-only sandbox, which can't read the keychain, so run.sh takes this
snapshot *before* launching it and hands over the file path instead.

Always writes OUT, and exits 0 either way: on failure the file carries
{"ok": false, "error": ...} so the planner falls back to file-based sources
knowingly rather than guessing why Linear is silent.

    linearsnap.py --out FILE
"""
import argparse
import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime

FIELDS = """
    pageInfo { hasNextPage endCursor }
    nodes {
      identifier title url priority priorityLabel updatedAt
      state { name type }
      labels { nodes { name parent { name } } }
      relations { nodes { type relatedIssue { identifier } } }
      inverseRelations { nodes { type issue { identifier } } }
      comments(first: 100) { nodes { body createdAt } }
      description
    }"""
# Active work, plus recently-closed tickets: a directive can ride on a ticket that's since been
# closed and still gate its repo's dirty tree (Step 1a), so the planner must see it. There used to
# be a `roadmap-directive` label driving a second query; it's retired — the planner now finds a
# pending directive by parsing the `## Directive` marker straight out of `description`, so this
# just needs every issue's description in front of it, active or recently closed.
ACTIVE_FILTER = """{
    team: { key: { eq: "DEV" } },
    state: { type: { nin: ["completed", "canceled"] } }
  }"""
CLOSED_FILTER = """{
    team: { key: { eq: "DEV" } },
    state: { type: { in: ["completed", "canceled"] } },
    updatedAt: { gt: "-P180D" }
  }"""


def issue_pages(issue_filter, page_size, deadline):
    after = ""
    seen_cursors = set()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("Linear snapshot pagination timed out")
        query = f"query {{ issues(first: {page_size}{after}, filter: {issue_filter}) {{{FIELDS}}} }}"
        p = subprocess.run(["linear", "api", query], capture_output=True, text=True,
                           timeout=min(90, remaining))
        if p.returncode != 0:
            raise RuntimeError((p.stderr or p.stdout).strip()[:500] or f"linear exited {p.returncode}")
        response = json.loads(p.stdout)
        if response.get("errors"):
            raise RuntimeError("Linear returned GraphQL errors while fetching issues")
        connection = response["data"]["issues"]
        page = connection["pageInfo"]
        yield from connection["nodes"]
        if page["hasNextPage"] is False:
            return
        cursor = page.get("endCursor")
        if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
            raise RuntimeError("Linear issue pagination returned a missing or repeated cursor")
        seen_cursors.add(cursor)
        after = ", after: " + json.dumps(cursor)


def fetch_issues():
    # The scheduler allows 180 seconds, including CLI and snapshot file overhead.
    deadline = time.monotonic() + 150
    by_id = {}
    for issue_filter, page_size in ((ACTIVE_FILTER, 100), (CLOSED_FILTER, 50)):
        for node in issue_pages(issue_filter, page_size, deadline):
            if node["identifier"] not in by_id:
                by_id[node["identifier"]] = flatten(node)
    return list(by_id.values())


def label_name(label):
    # Group children come back as bare names; `repo/<dir>` is what the docs match on.
    parent = (label.get("parent") or {}).get("name")
    return f"{parent}/{label['name']}" if parent else label["name"]


BOT_MARKER = "<!-- advance-roadmap:blocker -->"


def human_comments_sha(node):
    # This skill's own blocker comments are excluded, so posting one doesn't read as a change;
    # a reply from Jake does, and must re-open triage for that issue.
    bodies = sorted(c["body"] for c in node["comments"]["nodes"] if BOT_MARKER not in c["body"])
    return hashlib.sha1("\x00".join(bodies).encode()).hexdigest()[:16]


def blocker_comment(node):
    bot = [c for c in node["comments"]["nodes"] if BOT_MARKER in c["body"]]
    if not bot:
        return ""
    body = max(bot, key=lambda c: c.get("createdAt") or "")["body"]
    return body.replace(BOT_MARKER, "").strip()


def flatten(node):
    return {
        "id": node["identifier"],
        "title": node["title"],
        "url": node["url"],
        "state": node["state"]["name"],
        "state_type": node["state"]["type"],
        "priority": node["priority"],
        "priority_label": node["priorityLabel"],
        "updated_at": node["updatedAt"],
        "labels": sorted(label_name(l) for l in node["labels"]["nodes"]),
        "blocks": [r["relatedIssue"]["identifier"] for r in node["relations"]["nodes"] if r["type"] == "blocks"],
        "blocked_by": [r["issue"]["identifier"] for r in node["inverseRelations"]["nodes"] if r["type"] == "blocks"],
        "human_comments_sha": human_comments_sha(node),
        "blocker_comment": blocker_comment(node),
        "description": node.get("description") or "",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    snap = {"fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"), "source": "linear-cli"}
    try:
        nodes = fetch_issues()
        snap.update(ok=True, truncated=False, count=len(nodes), issues=nodes)
        print(f"linear: snapshot ok — {len(nodes)} DEV issues (active + recently-closed)")
    except Exception as e:  # noqa: BLE001 — any failure degrades to file-only triage
        snap.update(ok=False, error=str(e), issues=[])
        print(f"linear: snapshot FAILED — {e}")
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=2)
        f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
